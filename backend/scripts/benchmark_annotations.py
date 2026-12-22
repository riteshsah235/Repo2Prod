"""Benchmark results as GitHub annotations (readable through the API without the logs)."""

import json
import pathlib
import re

table = pathlib.Path("benchmark/RESULTS.md").read_text().split("## Every repo")[0]
rows = [
    line
    for line in table.splitlines()
    if line.startswith("| ") and not line.startswith("| Language")
]
print("::notice title=Benchmark by language::" + " %0A".join(rows))
drafts = []
for path in sorted(pathlib.Path("benchmark/results").glob("*.json")):
    r = json.loads(path.read_text())
    if r.get("outcome") == "READY":
        continue
    why = r.get("error") or "; ".join(f"{g['gate']}: {g['summary']}" for g in r.get("failing", []))
    tail = ""
    for g in r.get("failing", [])[:1]:
        lines = [
            line for line in g["output"].splitlines() if line.strip() and "Picked up" not in line
        ]
        tail = " | ".join(lines[-6:])[:600]
    if not tail.strip(" |") and r.get("log_tail"):
        tail = " | ".join(r["log_tail"][-10:])[:900]
    if r.get("log"):  # an internal error: the end of its traceback
        tail = " | ".join(r["log"].strip().splitlines()[-8:])[:900]
    msg = f"{r['repo']} {r.get('outcome') or r.get('status')}: {why} || {tail}"
    drafts.append(re.sub(r"[\r\n%]", " ", msg))
# GitHub keeps at most 10 annotations of each kind per step: four repos in each.
for i in range(0, len(drafts), 4):
    print(f"::warning title=Not ready ({i // 4 + 1})::" + "%0A".join(drafts[i : i + 4]))
