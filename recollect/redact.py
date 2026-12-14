#!/usr/bin/env python3
"""redact: strip credentials and personal identifiers before any token leaves the device.

Prose-form secrets are the hard case. "hy2 password 9ktYg..." and escaped-JSON
'"password": "..."' both appear in real agent traces, so the rules cover both.
"""
from __future__ import annotations

import collections
import json
import re

RULES: list[tuple[str, str]] = [
    ("api_key", r"sk-(?:proj-|ant-)?[A-Za-z0-9_\-]{16,}"),
    ("gh_token", r"gh[pousr]_[A-Za-z0-9]{20,}"),
    ("github_pat", r"github_pat_[A-Za-z0-9_]{20,}"),
    ("aws_key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("bearer", r"(?i)bearer\s+[A-Za-z0-9._\-]{20,}"),
    ("jwt", r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}"),
    ("passwd_assign", r"(?i)\b(password|passwd|pwd)\s*[=:]\s*\S{4,}"),
    ("passwd_prose", r"(?i)\b(?:password|passwd|passphrase|psk)\s+[A-Za-z0-9!@#$%^&*_\-]{6,}"),
    ("key_material", r"(?i)\b(?:private key|public key|secret|uuid|token)\s+[A-Za-z0-9+/=_\-]{12,}"),
    ("passwd_json", r'(?i)"(?:password|passwd|psk|secret|token)"\s*:\s*"[^"]{4,}"'),
    ("json_esc", r'(?i)\\?"(?:password|passwd|psk|secret|token|private_?key)\\?"\s*:\s*\\?"[^"\\]{4,}'),
    ("proxy_uri", r"(?i)\b(?:hysteria2|hy2|vless|vmess|trojan|ss)://[^\s\"'\\]+"),
    ("env_assign", r"[A-Z][A-Z0-9_]{3,}\s*=\s*[A-Za-z0-9+/=_\-]{10,}"),
    ("private_label", r"(?i)\b(?:private|secret|credential)s?\b\s*[:=]\s*[A-Za-z0-9+/=_\-]{12,}"),
    ("private_key", r"(?i)private_?key\s*[:=]?\s*[A-Za-z0-9+/=_\-]{16,}"),
    ("uuid", r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"),
    ("token_assign", r"(?i)\b(token|secret|api[_-]?key)\s*[=:]\s*\S{8,}"),
    ("email", r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
    ("phone_cn", r"(?<!\d)1[3-9]\d{9}(?!\d)"),
]


def redact(text: str) -> tuple[str, collections.Counter]:
    hits: collections.Counter = collections.Counter()
    for name, pat in RULES:
        def rep(_m, n=name):
            hits[n] += 1
            return f"[REDACTED:{n}]"
        text = re.sub(pat, rep, text)
    return text, hits


def scrub_file(src: str, dst: str) -> dict:
    raw = open(src, encoding="utf-8").read()
    out, hits = redact(raw)
    open(dst, "w", encoding="utf-8").write(out)
    return {"in_chars": len(raw), "out_chars": len(out),
            "total": sum(hits.values()), "by_kind": dict(hits.most_common())}


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(prog="redact")
    ap.add_argument("src")
    ap.add_argument("dst", nargs="?")
    a = ap.parse_args()
    dst = a.dst or a.src.replace(".md", ".scrubbed.md")
    r = scrub_file(a.src, dst)
    print(json.dumps(r, indent=1))
    print(f"wrote {dst}")


if __name__ == "__main__":
    main()
