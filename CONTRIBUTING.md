# Contributing to Automated Data Quality Platform

Thanks for looking. Contributions from anywhere are welcome: bug reports, documentation fixes, tests and features.

## Before you start
- For anything bigger than a small fix, open an issue first so we can agree on the approach.
- Issues labelled [good first issue](https://github.com/dineshbolla9/automated-data-quality-platform/labels/good%20first%20issue) are a good place to begin.
- Never commit secrets, real personal data or large data files. Use the synthetic or sample data.

## Set up
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt -r requirements-service.txt -e .
```

## Check your change
```bash
ruff check .
ruff format --check .
pytest
```
CI runs the same checks on every pull request.

Web service tests need PostgreSQL (`docker compose --profile service up -d db`) and are skipped with a message otherwise.

## Pull requests
- Branch from `main`, keep each pull request to one change, and describe how you tested it.
- Add or update tests when behaviour changes, and update the docs when usage changes.
- Say what does not work yet. An honest limitation is better than an unverified claim.

By contributing you agree that your work is released under this repository's [MIT licence](LICENSE) and that you follow the
[code of conduct](CODE_OF_CONDUCT.md). This is a one-maintainer project, so reviews may take a few days.
