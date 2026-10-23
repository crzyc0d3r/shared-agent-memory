# Shared agent memory

Keep useful coding-agent experience across Claude Code, Codex, and Cursor. This local tutorial imports an explicitly selected Beacon event file into SQLite, searches previous work, builds a continuation bundle for another agent, finds repeated successful workflows, and ranks reviewed skills using feedback. A small temporal detector highlights a sensitive-file read followed by a possible outbound request.

Everything in the demo is invented. The program never installs collectors or hooks, discovers agent histories, reads credential files, calls a model, executes historical commands, or sends network requests. Historical commands and approved skills remain inert JSON text.

## Run

Requires Python 3.10+ with SQLite support. There are no third-party dependencies. Run these commands from the project directory:

```powershell
python -B -m shared_memory demo
python -B -m unittest discover -s tests -v
```

The demo creates `generated/demo/synthetic-runtime.jsonl`, `memory.sqlite`, `report.json`, and an inert `skills/<id>/SKILL.md` artifact. It loads 14 synthetic events spanning three harnesses, repeats the import to demonstrate deduplication, finds one repeated two-command workflow, records a **simulated** review and three invented successful uses, produces a Cursor-to-Codex handoff, and detects one suspicious sequence. Re-running it adds no events, skills, or feedback. The report's inserted counts change to zero on later runs.

To exercise the review boundary yourself:

```powershell
python -B -m shared_memory fixture
python -B -m shared_memory ingest generated/synthetic-runtime.jsonl
python -B -m shared_memory search parser --project demo-app
python -B -m shared_memory handoff --project demo-app --to codex_cli
python -B -m shared_memory detect --project demo-app
python -B -m shared_memory mine
python -B -m shared_memory skills
python -B -m shared_memory review SKILL_ID --decision approve --reason "Reviewed each evidence event"
python -B -m shared_memory feedback SKILL_ID --usage-id trial-1 --harness cursor --outcome success
python -B -m shared_memory skills --approved --project demo-app
python -B -m shared_memory export-skill SKILL_ID
```

Replace `SKILL_ID` with the ID printed by `mine`. Each usage ID identifies one observation; replaying it is idempotent, and conflicting reuse is rejected. `--db PATH` precedes a subcommand if you want a separate database. Use `--decision reject` to keep an unsuitable candidate out of approved retrieval.

## How the pieces fit

```mermaid
flowchart TD
    F[Explicit Beacon endpoint JSONL or synthetic fixture] --> N[Validate and normalize exact fields]
    N --> D[(SQLite shared history)]
    D --> Q[Literal scoped search]
    D --> H[Data-only cross-agent handoff]
    D --> R[Temporal security review findings]
    D --> M[Repeated successful workflow evidence]
    R --> M
    M --> C[Candidate skill]
    C --> A[Explicit human approve or reject]
    A --> S[Approved skill retrieval]
    S --> U[Explicit usage feedback]
    U --> P[Rank and suggest retention or retirement]
```

## CODE MAP

| File | Responsibility |
| --- | --- |
| `shared_memory/__init__.py` | Package identity and version. |
| `shared_memory/__main__.py` | CLI commands and the synthetic end-to-end demonstration. Prints JSON and never launches agents or commands. |
| `shared_memory/schema.py` | Validates the supported Beacon 1.0 fields, preserves nanosecond time, and derives scoped event identities. |
| `shared_memory/store.py` | Atomic imports, first-seen deduplication, SQLite persistence, parameterized literal search, and scoped continuation bundles. |
| `shared_memory/security.py` | Sensitive-file patterns and bounded, same-scope temporal correlation. |
| `shared_memory/skills.py` | Exact repeated-command mining, review state, current-evidence availability, idempotent feedback, ranking, and inert Markdown skill export. |
| `shared_memory/fixtures.py` | Generates deterministic synthetic events in the upstream endpoint JSONL format. |
| `tests/test_memory.py` | Independent behavior tests for schema handling, persistence, import atomicity, search, handoff, security boundaries, review, and feedback. |
| `requirements.txt` | Documents the standard-library-only runtime. |
| `.gitignore` | Excludes caches, databases, generated data, and local environment files. |

## Beacon interoperability

