# Design: Know Your Rival

Status: draft v1 (2026-12-09). Expands the v0 sales-only scope. Milestones M0 to M3 and M3.1 are
implemented. Everything marked **Proposed** needs maintainer review before it is built.

## 1. Purpose

Know Your Rival (知己知彼) is a local-first intelligence workbench for e-commerce teams. It helps a
team answer four questions about itself and one or more named competitors:

1. Where are we strong, and where are they strong?
2. Where do we lose customers, and what do our customers and theirs say about us?
3. What exactly do they do differently in products, price, promotion, website workflow, content,
   brand, and audience?
4. What should we improve first, and how would we check whether a change worked?

The output is an evidence-linked improvement backlog. It is not a list of verdicts.

Target users: brands and small e-commerce companies selling on Shopify and/or Amazon, and the
analysts and agencies who support them. Users must be able to run the tool with only the files and
public information they already have.

## 2. Principles

- **Evidence first.** Every claim in a report cites at least one evidence item. A claim without
  evidence may appear only as a question.
- **Honest labels.** Every value and finding carries a confidence label (section 4.2).
- **Local-first.** The Python core makes no network calls and stores data on the user's machine.
- **Compliance before collection.** Public information is collected only within site terms,
  robots rules, and rate limits. Nothing is bypassed (section 6.3).
- **No irreversible actions.** Audits and collectors never place orders, create accounts with
  personal data, send messages, post content, or submit forms.
- **Judgment is labeled.** Qualitative conclusions are `inferred`, and they say which evidence led to them.
- **Decisions stay with the user.** The tool proposes questions and checks. It does not change prices,
  listings, or campaigns.

## 3. Scope

### 3.1 Dimensions

Each dimension has a "our position / their position / evidence / gap / questions" output.

| ID | Dimension | What is compared | Main sources | Status |
|---|---|---|---|---|
| D1 | Sales and traffic | Revenue, units, orders, AOV, sessions, conversion, buy box | Own exports; third-party estimates for peers | Implemented (M1 to M3) |
| D2 | Products and specifications | Variants, specs, materials, dimensions, claims, images count, descriptions, bundles | Catalog CSV from the user; evidence captures | Proposed (M5) |
| D3 | Pricing and promotions | Price history, discount frequency, coupons, bundles, free-shipping thresholds, promo calendar, price position (premium, parity, value, or price-war signal) | Price snapshots over time; promo logs | Proposed (M6) |
| D4 | Customer voice | Ratings, review themes, praise, complaints, questions, response behavior, on our site and other platforms | Review exports; coded review evidence | Proposed (M7) |
| D5 | Website and workflow | Navigation, search and filters, product page structure, add-to-cart path, checkout steps, account requirement, trust signals, mobile layout | Workflow audits; screenshots; browser traces | Proposed (M8) |
| D6 | Social and content | Channels, posting cadence, formats, engagement, community replies, tone of voice | User captures; platform APIs for own accounts | Proposed (M10) |
| D7 | Brand and style | Visual style, typography and palette, messaging claims, tone, positioning | Evidence captures; coded copy | Proposed (M10) |
| D8 | Target audience | Inferred personas from messaging, reviews, ads, and content | Derived from D4, D6, D7, D9 evidence | Proposed (M10), always `inferred` |
| D9 | Advertising | Ad presence, creative themes, promo messages | Ad library imports; user captures; ad exports | Proposed (M11) |
| D10 | Operations signals | Shipping speed and fees, returns policy, stock status, delivery promises | Policy page captures; listing data | Proposed (M11) |

### 3.2 Out of scope (all milestones)

- Hosting or a multi-tenant service (decision D-011: open-source, local-first).
- Automatic changes to any store, listing, ad, or price.
- Credential storage for third-party accounts.
- Circumventing bot detection, CAPTCHA, paywalls, or access controls.
- Collecting personal data about individuals beyond pseudonymous review text.

## 4. Core concepts

### 4.1 Evidence item

Every captured fact, excerpt, screenshot, or trace is an evidence item.

