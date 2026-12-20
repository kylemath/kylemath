#!/usr/bin/env python3
"""Auto-update kylemath's GitHub profile README.md and stats SVGs."""

from __future__ import annotations

import datetime as dt
import html
import io
import json
import math
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

USERNAME = "kylemath"
DISPLAY_NAME = "Kyle Mathewson"
ROOT = Path(__file__).resolve().parent.parent
README_PATH = ROOT / "README.md"
GENERATED_DIR = ROOT / "generated"
THUMBS_DIR = GENERATED_DIR / "thumbs"
THUMB_SIZE = (480, 270)
GRID_COLS = 6
GRID_ROWS = 4
GRID_LIMIT = GRID_COLS * GRID_ROWS

LANGUAGE_COLORS = {
    "Python": "#3572A5",
    "JavaScript": "#f1e05a",
    "TypeScript": "#3178c6",
    "HTML": "#e34c26",
    "CSS": "#563d7c",
    "Jupyter Notebook": "#DA5B0B",
    "MATLAB": "#e16737",
    "TeX": "#3D6117",
    "G-code": "#D08CF2",
    "C++": "#f34b7d",
    "C": "#555555",
    "Shell": "#89e051",
    "R": "#198CE7",
    "Rust": "#dea584",
    "Go": "#00ADD8",
    "Java": "#b07219",
    "Swift": "#F05138",
    "Vue": "#41b883",
    "SCSS": "#c6538c",
    "Makefile": "#427819",
    "Dockerfile": "#384d54",
    "ShaderLab": "#222c37",
    "GLSL": "#5686a5",
    "OpenSCAD": "#e5cd45",
}


def get_token() -> str:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token.strip()
    try:
        out = subprocess.check_output(["gh", "auth", "token"], text=True).strip()
        if out:
            return out
    except Exception:
        pass
    raise RuntimeError("GITHUB_TOKEN environment variable (or logged-in gh CLI) is required.")


def api_request(url: str, token: str, data: dict | None = None, method: str | None = None) -> dict | list:
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "kylemath-profile-updater",
    }
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def graphql(query: str, variables: dict, token: str) -> dict:
    res = api_request(
        "https://api.github.com/graphql",
        token,
        data={"query": query, "variables": variables},
        method="POST",
    )
    if "errors" in res:
        raise RuntimeError(f"GraphQL error: {res['errors']}")
    return res["data"]


def url_is_valid_image(url: str) -> bool:
    if not url or not url.startswith("https://"):
        return False
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "kylemath-profile-updater"},
        method="HEAD",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            return resp.status == 200 and (ctype.startswith("image/") or "octet-stream" in ctype)
    except Exception:
        return False


