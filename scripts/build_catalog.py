#!/usr/bin/env python3
"""Build catalog/builtin.json: the built-in Cortex detections that coverage checks compare against.

Sources:
  1. Cortex Analytics Alert Reference (public docs): every Analytics alert. Only facts are kept
     (name, severity, MITRE, required data, variation names, link), not the descriptions.
  2. catalog/bioc.csv (optional): global BIOC rules exported from a tenant, because Palo Alto
     Networks doesn't publish that list. Columns: name, severity, mitre, type (only name is required).

Runs weekly in the "Refresh built-in catalogue" GitHub Action.
Usage: python scripts/build_catalog.py [--bioc-only]
"""
from __future__ import annotations

import concurrent.futures as cf
import csv
import datetime as dt
import html
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "catalog" / "builtin.json"
BIOC = ROOT / "catalog" / "bioc.csv"
BASE = "https://cortex-docs.paloaltonetworks.com/analytics-alerts/alerts-by-name"
LINK = re.compile(r"\[((?:[^\[\]\\]|\\.)+)\]\((" + re.escape(BASE) + r"/[^)\s]+)\)")
MIN_ALERTS = 500  # refuse to replace a good catalogue with a broken download


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "rule-forge-catalogue/1.0", "Accept": "text/markdown"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == 3:
                raise
        time.sleep(3 * (attempt + 1))
    raise RuntimeError(url)


def clean(s: str) -> str:
    s = re.sub(r"<br\s*/?>", "; ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"\\([^\w\s])", r"\1", html.unescape(s))
    return re.sub(r"\s+", " ", s).strip()


def parse_index(md: str) -> list[tuple[str, str]]:
    seen, out = set(), []
    for name, url in LINK.findall(md):
        url = url.removesuffix(".md")
        if url not in seen:
            seen.add(url)
            out.append((clean(name), url))
    return out


def parse_alert(name: str, url: str, md: str) -> dict:
    main, _, variations = md.partition("### Variations")
    fields = {clean(k).lower(): clean(v) for k, v in re.findall(r"^\|\s*([^|]+?)\s*\|\s*(.*?)\s*\|\s*$", main, re.M)}
    data = re.sub(r"^Requires[^:]*:\s*;?\s*", "", fields.get("required data", ""))
    return {
        "name": name, "type": "Analytics", "url": url,
        "severity": fields.get("severity", ""),
        "tactic": fields.get("att&ck tactic", ""),
        "technique": fields.get("att&ck technique", ""),
        "data": data,
        "variations": [clean(v) for v in re.findall(r"<summary>(.*?)</summary>", variations, re.S)],
    }


def analytics() -> list[dict]:
    index = parse_index(fetch(BASE + ".md"))
    print(f"{len(index)} alerts in the index")
    if len(index) < MIN_ALERTS:
        sys.exit("Too few alerts found; the docs layout may have changed. Keeping the current catalogue.")

    def one(item):
        name, url = item
        try:
            return parse_alert(name, url, fetch(url + ".md"))
        except Exception as exc:  # keep the alert, without its details
            print(f"  no details for {name}: {exc}")
            return parse_alert(name, url, "")

    with cf.ThreadPoolExecutor(5) as pool:
        rows = list(pool.map(one, index))
    detailed = sum(bool(r["severity"]) for r in rows)
    print(f"{detailed} of {len(rows)} with details")
    if detailed < len(rows) * 0.8:
        sys.exit("Too many pages failed. Keeping the current catalogue.")
    return rows


def bioc() -> list[dict]:
    if not BIOC.exists():
        return []
    rows = []
    with BIOC.open(encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, (str, type(None)))}
            if r.get("name"):
                rows.append({"name": r["name"], "type": "BIOC", "url": "", "severity": r.get("severity", ""),
                             "tactic": r.get("type", ""), "technique": r.get("mitre", ""), "data": "XDR Agent", "variations": []})
    return rows


def main() -> None:
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    if "--bioc-only" in sys.argv:
        found = [r for r in old.get("rules", []) if r["type"] == "Analytics"]
        when = old.get("analytics_updated", "")
    else:
        found, when = analytics(), dt.date.today().isoformat()
    extra = bioc()
    OUT.parent.mkdir(exist_ok=True)
    data = {"analytics_updated": when, "source": BASE, "analytics_count": len(found), "bioc_count": len(extra)}
    # One rule per line keeps weekly diffs readable.
    body = ",\n".join(json.dumps(r, ensure_ascii=False) for r in found + extra)
    OUT.write_text(json.dumps(data, ensure_ascii=False)[:-1] + ', "rules": [\n' + body + "\n]}\n", encoding="utf-8")
    (ROOT / "docs" / "data" / "catalog.json").write_text(json.dumps(data) + "\n", encoding="utf-8")
    print(f"Wrote {len(found)} Analytics and {len(extra)} BIOC rules")


if __name__ == "__main__":
    main()
