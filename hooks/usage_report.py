#!/usr/bin/env python3
"""Token usage report from ~/.claude/metrics/usage.jsonl.

    usage_report.py            last 7 days, by day and by project
    usage_report.py 30         last 30 days
"""
import json
import os
import sys
import time
from collections import defaultdict

# Windows pipes use the active code page by default, which cannot encode project names such as 東京.
if os.name == "nt":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

LOG = os.path.expanduser("~/.claude/metrics/usage.jsonl")
days = int(sys.argv[1]) if len(sys.argv) > 1 else 7
since = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))

per_day = {}                                  # rows are cumulative: keep the last per session and day
if not os.path.exists(LOG):
    print("No usage recorded yet. It fills in after your first Claude Code reply with ECX installed.")
    sys.exit(0)
with open(LOG, encoding="utf-8", errors="replace") as f:
    for line in f:
        try:
            r = json.loads(line)
            key = (r["session"], r["ts"][:10])
            if key not in per_day or r["ts"] >= per_day[key]["ts"]:
                per_day[key] = r
        except (ValueError, KeyError, TypeError):
            continue


def fmt(n):
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k"


by_day, by_proj, by_model = defaultdict(lambda: [0, 0, 0]), defaultdict(lambda: [0, 0, 0]), defaultdict(lambda: [0, 0, 0])
sessions = defaultdict(list)
for (session, day), r in per_day.items():
    sessions[session].append((day, r))
for rows in sessions.values():
    previous = {}                             # cumulative totals at the end of the day before
    for day, r in sorted(rows):
        if day >= since:
            # A chat that began before the report window counts only what
            # came after it: every day adds its rise over the day before.
            for model, m in r["models"].items():
                if model == "<synthetic>":
                    continue
                p = previous.get(model, {})
                def added(field, m=m, p=p):
                    return max(0, m.get(field, 0) - p.get(field, 0))
                fresh = added("input_tokens") + added("cache_creation_input_tokens")
                cached, out = added("cache_read_input_tokens"), added("output_tokens")
                if fresh or cached or out:
                    for bucket in (by_day[day], by_proj[r["project"]], by_model[model]):
                        bucket[0] += fresh
                        bucket[1] += cached
                        bucket[2] += out
        previous = {**previous, **r["models"]}

for title, data in (("Day", by_day), ("Project", by_proj), ("Model", by_model)):
    print(f"\n{title:<28} {'new in':>8} {'cached':>8} {'out':>8}")
    for k, (a, b, c) in sorted(data.items(), key=lambda kv: kv[0] if title == "Day" else -sum(kv[1])):
        print(f"{k[:28]:<28} {fmt(a):>8} {fmt(b):>8} {fmt(c):>8}")
