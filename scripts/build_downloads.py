#!/usr/bin/env python3
"""Create the Excel files the website offers for download (runs in the Deploy website workflow).

  docs/downloads/rule-list-sample.xlsx      the file people fill in
  docs/downloads/coverage-check-<n>.xlsx    one result per docs/data/checks/issue-<n>.json
Needs openpyxl.
"""
import json
import pathlib

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "downloads"
HEAD = PatternFill("solid", fgColor="1F2937")
REQUIRED = PatternFill("solid", fgColor="C2410C")
FILL = {"Built-in": "D1FAE5", "Partial": "FEF3C7", "Custom": "FFEDD5"}
LABEL = {"Built-in": "Built-in", "Partial": "Partly built-in", "Custom": "Custom needed"}


def text(v) -> str:
    """Drop control characters, which Excel files can't hold."""
    return "".join(ch for ch in str(v or "") if ch in "\n\t" or ord(ch) >= 32)


def sheet(ws, headers, widths, rows, required=()):
    ws.append(headers)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
        c = ws.cell(1, i)
        c.font, c.fill = Font(bold=True, color="FFFFFF"), (REQUIRED if i in required else HEAD)
        c.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 30
    for r in rows:
        ws.append([v if isinstance(v, int) else text(v) for v in r])
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(vertical="top", wrap_text=True)
            if isinstance(c.value, str):
                c.data_type = "s"  # never let requester text that starts with = become a formula
    ws.freeze_panes = "A2"


def sample() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Rules"
    sheet(ws, ["Rule name", "What should it detect", "Data source", "Logic / conditions", "MITRE ATT&CK", "Severity"],
          [38, 60, 28, 44, 18, 14], [
        ["VPN brute force", "Many failed VPN logins for one user or from one source in a short time", "Fortinet FortiGate", "More than 10 failures in 10 minutes", "T1110", "High"],
        ["Login from a new country", "A user signs in from a country they have never signed in from before", "Okta", "", "T1078", "Medium"],
        ["Payment API called too often", "One client calls the payment API more than 15 times in 5 minutes", "API gateway", "More than 15 calls in 5 minutes per client", "", "High"],
    ], required=(1, 2))
    dv = DataValidation(type="list", formula1='"Informational,Low,Medium,High,Critical"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add("F2:F201")
    info = wb.create_sheet("How to fill this in")
    info.column_dimensions["A"].width = 100
    for i, line in enumerate([
        "How to fill in the Rules sheet",
        "Put one rule on each row, up to 200. Replace the three examples with your own rules.",
        "Rule name and What should it detect (orange headings) are required. The other columns are optional, but they make the match more accurate.",
        "Data source: write the product that sends the logs, for example Okta, Windows event logs or FortiGate. A built-in rule only works if its data source is connected.",
        "Keep the headings as they are.",
        "Don't include client names, hostnames, URLs, IP addresses or account numbers. The list you submit is public.",
    ], 1):
        info.cell(i, 1, line).alignment = Alignment(wrap_text=True, vertical="top")
    info["A1"].font = Font(bold=True, size=13)
    wb.save(OUT / "rule-list-sample.xlsx")


def result(rec: dict) -> None:
    wb = Workbook()
    s = wb.active
    s.title = "Summary"
    s.column_dimensions["A"].width, s.column_dimensions["B"].width = 26, 90
    total = len(rec["results"])
    rows = [["Coverage check", rec["title"]], ["Rules checked", total]]
    for v in FILL:
        rows.append([LABEL[v], sum(r["verdict"] == v for r in rec["results"])])
    rows += [["Compared with", f"{rec['analytics_count']} built-in Cortex Analytics alerts ({rec['catalog_date']})"
              + (" and the tenant's global BIOC rules" if rec["bioc_checked"] else "")]]
    if not rec["bioc_checked"]:
        rows.append(["BIOC rules", "Not compared. Palo Alto Networks doesn't publish its global BIOC list. Check the BIOC page in your tenant before building a custom rule."])
    rows.append(["Before you rely on it", "Confirm in your tenant that each built-in rule is enabled and that its required data source is connected."])
    for i, (k, v) in enumerate(rows, 1):
        s.cell(i, 1, k).font = Font(bold=True)
        c = s.cell(i, 2, v if isinstance(v, int) else text(v))
        if isinstance(c.value, str):
            c.data_type = "s"
        c.alignment = Alignment(wrap_text=True, vertical="top", horizontal="left")
        s.cell(i, 1).alignment = Alignment(vertical="top")
        for key, color in FILL.items():
            if k == LABEL[key]:
                s.cell(i, 1).fill = PatternFill("solid", fgColor=color)

    ws = wb.create_sheet("Results")
    own = lambda r, k: r[k] + (" (suggested)" if k in r.get("suggested", []) else "")  # noqa: E731
    join = lambda r, k: "\n".join(m.get(k) or "–" for m in r["matches"])  # noqa: E731
    sheet(ws, ["#", "Rule name", "What it should detect", "Data source", "MITRE ATT&CK", "Severity", "Result", "Built-in match", "Match type",
               "Built-in severity", "Data the built-in rule needs", "Built-in MITRE technique", "Why", "What to do next", "Documentation"],
          [5, 34, 46, 26, 28, 18, 16, 42, 12, 14, 40, 36, 50, 44, 50],
          [[r["row"], r["name"], r["detect"], *(own(r, k) for k in ("source", "mitre", "severity")), LABEL[r["verdict"]], join(r, "name"), join(r, "type"),
            join(r, "severity"), join(r, "data"), join(r, "technique"), r["reason"], r["action"], join(r, "url")] for r in rec["results"]])
    for i, r in enumerate(rec["results"], 2):
        ws.cell(i, 7).fill = PatternFill("solid", fgColor=FILL[r["verdict"]])
        ws.cell(i, 7).font = Font(bold=True)
        urls = [m["url"] for m in r["matches"] if m.get("url")]
        if len(urls) == 1:
            ws.cell(i, 15).hyperlink = urls[0]
            ws.cell(i, 15).font = Font(color="1D4ED8", underline="single")
    ws.auto_filter.ref = ws.dimensions
    ws.freeze_panes = "C2"
    wb.save(OUT / f"coverage-check-{rec['issue']}.xlsx")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    sample()
    files = sorted((ROOT / "docs" / "data" / "checks").glob("*.json"))
    for f in files:
        result(json.loads(f.read_text(encoding="utf-8")))
    print(f"Wrote the sample and {len(files)} result file(s)")
