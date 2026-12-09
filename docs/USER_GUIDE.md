# User Guide

This guide is for people who run a comparison without writing code. It explains which files to prepare,
how to run the `kyr` command, and how to read the report.

Know Your Rival runs on your own computer. It reads files you export and writes a report.
It does not connect to any store or website.

## 1. Install

You need Python 3.13 or newer.

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install git+https://github.com/jiajinz/know-your-rival.git
kyr --version
```

## 2. Prepare your files

You can run a comparison with any one of these inputs. Using more gives a fuller report.

**Shopify orders (your store).** In Shopify admin, export your orders for the period as a CSV file.
Keep the file unchanged. Columns are read by name, so do not rename them.
Notes: Shopify sends exports over 50 orders by email. Save the attached CSV.

**Amazon child-item report (your listings).** In Seller Central, download the Business Report
"Detail Page Sales and Traffic By Child Item" as CSV for the same period.
Notes: the report name and column names used by the tool are not yet verified against a real download.
If the tool reports missing columns, the export does not match what the tool expects. The command line does not yet accept a custom column mapping; that is planned.

**Peer observations (competitor figures).** Create a CSV with this header line:

```
entity_type,entity_id,metric,value,unit,currency,period_start,period_end,marketplace,confidence,source_name,null_reason
```

One row per figure. Example rows:

```
competitor_store,peer-a,units_sold,500,count,,2026-03-01,2026-03-31,US,estimated,third_party_tool_export,
competitor_store,peer-a,subtotal_sales,9000.00,currency,USD,2026-03-01,2026-03-31,US,estimated,third_party_tool_export,
competitor_store,peer-a,orders_count,,count,,2026-03-01,2026-03-31,US,estimated,third_party_tool_export,not published by the source
```

Rules:
- Use `confidence` to say how the figure was obtained: `actual` (from the peer's own reports),
  `estimated` (from a third-party model), or `inferred` (derived by you).
- Leave `value` blank only if the figure is unknown, and then fill `null_reason`.
- One file should describe one competitor store. Use separate files for separate competitors.

**Product matches (optional).** A CSV that links your listings to competitor listings:

```
own_listing_id,peer_listing_id,status,method,note
B0DEMO0001,B0PEER0001,confirmed,same ASIN in both reports,
```

`status` is `confirmed` or `candidate`. Only confirmed pairs are compared. Candidates are listed for you to review.

## 3. Run the comparison

```bash
kyr compare \
  --store-id "My Store" \
  --peer-label "Competitor A" \
  --marketplace US \
  --currency USD \
  --start 2026-03-01 \
  --end 2026-03-31 \
  --shopify-orders my_orders.csv \
  --amazon-child-items my_listings.csv \
  --peer-observations competitor_a.csv \
  --matches matches.csv \
  --out report.md
```

Leave out any input you do not have. The command prints the report path and a data-quality line.

Exit codes:
- `0`: the report was written and the data has no errors.
- `1`: the report was written, but some rows have errors. Read the Data quality section.
- `2`: the run did not start. The message says what is wrong, for example a missing column or a file that does not exist.

## 4. Read the report

- **Scope.** Which files were used, the period, and the marketplace. Check these first.
- **Store comparison.** One row per metric. Each value shows its confidence label.
  "Difference" is your value minus the competitor's. "Relative to peer" is that difference as a percentage of the competitor's value.
- **Where the peer is ahead / where we are ahead.** Only metrics where a direction is defined.
- **Follow-up questions.** Things to check. They are not conclusions.
- **Data gaps.** Metrics that could not be compared, with the reason.
- **Listing comparisons.** Only for confirmed matches.
- **Candidate matches.** Pairs you still need to confirm.
- **Data quality.** Errors, warnings, and notes. Fix errors before using the numbers.

Caution: a comparison with a few orders or a few listings says little about the market.
Check the sample size before drawing conclusions.

## 5. Common problems

| Message | What to do |
|---|---|
| `missing required columns` | The file is not the expected export. Check that you downloaded the right report. |
| `file not found` | Check the path. Paths are relative to the folder you run the command from. |
| `invalid_observation_row` | A row in your peer file is malformed. The message gives the line number. |
| `mixed_currency` | The orders in the period use more than one currency. Money metrics are withheld. |
| `non_contiguous_order` | An order number appears in two places in the Shopify file. Export the period again. |
| `multiple_peer_stores` | Your peer file describes more than one competitor. Split it into one file per competitor. |

## 6. Customer reviews (optional)

Export reviews for your store and for each competitor into one CSV with the columns
`owner,review_id,product_id,rating,review_date,title,body,site,confidence,source_name`.
Use `owner` = `own` for your store and the competitor's name for each competitor. Reviewer names are not read,
and email addresses and phone numbers in review text are removed.

To code themes, write a codebook CSV (`codebook_version,theme_code,theme_name,polarity,definition`), then code
the reviews, for example with the `kyr-voc` skill, into a codings CSV. Then run:

```bash
kyr compare ... --reviews reviews.csv --codebook codebook.csv --codings codings.csv --out report.md
```

Themes and rating patterns are shown only when a side has at least 30 reviews. Fewer are labelled anecdotal.
