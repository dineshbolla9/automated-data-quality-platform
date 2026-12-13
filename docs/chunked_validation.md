# Chunked validation design

## Problem

The in-memory path reads the whole dataset as text first (`dqp.io.read_dataset`)
and validates one DataFrame. On the 1M-row benchmark file in
`docs/performance.md` that peaked at about 2.5 GB, and files much larger than
memory cannot be validated at all. This document describes the chunked path
added for `dqp validate --chunk-size N` and the reasoning behind it.

## Which checks can run incrementally

| Class | Checks | Chunked handling |
|---|---|---|
| Per-row, stateless | type coercion (Pandera), required, allowed values, format/pattern, length, numeric range, date range, compare, conditional-required | evaluated per chunk with the existing vectorised helpers; evaluated/failed counts are summed |
| Stateful, bounded by distinct values | unique column, composite unique key, foreign keys | a seen-set is carried across chunks: value/key to first source row for unique checks, membership only for composite keys, and the distinct stripped reference keys for foreign keys |
| Stateful, whole-row | exact duplicate rows | one 16-byte digest per distinct row is kept in a set; a row whose digest was seen in an earlier chunk is a duplicate |
| Global, decided at the end | row-count bounds, score, clean-row rate, PASS/FAIL gate | counts are aggregated; row-count rules keep their position in the rule results but are finalised once the total row count is known |
| Header only | missing / unexpected columns | evaluated once from the first chunk, never per chunk |

Profiling and safe-fix remediation are deliberately not chunked yet: profiling
needs distribution statistics (quantiles, IQR outliers, top values) and
remediation rewrites and re-validates a whole cleaned copy. In chunked mode
`--clean` is rejected and the Excel report has no Column Profile sheet.

## Chosen approach: pandas/PyArrow chunk readers, one engine

`dqp.io.iter_dataset_chunks` streams csv/tsv via pandas `chunksize`, Parquet
via PyArrow batch iteration, and jsonl line by line. Chunks are converted to
text exactly as the in-memory reader does and carry a global 0-based row
index, so source-row references are identical. `dqp.engine.validate_chunked`
reuses the same per-chunk helpers as `validate`, with the stateful checks
switched to the cross-chunk state described above. The acceptance bar for
this design is exact equivalence: chunked and whole-frame runs must produce
identical issue tables and rule results (see `tests/test_chunked.py`), for
the demo datasets and for defects that fall across chunk boundaries.

Foreign-key reference datasets are not loaded whole in chunked mode either:
`dqp.io.collect_reference_keys` streams only the referenced column and
returns its distinct stripped values.

## Alternatives considered

- **DuckDB-backed validation.** DuckDB can spill to disk and would bound even
  the seen-sets. It would also mean translating every rule (Pandera type
  coercion with per-cell failures, format regexes, category variant actions)
  into SQL, plus a new runtime dependency, with a real risk of the SQL and
  pandas semantics drifting apart. The seen-sets are the natural place to
  spill later if distinct-key counts become the bottleneck; the per-row
  checks do not need it.
- **Polars lazy frames.** The project already has an optional Polars reader,
  but it materialises a pandas frame for the CSV path. A lazy implementation
  would duplicate every rule in Polars expressions, giving two engines to
  keep in agreement.
- **SQLite staging.** Similar trade-off to DuckDB with more hand-written
  plumbing, for a problem that chunked pandas solves without new storage.

Chunked pandas was chosen because it reuses the one tested implementation of
each rule and bounds the input frame to one chunk. That covers the reported
limitation (whole input file in memory) without changing any result.

## Memory bounds and honest limits

Chunked validation memory is proportional to:

- one chunk of input (bounded by `--chunk-size`),
- the seen-sets: distinct unique/composite keys, distinct foreign-key values,
  and one digest per distinct row for exact-duplicate detection, and
- the issue table itself. The full exception list is still materialised for
  the Excel report, `exceptions.csv` and scoring, so a file where most rows
  fail most rules still uses memory proportional to its failures. Streaming
  the exceptions to disk is future work.

Formats: csv, tsv, Parquet and jsonl are chunkable. xlsx and json arrays are
not (no streaming reader here) and raise a clear error in chunked mode;
validate those with the in-memory reader.

## Usage

```bash
dqp validate data/big.csv --ruleset rulesets/big.yaml --chunk-size 50000
```

The run summary (`summary.json`) records `chunked: true` and the chunk size.
`dqp validate --chunk-size` cannot be combined with `--clean` or
`--engine polars` (the chunk reader is pandas; Polars remains available for
the in-memory path).

## Future work

- Chunked/streaming profiling (reservoir sampling or quantile sketches for
  the distribution statistics).
- Streaming remediation that writes the cleaned copy chunk by chunk.
- Streaming the exceptions table to `exceptions.csv` instead of holding it.
- Spilling the seen-sets to DuckDB or SQLite if distinct-key counts grow
  beyond comfortable memory.
- Chunked mode for batch manifests (today only single-file `validate`).
