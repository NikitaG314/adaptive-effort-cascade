# Domain Verifier Patterns and Pitfalls

Escalation is only as good as its verifier. Always distinguish between:
- **Oracle verifier** (offline evaluation truth using ground truth / gold answers; measures true accuracy across all strategies).
- **Deployable verifier** (production-safe checks with **zero access to ground truth**; drives live escalation in `S8`).

Enforce this boundary in code with a **sentinel test**: pass a `Task` whose ground-truth attribute raises `AssertionError` on access and verify the deployable verifier never triggers it.

---

## 1. Text-to-SQL (Reference Domain in `aec`)

### Oracle (`SqlOracleVerifier`)
- Executes both candidate SQL and `gold_sql` against a **read-only SQLite sandbox** (`file:...?mode=ro`, `uri=True`).
- Enforces single-statement `SELECT`/`WITH` validation (strip comments and string literals before scanning; reject `;` and all DML/DDL/admin keywords like `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ATTACH`, `PRAGMA`).
- Enforces a wall-clock timeout (`set_progress_handler` with monotonic deadline) and `row_cap`.
- Compares result rows as multisets (`Counter(rows)`) unless `gold_sql` has a top-level `ORDER BY` outside parentheses.

### Deployable (`SqlDeployableVerifier`)
- Same read-only sandbox, single-statement check, timeout, and row cap.
- Checks `require_non_empty` (configurable) to flag suspicious 0-row queries.
- Optional **self-consistency** (`check_consistency`): run `K-1` extra billed/traced samples at the same level and pass iff majority execution-result signature reaches `agreement_threshold`.

### SQL Pitfalls
- **Writable connections**: Never execute untrusted model SQL on a writable DB handle.
- **Silent logical false positives**: On `klio-heldout-test` (`n=76`), syntax + non-empty + `k=3` self-consistency reached `100%` precision but only `20.6%` recall — 31 queries repeated the same wrong `JOIN` or missing `HAVING` filter across all samples. Close this gap with domain invariants (expected column types/cardinality, entity grounding, or assertion queries).
- **Empty-set false positives in oracle**: If `gold_sql` itself returns `[]`, any broken query returning `[]` falsely scores correct. Validate benchmark datasets so gold queries return non-empty rows (as enforced in `tests/test_m5_heldout.py`).
- **Threshold rounding**: Setting `agreement_threshold: 0.67` with `K=3` rejects 2/3 agreement (`0.6667 < 0.67`); use `0.66` or `2/3` when 2-of-3 majority is intended.

---

## 2. Structured Extraction / JSON Schema

### Deployable Verifier Pattern
1. **Strict JSON parse + Pydantic / JSON Schema validation**: Catches syntax errors, missing required keys, wrong types, enum violations.
2. **Domain invariant checks** (critical for catching semantically wrong valid JSON):
   - Cross-field consistency (`end_date >= start_date`, `subtotal + tax == total` within tolerance).
   - Grounding checks (extracted IDs, quotes, or spans actually exist in the source document).
   - Non-emptiness / cardinality bounds.

### Pitfall
Schema validation alone has very low recall on semantic hallucinations (valid JSON with wrong values). Without grounding or arithmetic invariants, schema-only cascades will under-escalate.

---

## 3. Code Generation / Bug Fixing

### Deployable Verifier Pattern
1. **Fast static gate**: Parser / AST syntax check, linter (`ruff`), strict type checker (`mypy --strict` / `tsc --noEmit`).
2. **Dynamic gate**: Isolated sandbox (container / read-only FS / network disabled / CPU+wall timeout) running unit tests, property-based tests, or reproduction scripts.

### Pitfalls
- **Flaky or weak tests**: Passing a trivial smoke test masks real bugs and causes silent under-escalation; flaky tests cause unnecessary escalation storms.
- **Missing sandbox isolation**: Untrusted generated code must never run with network access, host secrets, or writable project state outside a disposable workspace.

---

## 4. Domains Without an Objective Verifier

Open-ended writing, brainstorming, or subjective advice lack deterministic correctness checks. Per **Gate 1**, **do not build an effort cascade** until you either:
1. Decompose the workflow to isolate a verifiable sub-step (e.g. tool call schema, citation existence check, structured plan invariants), or
2. Build a calibrated domain checker validated against human labels before wiring escalation.
