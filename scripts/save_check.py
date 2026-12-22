#!/usr/bin/env python3
"""Validate and save the result of a coverage check, then (optionally) comment on the issue.

Usage:
  python scripts/save_check.py --work work.json --result result.json [--post] [--term "Client name"]

work.json    one item from scripts/pending_checks.py
result.json  a list with one object per rule:
  {"row": 1, "verdict": "Built-in" | "Partial" | "Custom", "matches": ["exact built-in name"],
   "reason": "one or two sentences", "action": "what to do next",
   "source": "...", "mitre": "...", "severity": "..."}   suggestions, used only where the requester left the cell empty

Every name in `matches` must exist in catalog/builtin.json, so a made-up rule can't be published.
Severity, MITRE, required data and link are filled in from the catalogue.
"""
import argparse
import datetime as dt
import json
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from build_index import build_index  # noqa: E402
from redact import redact_obj  # noqa: E402

VERDICTS = ["Built-in", "Partial", "Custom"]
FIELDS = ("name", "type", "severity", "tactic", "technique", "data", "url")


def load_catalog() -> tuple[dict, dict]:
    data = json.loads((ROOT / "catalog" / "builtin.json").read_text(encoding="utf-8"))
    index: dict = {}
    for r in data["rules"]:
        index.setdefault(r["name"].casefold(), r)
        for v in r.get("variations", []):
            index.setdefault(v.casefold(), r)  # a variation points to its parent alert
    return data, index


def validate(rules: list, results: list, index: dict) -> list:
    errors, out = [], []
    by_row: dict = {}
    for r in results:
        if r.get("row") in by_row:
            errors.append(f"row {r.get('row')}: appears twice")
        by_row[r.get("row")] = r
    extra = set(by_row) - {r["row"] for r in rules}
    if extra:
        errors.append(f"unknown rows: {sorted(extra, key=str)}")
    for rule in rules:
        r = by_row.get(rule["row"])
        if not r:
            errors.append(f"row {rule['row']}: missing")
            continue
        verdict, names = r.get("verdict"), r.get("matches") or []
        if verdict not in VERDICTS:
            errors.append(f"row {rule['row']}: verdict must be one of {VERDICTS}")
        if verdict == "Custom" and names:
            errors.append(f"row {rule['row']}: Custom can't have matches; use Partial")
        if verdict in ("Built-in", "Partial") and not names:
            errors.append(f"row {rule['row']}: {verdict} needs at least one match")
        if not str(r.get("reason", "")).strip():
            errors.append(f"row {rule['row']}: reason is empty")
        matches = []
        for name in names:
            hit = index.get(str(name).strip().casefold())
            if not hit:
                errors.append(f"row {rule['row']}: \"{name}\" is not in the catalogue")
            elif hit["name"] not in [m["name"] for m in matches]:
                matches.append({k: hit.get(k, "") for k in FIELDS})
        filled = dict(rule)
        suggested = []
        for key in ("source", "mitre", "severity"):
            value = str(r.get(key) or "").strip()
            if key == "mitre" and not value and matches:
                value = matches[0]["technique"]
            if not filled.get(key) and value:
                filled[key] = value
                suggested.append(key)
        out.append({**filled, "suggested": suggested, "verdict": verdict, "matches": matches,
                    "reason": str(r.get("reason", "")).strip(), "action": str(r.get("action", "")).strip()})
    if errors:
        sys.exit("Fix these and run again:\n- " + "\n- ".join(errors))
    return out


def comment(rec: dict, site: str) -> str:
    n = {v: sum(r["verdict"] == v for r in rec["results"]) for v in VERDICTS}
    lines = [
        f"## Coverage check: {len(rec['results'])} rules", "",
        "| Result | Rules |", "|---|---|",
        f"| Built-in | {n['Built-in']} |", f"| Partly built-in | {n['Partial']} |", f"| Custom needed | {n['Custom']} |", "",
        f"**[Download the result (.xlsx)]({site}downloads/coverage-check-{rec['issue']}.xlsx)** or [view it on the website]({site}check.html#check-{rec['issue']}). "
        "The links work a minute or two after this comment, once the site has updated.",
    ]
    if not rec["bioc_checked"]:
        lines += ["", "Compared with built-in Analytics alerts only. Palo Alto Networks doesn't publish its global BIOC list, "
                      "so check the BIOC page in your tenant before building a custom rule."]
    lines += ["", "Something looks wrong? Comment `/regenerate` followed by what to change."]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--post", action="store_true")
    ap.add_argument("--repo", default="prabodhghule/rule-forge")
    ap.add_argument("--term", action="append", default=[], help="client/company name to mask (not stored)")
    a = ap.parse_args()
    work = json.loads(pathlib.Path(a.work).read_text(encoding="utf-8"))
    results = json.loads(pathlib.Path(a.result).read_text(encoding="utf-8"))
    if not work.get("rules"):
        sys.exit("This request has no readable rules.")

    catalog, index = load_catalog()
    found: dict = {}
    # Mask only the requester's text and Claude's wording; catalogue names and links are public facts.
    rules = redact_obj(work["rules"], a.term, found)
    results = [{**r, **{k: redact_obj(r.get(k) or "", a.term, found) for k in ("reason", "action", "source", "mitre", "severity")}} for r in results]
    title = redact_obj(work["title"], a.term, found)
    if found:
        print(f"Masked: {found}")

    n = int(work["issue"])
    path = ROOT / "docs" / "data" / "checks" / f"issue-{n}.json"
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rec = {
        "issue": n, "issue_url": work.get("issue_url", ""), "title": title, "requested_by": work.get("author", ""),
        "created_at": previous["created_at"] if previous else now, "updated_at": now,
        "catalog_date": catalog["analytics_updated"], "analytics_count": catalog["analytics_count"],
        "bioc_checked": catalog["bioc_count"] > 0,
        "results": validate(rules, results, index),
    }
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    build_index()
    print(f"Saved {path.relative_to(ROOT)}: " + ", ".join(f"{v} {sum(r['verdict'] == v for r in rec['results'])}" for v in VERDICTS))

    if a.post:
        owner, repo = a.repo.split("/")
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as fh:
            fh.write(comment(rec, f"https://{owner}.github.io/{repo}/"))
        for args in (["comments", "-F", f"body=@{fh.name}"], ["labels", "-f", "labels[]=check-done"]):
            subprocess.run(["gh", "api", f"repos/{a.repo}/issues/{n}/{args[0]}", *args[1:]], check=True, capture_output=True)
        print(f"Commented on and labelled issue #{n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
