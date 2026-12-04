#!/usr/bin/env python3
"""Bake the current project list into index.html and refresh sitemap.xml.

The page still loads live data from the GitHub API in the visitor's browser.
This script only writes a snapshot of that data into the HTML itself, so
search engines (and visitors with JavaScript off) see every project name,
description and link without running any script.

    python3 tools/snapshot.py              uses the public GitHub API
    python3 tools/snapshot.py --gh         uses the `gh` CLI (your login)

Run it after adding a project or changing a description, then commit
index.html and sitemap.xml. Only public, non-archived repos are included.
"""

import datetime as dt
import html
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

USER = "peanutismint"
ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "index.html"
SITEMAP = ROOT / "sitemap.xml"
USE_GH = "--gh" in sys.argv
# Repos to read one by one if the account-wide list can't be fetched.
FALLBACK = [a.split("=", 1)[1].split(",") for a in sys.argv if a.startswith("--repos=")]


def api(path, raw=False):
    if USE_GH:
        cmd = ["gh", "api", path] + (["-H", "Accept: application/vnd.github.raw"] if raw else [])
        out = subprocess.run(cmd, capture_output=True, text=True)
        if out.returncode:
            raise RuntimeError(out.stderr.strip() or out.stdout.strip())
        return out.stdout if raw else json.loads(out.stdout)
    req = urllib.request.Request("https://api.github.com/" + path, headers={
        "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
        "User-Agent": "rack-snapshot"})
    with urllib.request.urlopen(req) as r:
        body = r.read().decode("utf-8")
    return body if raw else json.loads(body)


def readme_shots(md, repo):
    urls = [a or b for a, b in re.findall(r'!\[[^\]]*\]\(\s*<?([^)\s>]+)|<img[^>]+src=["\']([^"\']+)', md, re.I)]
    out = []
    for u in urls:
        if re.search(r"shields\.io|badge|buymeacoffee|\.svg(\?|$)|githubusercontent\.com/u/|github/workflows", u, re.I):
            continue
        u = re.sub(r"^https://github\.com/([^/]+/[^/]+)/(?:blob|raw)/(.+)$", r"https://raw.githubusercontent.com/\1/\2", u)
        if not re.match(r"https?:", u, re.I):
            u = f"https://raw.githubusercontent.com/{USER}/{repo}/HEAD/" + re.sub(r"^\.?/", "", u)
        if not any(x["f"] == u for x in out):
            out.append({"t": u, "f": u})
    return out[:8]


def collect():
    try:
        listing = api(f"users/{USER}/repos?per_page=100&sort=pushed&type=owner")
    except Exception:
        if not FALLBACK:
            raise
        listing = [api(f"repos/{USER}/{n}") for n in FALLBACK[0]]
    repos = []
    for r in listing:
        if r.get("private") or r["archived"] or r["name"].lower() == f"{USER}.github.io":
            continue
        commit = None
        try:
            c = api(f"repos/{USER}/{r['name']}/commits?per_page=1")
            if c:
                c = c[0]
                commit = {"message": c["commit"]["message"], "date": c["commit"]["committer"]["date"], "url": c["html_url"]}
        except Exception:
            pass
        parent = None
        if r["fork"]:
            try:
                parent = (r.get("parent") or api(f"repos/{USER}/{r['name']}")["parent"])["full_name"]
            except Exception:
                pass
        shots, homepage = [], r.get("homepage") or None
        try:
            md = api(f"repos/{USER}/{r['name']}/readme", raw=True)
            shots = readme_shots(md, r["name"])
            if not homepage:
                m = re.search(rf"https://{USER}\.github\.io/{re.escape(r['name'])}/", md, re.I)
                if m:
                    homepage = m.group(0)
        except Exception:
            pass
        repos.append({"shots": shots, "fork": r["fork"], "parent": parent, "name": r["name"],
                      "description": r["description"], "language": r["language"],
                      "stars": r["stargazers_count"], "url": r["html_url"], "homepage": homepage,
                      "pushed_at": r["pushed_at"], "commit": commit})
    repos.sort(key=lambda r: r["pushed_at"], reverse=True)
    return repos