def fetch_json_url(url: str) -> dict | None:
    req = urllib.request.Request(url, headers={"User-Agent": "kylemath-profile-updater"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    return None


def fetch_public_repos(token: str) -> list[dict]:
    repos: list[dict] = []
    page = 1
    while True:
        url = (
            f"https://api.github.com/users/{USERNAME}/repos"
            f"?type=owner&sort=pushed&direction=desc&per_page=100&page={page}"
        )
        batch = api_request(url, token)
        if not batch:
            break
        for r in batch:
            if r.get("private") or r.get("fork") or r.get("archived"):
                continue
            if r.get("name", "").lower() == USERNAME.lower():
                continue
            repos.append(r)
        if len(batch) < 100:
            break
        page += 1
    return repos


FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
)


def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def short_card_title(title: str) -> str:
    clean = title.strip()
    if len(clean) > 24 and ":" in clean:
        clean = clean.split(":", 1)[0].strip()
    if len(clean) > 26:
        clean = clean[:23].rstrip() + "…"
    return clean


def make_cropped_thumbnail(
    repo_name: str,
    image_url: str,
    title: str,
    stars: int = 0,
) -> str:
    """Download image_url, crop to THUMB_SIZE, and bake a clean title bar onto the bottom."""
    THUMBS_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", repo_name)
    out_path = THUMBS_DIR / f"{safe_name}.jpg"
    req = urllib.request.Request(image_url, headers={"User-Agent": "kylemath-profile-updater"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
        with Image.open(io.BytesIO(raw)) as img:
            if img.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", img.size, (13, 17, 23))
                rgba = img.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[-1])
                img = bg
            else:
                img = img.convert("RGB")
            cropped = ImageOps.fit(
                img,
                THUMB_SIZE,
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.35),
            ).convert("RGBA")

            w, h = cropped.size
            bar_h = 54
            overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            # Dark translucent caption bar + subtle divider & outer frame
            draw.rectangle([(0, h - bar_h), (w, h)], fill=(13, 17, 23, 218))
            draw.line([(0, h - bar_h), (w, h - bar_h)], fill=(255, 255, 255, 38), width=1)
            draw.rectangle([(0, 0), (w - 1, h - 1)], outline=(128, 128, 128, 70), width=2)

            font_title = load_font(22)
            font_star = load_font(19)
            label = short_card_title(title)
            star_text = f"★ {stars}" if stars > 0 else ""

            pad_x = 14
            right_reserve = 0
            if star_text:
                sbox = draw.textbbox((0, 0), star_text, font=font_star)
                sw, sh = sbox[2] - sbox[0], sbox[3] - sbox[1]
                right_reserve = sw + 14
                draw.text(
                    (w - pad_x - sw, h - bar_h + (bar_h - sh) // 2 - 2),
                    star_text,
                    font=font_star,
                    fill=(245, 197, 66, 255),
                )

            max_title_w = w - 2 * pad_x - right_reserve
            while len(label) > 6:
                tbox = draw.textbbox((0, 0), label, font=font_title)
                if (tbox[2] - tbox[0]) <= max_title_w:
                    break
                label = label[:-2].rstrip() + "…"
            tbox = draw.textbbox((0, 0), label, font=font_title)
            th = tbox[3] - tbox[1]
            draw.text(
                (pad_x, h - bar_h + (bar_h - th) // 2 - 2),
                label,
                font=font_title,
                fill=(240, 246, 252, 255),
            )

            composed = Image.alpha_composite(cropped, overlay).convert("RGB")
            composed.save(out_path, format="JPEG", quality=86, optimize=True)
        return f"generated/thumbs/{safe_name}.jpg"
    except Exception as exc:
        print(f"Warning: failed to crop thumbnail for {repo_name} ({image_url}): {exc}")
        return image_url


def enrich_repo(repo: dict) -> dict:
    name = repo["name"]
    branch = repo.get("default_branch") or "main"
    cat_url = f"https://raw.githubusercontent.com/{USERNAME}/{name}/{branch}/catalogue.json"
    catalogue = fetch_json_url(cat_url) or {}

    title = (catalogue.get("title") or name).strip()
    desc = (catalogue.get("oneLiner") or repo.get("description") or "").strip()
    if len(desc) > 60:
        desc = desc[:57].rstrip() + "…"

    # Pick best public link
    link = ""
    for candidate in (
        catalogue.get("demoUrl"),
        repo.get("homepage"),
        f"https://{USERNAME}.github.io/{name}/" if repo.get("has_pages") else "",
        repo.get("html_url"),
    ):
        if isinstance(candidate, str) and candidate.strip().startswith(("http://", "https://")):
            link = candidate.strip()
            break

    # Pick best verified public image URL (never broken / never local)
    image_candidates = []
    if isinstance(catalogue.get("screenshot"), str) and catalogue["screenshot"].startswith("https://"):
        image_candidates.append(catalogue["screenshot"])
    image_candidates.extend(
        [
            f"https://raw.githubusercontent.com/{USERNAME}/{name}/{branch}/screenshot.png",
            f"https://raw.githubusercontent.com/{USERNAME}/{name}/{branch}/screenshot.jpg",
            f"https://raw.githubusercontent.com/{USERNAME}/{name}/{branch}/preview.png",
        ]
    )

    image_url = f"https://opengraph.githubassets.com/1/{USERNAME}/{name}"
    for cand in image_candidates:
        if url_is_valid_image(cand):
            image_url = cand
            break

    stars = int(repo.get("stargazers_count") or 0)
    forks = int(repo.get("forks_count") or 0)
    thumb_url = make_cropped_thumbnail(name, image_url, title, stars=stars)

    return {
        "name": name,
        "title": title,
        "description": desc,
        "link": link,
        "image_url": thumb_url,
        "stars": stars,
        "forks": forks,
        "pushed_at": repo.get("pushed_at") or "",
        "default_branch": branch,
    }


def score_recent_repo(repo: dict, token: str, now: dt.datetime) -> float:
    pushed_str = repo.get("pushed_at") or ""
    try:
        pushed_dt = dt.datetime.fromisoformat(pushed_str.replace("Z", "+00:00"))
    except ValueError:
        return 0.0

    age_days = max(0.0, (now - pushed_dt).total_seconds() / 86400.0)
    # Recency decay: half-life ~14 days
    recency_weight = math.exp(-age_days / 20.0)

    # Light volume boost from recent commits (up to 5)
    volume = 1.0
    try:
        commits = api_request(
            f"https://api.github.com/repos/{USERNAME}/{repo['name']}/commits?per_page=5",
            token,
        )
        recent_count = 0
        for c in commits:
            c_date = (c.get("commit") or {}).get("committer", {}).get("date")
            if not c_date:
                continue
            cdt = dt.datetime.fromisoformat(c_date.replace("Z", "+00:00"))
            if (now - cdt).total_seconds() <= 30 * 86400:
                recent_count += 1
        volume = 1.0 + 0.35 * recent_count
    except Exception:
        pass

    return recency_weight * volume


def render_grid(items: list[dict]) -> str:
    """Render responsive wrapping inline cards (no <table>, zero horizontal scroll on mobile)."""
    cards = []
    for item in items:
        link = html.escape(item["link"], quote=True)
        img = html.escape(item["image_url"], quote=True)
        alt = html.escape(item["title"], quote=True)
        tooltip_parts = [item["title"]]
        if item["description"]:
            tooltip_parts.append(item["description"])
        if item["stars"] > 0:
            tooltip_parts.append(f"★{item['stars']}")
        tooltip = html.escape(" — ".join(tooltip_parts), quote=True)
        cards.append(
            f'<a href="{link}" title="{tooltip}">'
            f'<img src="{img}" alt="{alt}" width="136" />'
            f"</a>"
        )
    return '<p align="center">\n' + "\n".join(cards) + "\n</p>"


def render_readme(recent_items: list[dict], starred_items: list[dict]) -> str:
    recent_table = render_grid(recent_items)
    starred_table = render_grid(starred_items)
    return f"""<div align="center">

<a href="https://kylemath.github.io/cursor-launcher/">
  <img src="https://img.shields.io/badge/Project_library-grid_&_feed-667eea?style=for-the-badge" alt="Project library" />
</a>
&nbsp;
<a href="https://kylemathewson.com">
  <img src="https://img.shields.io/badge/Academic_homepage-kylemathewson.com-161b22?style=for-the-badge" alt="Academic homepage" />
</a>
&nbsp;
<a href="https://github.com/kylemath?tab=repositories">
  <img src="https://img.shields.io/badge/GitHub-kylemath-24292f?style=for-the-badge&logo=github" alt="GitHub repos" />
</a>

</div>

Recent public work, ranked by recent activity. Full grid and feed: **[Project library](https://kylemath.github.io/cursor-launcher/)**.

{recent_table}

### Most starred

{starred_table}

<div align="center">

<p>
<img src="https://img.shields.io/badge/EEG-research-6f42c1?style=flat-square" alt="EEG" />
<img src="https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python" />
<img src="https://img.shields.io/badge/JavaScript-F7DF1E?style=flat-square&logo=javascript&logoColor=black" alt="JavaScript" />
<img src="https://img.shields.io/badge/open_tools-for_neuroscience-1f6feb?style=flat-square" alt="Open tools" />
</p>

![](generated/overview.svg#gh-dark-mode-only)
![](generated/overview.svg#gh-light-mode-only)
![](generated/languages.svg#gh-dark-mode-only)
![](generated/languages.svg#gh-light-mode-only)

</div>
"""


def fetch_stats(token: str) -> tuple[dict, list[tuple[str, int, str]]]:
    query = """
    query($login: String!) {
      user(login: $login) {
        pullRequests(first: 1) { totalCount }
        issues(first: 1) { totalCount }
        repositoriesContributedTo(first: 1, contributionTypes: [COMMIT, ISSUE, PULL_REQUEST, REPOSITORY]) {
          totalCount
        }
        contributionsCollection {
          contributionYears
        }
        repositories(ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC, first: 100) {
          nodes {
            stargazerCount
            forkCount
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node {
                  name
                  color
                }
              }
            }
          }
        }
      }
    }
    """
    data = graphql(query, {"login": USERNAME}, token)["user"]
    years = data["contributionsCollection"]["contributionYears"]

    total_contributions = 0
    year_query = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          contributionCalendar {
            totalContributions
          }
        }
      }
    }
    """
    for y in years:
        ydata = graphql(
            year_query,
            {"login": USERNAME, "from": f"{y}-01-01T00:00:00Z", "to": f"{y}-12-31T23:59:59Z"},
            token,
        )
        total_contributions += ydata["user"]["contributionsCollection"]["contributionCalendar"][
            "totalContributions"
        ]

    stars = 0
    forks = 0
    lang_sizes: dict[str, int] = {}
    lang_colors: dict[str, str] = {}
    for repo in data["repositories"]["nodes"]:
        stars += repo["stargazerCount"]
        forks += repo["forkCount"]
        for edge in repo["languages"]["edges"]:
            lname = edge["node"]["name"]
            lang_sizes[lname] = lang_sizes.get(lname, 0) + edge["size"]
            if edge["node"].get("color"):
                lang_colors[lname] = edge["node"]["color"]

    top_langs = sorted(lang_sizes.items(), key=lambda x: x[1], reverse=True)[:7]
    lang_list = [
        (name, size, lang_colors.get(name) or LANGUAGE_COLORS.get(name, "#8b949e"))
        for name, size in top_langs
    ]

    overview = {
        "stars": stars,
        "forks": forks,
        "contributions": total_contributions,
        "prs": data["pullRequests"]["totalCount"],
        "issues": data["issues"]["totalCount"],
        "contributed_to": data["repositoriesContributedTo"]["totalCount"],
    }
    return overview, lang_list


def render_overview_svg(stats: dict) -> str:
    return f"""<svg id="gh-dark-mode-only" width="360" height="210" xmlns="http://www.w3.org/2000/svg">
