#!/usr/bin/env python3
"""Rule Forge gatekeeper: decides whether a GitHub issue event may start Claude.

Runs inside the "Rule request gatekeeper" GitHub Action. It never runs Claude itself;
it only POSTs to the Claude scheduled task's /fire endpoint when an approved user asks.

  * New rule request from a user in .github/allowed-users.txt  -> start Claude
  * New rule request from anyone else -> comment + label "awaiting-approval" (no Claude usage)
  * "/approve" comment by an approved user  -> start Claude for that issue
  * "/regenerate ..." comment by an approved user -> start Claude for that issue

All event text arrives through environment variables and is never executed.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
ALLOW_FILE = ROOT / ".github" / "allowed-users.txt"
REQUEST_LABELS = {"rule-request": "rule request", "coverage-check": "coverage check"}
WAIT_LABEL = "awaiting-approval"


def env(name: str) -> str:
    return os.environ.get(name, "") or ""


def allowed_users() -> set[str]:
    if not ALLOW_FILE.exists():
        return set()
    users = set()
    for line in ALLOW_FILE.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip().lstrip("@").lower()
        if line:
            users.add(line)
    return users


def gh(*args: str) -> None:
    result = subprocess.run(["gh", *args], capture_output=True, text=True)
    if result.returncode != 0:
        print(f"gh {' '.join(args[:2])} failed: {result.stderr.strip()}")


def comment(issue: str, body: str) -> None:
    gh("issue", "comment", issue, "--repo", env("REPO"), "--body", body)


def fire(issue: str, reason: str) -> bool:
    url, token = env("FIRE_URL"), env("ROUTINE_TOKEN")
    if not url or not token:
        print("::warning::CLAUDE_ROUTINE_TOKEN secret or fire URL is missing, so Claude was not started.")
        return False
    payload = json.dumps({"text": f"Rule Forge event: issue #{issue} ({reason})."}).encode()
    req = urllib.request.Request(url, data=payload, method="POST", headers={
        "Authorization": f"Bearer {token}",
        "anthropic-beta": "experimental-cc-routine-2026-04-01",
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read() or b"{}")
            print(f"Started Claude for issue #{issue} ({reason}): {data.get('claude_code_session_url', 'ok')}")
            return True
    except urllib.error.HTTPError as exc:
        print(f"::error::Claude /fire returned HTTP {exc.code}: {exc.read()[:300]!r}")
    except Exception as exc:  # network errors
        print(f"::error::Could not reach Claude /fire: {exc}")
    return False


def main() -> int:
    event, action = env("EVENT_NAME"), env("EVENT_ACTION")
    issue = env("ISSUE_NUMBER")
    labels = {l.lower() for l in json.loads(env("ISSUE_LABELS") or "[]")}
    users = allowed_users()

    if event == "workflow_dispatch":
        ok = fire("0", "connection test only: there is no new request, so pending.py should return nothing")
        return 0 if ok else 1

    kind = next((name for label, name in REQUEST_LABELS.items() if label in labels), None)
    if not kind:
        print("Not a rule request or coverage check; nothing to do.")
        return 0

    if event == "issues" and action in ("opened", "reopened"):
        author = env("ISSUE_AUTHOR").lower()
        if author in users:
            fire(issue, f"new {kind} from approved user @{author}")
        else:
            print(f"@{author} is not on the allow-list; waiting for approval.")
            gh("label", "create", WAIT_LABEL, "--repo", env("REPO"), "--color", "d4a72c",
               "--description", "Waiting for an approved user to comment /approve")
            gh("issue", "edit", issue, "--repo", env("REPO"), "--add-label", WAIT_LABEL)
            comment(issue, "Thanks for the request. Claude runs automatically only for approved users, "
                           "so this one is waiting for approval. A maintainer can comment `/approve` to start it.")
        return 0

    if event == "issue_comment" and action == "created":
        commenter = env("COMMENT_AUTHOR").lower()
        first_line = (env("COMMENT_BODY").strip().splitlines() or [""])[0].strip().lower()
        if commenter.endswith("[bot]"):
            return 0
        command = next((c for c in ("/approve", "/regenerate") if first_line.startswith(c)), None)
        if not command:
            return 0
        if commenter not in users:
            print(f"@{commenter} used {command} but is not on the allow-list; ignored.")
            return 0
        if command == "/approve":
            gh("issue", "edit", issue, "--repo", env("REPO"), "--remove-label", WAIT_LABEL)
        fire(issue, f"{command} by approved user @{commenter}")
        return 0

    print(f"Event {event}/{action} needs no action.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
