---
name: kyr-collector
description: Capture public pages for Know Your Rival under a configured allowlist, rights check, rate limit, and block rule, with each capture stored as evidence. Use only when the user has configured domains and the gates below are satisfied. Do not use for scraping at scale, for logged-in content, for bypassing blocks, or for any domain that the gates have not approved.
---

# kyr-collector: gated page capture

This skill fetches pages for evidence. Every fetch is preceded by `kyr collect check`, and the
core refuses anything that does not pass. The core makes no network calls; the browser tool does.

## Gate B: check before any run

Do not start a run on a domain whose owner is not `own` unless all of these are true:

1. The maintainer has approved P-003 (agent-assisted capture) and the config sets `p003_approved = true`.
2. A legal and terms review for that domain is done (O-004), and the config has its `legal_review_ref`.
3. The user has named the domain and pages for this run.

If any of these is missing, stop and say which one. Do not enable a domain to get past a refusal.

## Setup

- The config is a TOML file kept on the user's machine, outside the repository. Example:

```toml
p003_approved = false

[[domains]]
domain = "example-store.com"
owner = "own"
enabled = true
allowed_paths = ["/products/", "/collections/"]
rights_check = "checked_ok"          # set only after you have read robots.txt and the terms
rights_checked_at = "2026-12-09T10:00:00+00:00"
approval_ref = "user confirmed on 2026-12-09"
min_interval_seconds = 5             # the floor is 5; a larger value is allowed
max_pages_per_run = 10               # the ceiling is 20
```

- Automated rights review, before the first page: fetch the domain's `robots.txt` and its terms page with your
  tools (one request each, read only), save the text to files, then run
  `kyr rights review --domain <domain> --robots robots.txt --terms terms.txt --product-prefix /products/`.
  The command reads the text and writes a record. It never sets permission. A result of `restricted` or
  `unreadable` stops capture on that domain, and so does a `robots.txt` Disallow that covers a path you want.
  A result of `no_restriction_found` is still not permission: a person must review the terms (O-004).
  If the terms page or robots.txt returns an access block, do not retry around it. Record it and stop.
- Set `rights_check = "checked_ok"` in the config only after that human review.
- Rights checks expire after 7 days. Check again when the core refuses for that reason.

## Each run

1. `kyr collect start-run --run-id <id>`
2. For each page you want:
   a. `kyr collect check --config <config> --run-id <id> --url <url>` (the gate also reads the rights record and robots rules).
      Exit code 0 means allowed. Exit code 1 means refused: read the reason, and do not fetch.
   b. If allowed, fetch the page with the browser tool at the rate in the config. Read it only.
   c. Check the page for personal data (names, contact details, account pages). If it has any, do not store
      it; record the page as captured with no evidence and say why.
   d. Store the capture: `kyr evidence add --kind page_snapshot --subject <owner> --site <domain> --captured-at <ISO time> --capture-method agent_capture --rights-status checked_ok --dimensions D5 --confidence observed --file <path>`
   e. `kyr collect record --run-id <id> --url <url> --status captured --evidence EV-xxxxxx`
   f. If the page shows a CAPTCHA, a login wall, an access block, or a bot challenge, do not try again or work
      around it. Run `kyr collect record --run-id <id> --url <url> --status blocked --reason "<what was shown>"`
      and stop. Tell the user, and wait for their decision. Only the user can run `kyr collect clear-block`.

## Never

- Solve, evade, or retry past a CAPTCHA, login wall, access block, or bot challenge.
- Log in to any account, or use anyone's credentials.
- Enter any text into a form, click purchase, sign up, post, message, or download a file.
- Fetch a URL that `kyr collect check` refused, or fetch faster than the configured rate.
- Rotate IP addresses or change the user agent.
- Store personal data. Reviewer names, contact details, and account pages are out of scope.

## Reporting back

- Say how many pages were checked, captured, blocked, and refused, and give the refusal reasons.
- Give the evidence IDs for captured pages, so the user can review them.
- If a block happened, say which domain, which page, and what was shown. Then wait.
