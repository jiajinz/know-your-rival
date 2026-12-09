---
name: kyr-web-audit
description: Audit website workflows (for example, finding a product and reaching checkout) on the user's own site, or on a competitor site once approved, and record each step so that Know Your Rival can compare the flows. Use when the user wants to compare how their site and a competitor's site handle the same task, or to find friction in a flow. Stops before any irreversible action. Do not use to buy, sign up, post, message, submit forms, or collect personal data.
---

# kyr-web-audit: workflow audits

Records what a visitor would see and do, step by step, for one task on one domain.
Audits describe flows. They never complete them.

## Gate A: check this before the first run

- **Your own site or a staging copy:** allowed with the user's confirmation of the domain.
- **Any competitor domain:** do not start. Stop and ask the user whether the maintainer has approved
  the agent-assisted capture decision (P-003) and the own-site and staging decision (P-005), and whether
  the legal and terms review for this domain (O-004) is done. Ask for the approval reference, and record
  it. Do not assume approval from earlier messages.

## Guardrails (all runs)

1. **Allowlist.** Use only the domains and pages the user names for this run. Anything else is out of scope.
2. **Rights check first.** Read the domain's `robots.txt` and its terms of use before the first page.
   Record the result as `checked_ok` only if collection is allowed. Record `unknown` if unclear, and stop.
3. **Rate limit.** One page per five seconds per domain, with a cap on pages per run that the user agrees to.
4. **No bypass.** If you meet a CAPTCHA, a login wall, a block, or a bot challenge, stop the run, record the
   step outcome as `blocked`, and ask the user. Do not solve, evade, or retry around it.
5. **Stop before irreversible steps.** Never click purchase, place order, submit payment, create an account,
   submit a form, send a message, post content, or download a file (ask per file). When the flow reaches
   one of these, record `view_checkout` or the equivalent, set the outcome to `stopped_before_irreversible`,
   and stop.
6. **No personal data.** Do not enter any name, email, phone number, address, or payment detail, including
   test values. Do not sign in with anyone's credentials.
7. **Identity.** Use the browser tool's normal identity. Do not spoof user agents or rotate IPs.

## Recording a run

Add a row to the run log (`run_log.csv`):

```
run_id,owner,domain,task_id,observed_on,rights_check,approval_ref,stop_reason
```

- `owner` is `own` for the user's own site, or the competitor's name.
- `rights_check` is `checked_ok`, `user_asserted`, or `unknown`. For a competitor it must be `checked_ok`.
- `approval_ref` is the user's reference for the approval. Leave it empty only for `own`.

Add one row per step to the step trace (`steps.csv`), in order from 1 with no gaps:

```
run_id,owner,step_no,page,action,clicks,inputs_requested,account_required,friction,evidence_id,outcome
```

- `action` is one of: `navigate`, `search`, `filter`, `open_product`, `select_option`, `add_to_cart`,
  `view_cart`, `view_checkout`, `observe`, `stop`.
- `account_required` is `yes`, `no`, or `unknown`, as shown on that step.
- `friction` describes what made the step harder, in one sentence, without speculation about intent.
- `evidence_id` links to a screenshot or page snapshot stored with
  `kyr evidence add --kind screenshot|page_snapshot --subject <owner> --site <domain> --captured-at <ISO time> --capture-method agent_capture --rights-status <status> --dimensions D5 --confidence observed --file <path>`.
  Before storing a screenshot, check it for personal data. If there is any, do not store it; cite the step
  without evidence and say why.
- `outcome` is `completed`, `blocked`, `stopped_before_irreversible`, or `error`.

## Then run the comparison

```bash
kyr compare --store-id "<store>" --peer-label "<peer>" --marketplace US --currency USD \
  --start 2026-03-01 --end 2026-03-31 \
  --workflow-tasks tasks.csv --run-log run_log.csv --workflow-steps steps.csv --out report.md
```

A comparison needs at least two informative runs on different days on each side.

## Reporting back

- List the runs you made, the domains, and the outcome of each, including any blocked or refused steps.
- Say which steps were refused by the guardrails and why.
- Present friction as things to check, not as findings about the business. Give the evidence IDs.
- If a comparison is not available, say which side needs more runs and on which days.
