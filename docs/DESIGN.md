# Design: Know Your Rival

Status: draft v0 (2026-12-09). Design only; nothing is implemented.

## 1. Purpose

Help an e-commerce team answer: "How do we compare with our competitors on sales,
price, visibility, reviews, and advertising, and what should we look at next?"

Target users: brands and small e-commerce companies selling on Shopify and/or
Amazon, and the analysts who support them. The tool must work for any user,
including users with no API access to their own store.

## 2. Scope

In scope (v1):
- Platforms: Shopify and Amazon (marketplace-level, one country per run).
- Own-store analysis from user-supplied exports.
- Competitor analysis from user-supplied exports and snapshots.
- Side-by-side comparison, gap analysis, and a report.

Out of scope (v1):
- Live API connections to stores (may be added later as optional adapters).
- Scraping as part of the core. Any scraper would be a separate, user-run adapter
  with its own terms-of-service review.
- Hosting or multi-tenant service. Excluded by decision D-011: distribution is open-source and local-first.
- Forecasting, pricing optimization, and automatic actions on any platform.

## 3. Data sources (what users upload)

Own store, Shopify:
- Orders export (CSV, verified in section 13): order-level rows with line-item rows underneath.
  Order fields are blank on line-item rows, so the parser must carry order fields forward.
  Key columns: `Name` (order number), `Created at`, `Currency`, `Subtotal`, `Total`,
  `Discount Amount`, `Refunded Amount`, `Financial Status`, `Lineitem quantity`,
  `Lineitem name`, `Lineitem price`, `Lineitem SKU`, `Id`.
  There is no product ID or variant ID column. `Lineitem SKU` is the product key for own-store data.
  Limits: up to 50 orders (or the current page) download directly; larger or date-based exports are emailed.
  Format: UTF-8 CSV.
- Products export (CSV, not yet verified): SKU, title, cost per unit (optional, enables margin).
  If Shopify does not provide cost in an export, cost comes from a user-supplied cost table.
- Analytics export (CSV, metric names verified; export path not yet verified): store-level
  "Sessions", "Conversion rate", "Net sales", "Gross sales", "Orders", "Average order value",
  "Gross profit", "Gross margin". Product-level conversion rate is not verified (see section 13).
- Ad spend exports (CSV, not yet verified): Meta, Google, and others, by day and campaign.

Own store, Amazon:
- Detail Page Sales and Traffic By Child Item (CSV, not yet verified against a real download):
  third-party guides list the headers Sessions, Session Percentage, Page Views,
  Featured Offer (Buy Box) Percentage, Units Ordered, Unit Session Percentage,
  Ordered Product Sales, Total Order Items. The sources disagree, and no official header list was found.
  Percentages may be exported as strings with a `%` sign, and money with a currency symbol.
  The adapter must map headers through a config file rather than hardcode them.
- Advertising reports (CSV, column names not verified): spend, sales, ACoS, by campaign and ASIN.
  Verified formulas: ACoS = cost / sales; ROAS = sales / cost. The attribution window
  (for example 7-day or 14-day) must be fixed and recorded with every figure.
- Inventory report (optional, not verified).

Competitors:
- Listing snapshots (CSV) that the user creates or exports from a tool they already use:
  price, title, rating, review count, rank, stock status, observation date.
- Third-party sales estimates (CSV) from tools such as Jungle Scout or Helium 10,
  labeled `estimated` with the tool name as the source.
- Ad library data: no official CSV export was verified for Meta Ad Library or Google Ads
  Transparency Center for commercial ads. Treated as optional and source-dependent (see section 13).

Reference data (user-supplied):
- FX rate table for currency conversion (one rate per date and currency pair).
- Product match table: candidate or confirmed links between own and competitor products.

## 4. Canonical model (draft)

Every stored value is an observation:

| Field | Meaning |
|---|---|
| `entity_type` | `own_store`, `competitor_store`, or `listing` |
| `entity_id` | Internal ID, linked to platform and external ID |
| `metric` | Name from the metrics catalog (section 5) |
| `value` | `Decimal` (money and rates never use float) |
| `unit` | `currency`, `count`, `percent`, or `rank` |
| `currency` | ISO 4217 code when `unit` is `currency` |
| `period_start`, `period_end` | Observation window (point-in-time snapshots use the same date) |
| `marketplace` | Country or site code, for example `US` |
| `confidence` | `actual`, `estimated`, or `inferred` |
| `source_file`, `source_rows` | Provenance: the uploaded file and the physical line numbers used (header is line 1) |
| `source_name` | For example `shopify_orders_export`, `jungle_scout_csv` |
| `null_reason` | Required when `value` is unknown (null); must be empty otherwise |
| `issues` | Problems found while reading (errors, warnings, info). Nothing is dropped silently |

Product matching is a separate table:
`own_listing_id`, `competitor_listing_id`, `match_status` (`candidate` | `confirmed`),
`match_method`, `match_note`. A shared title or ASIN produces only a `candidate`.

Unknowns stay unknown: missing values are stored as null with a reason, never as zero.

## 5. Metrics catalog (v0 draft)

Own store (actual, when source provides it):
- Revenue (net of discounts and refunds), units, orders, average order value
- Refund rate, gross margin (only when cost data is supplied)
- Sessions, conversion rate (store level; product-level conversion not verified, see section 13)
- Ad spend, ad-attributed sales, ROAS / ACoS (attribution window recorded)
- Buy Box share (Amazon), inventory days of cover (if inventory is supplied)