<style>
svg {{
  font-family: -apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif, Apple Color Emoji, Segoe UI Emoji;
  font-size: 14px;
  line-height: 21px;
}}

#background {{
  width: calc(100% - 10px);
  height: calc(100% - 10px);
  fill: white;
  stroke: rgb(225, 228, 232);
  stroke-width: 1px;
  rx: 6px;
  ry: 6px;
}}

#gh-dark-mode-only:target #background {{
  fill: #0d1117;
  stroke-width: 0.5px;
}}

foreignObject {{
  width: calc(100% - 10px - 32px);
  height: calc(100% - 10px - 32px);
}}

table {{
  width: 100%;
  border-collapse: collapse;
  table-layout: auto;
}}

th {{
  padding: 0.5em;
  padding-top: 0;
  text-align: left;
  font-size: 14px;
  font-weight: 600;
  color: rgb(3, 102, 214);
}}

#gh-dark-mode-only:target th {{
  color: #58a6ff;
}}

td {{
  margin-bottom: 16px;
  margin-top: 8px;
  padding: 0.25em;
  font-size: 12px;
  line-height: 18px;
  color: rgb(88, 96, 105);
}}

#gh-dark-mode-only:target td {{
  color: #c9d1d9;
}}

tr {{
  transform: translateX(-200%);
  animation: slideIn 2s ease-in-out forwards;
}}

