#!/usr/bin/env python3
"""timeline: reconstruct which memory entries rode in which prompt.

Kelivo stores the exact injected memory block per prompt in message_prompt_rows.
Parsing it gives a real provenance record: first seen, last seen, snapshot count.
"""
from __future__ import annotations

import collections
import json
import re
import sqlite3

BLOCK = re.compile(r"<user_memory type=\"([a-z]+)\"(?:[^>]*)>(.*?)</user_memory>", re.S)
ENTRY = re.compile(r"^-\s*\[(\d{4}-\d{2}-\d{2})\]\s*(.+)$", re.M)


def build(db: str) -> dict:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "select payload, created_at from message_prompt_rows "
        "where carries_memory_snapshot=1 order by created_at").fetchall()
    seen: dict[str, list] = collections.defaultdict(list)
    snapshots = 0
    for r in rows:
        payload = r["payload"] or ""
        if "<user_memory" not in payload:
            continue
        snapshots += 1
        for kind, body in BLOCK.findall(payload):
            for date, text in ENTRY.findall(body):
                key = text.strip()[:120]
                seen[key].append((r["created_at"], kind, date))
    entries = []
    for text, hits in seen.items():
        seen_in = len(hits)
        entries.append({
            "key": text,
            "type": hits[0][1],
            "timeline": [{"snapshot": i, "kind": k, "dated": d}
                         for i, (_ts, k, d) in enumerate(hits)],
            "snapshots": {
                "count": seen_in,
                "first": hits[0][0],
                "last": hits[-1][0],
            },
        })
    entries.sort(key=lambda e: -e["snapshots"]["count"])
    return {"snapshots": snapshots, "distinct_entries": len(entries), "entries": entries}


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(prog="timeline")
    ap.add_argument("db")
    ap.add_argument("--out", default="build/timeline.json")
    a = ap.parse_args()
    t = build(a.db)
    json.dump(t, open(a.out, "w"), indent=1, ensure_ascii=False)
    print(f"snapshots={t['snapshots']} distinct_entries={t['distinct_entries']} -> {a.out}")


if __name__ == "__main__":
    main()