Competitor:
- Observed price, price range, discount frequency (share of snapshots with a discount)
- Rating, review count, review velocity (requires at least two snapshots)
- Rank (BSR or keyword rank), stock status
- Estimated units and revenue (estimated, from third-party tools only)
- Active ad count: optional and source-dependent; not in the v1 core (see section 13)
- Assortment size (count of listings per store)

## 6. Comparison rules

- Compare only within the same marketplace, period window, currency, and category.
- Convert currencies only through the FX table, with the rate date recorded.
- Never compare `estimated` with `actual` without showing both labels side by side.
- Gap calculations use the own-store value as the base and show absolute and relative differences.
- Review velocity and discount frequency need multiple snapshots; otherwise they are marked unavailable.
- Matched pairs use confirmed matches only for conclusions; candidates appear in a separate section for review.

## 7. Outputs

- Comparison report (Markdown first; HTML later): summary, metric tables with confidence labels,
  "where we lead / trail", competitors' moves we do not make, and data gaps.
- Each finding lists its source files and rows.
- Recommendations are framed as follow-up questions to check, not as decisions.
- Review flags are requests for follow-up, not conclusions.

## 8. Architecture

Layers, kept separate so each can be tested alone:

1. Adapters: one per export format. Convert files to canonical observations. No business logic.
2. Validation: schema checks, duplicate and conflict detection, unit and currency checks. Produces a validation report.
3. Storage: local SQLite file, created by the user. Raw uploads are kept read-only and hashed.
4. Analysis: metrics and comparison functions. Pure functions over observations.
5. Presentation: report templates, and the Claude skill that reads the outputs.

Technology (proposed):
- Python 3.13, `src` layout, typed interfaces, `pytest`.
- Money and rates in `decimal.Decimal`.
- Local-first: no network calls in the core.
- Claude skill as a thin wrapper that calls the CLI and explains the results.

## 9. Surfaces

- CLI `kyr`: `kyr ingest`, `kyr validate`, `kyr compare`, `kyr report`.
- Claude skill: asks for the data folder, runs the CLI, interprets the report, and asks follow-up questions.
- Later: read-only local dashboard.

## 10. Testing and fixtures

- All fixtures are synthetic, with invented store and product names.
- No real store data, competitor data, or raw exports are committed.
- Adapter tests use small sample files that mimic each export format.
- Analysis tests check unit handling, currency conversion, unknown-value handling, and comparison rules.

## 11. Milestones

- M0 (done): design and repository skeleton.
- M1 (done, not committed): canonical model, strict parsing, validation, one Shopify adapter, one Amazon adapter (header mapping, unverified defaults), synthetic fixtures, 43 tests.
- M2 (done, not committed): metrics catalog with direction, derived average order value and refund rate, comparison engine with blocking rules, confirmed-only listing matches, Markdown report. 57 tests in total.
- M3 (done, not committed): `kyr compare` command, canonical peer observations CSV, product match CSV, Claude skill in `skills/know-your-rival/`, and `docs/USER_GUIDE.md`. 71 tests in total.
- M4: optional dashboard, optional API adapters.

Each milestone ends with a review of the work against this design.

## 12. Open questions

- License: Apache-2.0 or MIT. Not yet chosen.
- Public GitHub remote: not created yet.
- Legal review of competitor data sources before any public release, including whether
  third-party estimate exports may be redistributed as examples (they will not be).
- Report language: English only in v1, or Chinese output as well.
- Final name: `know-your-rival` is a working name. A complete name-availability check is needed before public release.
- Ad library scope: whether v1 drops ad-library inputs entirely, or keeps them as manual imports.

## 13. Verification log (2026-12-09)

Checked against public sources. "Verified" means read on an official help page.
Anything else needs a real file download before the adapter is built.

| Item | Status | Design impact |
|---|---|---|
| Shopify orders export columns | Verified (Shopify Help Center, "Exporting orders") | Line-item rows, SKU as product key, no product ID |
| Shopify export delivery | Verified: up to 50 orders download, larger exports are emailed | Adapter must accept files delivered by email |
| Shopify analytics metric names | Verified (Shopify analytics fields page, top-30 table) | Store-level conversion and sales metrics available |
| Shopify product-level conversion | Not verified. Secondary sources say it is not a native report; ShopifyQL products dataset may include view-to-purchase fields on higher plans | v1 reports conversion at store level only |
| Amazon by-child-item columns | Not confirmed against an Amazon download. Third-party evidence agrees on a " - Total" naming style (SellerSpace label list; dxrn/sr2db README file-format list, which also gives the full ordered header list including B2B columns). Spelling differs between sources (for example "Sessions Percentage - Total" vs "Session Percentage - Total"). No official Amazon CSV sample was found | Adapter accepts several candidate headers per field, prefers " - Total", and reports which header was used. Confirm with one real download |
| Amazon advertising columns | Not verified | Confirm with a real download before M1 |
| Meta Ad Library CSV | Conflicting. The official tools page (updated Aug 2023) describes no CSV export for commercial ads; a 2024 article mentions an export with a daily limit | Do not rely on CSV; treat as optional |
| Google Ads Transparency export | No official export found; third-party scrapers only | Not in v1 inputs |

Sources: [Shopify: exporting orders](https://help.shopify.com/en/manual/orders/export-orders),
[Shopify: analytics fields](https://help.shopify.com/en/manual/reports-and-analytics/shopify-reports/report-types/analytics-fields),
[Meta: Ad Library tools](https://transparency.meta.com/en-us/researchtools/ad-library-tools),
[ShopifyQL products dataset](https://shopify.dev/api/shopifyql/datasets/products-dataset).
Amazon information came from third-party guides and one open-source parser README; no official Amazon header list was found. The Amazon developer documentation URLs returned redirects to a host that is not amazon.com, so they were not read.
