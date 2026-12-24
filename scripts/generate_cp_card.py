#!/usr/bin/env python3
"""Generate dark and light competitive programming SVG summary cards.

Queries Codeforces public API and LeetCode GraphQL for handle ``Orisis203``,
falling back cleanly to verified static values when an upstream API rate-limits,
times out, or returns an empty/unmatched user payload.
"""

from __future__ import annotations

import datetime as dt
import html
import http.cookiejar
import json
import pathlib
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, Optional

HANDLE = "Orisis203"
REQUEST_TIMEOUT_S = 15
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)

ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"


@dataclass
class CodeforcesStats:
    handle: str = HANDLE
    rank: str = "Specialist"
    rating: int = 1434
    max_rating: int = 1434
    max_rank: str = "Specialist"
    contests: Optional[int] = None
    solved: Optional[int] = None
    live: bool = False


@dataclass
class LeetCodeStats:
    handle: str = HANDLE
    badge: str = "Knight"
    rating: int = 2071
    max_rating: int = 2071
    global_rank: Optional[int] = None
    top_pct: Optional[float] = None
    contests: Optional[int] = None
    easy: Optional[int] = None
    medium: Optional[int] = None
    hard: Optional[int] = None
    total: Optional[int] = None
    live: bool = False


def _http_get_json(url: str, timeout: int = REQUEST_TIMEOUT_S) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_codeforces_stats(handle: str = HANDLE) -> CodeforcesStats:
    stats = CodeforcesStats(handle=handle)
    try:
        info = _http_get_json(f"https://codeforces.com/api/user.info?handles={handle}")
        if info.get("status") == "OK" and info.get("result"):
            user = info["result"][0]
            stats.rank = str(user.get("rank") or stats.rank).title()
            stats.max_rank = str(user.get("maxRank") or stats.rank).title()
            if isinstance(user.get("rating"), int):
                stats.rating = user["rating"]
            if isinstance(user.get("maxRating"), int):
                stats.max_rating = user["maxRating"]
            stats.live = True
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, IndexError):
        return stats

    try:
        rating_res = _http_get_json(f"https://codeforces.com/api/user.rating?handle={handle}")
        if rating_res.get("status") == "OK" and isinstance(rating_res.get("result"), list):
            stats.contests = len(rating_res["result"])
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError):
        pass

    try:
        status_res = _http_get_json(
            f"https://codeforces.com/api/user.status?handle={handle}&from=1&count=10000",
            timeout=20,
        )
        if status_res.get("status") == "OK" and isinstance(status_res.get("result"), list):
            unique_ok: set[tuple[str, str, str]] = set()
            for sub in status_res["result"]:
                if sub.get("verdict") != "OK":
                    continue
                prob = sub.get("problem") or {}
                cid = str(prob.get("contestId") or prob.get("problemsetName") or "")
                idx = str(prob.get("index") or "")
                name = str(prob.get("name") or "")
                unique_ok.add((cid, idx, name))
            stats.solved = len(unique_ok)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError):
        pass

    return stats