| Field | Meaning |
|---|---|
| `evidence_id` | Stable identifier, for example `EV-000123` |
| `kind` | `structured_row`, `text_excerpt`, `review`, `screenshot`, `page_snapshot`, `workflow_trace`, `social_post`, `ad_creative`, `policy_text`, `user_note` |
| `subject` | `own` or a peer identifier |
| `site` | Platform or domain, for example `amazon.com`, `example-store.com`, `reddit.com` |
| `url` | Public URL, when there is one |
| `captured_at` | Timestamp with timezone |
| `capture_method` | `export`, `user_entry`, `agent_capture`, `api` |
| `content_sha256` | Hash of the stored artifact, for reproducibility |
| `artifact_path` | Location in the local evidence folder (never inside the repository) |
| `rights_status` | `checked_ok` (terms and robots reviewed), `user_asserted`, or `unknown` |
| `dimensions` | One or more of D1 to D10 |
| `confidence` | `observed`, `actual`, `estimated`, or `inferred` |
| `pii_flag` | True when the artifact contains names, contact details, or other personal data |
| `notes` | Free text from the capturer |

### 4.2 Confidence labels

| Label | Meaning | Example |
|---|---|---|
| `actual` | From the subject's own records | Own Shopify orders |
| `observed` (Proposed, M4) | Captured as-is from a public page or product, with timestamp | Price shown on a product page on a given day |
| `estimated` | A model or third party estimated it | Competitor units from a sales estimator |
| `inferred` | A judgment drawn from evidence | "Peer targets value shoppers" |

Labels are never upgraded. A derived value takes the weakest label of its inputs.

### 4.3 Findings

A finding is a statement the report may show.

| Field | Meaning |
|---|---|
| `finding_id` | Stable identifier |
| `dimension` | D1 to D10 |
| `type` | `strength_own`, `strength_peer`, `gap`, `opportunity`, `risk`, `question` |
| `statement` | One sentence |
| `evidence_ids` | At least one evidence item (required; a question may cite none) |
| `confidence` | The weakest label among the evidence |
| `reviewed_by_user` | Boolean; the maintainer or user has accepted the finding |

Rules:
- A finding without evidence is stored only as a `question`.
- A finding built on an `inferred` judgment is shown with that label.
- A finding is never produced from a single review or a single screenshot if the report claims a pattern.
  Patterns need a stated minimum sample (section 6.4).

### 4.4 Workflow

