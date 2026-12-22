#!/usr/bin/env python3
"""Rewrite a GitHub issue's title and body with client/sensitive data masked.

Usage: python scripts/redact_issue.py <issue-number> [--term "Client Name" ...] [--repo owner/repo] [--dry-run]

Real values in sample logs (the "Sample logs" section and any fenced code block) are always
replaced with <masked> placeholders; field names and event-type values are kept.
--term adds client or company names to mask. They are used for this run only and never stored.
Prints what kind of data was masked. Exit code 0 even when nothing needed masking.

Note: GitHub keeps an issue's edit history. After this runs, the repo owner should delete
the original revision (issue → "edited" menu → select the first revision → "Delete revision").
"""
import argparse
import json
import pathlib
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from redact import mask_issue_samples, redact  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("issue", type=int)
    ap.add_argument("--term", action="append", default=[])
    ap.add_argument("--repo", default="prabodhghule/rule-forge")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-samples", action="store_true", help="the issue has no sample logs (coverage checks): keep key=value text")
    a = ap.parse_args()

    issue = json.loads(subprocess.run(["gh", "api", f"repos/{a.repo}/issues/{a.issue}"],
                                      check=True, capture_output=True, text=True).stdout)
    title, f1 = redact(issue.get("title") or "", a.term)
    original = issue.get("body") or ""
    masked_samples = original if a.no_samples else mask_issue_samples(original)
    body, f2 = redact(masked_samples, a.term)
    found = {k: f1.get(k, 0) + f2.get(k, 0) for k in set(f1) | set(f2)}
    if masked_samples != original:
        found["sample_values"] = 1
    if not found:
        print(f"Issue #{a.issue}: nothing sensitive found")
        return 0
    print(f"Issue #{a.issue}: masked {found}")
    if a.dry_run:
        print(body)
        return 0
    note = "> ⚠️ Client or sensitive details and real sample-log values were removed from this request automatically."
    if note not in body:
        body += "\n\n" + note
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
        json.dump({"title": title, "body": body}, fh)
    subprocess.run(["gh", "api", "-X", "PATCH", f"repos/{a.repo}/issues/{a.issue}", "--input", fh.name],
                   check=True, capture_output=True)
    print(f"Issue #{a.issue}: updated on GitHub. Delete the original revision from its edit history.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
