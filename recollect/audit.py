#!/usr/bin/env python3
"""audit: one request over the whole trace, one ruling per memory entry.

Verdict enum:
  supported        trace contains the origin, quoted
  contradicted     trace says otherwise, later
  stale            true once, expired now
  unsupported      no evidence anywhere in the trace (a negative proof)
  secret_exposure  entry stores a credential or a key path
"""
from __future__ import annotations

import json
import os
import re
import time

from . import subq

VERDICTS = {"supported", "contradicted", "stale", "unsupported", "secret_exposure"}

SYSTEM = """You audit an AI assistant's long-term memory against the trace it was built from.
Rules:
1. One ruling per memory entry. Use only these verdicts: supported, contradicted, stale,
   unsupported, secret_exposure.
2. Every ruling except unsupported needs at least one evidence quote copied EXACTLY from
   the trace, with its date and conversation title.
3. Never paraphrase quotes. If you cannot find exact text, the verdict is unsupported.
4. A contradiction needs two quotes: the memory's origin and the later counter-evidence,
   and the counter-evidence must be later in time.
5. stale means the entry described a future event or a now-finished state.
6. secret_exposure means the entry holds a credential, key path, private address or
   account identifier. Quote the surrounding sentence, never the secret itself.
7. Output JSON only. No prose, no markdown fences."""

SCHEMA_HINT = """{
 "verdicts": [
  {"id": "mem_xxx", "verdict": "supported|contradicted|stale|unsupported|secret_exposure",
   "confidence": 0.0,
   "reason": "one sentence",
   "evidence": [{"quote": "exact trace text", "date": "YYYY-MM-DD", "conversation": "title"}],
   "action": "what the owner should do, or empty"}
 ],
 "discovered": [
  {"fact": "durable fact about the owner found in the trace but absent from memory",
   "evidence": [{"quote": "exact trace text", "date": "YYYY-MM-DD", "conversation": "title"}]}
 ],
 "duplicates": [["mem_a", "mem_b"]]
}"""


def build_prompt(trace: str, memory: list[dict], timeline: dict | None) -> tuple[str, str]:
    mem_lines = [
        f"- id={m['id']} type={m['type']} status={m['status']} "
        f"created={m['created']} updated={m['updated']}: {m['content']}"
        for m in memory
    ]
    memory_block = "\n".join(mem_lines)
    tl = ""
    if timeline:
        rows = [
            f"- {e['key'][:100]} | seen in {e['snapshots']['count']} snapshots"
            for e in timeline.get("entries", [])[:80]
        ]
        tl = ("\n## Snapshot history (which entries rode in which prompt)\n"
              + "\n".join(rows) + "\n")
    corpus = f"## Trace\n\n{trace}\n"
    question = (
        f"\n## Memory entries to audit ({len(memory)} total)\n{memory_block}\n{tl}"
        f"\n## Task\nAudit every entry above against the trace. Return JSON matching:\n{SCHEMA_HINT}\n"
    )
    return corpus, question


def parse(raw: str) -> dict:
    s = raw.strip()
    s = re.sub(r"^```(?:json)?|```$", "", s, flags=re.M).strip()
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j < i:
        raise ValueError("no JSON object in reply")
    return json.loads(s[i:j + 1])


def verify(parsed: dict, trace: str) -> dict:
    """Check verdict enum and byte-match every quote against the trace."""
    known = set(VERDICTS)
    good = bad = 0
    for v in parsed.get("verdicts", []):
        if v.get("verdict") not in known:
            v["verdict"] = "unsupported"
            v["reason"] = (v.get("reason") or "") + " [invalid verdict coerced]"
        for e in v.get("evidence", []) or []:
            q = (e.get("quote") or "").strip()
            if q and q[:120] in trace:
                e["verified"] = True
                good += 1
            else:
                e["verified"] = False
                bad += 1
    for d in parsed.get("discovered", []) or []:
        for e in d.get("evidence", []) or []:
            q = (e.get("quote") or "").strip()
            if q and q[:120] in trace:
                e["verified"] = True
                good += 1
            else:
                e["verified"] = False
                bad += 1
    totals: dict[str, int] = {}
    for v in parsed.get("verdicts", []):
        totals[v["verdict"]] = totals.get(v["verdict"], 0) + 1
    return {"quotes_verified": good, "quotes_unverified": bad,
            "totals": totals,
            "quote_precision": round(good / (good + bad), 3) if good + bad else 0.0}


