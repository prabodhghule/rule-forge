#!/usr/bin/env python3
"""List coverage checks that need work. scripts/pending.py includes these in its list.

Prints a JSON list to stdout: open issues labelled "coverage-check" without a result yet, from
approved users (.github/allowed-users.txt), or approved with `/approve`, or asked again with
`/regenerate ...`. Usage: python scripts/pending_checks.py [owner/repo]
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from pending import allowed, gh  # noqa: E402

KEYS = ["name", "detect", "source", "logic", "mitre", "severity"]
MAX_ROWS = 200


def parse_rules(body: str) -> list[dict]:
    """Read "n | name | detect | source | logic | mitre | severity" lines from an issue body."""
    m = re.search(r"^###\s+Rules to check[^\n]*\n(.*)\Z", body or "", re.S | re.M | re.I)
    text = m.group(1) if m else (body or "")
    rows = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 3 or not parts[0].isdigit():
            continue
        values = (parts[1:7] + [""] * 6)[:6]
        row = {"row": len(rows) + 1, **dict(zip(KEYS, values))}
        if row["name"] or row["detect"]:
            rows.append(row)
    return rows[:MAX_ROWS]


def list_checks(repo: str) -> list[dict]:
    work = []
    for issue in gh(f"repos/{repo}/issues?labels=coverage-check&state=open&per_page=100"):
        if issue.get("pull_request"):
            continue
        n = issue["number"]
        path = ROOT / "docs" / "data" / "checks" / f"issue-{n}.json"
        since = json.loads(path.read_text(encoding="utf-8"))["updated_at"] if path.exists() else ""
        feedback, asked = "", False
        if issue.get("comments"):
            for c in gh(f"repos/{repo}/issues/{n}/comments?per_page=100"):
                body = (c.get("body") or "").strip()
                if not allowed((c.get("user") or {}).get("login")) or c["created_at"] <= since:
                    continue
                if body.startswith("/regenerate"):
                    feedback, asked = body[len("/regenerate"):].strip(), True
                elif body.startswith("/approve"):
                    asked = True
        if not asked and (since or not allowed(issue["user"]["login"])):
            continue
        work.append({
            "kind": "coverage-check", "instructions": "Follow prompts/check-task.md. Do not write a detection rule for this item.",
            "issue": n,
            "title": re.sub(r"^\[Check\]\s*", "", issue["title"]).strip() or f"Rule list #{n}",
            "issue_url": issue["html_url"], "author": issue["user"]["login"],
            "feedback": feedback, "rules": parse_rules(issue.get("body") or ""),
        })
    return work


if __name__ == "__main__":
    json.dump(list_checks(sys.argv[1] if len(sys.argv) > 1 else "prabodhghule/rule-forge"), sys.stdout, indent=1, ensure_ascii=False)
    print()
