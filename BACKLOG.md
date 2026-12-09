# Backlog

Features that are planned but not built. Last checked against `main` at `ddf5fa5` on 2026-12-09.
When a feature ships, delete its entry.

## Planned, not started

1. **Prompt tests.** A small saved set of emails and statements with expected results, run by
   `make eval`, to catch a bad edit made on the Prompts page. Today the only check is that each
   prompt loads.
2. **Push alerts.** The Needs attention list shows only inside the app. Send the same items by
   email or webhook. Gmail access is read-only by design, so this needs a separate channel.
3. **Capital improvements register.** An expense is either deducted or not; a new roof or HVAC
   unit cannot be marked as an improvement that is depreciated over years. Add a table of
   improvements (date, cost, description) and a section in the tax report, so the CPA has the
   basis additions and the records exist when the property is sold.
4. **Mileage log.** Trips to the property are deductible only with a log of date, miles and
   purpose. Add a chat card to record a trip and a mileage line (Auto and travel) in the tax
   report. The IRS rate changes each year, so it must be a setting per tax year.
5. **Gmail per account** (step 4 of the multi-account plan; steps 1-3 shipped in `6797337`,
   `d645aa3` and `35856c4`). Today the env file's `GMAIL_TOKEN` is account 1's mailbox only, so
   other accounts import no email.
   - Each account's owner connects one or more mailboxes. Tokens go in `gmail_connections`,
     encrypted with a new `RENTAL_ENCRYPTION_KEY`; a one-time command moves the env file's token.
   - Sync runs per mailbox: `last_successful_sync_start` and the processed message ids per
     `gmail_connection_id`.
   - Sender rules move from `config/email_sources.toml` to `accounts.email_rules`, edited on the
     Settings page.
   - The property list sent to Claude includes the current tenants' names.
   - Drop the last keys that are unique across all accounts: `reference_documents.path`,
     `source_message_id` on rent, expenses and mortgage, and the `email_ingest_log` key.
   - Google: `gmail.readonly` is a restricted scope. In "Testing", tokens expire after 7 days;
     "In production" without review shows an "unverified app" warning (100-user cap).
6. **Claude key and budgets per account** (step 5 of the multi-account plan).
   - Each account uses the platform `ANTHROPIC_API_KEY`, or its own key, stored encrypted.
   - `claude_usage` records input, output and cache tokens, the user and the key source.
   - A monthly budget per account on the platform key: refuse a Claude call over budget with a
     clear message, and pass the remaining amount as `max_budget_usd`. The Dashboard meter reads
     the account's budget instead of `RENTAL_CLAUDE_MONTHLY_BUDGET`.
   - Langfuse traces tagged with the account and user.
   - Drop `CLAUDE_CODE_OAUTH_TOKEN`: other people's usage shouldn't run on a personal
     subscription.
## Offered, not decided

- **Connector for Claude chat or Duet.** An MCP server that exposes the jobs as tools, so they can
  be started from outside the app. A remote connector must be reachable over HTTPS and needs its
  own sign-in.
- **Lease extension with the LLC as landlord.** Only worth doing once the LLC holds the deed.

## Small fixes

- **Evening-only test failure.** `test_sync_inserts_then_dedupes` in `tests/test_email_sync_db.py`
  compares against the local date, so it fails when the UTC date is a day ahead.
- **Missing Renewal link.** The shortcut row under the chat box in
  `src/rental_agent/web/templates/chat.html` has no Renewal link.

## Decided against

A tenant portal and rent collection: too much for one property. (Multi-user access was here
until the owner chose accounts and members on 2026-12-09.)