def run(trace_path: str, corpus_json: str, timeline_path: str | None,
        out_path: str, model: str = subq.DEFAULT_MODEL, stream: bool = True,
        batch: int = 8, max_tokens: int = 48000) -> dict:
    """Audit in batches over one cached prefix. Reasoning models burn output budget,
    so each call gets a small set of entries and the corpus stays cached."""
    trace = open(trace_path, encoding="utf-8").read()
    meta = json.load(open(corpus_json, encoding="utf-8"))
    memory = meta["memory"]
    timeline = json.load(open(timeline_path, encoding="utf-8")) if timeline_path and os.path.exists(timeline_path) else None
    corpus, _q = build_prompt(trace, memory, timeline)
    head = (corpus + "\n## Task\nAudit only the entries listed below against the trace above.\n"
            "Return JSON only, no prose, no fences. Schema:\n" + SCHEMA_HINT + "\n")

    verdicts: list[dict] = []
    discovered: list[dict] = []
    usage_total: dict = {}
    started = time.time()
    outdir = os.path.dirname(out_path) or "."
    os.makedirs(outdir, exist_ok=True)

    for i in range(0, len(memory), batch):
        chunk = memory[i:i + batch]
        block = "\n".join(
            f"- id={m['id']} type={m['type']} status={m['status']} "
            f"created={m['created']} updated={m['updated']}: {m['content']}"
            for m in chunk)
        question = head + f"\n## Entries to audit ({len(chunk)})\n{block}\n"
        text, usage = "", {}
        for attempt in range(2):
            text, _r, usage = subq.chat([question], model=model, system=SYSTEM,
                                        max_tokens=max_tokens, stream=stream)
            if usage.get("prompt_tokens_details", {}).get("cached_tokens"):
                pass
            for k, v in (usage or {}).items():
                if isinstance(v, int):
                    usage_total[k] = usage_total.get(k, 0) + v
            try:
                parsed = parse(text)
                break
            except Exception:
                parsed = None
                if attempt == 0:
                    question += ("\nReturn the JSON object now. Do not analyse. "
                                 "If an entry has no evidence, emit verdict unsupported.\n")
        if parsed is None:
            open(os.path.join(outdir, f"raw_fail_{i}.txt"), "w", encoding="utf-8").write(text)
            verdicts += [{"id": m["id"], "verdict": "unsupported", "confidence": 0.0,
                          "reason": "model returned no parsable JSON", "evidence": []}
                         for m in chunk]
            continue
        got = {v.get("id") for v in parsed.get("verdicts", [])}
        verdicts += [v for v in parsed.get("verdicts", []) if v.get("id") in {m["id"] for m in chunk}]
        for m in chunk:
            if m["id"] not in got:
                verdicts.append({"id": m["id"], "verdict": "unsupported", "confidence": 0.0,
                                 "reason": "model skipped this entry", "evidence": []})
        discovered += parsed.get("discovered", []) or []
        print(f"  batch {i//batch + 1}: {len(chunk)} entries, "
              f"{usage.get('completion_tokens')} out tokens, "
              f"{usage.get('completion_tokens_details', {}).get('reasoning_tokens')} reasoning")

    elapsed = time.time() - started
    checks = verify({"verdicts": verdicts, "discovered": discovered}, trace)
    result = {
        "model": model,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "corpus": {"trace_chars": len(trace), "memory_entries": len(memory),
                   "est_tokens": meta["stats"].get("est_tokens")},
        "usage": usage_total,
        "cost_usd": round(subq.cost(usage_total), 4),
        "elapsed_s": round(elapsed, 1),
        "batches": (len(memory) + batch - 1) // batch,
        **checks,
        "verdicts": verdicts,
        "discovered": discovered,
        "duplicates": [],
    }
    json.dump(result, open(out_path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    return result
