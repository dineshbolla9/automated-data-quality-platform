# Ruleset reference

A ruleset is a YAML file validated by the Pydantic models in `src/dqp/config.py`.
Unknown keys are rejected, and rules may only reference declared columns.

```yaml
dataset: orders
description: optional text
primary_key: [order_id]          # composite keys allowed; checked for missing + duplicate values
pass_threshold: 98               # score needed to pass, 0-100 (default 95)
allow_extra_columns: true        # false = unexpected columns are schema violations
null_values: ["", "?"]           # tokens treated as missing (default: "", null, NULL, None, NaN, nan, N/A, n/a)
columns:
  <column>:
    type: string | integer | float | boolean | date | datetime   # default string
    required: true
    unique: true
    allowed_values: [A, B]       # unexpected category detection
    case_sensitive: true
    format: email | uk_postcode | phone | url | uuid | iban
    pattern: '^C\d{6,8}$'        # regular expression, full match (max 500 characters; see below)
    min: 0                       # numeric range
    max: 100
    min_length: 1
    max_length: 50
    date_format: '%d/%m/%Y %H:%M'   # default ISO 8601
    min_date: '2015-01-01'          # or 'today'
    max_date: today
    not_in_future: true
    severity: critical | high | medium | low   # overrides the default for every check on this column
    description: free text
rules:
  - type: unique_key             # duplicate business key (default severity critical)
    id: order_line
    columns: [order_id, line_no]
  - type: compare                # column vs column, or column vs literal (default high)
    id: ship_after_order
    left: ship_date
    operator: ">="               # < <= > >= == !=
    right: order_date
    right_is_value: false
  - type: conditional_required   # (default high)
    id: cancel_reason
    when_column: status
    when_values: [Cancelled]
    then_required: [cancellation_reason]
  - type: foreign_key            # referential integrity (default critical)
    id: customer_fk
    column: customer_id
    reference_dataset: customers # --ref customers=path, or another dataset in the manifest
    reference_column: customer_id
  - type: row_count              # (default critical)
    id: minimum_volume
    min: 100
```

Every table rule accepts `id`, `severity` and `action` (custom corrective action text).
`iban` ignores spaces and letter case, checks the ISO 13616 structure (country code, two check digits,
11–30 letters or digits) and the mod-97 checksum. Country-specific lengths are not checked.

Null values never fail format, range or compare checks; they are reported once by `required`.
A foreign key whose reference dataset was not supplied is reported as SKIPPED, not passed.

## Checks, rule ids and defaults

| Check | Rule id | Category | Default severity |
|---|---|---|---|
| Declared column missing / extra column | `<col>.present`, `<col>.unexpected` | Schema violation | critical / low |
| Type (Pandera coercion) | `<col>.type` | Schema violation | high |
| Required | `<col>.required` | Missing values | high (critical for key columns) |
| Unique | `<col>.unique` | Duplicate records | high (critical for key columns) |
| Allowed values | `<col>.allowed_values` | Unexpected category | medium |
| Format / pattern | `<col>.format` | Invalid format | medium |
| Length | `<col>.length` | Invalid format | low |
| Numeric range | `<col>.range` | Out of range | medium |
| Date range / future dates | `<col>.date_range` | Out of range | high |
| Composite primary key (single-column keys use `<col>.unique`) | `primary_key` | Duplicate records | critical |
| Exact duplicate rows (always on) | `dataset.duplicate_rows` | Duplicate records | medium |
| Table rules | the rule's `id` | Business rule / Referential integrity / Duplicate records | see above |

Each issue carries a suggested corrective action, for example "Standardise to 'Consumer'
(case/whitespace variant)" for a category variant, or "Create the missing customers record
or correct the reference" for a failed foreign key.

## Batch manifest

```yaml
datasets:
  - {name: customers, path: data/demo/customers.csv, ruleset: rulesets/customers.yaml}
  - {name: products,  path: data/demo/products.csv,  ruleset: rulesets/products.yaml}
  - {name: orders,    path: data/demo/orders.csv,    ruleset: rulesets/orders.yaml}
```

All datasets in a manifest are available to each other as foreign-key references.

## Custom `pattern` limits

A `pattern` is checked when the ruleset loads: it must compile and be at most 500 characters, otherwise the ruleset
is rejected with a clear message (the API answers 422). At run time each value is matched with a 0.5 s limit and
each rule has a total budget of 10 s plus 50 µs per value (so a column of several million values is fine). A pattern that exceeds either (typically one with nested or overlapping repetition
such as `(a|aa)+$`) stops validation with an error that names the pattern, instead of hanging the process.
The built-in `format:` checks are not affected.
