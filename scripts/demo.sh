#!/usr/bin/env bash
# Reproducible command-line demonstration of the platform, using only synthetic data.
# Usage (from the repository root, with the package installed): bash scripts/demo.sh
# Writes to ./data/demo and ./reports, which are git-ignored. Nothing leaves this machine.
set -euo pipefail

step() { printf '\n\033[1m== %s\033[0m\n' "$1"; }

step "1. Generate synthetic datasets with injected, recorded defects"
dqp demo

step "2. Profile a dataset and draft a ruleset from it"
mkdir -p drafts
dqp profile data/demo/customers.csv --suggest drafts/customers.yaml | head -20

step "3. Validate with the YAML ruleset; write the Excel exception report and a cleaned copy"
dqp validate data/demo/customers.csv --ruleset rulesets/customers.yaml --clean

step "4. Quality gate: --fail-on-error exits with code 2 when the dataset fails"
set +e
dqp validate data/demo/orders.csv --ruleset rulesets/orders.yaml \
  --ref customers=data/demo/customers.csv --ref products=data/demo/products.csv --fail-on-error
code=$?
set -e
echo "exit code: $code (2 means the quality gate failed, as intended for this demo data)"

step "5. Run every dataset in the manifest as one batch"
dqp batch rulesets/demo_manifest.yaml --clean

step "6. Quality history across runs"
dqp history --dataset customers | head -8

step "Done. Excel reports are under reports/<dataset>/<timestamp>_<run_id>/report.xlsx"
