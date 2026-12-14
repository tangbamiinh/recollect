#!/usr/bin/env python3
"""subq: minimal client for api.subq.ai (OpenAI-compatible).

Verified 2026-12-13: prefix caching is automatic, reasoning is returned in
message.reasoning and billed in completion_tokens_details.reasoning_tokens.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

BASE = "https://api.subq.ai/v1"
DEFAULT_MODEL = "subq-savant-1.4"
PRICE = {"input": 0.10, "cached": 0.01, "output": 0.50}  # USD per 1M


def api_key() -> str:
    k = os.environ.get("SUBQ_API_KEY")
    if k:
        return k
    for p in (os.path.expanduser("~/.subq.env"), ".subq.env"):
        if os.path.exists(p):
            for line in open(p):
                if line.startswith("SUBQ_API_KEY="):
                    return line.split("=", 1)[1].strip()
    raise SystemExit("no SUBQ_API_KEY (env or ~/.subq.env)")


def _post(path: str, body: dict, timeout: int = 1800, retries: int = 3):
    data = json.dumps(body).encode()
    for attempt in range(retries):
        req = urllib.request.Request(
            BASE + path, data=data,
            headers={"Authorization": f"Bearer {api_key()}",
                     "Content-Type": "application/json"})
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            msg = e.read()[:400].decode("utf-8", "replace")
            if e.code in (429, 500, 502, 503, 504) and attempt + 1 < retries:
                time.sleep(3 * 2 ** attempt)
                continue
            raise SystemExit(f"HTTP {e.code}: {msg}")
        except urllib.error.URLError as e:
            if attempt + 1 < retries:
                time.sleep(3 * 2 ** attempt)
                continue
            raise SystemExit(f"network: {e}")


def chat(parts: list[str], model: str = DEFAULT_MODEL, system: str | None = None,
         max_tokens: int = 16000, stream: bool = False, on_delta=None):
    """parts are joined as consecutive user messages: keep the big corpus first."""
    msgs = ([{"role": "system", "content": system}] if system else [])
    msgs += [{"role": "user", "content": p} for p in parts]
    body = {"model": model, "messages": msgs, "max_tokens": max_tokens}
    if not stream:
        d = json.load(_post("/chat/completions", body))
        m = d["choices"][0]["message"]
        return m.get("content") or "", m.get("reasoning") or "", d.get("usage", {})
    body["stream"] = True
    body["stream_options"] = {"include_usage": True}
    text, usage = [], {}
    for raw in _post("/chat/completions", body):
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        p = line[5:].strip()
        if p == "[DONE]":
            break
        d = json.loads(p)
        if d.get("usage"):
            usage = d["usage"]
        for c in d.get("choices", []):
            t = c.get("delta", {}).get("content")
            if t:
                text.append(t)
                if on_delta:
                    on_delta(t)
    return "".join(text), "", usage


def cost(usage: dict) -> float:
    p = usage.get("prompt_tokens", 0)
    c = usage.get("prompt_tokens_details", {}).get("cached_tokens", 0)
    o = usage.get("completion_tokens", 0)
    return ((p - c) * PRICE["input"] + c * PRICE["cached"] + o * PRICE["output"]) / 1_000_000