The file boundary uses the actual [Agent Beacon](https://github.com/Asymptote-Labs/agent-beacon) endpoint event schema, pinned during implementation to commit [`808a32199c16c68d0c18597ccf54d05d0c9078ab`](https://github.com/Asymptote-Labs/agent-beacon/tree/808a32199c16c68d0c18597ccf54d05d0c9078ab), dated 2026-10-21. The [schema contract](https://github.com/Asymptote-Labs/agent-beacon/blob/808a32199c16c68d0c18597ccf54d05d0c9078ab/docs/telemetry-schema/event-schema.mdx) and [Go event types](https://github.com/Asymptote-Labs/agent-beacon/blob/808a32199c16c68d0c18597ccf54d05d0c9078ab/pkg/asymptoteobserve/event.go) are the references. This implementation is independent teaching code, not a replacement for Beacon, a vendor integration with private Claude/Codex/Cursor transcript formats, or a complete Beacon schema validator.

An existing Beacon deployment writes `runtime.jsonl`. You can explicitly import a reviewed, approved copy:

```powershell
python -B -m shared_memory --db generated/reviewed.sqlite ingest path/to/reviewed-runtime.jsonl
```

The importer reads `vendor: beacon`, `product: endpoint-agent`, `schema_version: 1.0`, `timestamp`, `sequence`, `event`, `endpoint`, `harness`, `session`, `repository` or `run.repository`, `prompt`, `message`, `command`, `file`, and `tool`. Unknown fields are ignored. This compact importer requires a nonblank endpoint hostname, harness name, session ID, and repository or working-directory scope; the full upstream schema allows some of these fields to be absent. It rejects unsupported/unscoped events instead of pooling unrelated sessions. It does not import the separate `beacon.trace.v1` bundle format or OpenTelemetry envelopes.

If Beacon is separately installed, its [local MCP server](https://github.com/Asymptote-Labs/agent-beacon/blob/808a32199c16c68d0c18597ccf54d05d0c9078ab/docs/cli/mcp-serve.mdx) accepts the generated fixture with `beacon mcp serve --log-path generated/demo/synthetic-runtime.jsonl --transport stdio`. That is an optional manual inspection command; it is not required or invoked by this project. Beacon itself was not installed or executed during validation. This project's SQLite skills do not modify Beacon's reviewed-memory store or register any client configuration.

## Behavior and limits

- **Deduplication:** identity includes hostname, harness, profile, session, project, and upstream `event.id`. If an ID is absent, the canonical JSON record's SHA-256 supplies its identity. Same-ID conflicts keep the first imported record, including when a later duplicate has richer content; inspect the original file if you need a merge policy. An entirely malformed import leaves the database unchanged.
- **Ordering:** events are ordered by exact UTC nanosecond instant, then sequence, then stable key. Sequence is only a timestamp tiebreaker; different writers' counters do not establish causality. The clock is assumed accurate enough for a five-minute heuristic. Tied timestamps with no reliable sequence remain ambiguous.
- **Search and continuation:** search is case-insensitive literal substring matching for every query token, scoped optionally by project and harness. This is lexical search, not embeddings. Handoff uses the newest complete scoped session from a different harness and includes the latest 12 events plus review warnings. It produces data for manual review; it neither resumes nor controls an agent.
- **Skill generation:** mines exact sequences of two to four consecutive observed successful commands, repeated in at least two distinct scoped sessions of the same project. Command text is preserved, including quoted whitespace. Failed, unknown-exit, inferred commands and new prompts break a run. Flagged sessions are excluded. This is deterministic pattern extraction, not an LLM evaluating whether a workflow is wise or generally safe. Sources stay attached as evidence. Explicit `review` is separate from any telemetry approval event. New imported project events make previous skills unavailable until re-mining validates their support; insufficient or newly flagged evidence stays unavailable to approved retrieval, feedback, and export. Review decisions remain recorded. Export writes an inert Markdown skill under `generated/` by default and installs nothing.
- **Curation:** score is the Beta(1,1) posterior mean `(successes + 1) / (uses + 2)`. After three observations, scores at least 0.7 suggest preference; below 0.4 suggest a retirement review. Candidates are never silently installed or deleted. Self-reported feedback does not prove causality or productivity.
- **Security:** the detector recognizes a few sensitive path names, file-read tools, basic shell reads, and curl/wget/PowerShell HTTP commands containing an HTTP URL. Correlation requires identical project, hostname, harness, profile, and session; the inclusive window is 300 seconds. This conservative heuristic is a prompt for inspection, not evidence that credentials were transmitted. It misses many tools and obfuscations, and quoted command text may produce false positives. No filesystem path or URL in a trace is opened.
- **Privacy:** explicit imports retain selected prompt/message/command/path content in plaintext SQLite. There is no automatic secret sanitization, encryption, account discovery, or background collection. Review and redact any real export before intentionally importing it. Tests and the demo use only synthetic content and the reserved `.invalid` domain.

The test suite validates the file-level integration and independent teaching behavior. It does not validate a live Beacon service, a real agent history, MCP interoperability at runtime, or any hosted destination.