def esc(s):
    return html.escape(s or "", quote=True)


def static_cards(repos, sites):
    """The same markup render() builds in the browser, as plain HTML."""
    out = []
    for s in sites:
        out.append(
            f'<article class="mod"><div class="mod-top"><h2><a href="{esc(s["site"])}">{esc(s["name"])}</a></h2>'
            f'<span class="led hot" title="Live website"><i></i>Online</span></div>'
            f'<p class="desc">{esc(s["description"])}</p>'
            f'<div class="lcd"><div class="prompt">$ open {esc(s["host"])}</div>'
            f'<a class="msg" href="{esc(s["site"])}">live at {esc(s["host"])} · source is private</a></div>'
            f'<div class="mod-foot"><span class="lang">Website</span><span>Private repo</span>'
            f'<a class="live" href="{esc(s["site"])}">Visit {esc(s["name"])} ↗</a></div></article>')
    for r in repos:
        msg = (r["commit"] or {}).get("message", "").split("\n")[0]
        parts = [f'<article class="mod"><div class="mod-top"><h2><a href="{esc(r["url"])}">{esc(r["name"])}</a></h2></div>']
        if r["fork"]:
            parts.append(f'<p class="fork">⑂ Forked from {esc(r["parent"] or "another repo")}</p>')
        parts.append(f'<p class="desc{"" if r["description"] else " none"}">{esc(r["description"] or "No description yet.")}</p>')
        if r["shots"]:
            parts.append(f'<div class="shots"><span class="shot"><img src="{esc(r["shots"][0]["t"])}" alt="{esc(r["name"])} screenshot" loading="lazy" decoding="async"></span></div>')
        parts.append(f'<div class="lcd{"" if msg else " empty"}"><div class="prompt">$ git log -1</div><div class="msg">{esc(msg or "no commits found")}</div></div>')
        foot = []
        if r["language"]:
            foot.append(f'<span class="lang">{esc(r["language"])}</span>')
        if r["homepage"]:
            foot.append(f'<a class="live" href="{esc(r["homepage"])}">Open {esc(r["name"])} ↗</a>')
        parts.append(f'<div class="mod-foot">{"".join(foot)}</div></article>')
        out.append("".join(parts))
    return "\n".join(out)


def sites_from_page(page):
    block = re.search(r"const SITES = (\[.*?\n\]);", page, re.S).group(1)
    # The SITES literal is plain JS object syntax: quote its keys to read it as JSON.
    return json.loads(re.sub(r"([{,]\s*)([a-z]+):", r'\1"\2":', block))


def replace(page, start, end, body):
    pat = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    if not pat.search(page):
        raise SystemExit(f"index.html is missing the {start} marker")
    return pat.sub(lambda _: start + body + end, page, count=1)


def main():
    repos = collect()
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    page = PAGE.read_text(encoding="utf-8")
    sites = sites_from_page(page)
    data = json.dumps(repos, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page = re.sub(r"const SNAPSHOT = .*?;\nconst SNAPSHOT_AT = .*?;\n",
                  lambda _: f"const SNAPSHOT = {data};\nconst SNAPSHOT_AT = \"{now}\";\n", page, count=1, flags=re.S)
    page = replace(page, "<!--snapshot:start-->", "<!--snapshot:end-->", "\n" + static_cards(repos, sites) + "\n")
    PAGE.write_text(page, encoding="utf-8")

    last = max([r["pushed_at"] for r in repos] + [now])[:10]
    SITEMAP.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f'  <url><loc>https://{USER}.github.io/</loc><lastmod>{last}</lastmod></url>\n'
        '</urlset>\n', encoding="utf-8")
    print(f"Snapshot of {len(repos)} repos written to index.html; sitemap.xml updated.")


if __name__ == "__main__":
    main()