A workflow is an ordered list of steps to complete one task (for example, "find a product and reach
the payment page, then stop"). Each step records: page or screen, action, number of clicks or
inputs, required fields, account requirement, visible friction, and the evidence item for the step.
Workflows are compared only for the same task definition.

### 4.5 Improvement backlog

The backlog is the main output of the "know yourself" half. Each item has:
- the dimension and the finding it comes from,
- the evidence,
- a suggested check (for example an A/B test, a survey question, or a metric to track),
- an effort and impact estimate written by the user, not by the tool,
- a status: `open`, `testing`, `done`, `dropped`.

## 5. Architecture

Layers, kept separate so each can be tested alone:

1. **Acquisition.** Export adapters (existing), evidence capture (manual or agent-assisted),
   optional API connectors. Each writes evidence items and observations. None of them analyze.
2. **Evidence store.** Local SQLite database plus a local evidence folder. Artifacts are copied in,
   hashed, and made read-only. The folder is outside the repository.
3. **Validation and normalization.** Schema checks, duplicates, unit and currency checks, and evidence
   completeness checks (every finding cites evidence; every evidence item has a hash and a capture method).
4. **Analysis.** Quantitative functions (existing metrics and comparison) and a findings engine that
   checks the evidence rules. The core does not call a language model.
5. **Presentation.** Markdown report by dimension, plus the improvement backlog.

Where judgment happens:
- Language and image understanding (theme coding, UI and brand reading, persona drafts) happens in
  Claude skills. Skills write their results through `kyr` commands, so every judgment is stored with its evidence.
- Browsing (agent-assisted capture and audits) happens in the Claude session through the browser tools
  the user has enabled. The Python core never opens a network connection.

Technology (unchanged): Python 3.13, `src` layout, typed interfaces, `pytest`, `Decimal` for money and rates,
no third-party runtime dependencies in the core.

## 6. Data acquisition

### 6.1 Modes

| Mode | What it is | Status |
|---|---|---|
| 1. Exports | Shopify, Amazon, and peer CSV files | Implemented for orders, child-item report, and peer observations |
| 2. User evidence | Screenshots, pasted text, saved pages, review exports, notes, with metadata | Proposed (M4) |
| 3. Agent-assisted capture | A Claude session visits public pages with browser tools and records structured observations and screenshots | Proposed (M9), gated |
| 4. Official APIs | Own stores and own accounts only (Shopify Admin API, Amazon SP-API, platform business APIs), and third-party APIs within their terms | Proposed (M12) |

### 6.2 What is never collected

- Login-protected content of others, or using anyone's credentials.
- Private messages, personal profiles, contact details.
- Payment data, addresses, or any data entered into forms.

### 6.3 Guardrails for agent-assisted capture and audits (Mode 3)

These rules apply to every skill that uses a browser, including audits on the user's own site.

1. **Allowlist per run.** The user names the domains and pages for the run. Anything outside the list is refused.
2. **Rights check first.** Before the first capture on a domain, read its robots rules and terms of use,
   record the result as `rights_status`, and stop if collection is disallowed or unclear.
3. **No bypass.** On a CAPTCHA, login wall, access block, or bot challenge, stop and ask the user. Do not
   solve, evade, or retry around it.
4. **Rate limits.** Default one page per five seconds per domain, with a cap on pages per run. Both can be lowered, not raised, without a decision record.
5. **Honest identification.** Use the browser tool's normal identity. Do not spoof user agents or rotate IPs.
6. **Stop before irreversible steps.** Audits stop before any purchase, order, account creation with
   personal data, payment, form submission, message, or post. They record the step and stop.
7. **No personal data.** Reviewer names and handles are replaced with pseudonyms. Contact details and
   profile pages are not stored. Screenshots are checked for personal data before they are saved; if
   present, they are blurred or discarded.
8. **File downloads need per-file user approval.**
9. **Logging.** Each run records the domains, the rights check result, the pages visited, the number of
   steps, and the evidence IDs it created.
10. **Own properties.** Audits of the user's own site or staging follow the same rules. Test orders are
    allowed only if the user's own policy allows them, and only on a test mode of their platform.

Reviews and social platforms: use official APIs or user-provided exports where the platform offers them.
Scraping a platform's content is allowed only after the rights check says terms permit it.

### 6.4 Sample sizes

Patterns need a minimum sample, set per dimension and shown in the report:
- Reviews: at least 30 reviews before a theme is reported as a pattern; fewer are shown as anecdotes.
- Workflows: one workflow trace is an observation; a comparison needs the same task on both sides, captured at least twice on different days.
- Pricing position: at least four snapshots over at least two weeks before a price-war signal is shown.

## 7. Comparison and reporting rules

- Quantitative rules from v0 still apply (same period, marketplace, unit, and currency; blocked rows explain why).
- Qualitative comparisons require the same product scope or the same task. Otherwise the report says they are not comparable.
- Every dimension section ends with: our strengths, their strengths, gaps, and questions. Each line cites evidence IDs.
- The report separates four labelled groups: measured (actual/observed), estimated, inferred, and questions.
- Competitor figures from third parties are always shown with their source label.
- Recommendations are phrased as checks to run. The tool does not rank the user's business.

## 8. Surfaces

- **CLI `kyr`.** Existing: `kyr compare`. Proposed: `kyr evidence add | list | validate`, `kyr finding add | list`,
  `kyr report`, `kyr backlog`.
- **Claude skills** (in `skills/`):
  - `know-your-rival`: analysis and interpretation (existing).
  - `kyr-voc`: review coding with a codebook and evidence links (Proposed, M7).
  - `kyr-web-audit`: workflow audits under section 6.3 (Proposed, M8).
  - `kyr-collector`: agent-assisted capture under section 6.3 (Proposed, M9, gated).
- **Documentation.** `docs/USER_GUIDE.md` is updated at each milestone.
- **Later:** a read-only local dashboard (M12).

## 9. Testing and fixtures

- All fixtures are synthetic: invented stores, products, reviewers, and pages.
- No real store data, competitor data, screenshots, reviews, or evidence artifacts are committed.
- Adapter tests use small files that mimic each format.
- Evidence tests: hashes match, read-only artifacts stay unchanged, personal-data flags are respected.
- Findings tests: a finding without evidence is rejected unless typed as a question.
- Guardrail tests (for skills that define them): run logs contain the rights check; a disallowed domain is refused;
  an audit step that would be irreversible stops before it.
- Core-isolation test: the Python core imports no network libraries.

## 10. Milestones

Completed:
- **M0**: design and repository skeleton.
- **M1**: canonical model, strict parsing, validation, Shopify orders adapter, Amazon child-item adapter (committed).
- **M2**: metrics catalog, derived metrics, comparison engine with blocking rules, confirmed-only listing matches, Markdown report (committed).
- **M3**: `kyr compare`, peer observations CSV, product matches CSV, `know-your-rival` skill, user guide (committed).
- **M3.1**: Amazon header candidates and the "column used" note (committed).

Proposed, in order. Milestones M5 to M7 can run in any order after M4. Gates are marked.

- **M4 (done, not committed): Evidence foundation.** Implemented: `observed` label (P-004), SQLite evidence store with read-only content-addressed artifacts outside the repository, findings with evidence rules and weakest-label derivation, `kyr evidence add | list | validate`, `kyr finding add | list | review | report`, and the findings report by dimension. 99 tests in total. Pending: maintainer confirmation of P-004.
  Original scope: Evidence store, `observed` label, `kyr evidence` and `kyr finding` commands,
  evidence and finding rules, report sections per dimension, user-evidence intake format (screenshots, pasted text, review exports).
  *Exit:* tests for hashes, read-only artifacts, and finding rules; sample report with dimension sections; no new external sources.

- **M5 (done, not committed): Products and specifications (D2).** Implemented: long-format catalog CSV reader with strict validation and confidence labels (actual or observed only), attribute-based candidate suggestions (never confirmed, at least two common attributes, score 0.6 or more), specification comparison for confirmed pairs, claim questions, and a D2 report section wired into `kyr compare --catalog`. 117 tests in total.
  Original scope: Catalog CSV adapter for own and peer products (variants, specs, claims),
  attribute-based candidate matching (never auto-confirmed), spec comparison table.
  *Exit:* synthetic catalog fixtures; matching tests; spec table in the report.

- **M6 (done, not committed): Pricing and promotions (D3).** Implemented: price snapshot and promo CSV readers with strict validation; series statistics (median, range, discount shown, promo coverage, cuts and rises); position against confirmed pairs with named thresholds (1.10 premium, 0.90 value); price-war signal only when the sample rule is met on both sides; D3 report section wired into `kyr compare --prices [--promos]`. 139 tests in total.
  Original scope: Price snapshot time series, promo log input, discount frequency,
  price-position rules (premium, parity, value, price-war signal), with the sample rule in section 6.4.
  *Exit:* tests for position rules and insufficient-sample cases; report section.

- **M7 (done, not committed): Customer voice (D4).** Implemented: review reader that never reads reviewer identities and redacts emails and phone numbers; versioned codebook (one version per file); coding reader that refuses unknown reviews, unknown themes, and version mismatches; ratings distribution and theme prevalence with coverage and the 30-review pattern rule; own-versus-peer theme comparison only when both sides qualify; D4 report section with traceable review IDs and short excerpts; `kyr-voc` skill. 162 tests in total.
  Original scope: Review adapters for own and peer exports, `kyr-voc` skill with a codebook and
  evidence links, rating distribution comparison, theme prevalence with sample-size labels.
  *Exit:* codebook versioned; theme outputs trace to review IDs; pseudonymization tests.

- **M8 (done, not committed; live runs pending): Website and workflow audits (D5).** Implemented: run log that enforces Gate A in code (non-own runs need checked rights and an approval reference), step trace with an action vocabulary, refusal of the whole run on any irreversible or personal-data action, step-order checks, same-task comparison with the two-runs-on-different-days rule, D5 report section with evidence IDs, and the `kyr-web-audit` skill. 175 tests in total. No live audit has been run: the own-site domain has not been provided, and no competitor domain may be audited until P-003 and P-005 are approved.
  Original scope: Workflow trace schema, task definitions, `kyr-web-audit` skill that runs
  audits under section 6.3 on the user's own site and on allowlisted pages, screenshot evidence, comparison of the same task.
  *Exit:* guardrail tests; a manual dry run on the user's own staging or public pages with the run log reviewed.
  *Gate A:* maintainer approval of P-003 and P-005 before any peer domain is audited.

- **M9 (partly done, not committed; gate B still closed for third parties): Agent-assisted capture (Mode 3).** Implemented: gatekeeper in the core (allowlist, https only, or http for localhost test hosts, path prefixes, rights-check age, 5-second rate floor, 20-page ceiling, block persistence until the user clears it, captures linked to existing evidence, robots Disallow enforcement, refusal of restricted or unreadable rights reviews), an append-only ledger, the `kyr collect` commands, the `kyr-collector` skill, and a text-only rights review (`kyr rights review`) that reads robots.txt and terms text fetched by the agent. Local mock storefronts (store-a.localhost, rival-b.localhost) are under tests/fixtures/mock_sites and were used for a local dry run: one page captured with evidence, one restricted domain refused, one disallowed path refused. The core still makes no network calls. 213 tests in total.
  Original scope: `kyr-collector` skill with the allowlist, rights check, rate limits, and
  evidence write-back. *Gate B:* P-003 approved and legal review (O-004) complete before the skill is enabled for any peer domain.
  *Exit:* dry run on the user's own site; refusal tests for disallowed domains and blocked pages.

- **M10 (done, not committed): Social, brand, and audience (D6, D7, D8).** Implemented: content reader with no author fields, redaction, counts-only engagement, and strict validation; versioned style, claim, and audience codebook; codings that cite item IDs and refuse unknown items, codes, and versions; cadence, type mix, median engagement, and code shares; a 20-item pattern rule; own-versus-peer style and claim comparison only when both sides qualify; audience segments always labelled inferred and described at segment level; D6, D7, and D8 report sections; `kyr-brand` skill. Captures of competitor content still go through the gate. 234 tests in total.
  Original scope: Content captures and cadence metrics, copy and style coding,
  audience personas drafted from evidence and always labelled `inferred`. *Gate:* same as M9 for any peer content.
  *Exit:* persona outputs show their evidence and sample sizes.

- **M11 (done, not committed): Advertising and operations signals (D9, D10).** Implemented: manual ad import (no pulls from ad libraries) mapped to content items so the D6–D8 codebook and coding rules apply; D9 section with ad counts by platform and format, claim shares with ad IDs, and a note that counts are not spend or reach; policy values for shipping and returns, each with an evidence ID, and a side-by-side table with differences; stock snapshots (yes or no only, unknown rows left out) with out-of-stock share, transitions, and the sample rule; questions for threshold and window differences; `kyr-ops` skill. 248 tests in total.
  Original scope: Ad library manual imports (where terms allow), creative theme coding,
  shipping and returns policy captures, stock-status signals.
  *Exit:* tests for imports; policy captures carry `rights_status`.

- **M12 (done, not committed; limits below): Connectors and dashboard (optional).** Implemented: an offline converter from Shopify Admin REST order JSON to the existing orders CSV layout (`kyr import shopify-json`), a connector for the user's own Shopify store outside the core (`connectors/shopify/fetch_orders.py`) that reads the token from the environment, follows Link-header pagination, stops at 401, 403, or 429 without retrying, and writes raw JSON outside the repository, and a read-only static dashboard (`kyr dashboard`) that opens the database in read-only mode and never creates files. 259 tests in total. Limits: the Shopify REST Admin API is documented as legacy and new public apps must use GraphQL; field names beyond the sample payload and refund semantics were not verified; the connector has only been tested against a local fake store, never a live store; no Amazon SP-API connector was built because its documentation could not be read here. Connector credentials stay with the user.
  Original scope: Official API connectors for users with access to their own stores,
  and a read-only local dashboard.
  *Exit:* connector tests with recorded fixtures; dashboard reads only the local store.

Each milestone ends with a review against this design, updated tests and fixtures, and updated user documentation.

## 11. Proposed decisions (pending maintainer review)

- **P-001 (Proposed):** Expand the scope to ten dimensions (section 3.1). Sales-only v0 remains the first slice.
- **P-002 (Proposed):** Evidence-first architecture. Findings require evidence; questions do not.
- **P-003 (Approved by the user, 2026-12-09):** Allow agent-assisted capture and audits, but only in skills under section 6.3. The Python core stays network-free (D-004 holds). Approval does not by itself open any peer domain: gate B also needs a legal review reference (O-004) for each domain, and the config flag for each run.
  This revises D-005 for skills only. Scrapers inside the core remain excluded.
- **P-004 (Proposed):** Add the `observed` confidence label (M4).
- **P-005 (Approved by the user, 2026-12-09):** Allow audits of the user's own site and staging under the same guardrails. Approval covers the user's own properties only. It does not open any competitor domain, which still needs gate A (P-003 and P-005 as recorded here) and gate B (P-003, a legal review reference, and the config flag).
- **P-006 (Proposed):** Legal and terms review is a gate before any peer collection is enabled (Gate B).
- **P-007 (Proposed):** Renumber milestones as in section 10. The former M4 (dashboard and API adapters) becomes M12.

## 12. Open questions

- **O-001 (closed):** Distribution is open-source and local-first (D-011).
- **O-002 (closed):** License is MIT (LICENSE file in the repository).
- **O-003 (closed):** A public GitHub repository exists at `jiajinz/know-your-rival`.
- **O-004:** Legal and terms review for each peer source before any public release of collectors.
  Includes whether third-party estimate exports may appear in examples (they will not).
- **O-005:** Report language: English only in v1, or Chinese output as well.
- **O-006:** Final name. `know-your-rival` is public; confirm before any wider launch.
- **O-007:** Which dimensions the first real users need first (this sets the order of M5 to M8).
- **O-008:** Which browser runtime the collectors use in practice (Claude's browser tools only, or an additional
  automation library in a later milestone). Not decided; the core stays network-free either way.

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
| Amazon advertising columns | Not verified | Confirm with a real download before the ads milestone (M11) |
| Meta Ad Library CSV | Conflicting. The official tools page (updated Aug 2023) describes no CSV export for commercial ads; a 2024 article mentions an export with a daily limit | Do not rely on CSV; treat as optional (M11) |
| Google Ads Transparency export | No official export found; third-party scrapers only | Not in v1 inputs |
| Rights check: hydroflask.com, yeti.com, stanley1913.com (2026-12-09, read-only, 8 requests) | stanley1913.com: terms prohibit "data mining, robots, or similar data gathering and extraction tools" and copying the site; its robots.txt header prohibits scraping and buy-for-me agents. Not capturable. hydroflask.com and yeti.com: homepage returned HTTP 403, so terms could not be read; robots.txt disallows checkout, search, and account paths. Not checked_ok. Reviews, social platforms, and other storefronts: not checked | Gate B (M9). No domain is currently cleared for capture. A block (403) is treated as a stop, not retried around |
| Amazon developer documentation (sales and traffic report fields) | Two official URLs returned redirects to a host that is not amazon.com; they were not read | Field names remain third-party only |

Sources: [Shopify: exporting orders](https://help.shopify.com/en/manual/orders/export-orders),
[Shopify: analytics fields](https://help.shopify.com/en/manual/reports-and-analytics/shopify-reports/report-types/analytics-fields),
[Meta: Ad Library tools](https://transparency.meta.com/en-us/researchtools/ad-library-tools),
[ShopifyQL products dataset](https://shopify.dev/api/shopifyql/datasets/products-dataset).
Amazon information came from third-party guides and one open-source parser README; no official Amazon header list was found.