.octicon {{
  fill: rgb(88, 96, 105);
  margin-right: 1ch;
  vertical-align: top;
}}

#gh-dark-mode-only:target .octicon {{
  fill: #8b949e;
}}

@keyframes slideIn {{
  to {{
    transform: translateX(0);
  }}
}}
</style>
<g>
<rect x="5" y="5" id="background" />
<g>
<foreignObject x="21" y="21" width="318" height="168">
<div xmlns="http://www.w3.org/1999/xhtml">

<table>
<thead><tr style="transform: translateX(0);">
<th colspan="2">{html.escape(DISPLAY_NAME)}'s GitHub Statistics</th>
</tr></thead>
<tbody>

<tr><td><svg class="octicon" viewBox="0 0 16 16" xmlns="http://www.w3.org/2000/svg" version="1.1" width="16" height="16"><path fill-rule="evenodd" d="M8 .25a.75.75 0 01.673.418l1.882 3.815 4.21.612a.75.75 0 01.416 1.279l-3.046 2.97.719 4.192a.75.75 0 01-1.088.791L8 12.347l-3.766 1.98a.75.75 0 01-1.088-.79l.72-4.194L.818 6.374a.75.75 0 01.416-1.28l4.21-.611L7.327.668A.75.75 0 018 .25zm0 2.445L6.615 5.5a.75.75 0 01-.564.41l-3.097.45 2.24 2.184a.75.75 0 01.216.664l-.528 3.084 2.769-1.456a.75.75 0 01.698 0l2.77 1.456-.53-3.084a.75.75 0 01.216-.664l2.24-2.183-3.096-.45a.75.75 0 01-.564-.41L8 2.694v.001z"></path></svg>Stars</td><td>{stats["stars"]:,}</td></tr>

