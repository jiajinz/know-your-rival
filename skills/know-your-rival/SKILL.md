---
name: know-your-rival
description: Compare a store with a competitor from exported Shopify, Amazon, and peer CSV files, using the local `kyr` command. Use when the user asks how their store compares with a competitor, wants a gap analysis on sales, pricing, visibility, or reviews, or has exported files to compare. Do not use for live store data or scraping.
---

# Know Your Rival

Runs a local, offline comparison and interprets the Markdown report it writes.
All data stays on the user's machine. The tool makes no network calls.

## Before running

1. Check that `kyr` is installed: run `kyr --version`.
   If not, tell the user to install it from the repository:
   `pip install git+https://github.com/jiajinz/know-your-rival.git`
2. Collect these from the user. Ask for anything missing, and do not guess:
   - store name (`--store-id`) and competitor name (`--peer-label`)
   - marketplace code (`--marketplace`, for example `US`) and currency (`--currency`, for example `USD`)
   - period start and end (`--start`, `--end`, as `YYYY-MM-DD`)
   - at least one input file: Shopify orders CSV, Amazon child-item CSV, or peer observations CSV
   - optionally, a product match CSV

## Run

```bash
kyr compare --store-id "<store>" --peer-label "<peer>" --marketplace US --currency USD \
  --start 2026-03-01 --end 2026-03-31 \
  --shopify-orders <path> --amazon-child-items <path> \
  --peer-observations <path> --matches <path> \
  --out <report.md>
```

Omit any input the user does not have. Exit codes:
- `0`: report written, no data errors.
- `1`: report written, but the data has errors. Read the Data quality section first.
- `2`: the run did not start. Show the error message and ask the user to fix the input.

## Read the report

Summarize it using these rules:

1. **Report data errors before findings.** If the Data quality section lists errors or warnings,
   say so first and explain what they mean for the numbers.
2. **Keep confidence labels.** Every value shows `[actual]`, `[estimated]`, or `[inferred]`.
   Never describe an estimate as an actual figure, and never drop a label when quoting a number.
3. **Explain blocked rows; do not fill them.** A row marked blocked or unknown has a reason in the
   report. Repeat the reason. Do not estimate a missing value or treat an unknown as zero.
4. **Present gaps as questions.** The report's follow-up lines ask what differs. Do not present
   them as verdicts or causes. Suggest checks the user could run.
5. **Respect the scope.** Compare only what the report compared. Listings are compared only through
   confirmed matches. Candidate matches are not compared.
6. **Flag unverified inputs.** If the report says Amazon headers are unverified, say so once where
   you discuss Amazon figures.
7. **Do not invent peer numbers.** If the user asks for a competitor figure that is not in the
   report, say it is not available from the files provided.

## Helping the user build the peer file

The peer observations CSV has these columns, in this order:
`entity_type, entity_id, metric, value, unit, currency, period_start, period_end, marketplace, confidence, source_name, null_reason`

- `entity_type`: `competitor_store` for store-level figures, `listing` for listing-level figures.
- `unit`: `count`, `currency`, `percent`, or `rank`.
- `confidence`: `actual`, `estimated`, or `inferred`. Use the label the source actually supports.
- A blank `value` needs a `null_reason` that says why.

See `docs/USER_GUIDE.md` in the repository for the full guide.
