---
name: kyr-ops
description: Prepare advertising and operations inputs for Know Your Rival: imported ad records, shipping and returns policy values with evidence, and stock snapshots. Use when the user wants to compare ads, delivery and returns policies, or stock patterns with a competitor. Do not use to pull ads automatically, to read ad accounts, or to capture competitor pages outside the capture gate.
---

# kyr-ops: advertising and operations inputs

Each input here comes from something a person saw, or from an export the user is allowed to use. Each value
carries an evidence ID or a source name, so every number can be traced.

## Ads (D9)

- Ads are imported by hand. Read a public ad library page yourself, or take an export the user has the right to
  use. Do not call ad-library APIs or scrape ad library pages. Before you import anything, check the library's
  terms of use, and tell the user what you found.
- One row per ad, with the columns the tool expects: `owner,ad_id,platform,first_seen,last_seen,format,creative_text,source_name`.
  `first_seen` and `last_seen` are the dates the ad was seen. Keep them honest. Do not extend them.
- Remove any personal data from `creative_text` before you import it, such as names and contact details.
- Code the claims and tones in ads with the same codebook rules as `kyr-brand`. Each coding cites the ad ID.
- Report ad counts as what was seen. Never describe them as spend, reach, or budget.

## Policies (D10)

- Record each shipping and returns value as it is stated on the page: one row per field, with the value,
  currency where money is involved, and an evidence ID for the capture.
- For a competitor, the page must come through the capture gate (`kyr-collector`) first.
- If a policy is not stated, record it as a text value such as `not stated`, with the evidence ID that shows it.
  Do not leave the cell blank, and do not guess a number.
- Fields the tool knows: `standard_shipping_fee`, `free_shipping_threshold`, `delivery_days_min`,
  `delivery_days_max`, `returns_window_days`, `returns_fee`, `returns_policy_text`, `shipping_policy_text`.

## Stock (D10)

- Record `yes` or `no` per product and observation time, with an evidence ID.
- If stock is unclear (for example, a page shows "few left" without a clear state), leave that row out and
  say so. Do not record `yes` or `no` by guessing.
- Stock patterns need at least four snapshots spanning fourteen days on that side.

## Then run the comparison

```bash
kyr compare --store-id "<store>" --peer-label "<peer>" --marketplace US --currency USD \
  --start 2026-12-01 --end 2026-12-31 \
  --ads ads.csv --ads-codebook codebook.csv --ads-codings ad_codings.csv \
  --policies policies.csv --stock stock.csv --out report.md
```

## Reporting back

- Say how many ads, policy values, and stock snapshots were imported, and how many rows were refused and why.
- Say which evidence IDs back each policy value.
- Present differences as questions to check, not as conclusions about the business.