<tr style="animation-delay: 150ms"><td><svg class="octicon" viewBox="0 0 16 16" xmlns="http://www.w3.org/2000/svg" version="1.1" width="16" height="16" role="img"><path fill-rule="evenodd" d="M5 3.25a.75.75 0 11-1.5 0 .75.75 0 011.5 0zm0 2.122a2.25 2.25 0 10-1.5 0v.878A2.25 2.25 0 005.75 8.5h1.5v2.128a2.251 2.251 0 101.5 0V8.5h1.5a2.25 2.25 0 002.25-2.25v-.878a2.25 2.25 0 10-1.5 0v.878a.75.75 0 01-.75.75h-4.5A.75.75 0 015 6.25v-.878zm3.75 7.378a.75.75 0 11-1.5 0 .75.75 0 011.5 0zm3-8.75a.75.75 0 100-1.5.75.75 0 000 1.5z"></path></svg>Forks</td><td>{stats["forks"]:,}</td></tr>

<tr style="animation-delay: 300ms"><td><svg class="octicon" viewBox="0 0 16 16" xmlns="http://www.w3.org/2000/svg" version="1.1" width="16" height="16" aria-hidden="true"><path fill-rule="evenodd" d="M1 2.5A2.5 2.5 0 013.5 0h8.75a.75.75 0 01.75.75v3.5a.75.75 0 01-1.5 0V1.5h-8a1 1 0 00-1 1v6.708A2.492 2.492 0 013.5 9h3.25a.75.75 0 010 1.5H3.5a1 1 0 100 2h5.75a.75.75 0 010 1.5H3.5A2.5 2.5 0 011 11.5v-9zm13.23 7.79a.75.75 0 001.06-1.06l-2.505-2.505a.75.75 0 00-1.06 0L9.22 9.229a.75.75 0 001.06 1.061l1.225-1.224v6.184a.75.75 0 001.5 0V9.066l1.224 1.224z"></path></svg>All-time contributions</td><td>{stats["contributions"]:,}</td></tr>

<tr style="animation-delay: 450ms"><td><svg class="octicon" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16"><path fill-rule="evenodd" d="M8.75 1.75a.75.75 0 00-1.5 0V5H4a.75.75 0 000 1.5h3.25v3.25a.75.75 0 001.5 0V6.5H12A.75.75 0 0012 5H8.75V1.75zM4 13a.75.75 0 000 1.5h8a.75.75 0 100-1.5H4z"></path></svg>Pull requests</td><td>{stats["prs"]:,}</td></tr>

