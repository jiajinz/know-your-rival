# Know Your Rival (知己知彼)

An open, local-first toolkit that helps e-commerce companies compare their own
Shopify and Amazon performance against competitors: sales, pricing, visibility,
reviews, and advertising.

Users bring their own data exports. The toolkit does not require access to any
store's back office and does not collect or send data anywhere.

## Status

**Milestones 1 to 9 are partly implemented and tested on synthetic data:** the data model, import adapters,
metrics, comparison rules, a Markdown report, the `kyr compare` command, a Claude skill, and an evidence
store with findings that must cite evidence (`kyr evidence`, `kyr finding`), and product
specification comparison (`kyr compare --catalog`), pricing and promotion analysis (`kyr compare --prices --promos`), and customer-review themes with a
versioned codebook (`kyr compare --reviews --codebook --codings`), and website workflow audits with
guardrails (`kyr compare --workflow-tasks --run-log --workflow-steps`, skill `kyr-web-audit`), and a gatekeeper for agent-assisted capture (`kyr collect`, skill `kyr-collector`). The capture
gate is closed for non-own domains until the design decision P-003 is approved and a legal review is recorded.
Header names for the Amazon report are unverified.
See [docs/DESIGN.md](docs/DESIGN.md) for the design map, scope, and open questions.

## Quick start

```bash
pip install git+https://github.com/jiajinz/know-your-rival.git
kyr compare --help
```

See [docs/USER_GUIDE.md](docs/USER_GUIDE.md) for the step-by-step guide.

## Development

```bash
python3.13 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

## Planned surfaces

- A Python package with a CLI (`kyr`) for importing, validating, comparing, and reporting.
- A Claude skill that runs the analysis conversationally on top of those outputs.
- Optional, later: a read-only local dashboard.

## Principles

- Every number carries its source and a confidence label: `actual`, `estimated`, or `inferred`.
- Shared product names are candidate matches until confirmed.
- Comparisons require the same period, marketplace, currency, and category.
- Competitor sales figures are third-party estimates and are always labeled as such.

## License

Released under the [MIT License](LICENSE).