def fetch_leetcode_stats(handle: str = HANDLE) -> LeetCodeStats:
    stats = LeetCodeStats(handle=handle)
    query = """
    query userProfile($username: String!) {
      matchedUser(username: $username) {
        username
        profile {
          ranking
        }
        submitStatsGlobal {
          acSubmissionNum {
            difficulty
            count
          }
        }
        badges {
          displayName
        }
      }
      userContestRanking(username: $username) {
        attendedContestsCount
        rating
        globalRanking
        topPercentage
        badge {
          name
        }
      }
    }
    """
    payload = json.dumps({"query": query, "variables": {"username": handle}}).encode("utf-8")

    try:
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

        # Best-effort prefetch to pick up csrftoken if required by LeetCode edge.
        try:
            home_req = urllib.request.Request(
                f"https://leetcode.com/u/{handle}/",
                headers={"User-Agent": USER_AGENT},
            )
            with opener.open(home_req, timeout=8):
                pass
        except Exception:
            pass

        csrf = ""
        for cookie in cj:
            if cookie.name == "csrftoken":
                csrf = cookie.value
                break

        headers = {
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Referer": f"https://leetcode.com/u/{handle}/",
            "Origin": "https://leetcode.com",
        }
        if csrf:
            headers["x-csrftoken"] = csrf

        req = urllib.request.Request("https://leetcode.com/graphql", data=payload, headers=headers)
        with opener.open(req, timeout=REQUEST_TIMEOUT_S) as resp:
            data = json.loads(resp.read().decode("utf-8")).get("data") or {}

        matched = data.get("matchedUser")
        if not matched:
            return stats

        ac_list = (matched.get("submitStatsGlobal") or {}).get("acSubmissionNum") or []
        counts = {item.get("difficulty"): item.get("count") for item in ac_list if isinstance(item, dict)}
        if isinstance(counts.get("All"), int):
            stats.total = counts["All"]
            stats.easy = counts.get("Easy")
            stats.medium = counts.get("Medium")
            stats.hard = counts.get("Hard")

        ranking_info = data.get("userContestRanking") or {}
        if isinstance(ranking_info.get("rating"), (int, float)):
            live_rating = round(ranking_info["rating"])
            stats.rating = live_rating
            stats.max_rating = max(stats.max_rating, live_rating)
        if isinstance(ranking_info.get("globalRanking"), int):
            stats.global_rank = ranking_info["globalRanking"]
        if isinstance(ranking_info.get("topPercentage"), (int, float)):
            stats.top_pct = float(ranking_info["topPercentage"])
        if isinstance(ranking_info.get("attendedContestsCount"), int):
            stats.contests = ranking_info["attendedContestsCount"]

        badge_name = (ranking_info.get("badge") or {}).get("name")
        if badge_name:
            stats.badge = str(badge_name)

        stats.live = True
    except Exception:
        return stats

    return stats


def _esc(val: Any) -> str:
    return html.escape(str(val), quote=True)