<tr style="animation-delay: 600ms"><td><svg class="octicon" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16"><path fill-rule="evenodd" d="M1.679 7.932c.412-.621 1.242-1.75 2.366-2.717C5.175 4.242 6.527 3.5 8 3.5c1.473 0 2.824.742 3.955 1.715 1.124.967 1.954 2.096 2.366 2.717a.119.119 0 010 .136c-.412.621-1.242 1.75-2.366 2.717C10.825 11.758 9.473 12.5 8 12.5c-1.473 0-2.824-.742-3.955-1.715C2.92 9.818 2.09 8.69 1.679 8.068a.119.119 0 010-.136zM8 2c-1.981 0-3.67.992-4.933 2.078C1.797 5.169.88 6.423.43 7.1a1.619 1.619 0 000 1.798c.45.678 1.367 1.932 2.637 3.024C4.329 13.008 6.019 14 8 14c1.981 0 3.67-.992 4.933-2.078 1.27-1.091 2.187-2.345 2.637-3.023a1.619 1.619 0 000-1.798c-.45-.678-1.367-1.932-2.637-3.023C11.671 2.992 9.981 2 8 2zm0 8a2 2 0 100-4 2 2 0 000 4z"></path></svg>Issues opened</td><td>{stats["issues"]:,}</td></tr>

<tr style="animation-delay: 750ms"><td><svg class="octicon" viewBox="0 0 16 16" xmlns="http://www.w3.org/2000/svg" version="1.1" width="16" height="16" aria-hidden="true"><path fill-rule="evenodd" d="M2 2.5A2.5 2.5 0 014.5 0h8.75a.75.75 0 01.75.75v12.5a.75.75 0 01-.75.75h-2.5a.75.75 0 110-1.5h1.75v-2h-8a1 1 0 00-.714 1.7.75.75 0 01-1.072 1.05A2.495 2.495 0 012 11.5v-9zm10.5-1V9h-8c-.356 0-.694.074-1 .208V2.5a1 1 0 011-1h8zM5 12.25v3.25a.25.25 0 00.4.2l1.45-1.087a.25.25 0 01.3 0L8.6 15.7a.25.25 0 00.4-.2v-3.25a.25.25 0 00-.25-.25h-3.5a.25.25 0 00-.25.25z"></path></svg>Repositories with contributions</td><td>{stats["contributed_to"]:,}</td></tr>

</tbody>
</table>

</div>
</foreignObject>
</g>
</g>
</svg>
"""


def render_languages_svg(lang_list: list[tuple[str, int, str]]) -> str:
    total = sum(size for _, size, _ in lang_list) or 1
    bars = []
    items = []
    for idx, (name, size, color) in enumerate(lang_list):
        pct = 100.0 * size / total
        bars.append(f'<span style="background-color: {color};width: {pct:.3f}%;" class="progress-item"></span>')
        items.append(
            f'<li style="animation-delay: {idx * 150}ms;">'
            f'<svg xmlns="http://www.w3.org/2000/svg" class="octicon" style="fill:{color};" viewBox="0 0 16 16" version="1.1" width="16" height="16">'
            f'<path fill-rule="evenodd" d="M8 4a4 4 0 100 8 4 4 0 000-8z"></path></svg>'
            f'<span class="lang">{html.escape(name)}</span>'
            f'<span class="percent">{pct:.2f}%</span></li>'
        )
    bars_html = "".join(bars)
    items_html = "\n".join(items)
    return f"""<svg id="gh-dark-mode-only" width="360" height="210" xmlns="http://www.w3.org/2000/svg">
<style>
svg {{
  font-family: -apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif, Apple Color Emoji, Segoe UI Emoji;
  font-size: 14px;
  line-height: 21px;
}}

#background {{
  width: calc(100% - 10px);
  height: calc(100% - 10px);
  fill: white;
  stroke: rgb(225, 228, 232);
  stroke-width: 1px;
  rx: 6px;
  ry: 6px;
}}

#gh-dark-mode-only:target #background {{
  fill: #0d1117;
  stroke-width: 0.5px;
}}

foreignObject {{
  width: calc(100% - 10px - 32px);
  height: calc(100% - 10px - 24px);
}}

h2 {{
  margin-top: 0;
  margin-bottom: 0.75em;
  line-height: 24px;
  font-size: 16px;
  font-weight: 600;
  color: rgb(36, 41, 46);
  fill: rgb(36, 41, 46);
}}

