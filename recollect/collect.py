#!/usr/bin/env python3
"""collect: Kelivo snapshot -> auditable trace corpus + memory export.

Policy is deterministic and reported, never hidden:
  verbatim : user text, assistant text, reasoning, file writes/edits, memory ops
  elided   : long tool output, head/tail kept
  compact  : search results, title + URL only
  dropped  : UI dumps, image bytes, round markers
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import time
import zipfile

SEARCH_KEEP = 12
ELIDE_HEAD = 400
ELIDE_TAIL = 400
ELIDE_OVER = 1200
LOW_VALUE = {"phone_control", "generate_image"}
CHARS_PER_TOKEN = 3.30  # measured against subq-savant-1.4 usage.prompt_tokens


def fmt_ts(us: int | None) -> str:
    if not us:
        return "?"
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(us / 1_000_000 + 8 * 3600))


def unpack(snapshot: str, workdir: str) -> str:
    """Accept a Kelivo backup zip or a bare kelivo.db path. Return db path."""
    if snapshot.endswith(".db"):
        return snapshot
    os.makedirs(workdir, exist_ok=True)
    with zipfile.ZipFile(snapshot) as z:
        names = z.namelist()
        dbmember = next((n for n in names if n.endswith("kelivo.db")), None)
        if dbmember is None:
            raise SystemExit("no kelivo.db inside the archive")
        target = os.path.join(workdir, "kelivo.db")
        with z.open(dbmember) as src, open(target, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 20)
    return target


def elide(text: str) -> tuple[str, int]:
    if len(text) <= ELIDE_OVER:
        return text, 0
    cut = len(text) - ELIDE_HEAD - ELIDE_TAIL
    return (text[:ELIDE_HEAD] + f"\n[{cut} chars elided]\n" + text[-ELIDE_TAIL:]), cut


def compact_search(payload: str) -> tuple[str, int]:
    try:
        d = json.loads(payload)
    except Exception:
        return payload[:2000], max(0, len(payload) - 2000)
    name = d.get("name") or "search_web"
    args = d.get("arguments") or {}
    q = args.get("query") or args.get("q") or ""
    out = [f"[TOOL {name}] query={q!r}"]
    try:
        cd = json.loads(d.get("content") or "")
    except Exception:
        body = (d.get("content") or "")[:1200]
        out.append(body)
        return "\n".join(out), max(0, len(payload) - len(body))
    items = cd.get("items") or cd.get("results") or []
    for it in items[:SEARCH_KEEP]:
        out.append(f"  - {(it.get('title') or '')[:120]} :: {(it.get('url') or '')[:160]}")
    if len(items) > SEARCH_KEEP:
        out.append(f"  (+{len(items) - SEARCH_KEEP} results, snippets dropped)")
    text = "\n".join(out)
    return text, max(0, len(payload) - len(text))


def export_memory(con: sqlite3.Connection) -> list[dict]:
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "select id, type, status, content, entry_created_at, entry_updated_at "
        "from memory_entry_rows order by entry_created_at").fetchall()
    return [{
        "id": r["id"], "type": r["type"], "status": r["status"],
        "created": fmt_ts(r["entry_created_at"]),
        "updated": fmt_ts(r["entry_updated_at"]),
        "content": r["content"],
    } for r in rows]


def collect(db: str, out_md: str, out_json: str, limit: int | None = None) -> dict:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    memory = export_memory(con)
    stats = {"conversations": 0, "messages": 0, "parts": 0,
             "kept_chars": 0, "elided_chars": 0, "dropped_chars": 0,
             "classes": {}, "memory_entries": len(memory)}
    q = ("select id, title, created_at from conversation_rows "
         "where id in (select distinct conversation_id from message_rows) "
         "order by created_at")
    convs = con.execute(q).fetchall()
    if limit:
        convs = convs[-limit:]
    os.makedirs(os.path.dirname(out_md), exist_ok=True)
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("# Trace corpus\n\n")
        for cv in convs:
            stats["conversations"] += 1
            msgs = con.execute(
                "select id, role, timestamp from message_rows "
                "where conversation_id=? and is_streaming=0 "
                "order by message_order, timestamp", (cv["id"],)).fetchall()
            if not msgs:
                continue
            f.write(f"\n## [{fmt_ts(msgs[0]['timestamp'])} .. {fmt_ts(msgs[-1]['timestamp'])}] {cv['title']}\n\n")
            for m in msgs:
                stats["messages"] += 1
                parts = con.execute(
                    "select kind, payload from message_part_rows "
                    "where revision_id=? order by ordinal", (m["id"],)).fetchall()
                for p in parts:
                    kind, payload = p["kind"], p["payload"] or ""
                    stats["parts"] += 1
                    if kind in ("assistant_round_end", "image", "file"):
                        stats["dropped_chars"] += len(payload)
                        continue
                    try:
                        d = json.loads(payload)
                    except Exception:
                        d = None
                    name = d.get("name") if isinstance(d, dict) else None
                    if kind == "tool_call" and name == "search_web":
                        text, cut = compact_search(payload)
                        cls = "search_web_compact"
                        stats["dropped_chars"] += cut
                    elif kind == "tool_call":
                        args = d.get("arguments") if isinstance(d, dict) else None
                        body = d.get("content") if isinstance(d, dict) else None
                        a = json.dumps(args, ensure_ascii=False) if args else ""
                        if name in LOW_VALUE:
                            text = f"[TOOL {name}] invoked (output dropped: low audit value) {a[:160]}"
                            stats["dropped_chars"] += len(body or "")
                            cls = f"dropped:{name}"
                        else:
                            text = f"[TOOL {name}]\n{a[:1500]}"
                            if body:
                                body, cut = elide(body)
                                stats["elided_chars"] += cut
                                text += f"\n--- result ---\n{body}"
                            cls = f"tool:{name}"
                    elif kind == "reasoning":
                        text, cls = f"[REASONING]\n{payload}", "reasoning"
                    elif kind == "text":
                        text = f"[{m['role'].upper()} {fmt_ts(m['timestamp'])}]\n{payload}"
                        cls = f"text:{m['role']}"
                    else:
                        text, cls = payload, kind
                    text = text.replace("\x00", "")
                    f.write(text + "\n\n")
                    st = stats["classes"].setdefault(cls, {"chars": 0, "n": 0})
                    st["chars"] += len(text)
                    st["n"] += 1
                    stats["kept_chars"] += len(text)
    stats["est_tokens"] = int(stats["kept_chars"] / CHARS_PER_TOKEN)
    summary = {k: v for k, v in stats.items() if k != "classes"}
    summary["classes"] = sorted(
        ({"class": c, **v, "est_tokens": int(v["chars"] / CHARS_PER_TOKEN)}
         for c, v in stats["classes"].items()),
        key=lambda x: -x["chars"])
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump({"stats": summary, "memory": memory,
                   "chars_per_token": CHARS_PER_TOKEN}, f, indent=1, ensure_ascii=False)
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(prog="collect")
    ap.add_argument("snapshot")
    ap.add_argument("--out", default="build")
    ap.add_argument("--limit-conversations", type=int, default=None)
    a = ap.parse_args()
    db = unpack(a.snapshot, os.path.join(a.out, "db"))
    s = collect(db, os.path.join(a.out, "trace.md"),
                os.path.join(a.out, "corpus.json"), a.limit_conversations)
    print(f"conversations={s['conversations']} messages={s['messages']} "
          f"memory={s['memory_entries']} tokens~{s['est_tokens']:,} "
          f"elided={s['elided_chars']/1e6:.2f}MB dropped={s['dropped_chars']/1e6:.2f}MB")


if __name__ == "__main__":
    main()
