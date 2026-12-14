# recollect

[![check](https://github.com/tangbamiinh/recollect/actions/workflows/check.yml/badge.svg)](https://github.com/tangbamiinh/recollect/actions/workflows/check.yml)

Audit an AI assistant's long-term memory against the trace it was built from.

A memory entry is a claim. `recollect` checks every claim against the full session
trace, in one context window, with no retrieval and no chunking. It returns five
rulings: `supported`, `contradicted`, `stale`, `unsupported`, `secret_exposure`.

Built for [SubQ Savant](https://subq.ai/contextmax) — 4M-token context, $0.10/M input.

## The problem

Agent apps now keep durable memory about their user. The memory is small, cheap to
inject, and never audited. Three failure modes are common in real snapshots:

- **Credentials in memory.** Entries hold proxy passwords, private keys, root hosts and
  key paths. The memory block rides in every prompt, so every provider request re-sends
  them.
- **Expired facts stay active.** An instruction about an appointment that passed two
  weeks ago still sits in every request.
- **Silent rewrites.** Nine entries rewritten at the same second, with no record of why.

## Why Savant, and not retrieval

`unsupported` is a **negative proof**. To claim an entry has no support, the model must
have seen every token. No retrieval system can answer a negative: top-k always returns
*something*, so RAG converts `unsupported` into a false `supported` with an invented quote.

`recollect` measures exactly that. Every evidence quote is byte-matched against the
trace, so a fabricated quote scores zero.

## How Savant is used

- Full trace (raw payload 93 MB) is compacted by a deterministic policy to ~3.5M tokens:
  see `collect.py`. No model touches the compaction.
- The corpus is sent as a stable prefix. Savant prefix caching is automatic, so repeat
  passes cost $0.01/M instead of $0.10/M. Measured cache hit: 99%.
- Entries are audited in batches of 10 over the same cached prefix. Savant spends output
  budget on reasoning, so batching keeps every JSON reply parsable.
- `verify()` rejects any quote that is not an exact substring of the trace.

## Pipeline

```
kelivo-snapshot.zip
  └─ collect.py    trace corpus + memory export + snapshot timeline
  └─ redact.py     credentials and PII removed before any request
  └─ timeline.py   which entries rode in which prompt, and when
  └─ audit.py      batched Savant passes over one cached prefix
  └─ report.py     static HTML report, personal entries masked by default
```

## Quick start

```bash
python -m recollect --out build run kelivo-snapshot-YYYYMMDD.zip
python -m recollect --out build report --unmask      # local only
```

Or step by step:

```bash
python -m recollect --out build collect kelivo-snapshot.zip
python -m recollect --out build redact
python -m recollect --out build audit --model subq-savant-1.4
python -m recollect --out build report
```

## Dry run, no key

The fixture is synthetic: 5 conversations, 8 memory entries, 3 prompt snapshots. It needs
no API key, because the two local stages touch no network.

```bash
python3 tools/make_demo_snapshot.py
python3 -m recollect --out build-demo collect examples/demo-snapshot.zip
python3 -m recollect --out build-demo redact
```

```
collect: 5 conv, 12 msgs, 8 memories, ~287 tokens, 3 snapshots
redact: 2 redactions {'passwd_assign': 1, 'email': 1}
```

Expected outputs are committed under `examples/demo/` (`corpus.json`, `redaction.json`,
`timeline.json`), so you can diff your run against a known good one. The fixture holds one
entry per failure mode: a credential, an expired instruction, a fact the trace contradicts
and a fact the trace never mentions. Only the `audit` stage needs a key.

## Measured results

Two runs, one device, one snapshot, `subq-savant-1.4`. Nothing here is estimated by hand:
every figure comes from `stats.json`, `corpus.json` or `audit.json`.

**Corpus build** (full trace, local only, no API call):

| Metric | Value |
|---|---|
| Snapshot | `kelivo.db`, 117 MiB, 2026-12-12 |
| Conversations / messages | 154 / 1,588 |
| Kept text | 11.6 MB of 81.3 MB (`dropped_bytes` 69.7 MB) |
| Audit corpus | 3,514,352 tokens |
| Redactions | 889 |
| Largest redaction classes | uuid 340, env_assign 235, email 83, token_assign 43 |

**Audit pass** (49 memory entries = 35 active + 14 archived, batched 10 per call over one
cached prefix):

| Metric | Value |
|---|---|
| Context per batch | 56,170 tokens (compacted subset) |
| Prompt / completion tokens | 305,928 / 98,247 |
| Cost | $0.0797 total, 5 calls |
| Wall clock | 1,297 s |
| Rulings | `unsupported` 40, `secret_exposure` 6, `supported` 3 |
| Evidence quotes | 23 checked, 23 byte-exact, 0 fabricated |

The 6 `secret_exposure` rulings are the point of the tool: credentials were sitting in the
memory block, which rides in every prompt, on every request, to every provider.

Read that wall clock as a warning. Savant spends most of its output budget on reasoning,
so 1,297 s bought only 98K output tokens. A full 3.5M-token pass costs about $0.49 in and
takes tens of minutes, not seconds. Plan the demo around one full pass, not a loop.

Fill both tables from `build/stats.json` and `build/audit.json` after each run. Do not
publish numbers you did not measure.

## Verdicts

| Verdict | Meaning | Action |
|---|---|---|
| `supported` | Origin present in the trace, quoted | keep |
| `contradicted` | Later evidence says otherwise | amend |
| `stale` | True once, expired now | delete |
| `unsupported` | No evidence anywhere in the trace | confirm or drop |
| `secret_exposure` | Holds a credential, key path or private address | rotate, then redact |

## Privacy

The corpus never leaves the device except as a Savant prompt. `redact.py` removes API
keys, GitHub tokens, AWS keys, proxy URIs, UUIDs, password assignments in prose and JSON
form, emails and phone numbers. Personal entries are masked in the HTML report by default;
`--unmask` is for local viewing only.

`build/` is gitignored. Backups and databases must never be committed.

## Honest limits

- Compaction drops search snippets and elides long tool output. `corpus.json` reports the
  exact loss budget.
- Batched passes mean each entry sees the whole trace, but not each other. Cross-entry
  duplicate detection is weaker than in a single pass.
- Latency at 3.5M tokens is minutes, not seconds. TTFT at 4M is about 45 s.
- `unsupported` means "not in this trace", not "not true".

## Credit and licence

Trace schema: [Kelivo](https://github.com/Chevey339/kelivo) (AGPL-3.0). This tool reads
`kelivo.db`; it contains no Kelivo code. Licensed AGPL-3.0 to stay compatible with the
ecosystem it reads.