#gh-dark-mode-only:target h2 {{
  color: #c9d1d9;
  fill: #c9d1d9;
}}

ul {{
  list-style: none;
  padding-left: 0;
  margin-top: 0;
  margin-bottom: 0;
}}

li {{
  display: inline-flex;
  font-size: 12px;
  margin-right: 1ch;
  align-items: center;
  flex-wrap: nowrap;
  transform: translateX(-500%);
  animation: slideIn 2s ease-in-out forwards;
}}

@keyframes slideIn {{
  to {{
    transform: translateX(0);
  }}
}}

div.ellipsis {{
  height: 176px;
  overflow: hidden;
  text-overflow: ellipsis;
}}

.octicon {{
  fill: rgb(88, 96, 105);
  margin-right: 0.5ch;
  vertical-align: top;
}}

#gh-dark-mode-only:target .octicon {{
  color: #8b949e;
  fill: #8b949e;
}}

.progress {{
  display: flex;
  height: 8px;
  overflow: hidden;
  background-color: rgb(225, 228, 232);
  border-radius: 6px;
  outline: 1px solid transparent;
  margin-bottom: 1em;
}}

#gh-dark-mode-only:target .progress {{
  background-color: rgba(110, 118, 129, 0.4);
}}

.progress-item {{
  outline: 2px solid rgb(225, 228, 232);
  border-collapse: collapse;
}}

#gh-dark-mode-only:target .progress-item {{
  outline: 2px solid #393f47;
}}

.lang {{
  font-weight: 600;
  margin-right: 4px;
  color: rgb(36, 41, 46);
}}

#gh-dark-mode-only:target .lang {{
  color: #c9d1d9;
}}

.percent {{
  color: rgb(88, 96, 105)
}}

#gh-dark-mode-only:target .percent {{
  color: #8b949e;
}}
</style>
<g>
<rect x="5" y="5" id="background" />
<g>
<foreignObject x="21" y="17" width="318" height="176">
<div xmlns="http://www.w3.org/1999/xhtml" class="ellipsis">

<h2>Languages Used (By File Size)</h2>

<div>
<span class="progress">
{bars_html}
</span>
</div>

<ul>

{items_html}

</ul>

</div>
</foreignObject>
</g>
</g>
</svg>
"""


def main() -> None:
    token = get_token()
    now = dt.datetime.now(dt.timezone.utc)

    print("Fetching public repositories...")
    repos = fetch_public_repos(token)
    print(f"Found {len(repos)} public non-fork repositories.")

    # Recent: score top 40 most recently pushed
    recent_candidates = repos[:40]
    scored = [(score_recent_repo(r, token, now), r) for r in recent_candidates]
    scored.sort(key=lambda x: x[0], reverse=True)
    top_recent = [enrich_repo(r) for _, r in scored[:GRID_LIMIT]]

    # Most starred: top GRID_LIMIT by stars, forks, pushed_at
    starred_sorted = sorted(
        repos,
        key=lambda r: (
            int(r.get("stargazers_count") or 0),
            int(r.get("forks_count") or 0),
            r.get("pushed_at") or "",
        ),
        reverse=True,
    )
    top_starred = [enrich_repo(r) for r in starred_sorted[:GRID_LIMIT]]

    # Remove stale thumbnails no longer referenced
    active_thumbs = {
        Path(item["image_url"]).name
        for item in (*top_recent, *top_starred)
        if item["image_url"].startswith("generated/thumbs/")
    }
    if THUMBS_DIR.exists():
        for existing in THUMBS_DIR.iterdir():
            if existing.is_file() and existing.name not in active_thumbs:
                existing.unlink()

    print("Writing README.md...")
    README_PATH.write_text(render_readme(top_recent, top_starred), encoding="utf-8")

    print("Fetching GitHub stats for SVGs...")
    overview_stats, lang_list = fetch_stats(token)
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    (GENERATED_DIR / "overview.svg").write_text(render_overview_svg(overview_stats), encoding="utf-8")
    (GENERATED_DIR / "languages.svg").write_text(render_languages_svg(lang_list), encoding="utf-8")
    print("Done! Updated README.md, generated/overview.svg, and generated/languages.svg.")


if __name__ == "__main__":
    main()
