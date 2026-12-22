#!/usr/bin/env python3
"""List rule requests that need work. Used by the scheduled Claude task.

Prints a JSON list to stdout. Each item is either a new request (no rule yet) from an
approved user, a request an approved user approved with `/approve`, or a regeneration (an
approved user commented `/regenerate ...` after the rule was last written).
Approved users are listed in .github/allowed-users.txt.
Coverage checks are in the same list, with "kind": "coverage-check".

Needs the GitHub CLI (`gh`) with access to the repository.
Usage: python scripts/pending.py [owner/repo]
"""
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from generate_rule import parse_issue_body  # noqa: E402
from redact import mask_sample_values  # noqa: E402

ALLOW_FILE = ROOT / ".github" / "allowed-users.txt"


def allowed_users() -> set[str]:
    """Usernames in .github/allowed-users.txt (lower-case). Same list the gatekeeper Action uses."""
    if not ALLOW_FILE.exists():
        return set()
    users = set()
    for line in ALLOW_FILE.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip().lstrip("@").lower()
        if line:
            users.add(line)
    return users


USERS = allowed_users()


def gh(path: str):
    out = subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def allowed(login: str) -> bool:
    return (login or "").lower() in USERS


def main() -> None:
    repo = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("GITHUB_REPOSITORY", "prabodhghule/rule-forge")
    issues = gh(f"repos/{repo}/issues?labels=rule-request&state=open&per_page=100")
    work = []
    for issue in issues:
        if issue.get("pull_request"):
            continue
        n = issue["number"]
        rule_file = ROOT / "rules" / f"issue-{n}.json"
        previous = json.loads(rule_file.read_text(encoding="utf-8")) if rule_file.exists() else None
        since = previous["updated_at"] if previous else ""

        # Commands only count from approved users (.github/allowed-users.txt).
        feedback, maintainer_ok = "", False
        if issue.get("comments"):
            for c in gh(f"repos/{repo}/issues/{n}/comments?per_page=100"):
                body = (c.get("body") or "").strip()
                if not allowed((c.get("user") or {}).get("login")) or c["created_at"] <= since:
                    continue
                if body.startswith("/regenerate"):
                    feedback, maintainer_ok = body[len("/regenerate"):].strip(), True
                elif body.startswith("/approve"):
                    maintainer_ok = True

        if previous and not maintainer_ok:
            continue  # already done, nothing new asked
        if not previous and not (allowed(issue["user"]["login"]) or maintainer_ok):
            continue  # request from someone not approved, waiting for /approve

        request = parse_issue_body(issue.get("body") or "")
        if request.get("samples"):
            request["samples"] = mask_sample_values(request["samples"])  # real values are never needed
        work.append({
            "kind": "rule-request",
            "issue": n,
            "title": issue["title"],
            "issue_url": issue["html_url"],
            "author": issue["user"]["login"],
            "request": request,
            "feedback": feedback,
            "previous_query": previous["rule"].get("query", "") if previous else "",
        })
    from pending_checks import list_checks  # imported here because it uses this module
    work += list_checks(repo)
    json.dump(work, sys.stdout, indent=2, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()
