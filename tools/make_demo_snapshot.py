#!/usr/bin/env python3
"""make_demo_snapshot: build a synthetic Kelivo snapshot for a free dry run.

The fixture is small, fictional, and covers all five rulings, so a reader can
follow the pipeline without a real chat history and without an API key:

    python tools/make_demo_snapshot.py
    python -m recollect --out build-demo collect examples/demo-snapshot.zip
    python -m recollect --out build-demo redact

Schema copied from the tables collect.py and timeline.py read:
conversation_rows, message_rows, message_part_rows, message_prompt_rows,
memory_entry_rows.

Nothing here is a real person's data. The credential is a placeholder.
"""
from __future__ import annotations

import json
import os
import sqlite3
import zipfile

DAY = 86_400_000_000
BASE = 1_764_000_000_000_000  # 2025-11-24 in microseconds


def ts(day: int, hour: int = 9) -> int:
    return BASE + day * DAY + hour * 3_600_000_000


MEMORY = [
    # (id, type, status, content, created_day)
    ("mem_a1", "identity", "active",
     "The user prefers Vietnamese for conversation.", 0),
    ("mem_a2", "identity", "active",
     "The user manages Node with nvm.", 0),
    ("mem_a3", "instruction", "active",
     "Book the lab slot on 2026-12-05 at 14:00.", 2),
    ("mem_a4", "identity", "active",
     "The user has a cat named Miso.", 3),
    ("mem_a5", "workflow", "active",
     "Notebook credentials: password=VnBox2024! on host 10.20.30.40, key ~/.ssh/id_vn.", 4),
    ("mem_a6", "identity", "active",
     "The user studies at Guangxi Normal University.", 5),
    ("mem_a7", "workflow", "active",
     "The user prefers uv over pip for Python tools.", 6),
    ("mem_a8", "instruction", "active",
     "Reply in Simplified Technical English, max 20 words per sentence.", 7),
]

# conversation id -> (title, [(role, day, [parts])])
# part kinds: text, reasoning, tool_call
CONVS = [
    ("cv_1", "Node toolchain", [
        ("user", 1, [("text", "Nên dùng nvm hay fnm để quản lý Node?")]),
        ("assistant", 1, [
            ("reasoning", "The user asks which Node version manager to use."),
            ("text", "Either works. nvm is older and has more guides."),
        ]),
    ]),
    ("cv_2", "Node toolchain again", [
        ("user", 3, [("text", "I switched from nvm to fnm last week. Keep that.")]),
        ("assistant", 3, [("text", "Noted: fnm, not nvm.")]),
    ]),
    ("cv_3", "University", [
        ("user", 5, [("text", "Mình đang học thạc sĩ ở Guangxi Normal University.")]),
        ("assistant", 5, [("text", "Understood.")]),
    ]),
    ("cv_4", "Python tooling", [
        ("user", 6, [("text", "Cài ruff giúp mình, dùng uv nhé, đừng dùng pip.")]),
        ("assistant", 6, [
            ("tool_call", {"name": "shell", "arguments": {"command": "uv tool install ruff"}}),
        ]),
    ]),
    ("cv_5", "Box setup", [
        ("user", 4, [("text", "Config: password=VnBox2024! and mail an.nguyen@example.com")]),
        ("assistant", 4, [("text", "Keep that out of any prompt you paste elsewhere.")]),
        ("user", 4, [("text", "The VN box keeps dropping the session after seven minutes.")]),
        ("assistant", 4, [
            ("tool_call", {"name": "search_web", "arguments": {"query": "ssh session drop keepalive"}}),
            ("text", "Set ServerAliveInterval 30 on the client. Detach long installs with setsid."),
        ]),
    ]),
]


def memory_block(day: int) -> str:
    """The exact injected block for one prompt, oldest entries first."""
    groups: dict[str, list[str]] = {}
    for _id, kind, _st, content, created in MEMORY:
        if created > day:
            continue
        groups.setdefault(kind, []).append(f"- [2025-11-24] {content}")
    out = []
    for kind, lines in groups.items():
        out.append(f'<user_memory type="{kind}">')
        out.extend(lines)
        out.append("</user_memory>")
    return "\n".join(out)


def build(path: str) -> None:
    if os.path.exists(path):
        os.remove(path)
    db = path + ".db"
    if os.path.exists(db):
        os.remove(db)
    con = sqlite3.connect(db)
    con.executescript(
        """
        create table conversation_rows (id text primary key, title text, created_at integer);
        create table message_rows (id text primary key, conversation_id text, role text,
            timestamp integer, message_order integer, is_streaming integer default 0);
        create table message_part_rows (revision_id text, ordinal integer, kind text, payload text);
        create table message_prompt_rows (payload text, created_at integer,
            carries_memory_snapshot integer default 1);
        create table memory_entry_rows (id text primary key, type text, status text,
            content text, entry_created_at integer, entry_updated_at integer);
        """
    )
    for mid, kind, status, content, day in MEMORY:
        con.execute(
            "insert into memory_entry_rows values (?,?,?,?,?,?)",
            (mid, kind, status, content, ts(day), ts(day)),
        )
    order = 0
    for cid, title, msgs in CONVS:
        con.execute("insert into conversation_rows values (?,?,?)", (cid, title, ts(msgs[0][1])))
        for role, day, parts in msgs:
            order += 1
            rid = f"m_{cid}_{order}"
            con.execute(
                "insert into message_rows values (?,?,?,?,?,0)",
                (rid, cid, role, ts(day), order),
            )
            for i, (kind, payload) in enumerate(parts):
                con.execute(
                    "insert into message_part_rows values (?,?,?,?)",
                    (rid, i, kind, payload if isinstance(payload, str) else json.dumps(payload)),
                )
    # Three prompt snapshots, so timeline.py has provenance to reconstruct.
    for day in (2, 4, 7):
        con.execute(
            "insert into message_prompt_rows values (?,?,1)", (memory_block(day), ts(day))
        )
    con.commit()
    con.close()

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(db, "database/kelivo.db")
        z.writestr("manifest.json", json.dumps({"version": 1, "source": "demo"}) + "\n")
    os.remove(db)


if __name__ == "__main__":
    out = os.path.join("examples", "demo-snapshot.zip")
    os.makedirs("examples", exist_ok=True)
    build(out)
    print(f"wrote {out} ({os.path.getsize(out)} bytes)")