def render_svg(lc: LeetCodeStats, cf: CodeforcesStats, theme: str) -> str:
    is_dark = theme == "dark"
    p = (
        {
            "bg": "#0d1117",
            "panel": "#161b22",
            "border": "#30363d",
            "text": "#f0f6fc",
            "muted": "#8b949e",
            "subtle": "#6e7681",
            "rose": "#f43f5e",
            "indigo": "#6366f1",
            "pill_bg": "#21262d",
            "pill_text": "#e2e8f0",
            "track": "#21262d",
            "easy": "#22c55e",
            "medium": "#f59e0b",
            "hard": "#f43f5e",
        }
        if is_dark
        else {
            "bg": "#ffffff",
            "panel": "#f6f8fa",
            "border": "#d0d7de",
            "text": "#0f172a",
            "muted": "#475569",
            "subtle": "#64748b",
            "rose": "#e11d48",
            "indigo": "#4f46e5",
            "pill_bg": "#eef2f6",
            "pill_text": "#1e293b",
            "track": "#e2e8f0",
            "easy": "#16a34a",
            "medium": "#d97706",
            "hard": "#e11d48",
        }
    )

    updated = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d UTC")

    # Left panel: LeetCode content
    if lc.live and lc.total is not None:
        total = max(1, lc.total)
        easy = lc.easy or 0
        med = lc.medium or 0
        hard = lc.hard or 0
        bar_w = 376.0
        w_e = round(bar_w * (easy / total), 1)
        w_m = round(bar_w * (med / total), 1)
        w_h = round(max(0.0, bar_w - w_e - w_m), 1)
        lc_left_label = "CONTEST RATING"
        lc_left_value = f"{lc.rating}"
        lc_left_sub = f"Max {lc.max_rating}"
        lc_metric_label = "SOLVED PROBLEMS"
        lc_metric_value = f"{lc.total}"
        lc_sub_right = (
            f"Top {lc.top_pct:.1f}%" if lc.top_pct is not None else f"Peak {lc.max_rating}"
        )
        lc_bottom = f"""
        <rect x="0" y="0" width="376" height="7" rx="3.5" fill="{p['track']}"/>
        <rect x="0" y="0" width="{w_e}" height="7" rx="3.5" fill="{p['easy']}"/>
        <rect x="{w_e}" y="0" width="{w_m}" height="7" fill="{p['medium']}"/>
        <rect x="{round(w_e + w_m, 1)}" y="0" width="{w_h}" height="7" rx="3.5" fill="{p['hard']}"/>
        <text x="0" y="25" fill="{p['easy']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="11.5" font-weight="600">Easy {easy}</text>
        <text x="128" y="25" fill="{p['medium']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="11.5" font-weight="600">Medium {med}</text>
        <text x="278" y="25" fill="{p['hard']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="11.5" font-weight="600">Hard {hard}</text>
        """
    else:
        lc_left_label = "PEAK RATING"
        lc_left_value = f"{lc.max_rating}"
        lc_left_sub = "Knight"
        lc_metric_label = "BEST CONTEST"
        lc_metric_value = "#629"
        lc_sub_right = "Weekly 510"
        # Rating progress relative to 2400 Guardian scale
        fill_w = round(min(376.0, max(40.0, 376.0 * (lc.max_rating / 2400.0))), 1)
        lc_bottom = f"""
        <rect x="0" y="0" width="376" height="7" rx="3.5" fill="{p['track']}"/>
        <rect x="0" y="0" width="{fill_w}" height="7" rx="3.5" fill="url(#cp-grad-{theme})"/>
        <text x="0" y="25" fill="{p['muted']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="11">Global: #629 (W510) · #682 (BW187) · #813 (BW185)</text>
        """

    # Right panel: Codeforces content
    cf_solved_str = str(cf.solved) if cf.solved is not None else "Active"
    cf_contests_str = f"{cf.contests} Contests" if cf.contests is not None else "Rated C++"
    cf_fill_w = round(min(376.0, max(40.0, 376.0 * (cf.max_rating / 1900.0))), 1)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 240" width="900" height="240" role="img" aria-label="Competitive Programming Stats for Orisis203">
  <defs>
    <linearGradient id="cp-grad-{theme}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{p['rose']}"/>
      <stop offset="100%" stop-color="{p['indigo']}"/>
    </linearGradient>
    <clipPath id="cp-clip-{theme}">
      <rect x="1" y="1" width="898" height="238" rx="14" ry="14"/>
    </clipPath>
  </defs>

  <g clip-path="url(#cp-clip-{theme})">
    <rect width="900" height="240" fill="{p['bg']}"/>
    <rect x="0" y="0" width="900" height="2" fill="url(#cp-grad-{theme})"/>

    <!-- Header Strip -->
    <text x="26" y="34" fill="{p['text']}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="14" font-weight="700" letter-spacing="0.4">COMPETITIVE PROGRAMMING  ·  LIVE TELEMETRY</text>
    <text x="874" y="34" text-anchor="end" fill="{p['subtle']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="11">HANDLE: {_esc(HANDLE)}  ·  {updated}</text>

    <!-- Left Card: LeetCode -->
    <g transform="translate(24, 50)">
      <rect x="0" y="0" width="416" height="156" rx="10" fill="{p['panel']}" stroke="{p['border']}" stroke-width="1"/>
      <text x="20" y="28" fill="{p['text']}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="15" font-weight="700">LeetCode</text>
      <text x="96" y="28" fill="{p['muted']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="11.5">@{_esc(lc.handle)}</text>

      <rect x="308" y="12" width="88" height="22" rx="11" fill="{p['pill_bg']}" stroke="{p['rose']}" stroke-opacity="0.65"/>
      <text x="352" y="26.5" text-anchor="middle" fill="{p['rose']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="11" font-weight="700">{_esc(lc.badge.upper())}</text>

      <!-- Key Metrics -->
      <text x="20" y="64" fill="{p['subtle']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="10" letter-spacing="0.7">{_esc(lc_left_label)}</text>
      <text x="20" y="92" fill="{p['text']}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="24" font-weight="800">{_esc(lc_left_value)}</text>
      <text x="94" y="92" fill="{p['muted']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="11">{_esc(lc_left_sub)}</text>

      <text x="220" y="64" fill="{p['subtle']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="10" letter-spacing="0.7">{_esc(lc_metric_label)}</text>
      <text x="220" y="92" fill="{p['text']}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="24" font-weight="800">{_esc(lc_metric_value)}</text>
      <text x="294" y="92" fill="{p['muted']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="11">{_esc(lc_sub_right)}</text>

      <!-- Progress / Breakdown -->
      <g transform="translate(20, 114)">
        {lc_bottom}
      </g>
    </g>

    <!-- Right Card: Codeforces -->
    <g transform="translate(460, 50)">
      <rect x="0" y="0" width="416" height="156" rx="10" fill="{p['panel']}" stroke="{p['border']}" stroke-width="1"/>
      <text x="20" y="28" fill="{p['text']}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="15" font-weight="700">Codeforces</text>
      <text x="112" y="28" fill="{p['muted']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="11.5">@{_esc(cf.handle)}</text>

      <rect x="292" y="12" width="104" height="22" rx="11" fill="{p['pill_bg']}" stroke="{p['indigo']}" stroke-opacity="0.7"/>
      <text x="344" y="26.5" text-anchor="middle" fill="{p['indigo']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="11" font-weight="700">{_esc(cf.rank.upper())}</text>

      <!-- Key Metrics -->
      <text x="20" y="64" fill="{p['subtle']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="10" letter-spacing="0.7">CURRENT RATING</text>
      <text x="20" y="92" fill="{p['text']}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="24" font-weight="800">{_esc(cf.rating)}</text>
      <text x="94" y="92" fill="{p['muted']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="11">Peak {_esc(cf.max_rating)}</text>

      <text x="220" y="64" fill="{p['subtle']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="10" letter-spacing="0.7">ACCEPTED SOLVED</text>
      <text x="220" y="92" fill="{p['text']}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="24" font-weight="800">{_esc(cf_solved_str)}</text>
      <text x="294" y="92" fill="{p['muted']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="11">{_esc(cf_contests_str)}</text>

      <!-- Progress / Highlights -->
      <g transform="translate(20, 114)">
        <rect x="0" y="0" width="376" height="7" rx="3.5" fill="{p['track']}"/>
        <rect x="0" y="0" width="{cf_fill_w}" height="7" rx="3.5" fill="url(#cp-grad-{theme})"/>
        <text x="0" y="25" fill="{p['muted']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="11">C++ DSA &amp; STL · Max: {_esc(cf.max_rank)} · CODE.FT 6.0 (#4 / 400+)</text>
      </g>
    </g>

    <!-- Footer Strip -->
    <text x="26" y="226" fill="{p['subtle']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="10.5">leetcode.com/u/{_esc(HANDLE)}   ·   codeforces.com/profile/{_esc(HANDLE)}</text>
    <text x="874" y="226" text-anchor="end" fill="{p['subtle']}" font-family="'SFMono-Regular', Consolas, monospace" font-size="10.5">AUTO-SYNCED VIA GITHUB ACTIONS</text>
  </g>

  <rect x="1" y="1" width="898" height="238" rx="14" ry="14" fill="none" stroke="{p['border']}" stroke-width="1.2"/>
</svg>
"""


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    cf = fetch_codeforces_stats(HANDLE)
    lc = fetch_leetcode_stats(HANDLE)

    print(
        f"Codeforces ({cf.handle}): live={cf.live} rank={cf.rank} "
        f"rating={cf.rating} max={cf.max_rating} contests={cf.contests} solved={cf.solved}"
    )
    print(
        f"LeetCode ({lc.handle}): live={lc.live} badge={lc.badge} "
        f"rating={lc.rating} max={lc.max_rating} total={lc.total}"
    )

    for theme in ("dark", "light"):
        svg = render_svg(lc, cf, theme)
        ET.fromstring(svg)  # Validate well-formed XML before writing.
        out_path = ASSETS_DIR / f"cp-stats-{theme}.svg"
        out_path.write_text(svg, encoding="utf-8")
        print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
