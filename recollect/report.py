#!/usr/bin/env python3
"""report: static, self-contained HTML from audit.json. No CDN, no network."""
from __future__ import annotations

import html
import json
import re

PERSONAL = re.compile(
    r"(?i)\b(son|daughter|child|wife|husband|girlfriend|boyfriend|family|"
    r"haircut|appointment|birthday|doctor|hospital|health|illness|"
    r"university|teacher|roommate|landlord|salary|passport|visa)\b")

BADGE = {
    "supported": "#1f7a4d",
    "contradicted": "#b3261e",
    "stale": "#8a6d00",
    "unsupported": "#4a4a4a",
    "secret_exposure": "#8a1c8a",
}


def esc(s: str) -> str:
    return html.escape(s or "")


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(prog="report")
    ap.add_argument("--audit", default="build/audit.json")
    ap.add_argument("--corpus", default="build/corpus.json")
    ap.add_argument("--out", default="build/report.html")
    ap.add_argument("--unmask", action="store_true", help="show personal entries in full")
    a = ap.parse_args()

    d = json.load(open(a.audit, encoding="utf-8"))
    meta = json.load(open(a.corpus, encoding="utf-8"))
    content = {m["id"]: m for m in meta["memory"]}
    totals = d.get("totals", {})

    rows = []
    for v in d["verdicts"]:
        m = content.get(v["id"], {})
        text = m.get("content", "")
        masked = bool(PERSONAL.search(text)) and not a.unmask
        shown = "personal entry (masked)" if masked else text
        ev = "".join(
            f'<blockquote class="{"ok" if e.get("verified") else "bad"}">'
            f'<span class="q">{esc(e.get("quote", ""))}</span>'
            f'<cite>{esc(e.get("date", ""))} · {esc(e.get("conversation", ""))}</cite>'
            f'</blockquote>'
            for e in (v.get("evidence") or []))
        rows.append(f"""<tr data-verdict="{esc(v['verdict'])}" data-search="{esc((shown + ' ' + text).lower())}">
<td><span class="badge" style="background:{BADGE.get(v['verdict'], '#444')}">{esc(v['verdict'])}</span></td>
<td><code>{esc(v['id'])}</code><br><span class="meta">{esc(m.get('type',''))} · {esc(m.get('status',''))} · created {esc(m.get('created',''))}</span></td>
<td class="claim">{esc(shown)}</td>
<td class="reason">{esc(v.get('reason',''))}{'<br><em>' + esc(v.get('action','')) + '</em>' if v.get('action') else ''}{ev}</td>
</tr>""")

    disc = "".join(
        f"<li><strong>{esc(x.get('fact',''))}</strong>"
        + "".join(f'<blockquote class="{"ok" if e.get("verified") else "bad"}"><span class="q">{esc(e.get("quote",""))}</span><cite>{esc(e.get("date",""))} · {esc(e.get("conversation",""))}</cite></blockquote>' for e in (x.get("evidence") or []))
        + "</li>" for x in (d.get("discovered") or []))

    chips = " ".join(
        f'<button class="chip" data-f="{k}">{k} {totals.get(k,0)}</button>'
        for k in BADGE)

    stats = [
        ("memory entries", len(d["verdicts"])),
        ("corpus tokens", f'{d["corpus"].get("est_tokens"):,}' if d["corpus"].get("est_tokens") else "?"),
        ("verdicts", len(d["verdicts"])),
        ("quotes byte-matched", f'{d.get("quote_precision",0)*100:.0f}%'),
        ("cost", f'${d.get("cost_usd",0):.3f}'),
        ("wall clock", f'{d.get("elapsed_s",0):.0f}s'),
    ]

    html_out = f"""<!doctype html>
<meta charset="utf-8">
<title>recollect · memory audit</title>
<style>
:root {{ color-scheme: light dark; }}
* {{ box-sizing: border-box; }}
body {{ margin:0; font:15px/1.5 ui-sans-serif,-apple-system,Segoe UI,Roboto,sans-serif;
  background:#fbfbfa; color:#141414; }}
@media (prefers-color-scheme: dark) {{ body {{ background:#121212; color:#e8e8e8; }} td,th {{ border-color:#2a2a2a !important; }} .claim,.reason {{ color:#ddd; }} }}
header {{ padding:34px 28px 12px; max-width:1180px; margin:0 auto; }}
h1 {{ margin:0 0 4px; font-size:30px; letter-spacing:-.02em; }}
.sub {{ color:#777; margin:0 0 20px; }}
.stats {{ display:flex; flex-wrap:wrap; gap:10px; margin:18px 0 8px; }}
.stat {{ border:1px solid #e2e0db; border-radius:10px; padding:8px 12px; min-width:120px; background:#fff; }}
@media (prefers-color-scheme: dark) {{ .stat {{ background:#1b1b1b; border-color:#2a2a2a; }} }}
.stat b {{ display:block; font-size:19px; }}
.stat span {{ font-size:11px; text-transform:uppercase; letter-spacing:.06em; color:#888; }}
.chips {{ margin:16px 0 22px; display:flex; gap:8px; flex-wrap:wrap; }}
.chip {{ border:1px solid #d9d6d0; background:transparent; color:inherit; border-radius:999px;
  padding:6px 13px; font-size:13px; cursor:pointer; }}
.chip[aria-pressed="true"] {{ background:#141414; color:#fff; border-color:#141414; }}
@media (prefers-color-scheme: dark) {{ .chip[aria-pressed="true"] {{ background:#e8e8e8; color:#121212; }} }}
main {{ max-width:1180px; margin:0 auto; padding:0 28px 60px; }}
table {{ width:100%; border-collapse:collapse; }}
th {{ text-align:left; font-size:11px; text-transform:uppercase; letter-spacing:.07em; color:#888;
  border-bottom:1px solid #ddd; padding:8px 10px; }}
td {{ border-bottom:1px solid #e6e4df; padding:12px 10px; vertical-align:top; }}
.badge {{ color:#fff; font-size:11px; padding:3px 8px; border-radius:6px; white-space:nowrap; }}
code {{ font-size:12px; color:#666; }}
.meta {{ font-size:11px; color:#999; }}
.claim {{ max-width:330px; }}
.reason {{ max-width:430px; font-size:13.5px; }}
blockquote {{ margin:8px 0 0; padding:8px 10px; border-left:3px solid #1f7a4d; background:#f3f6f4;
  font-size:12.5px; color:#333; }}
blockquote.bad {{ border-color:#b3261e; background:#fbf1f0; }}
@media (prefers-color-scheme: dark) {{ blockquote {{ background:#1a231d; color:#cfd8d2; }} blockquote.bad {{ background:#251a1a; }} }}
blockquote cite {{ display:block; margin-top:4px; color:#888; font-style:normal; font-size:11px; }}
.sec {{ margin:38px 0 0; }}
.sec h2 {{ font-size:18px; margin:0 0 10px; }}
ul {{ padding-left:18px; }}
</style>
<header>
  <h1>Memory audit</h1>
  <p class="sub">{esc(d['model'])} · one request · whole trace · no retrieval</p>
  <div class="stats">{''.join(f'<div class="stat"><b>{esc(str(v))}</b><span>{esc(k)}</span></div>' for k, v in stats)}</div>
  <div class="chips">{chips}</div>
</header>
<main>
<table><thead><tr><th>verdict</th><th>entry</th><th>claim</th><th>ruling and evidence</th></tr></thead>
<tbody id="rows">{''.join(rows)}</tbody></table>
<section class="sec"><h2>Facts in the trace that never reached memory ({len(d.get('discovered') or [])})</h2><ul>{disc or '<li>none</li>'}</ul></section>
</main>
<script>
const rows=[...document.querySelectorAll('#rows tr')],chips=[...document.querySelectorAll('.chip')];
let active=null;
chips.forEach(c=>c.addEventListener('click',()=>{{
  active = active===c.dataset.f ? null : c.dataset.f;
  chips.forEach(x=>x.setAttribute('aria-pressed', String(x.dataset.f===active)));
  rows.forEach(r=>{{ r.style.display = !active || r.dataset.verdict===active ? '' : 'none'; }});
}}));
</script>
"""
    open(a.out, "w", encoding="utf-8").write(html_out)
    print(f"wrote {a.out} ({len(html_out)/1024:.1f} KB)")


if __name__ == "__main__":
    main()
