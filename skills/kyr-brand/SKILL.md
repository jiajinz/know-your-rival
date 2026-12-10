---
name: kyr-brand
description: Code a store's content (posts, captions, product copy, video titles) against a versioned style, claim, and audience codebook for Know Your Rival, so that tone, claims, and the groups the content addresses can be compared with a competitor. Use when the user has content exports, or captured pages, and wants to compare brand style, claims, or target audience. Do not use to identify people, to read account or follower data, or to capture competitor content outside the capture gate.
---

# kyr-brand: style, claims, and audience coding

Turns content text into codings that `kyr` can check and report. Every coding cites an item ID, and every
coding is a judgment, so it is stored as `inferred`. Audience segments describe what the content addresses.
They are never profiles of people.

## Before coding

1. Get the content file (`content.csv`), with one row per item and these columns:
   `owner,item_id,channel,posted_at,content_type,text,engagement,confidence,source_name`.
   Do not add author, account, or follower columns. If the export has them, drop them before you start.
2. Get the codebook (`codebook.csv`) with one version and these columns:
   `codebook_version,code_id,code_name,category,definition`, where category is `style`, `claim`, or `audience`.
   If the user has none, propose a short one (5 to 15 codes) and wait for agreement before coding.
3. Where the content is a competitor's, check first that it came through the capture gate (`kyr-collector`),
   or is the user's own export. Do not capture competitor content any other way.

## Coding rules

- Use only codes in the codebook. Do not invent codes in the coding file. If something does not fit, note it
  for the user so that a new codebook version can be made.
- A style code says how the item sounds. A claim code says what the item promises or asserts. An audience
  code says which group the item addresses, judged from the text alone.
- Audience codes describe content. Never infer an individual's age, health, income, location, or any other
  personal attribute, and never name or describe a real person in an audience code.
- Leave an item uncoded if nothing fits. Do not force a code.
- Re-read 10 percent of your codings at random, and report any you would change.

## Output

Write `codings.csv` with these columns, one row per item and code:

```
owner,item_id,code_id,codebook_version,coder
own,OWN-001,playful,v1,claude-brand-skill
```

Then run:

```bash
kyr compare --store-id "<store>" --peer-label "<peer>" --marketplace US --currency USD \
  --start 2026-12-01 --end 2026-12-31 \
  --content content.csv --content-codebook codebook.csv --content-codings codings.csv --out report.md
```

## Reporting back

- Say how many items were coded and what share of the total that is. The report shows coverage too.
- Say how many codings the tool refused, and why, before presenting any segment or style result.
- Label every audience segment as inferred, and say how many items support it.
- Themes below 20 items on a side are anecdotes. Say so.
- Present claims and tone as things to check, not as conclusions about the business.
