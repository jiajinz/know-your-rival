---
name: kyr-voc
description: Code customer reviews against a versioned theme codebook for Know Your Rival, so that review themes, sentiment, and ratings can be compared between a store and its competitors. Use when the user has review exports for their own store or competitors and wants themes or pain points, or wants to prepare review codings for `kyr compare --codings`. Do not use for scraping reviews from websites or for identifying reviewers.
---

# kyr-voc: review coding

Turns review text into theme codings that `kyr` can check and report. Every coding cites a review ID,
and every coding is a judgment, so the tool stores it as `inferred`.

## Before coding

1. Get the reviews file (`reviews.csv`) and the codebook (`codebook.csv`) from the user. Check the
   codebook has one version (`codebook_version`). If the user has no codebook, create one only with the
   user's agreement, and keep it short: 5 to 15 themes, each with a definition.
2. Read the reviews file only for: `owner`, `review_id`, `rating`, `body`, and `title`.
   Do not read or repeat any reviewer name or handle, even if the column is present.
3. If review text contains an email address or phone number, do not repeat it in your output.

## Coding rules

- Assign only theme codes that exist in the codebook. Never invent a new code in a coding file.
  If something does not fit, record it as a note for the user, so the codebook can change in a new version.
- A review can have one or several themes. A review with no fitting theme stays uncoded, and the report
  shows it as uncoded. Do not force a theme onto it.
- `sentiment` is `positive`, `negative`, or `neutral`, judged on that theme only.
- Do not infer the reviewer's age, gender, income, or any other personal attribute. Target-audience
  work belongs to a later milestone, and it is labelled `inferred` there.
- Keep a sample check: re-read 10 percent of codings at random, and report any you would change.

## Output

Write `codings.csv` with these columns, one row per review and theme:

```
owner,review_id,theme_code,sentiment,codebook_version,coder
own,R0001,leakproof,positive,v1,claude-skill
```

- `codebook_version` must equal the codebook's version exactly.
- `coder` is `claude-skill` unless the user names a person.

Then run:

```bash
kyr compare --store-id "<store>" --peer-label "<peer>" --marketplace US --currency USD \
  --start 2026-03-01 --end 2026-03-31 \
  --reviews reviews.csv --codebook codebook.csv --codings codings.csv --out report.md
```

## Reporting back

- Say how many reviews were coded and what share of the total that is. The report shows coverage too.
- Say how many codings the tool refused, and why, before presenting any theme.
- Quote review excerpts only as the tool shows them, with their review IDs.
- Themes below the pattern threshold (30 reviews on that side) are anecdotes. Say so.
- Present complaints and praise as things to check, not as conclusions about the product.
