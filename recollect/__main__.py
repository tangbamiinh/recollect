#!/usr/bin/env python3
"""recollect: audit an AI assistant's long-term memory against the trace it came from.

    python -m recollect run --snapshot kelivo-YYYYMMDD.zip
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import audit, collect, redact, report, timeline


def cmd_collect(a) -> None:
    db = collect.unpack(a.snapshot, os.path.join(a.out, "db"))
    s = collect.collect(db, os.path.join(a.out, "trace.md"),
                        os.path.join(a.out, "corpus.json"), a.limit_conversations)
    t = timeline.build(db)
    json.dump(t, open(os.path.join(a.out, "timeline.json"), "w"),
              indent=1, ensure_ascii=False)
    print(f"collect: {s['conversations']} conv, {s['messages']} msgs, "
          f"{s['memory_entries']} memories, ~{s['est_tokens']:,} tokens, "
          f"{t['snapshots']} snapshots")


def cmd_redact(a) -> None:
    r = redact.scrub_file(os.path.join(a.out, "trace.md"),
                          os.path.join(a.out, "trace.scrubbed.md"))
    json.dump(r, open(os.path.join(a.out, "redaction.json"), "w"), indent=1)
    print(f"redact: {r['total']} redactions {r['by_kind']}")


def cmd_audit(a) -> None:
    res = audit.run(os.path.join(a.out, "trace.scrubbed.md"),
                    os.path.join(a.out, "corpus.json"),
                    os.path.join(a.out, "timeline.json"),
                    os.path.join(a.out, "audit.json"),
                    model=a.model, stream=not getattr(a, "no_stream", False),
                    batch=getattr(a, "batch", 8), max_tokens=getattr(a, "max_tokens", 48000))
    print(f"audit: {res['totals']} quotes={res['quote_precision']:.0%} "
          f"cost=${res['cost_usd']} {res['elapsed_s']}s")


def cmd_report(a) -> None:
    argv = ["report", "--audit", os.path.join(a.out, "audit.json"),
            "--corpus", os.path.join(a.out, "corpus.json"),
            "--out", os.path.join(a.out, "report.html")]
    if a.unmask:
        argv.append("--unmask")
    sys.argv = argv
    report.main()


def main() -> None:
    ap = argparse.ArgumentParser(prog="recollect")
    ap.add_argument("--out", default="build")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("collect")
    c.add_argument("snapshot")
    c.add_argument("--limit-conversations", type=int, default=None)
    c.set_defaults(fn=cmd_collect)

    sub.add_parser("redact").set_defaults(fn=cmd_redact)

    au = sub.add_parser("audit")
    au.add_argument("--model", default="subq-savant-1.4")
    au.add_argument("--no-stream", action="store_true")
    au.add_argument("--batch", type=int, default=8)
    au.add_argument("--max-tokens", type=int, default=48000)
    au.set_defaults(fn=cmd_audit)

    rp = sub.add_parser("report")
    rp.add_argument("--unmask", action="store_true")
    rp.set_defaults(fn=cmd_report)

    run = sub.add_parser("run", help="collect -> redact -> audit -> report")
    run.add_argument("snapshot")
    run.add_argument("--limit-conversations", type=int, default=None)
    run.add_argument("--model", default="subq-savant-1.4")
    run.add_argument("--unmask", action="store_true")
    run.add_argument("--no-stream", action="store_true")
    run.set_defaults(fn=None)

    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    if a.cmd == "run":
        cmd_collect(a)
        cmd_redact(a)
        cmd_audit(a)
        cmd_report(a)
        return
    a.fn(a)


if __name__ == "__main__":
    main()
