# Rental Agent: setup

A private web app that helps run a small rental-property LLC:

- **Chat** (home page): ask questions, attach receipts to record expenses, import bank or card
  statements to record rent and expenses, import new leases and LLC documents, import the
  year-end Form 1098, property tax statement and insurance declaration, set a property's
  facts, ask about your leases or local rental rules, and start jobs. Every change waits for
  you to click a confirm card.
- **Dashboard**: a **Needs attention** list at the top: rent that is missing or short in
  the last three months, the lease renewal deadline, a security deposit to return after a
  move-out, the property-tax protest deadline, a reminder that is coming due, rows waiting
  for review, and a failed email sync. The chat home page shows how many items there are.
- **Reminders**: bills and filings that come back on a date, such as the insurance renewal,
  HOA dues, property tax and the LLC's Texas franchise filing. Give each one a due date, how
  often it repeats (once, monthly, quarterly, twice a year, yearly) and its days of warning
  (30 unless you change it). It joins Needs attention that many days ahead and stays until
  you click **Done**, which moves it to its next date. You enter the dates; the page pays
  and files nothing.
- **Mortgage**: the lender's "payment received" emails, one row per payment. From the first
  payment recorded, the Dashboard reminds you from the 6th when a month has none. Which email
  counts is the `[mortgage]` section of `config/email_sources.toml`.
- **Review**: all email-derived rent, expense and mortgage proposals require explicit approval
  here before writing to the ledger. Check the source email and actual payment evidence, edit
  the proposed values if necessary, then approve or reject. Model confidence and sender
  addresses never authorize a payment. Previously flagged ledger rows can still be corrected.
  Rent and Expenses have an **Edit** link on every row. A removed row is left out of totals
  and reports and can be restored; nothing is deleted.
- **Renewal**: the yearly lease extension in three steps, with a button for the next one:
  research the rent, generate the extension, then import the signed copy in the chat. The
  renewal opens 90 days before the term ends. Rent research then starts by itself, once.
  A generated extension is recorded as *awaiting signature*, and the Dashboard reminder stays
  until its signed copy is imported.
- **Leases**: at the bottom, **Move-out and security deposit**. Record the day the tenants
  move out and their forwarding address, list what you keep from the deposit (or attach
  photos and repair invoices in the chat and ask it to draft the lines), write the itemized
  letter as a PDF, then record the day you sent it. The date at the top is the last day to
  send it: 30 days after the move-out. A recorded move-out stops that lease's renewal and
  rent reminders. The app sends nothing and moves no money.
- **Property tax**: the yearly protest for a property in Collin County. The date that
  matters now is at the top, then three steps (prepare the evidence, file the protest, go to
  the hearing) and every date of the tax year, with the last days to act in bold. Record the
  day you filed and the hearing date there; the hearing date gives the exact day to upload
  your evidence. The Dashboard reminder runs from the district's notice (about April 15)
  until you record the filing or the deadline passes. The page files nothing.
- **Jobs**: `sync-email` imports rent, expense and mortgage-payment emails from Gmail (automatically once a
  day), `research-rent` recommends next year's rent from comparable listings
  (automatically when a renewal opens), `generate-lease` writes the yearly lease extension
  as one PDF (the filled-in extension form followed by the original lease), `tax-report`
  builds the year-end Schedule E summary (with a depreciation estimate on its Review sheet
  when the property's purchase date and cost basis are set), and `tax-protest` prepares a
  Collin County property-tax protest: what to file, the dates, and evidence from the
  district's own values for similar homes, recent sales and the saved rent research. It
  writes a report for you and, when the evidence supports a lower value, an evidence packet
  (PDF) to upload for the hearing.
- **Memory**: each account's standing rules for every chat and job, on the Memory page.
- **Accounts and members**: each landlord's data is a separate account, kept apart by the
  database itself. An account's owners add people on its **Members** page as owner, editor
  (changes everything but the members) or viewer (looks, changes nothing).

It runs in Docker on your Mac, reached through a Cloudflare Tunnel with Cloudflare Access as
the sign-in. Data lives in Supabase (Postgres),
and Claude does the reading, research and extraction.

## Contents

1. [What you need](#1-what-you-need)
2. [Start the app](#2-start-the-app)
3. [Supabase (database)](#3-supabase-database)
4. [Anthropic / Claude credentials](#4-anthropic--claude-credentials)
5. [Gmail](#5-gmail)
6. [Add your LLC, property and leases](#6-add-your-llc-property-and-leases)
7. [Using it for your own business](#7-using-it-for-your-own-business)
8. [Where things are stored](#8-where-things-are-stored)
9. [Troubleshooting](#9-troubleshooting)

---

## 1. What you need

- A Mac with [Docker Desktop](https://www.docker.com/products/docker-desktop/) running.
- [`uv`](https://docs.astral.sh/uv/) (used once by `make init-env`): `brew install uv`.
- A domain on a [Cloudflare](https://dash.cloudflare.com) account, for the tunnel and
  Cloudflare Access (free Zero Trust plan).
- Accounts: [Supabase](https://supabase.com) (free plan is fine),
  [Google Cloud](https://console.cloud.google.com) (free), and either an
  [Anthropic API key](https://console.anthropic.com) or a Claude subscription with
  [Claude Code](https://docs.claude.com/en/docs/claude-code) installed.

## 2. Start the app

The app has no login of its own. **Cloudflare Access** signs people in, and a
**Cloudflare Tunnel** is the only way to reach the app, from your Mac or your phone. The app
publishes no port. It refuses any request that doesn't carry Access's signed token, so
nothing reaches it without going through Cloudflare. You need a domain on your Cloudflare
account; everything below is in the Cloudflare dashboard under **Zero Trust** (the free plan
covers up to 50 users).

### 2.1 Create the env file

From the project folder:

```bash
make init-env
```

This runs once. It creates the **env file**, `~/.config/rental-agent/rental.env`, which holds
every secret the app needs:

| In the env file | What it is |
|---|---|
| `CLOUDFLARE_TUNNEL_TOKEN`, `RENTAL_PUBLIC_URL`, `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD` | The tunnel and Access settings. You copy them in (section 2.2). Required. |
| `RENTAL_SECRET_KEY` | A random value that signs the app's session cookie (messages, Gmail sign-in). Generated for you. |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Optional: the keys the app sends its traces with. You copy them in (section [Traces](#traces)). |
| `RENTAL_DB_URL` | The database login. You add it by hand (section 3.5); the app needs it to know who signs in. |
| `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN`, `GMAIL_CLIENT_CONFIG`, `GMAIL_TOKEN` | What you save later on the **Settings** page (sections 4 and 5). Until Gmail connects per account, `GMAIL_TOKEN` is account 1's mailbox. |

- **Plain text.** The file is not encrypted. Anyone who can read it has your database, your
  Claude key and your tunnel. It is readable by your Mac user only, and it is outside the
  project folder, so it can't be committed to git. Keep it out of shared or synced folders.
- **One file, wherever you start from.** It is not in a Docker volume, so removing volumes or
  starting the app from another copy of the project never loses your settings.
- **Editing it.** The Settings page saves into it. You can also edit it by hand: one
  `NAME='value'` per line, in single quotes (a value can't hold a single quote), then run
  `make up`.
- **Back it up.** It is not in the app's own backup. Your Mac's backup (Time Machine) covers it.

### 2.2 Set up the tunnel and Access

1. **Create the tunnel.** Under **Networks > Tunnels**, create a tunnel of type
   **Cloudflared** and name it `rental-agent`. The next page shows an install command that
   ends in a long token starting with `eyJ`. Copy only the token. It lets anyone run your
   tunnel, so treat it like a password.
2. **Add the hostname.** On the tunnel's **Public Hostname** tab, add a hostname:
   - **Subdomain** and **Domain**: the name you want, for example `rental` on `example.com`.
   - **Service**: type `HTTPS`, URL `rental-agent:8080`.
   - Under **Additional application settings > TLS**, turn on **No TLS Verify**. The app's
     certificate is self-signed; this hop stays inside Docker on your Mac.
3. **Decide who gets in.** Under **Access > Applications**, add a **Self-hosted**
   application for the same hostname. Give it one policy with action **Allow** and the rule
   **Include > Emails >** your email address (add more emails later for other people).
   Leave everything else off; with no other policy, everyone else is refused. Access sends
   each person a one-time code by email, unless you add an identity provider such as Google.
4. **Copy the two Access values.** Open the application's **Overview** tab and copy the
   **Application Audience (AUD) Tag**. Your **team domain**, `<team>.cloudflareaccess.com`,
   is shown in the Zero Trust **Settings** (team name and domain); it is also the address of
   the page where Cloudflare asks for your email.
5. **Fill in the env file.** Its top has four commented lines. Fill them in and remove the
   `# ` in front of each, so they read:

   ```
   CLOUDFLARE_TUNNEL_TOKEN='eyJ...'
   RENTAL_PUBLIC_URL='https://rental.example.com'
   CF_ACCESS_TEAM_DOMAIN='<team>.cloudflareaccess.com'
   CF_ACCESS_AUD='<the AUD tag>'
   ```

   `make up` refuses to start until all four are set.

### 2.3 Start it

```bash
make up
```

Open your hostname, for example `https://rental.example.com`, on your Mac or your phone.
Cloudflare asks for your email and sends a code. The first time, the app then answers
"Can't check your access": it needs the database (section 3) to know who you are. From a
browser that is not signed in to Access, check that you get Cloudflare's page, not the app.
**Sign out** in the sidebar ends the Access sign-in.

Other commands: `make down` (stop), `make logs` (follow logs), and
`docker logs rental-agent-cloudflared` for the tunnel (it shows as **Healthy** in the
dashboard). Run `make up` again after pulling new code or editing the env file.

**Who can sign in** takes two locks. The Access application's policy decides who reaches the
app at all; then the app lets in only an email that is a member of an account (section 3.6),
and shows it only that account's data. To let someone in, add their email to the policy and
to an account's Members page; to lock someone out, remove it from either. The app checks the
signature, issuer, expiry and audience of the token on every request, so a token for another
Access application, or one sent without going through Cloudflare, is refused.

**Coming from the old email + password login?** Delete the `RENTAL_UI_USERNAME`,
`RENTAL_UI_PASSWORD` and `COMPOSE_PROFILES` lines from the env file; nothing reads them now.
`https://localhost:8080` no longer answers; use your hostname instead.

**HTTPS inside Docker.** The app still serves HTTPS with a self-signed certificate, for the
hop from the tunnel container. The first `make up` creates it in
`~/.config/rental-agent/tls/`, next to the env file. It is valid for 825 days; to make a new
one, delete the two files in that folder and run `make up`.

The rest of the setup happens on the **Settings** page, which only the platform admin
(section 3.6) can open.

## 3. Supabase (database)

### 3.1 Create the project

1. Sign in at <https://supabase.com/dashboard> and click **New project**.
2. Pick a name, a strong database password (save it in your password manager), and the region
   closest to you (for Texas, a US region).

### 3.2 Create the tables

1. In the project, open **SQL Editor** and click **New query**.
2. Paste the whole contents of [`supabase/schema.sql`](supabase/schema.sql) and click **Run**.

This is the only SQL file you need. It creates every table, a restricted database role called
`rental_agent` (it can read, add and update rows, but never delete), and row-level security so
Supabase's public API keys see nothing. It's safe to run again: it skips anything that already
exists. After pulling a newer version of this repo, run it again.

### 3.3 Give the app its own login

In the SQL Editor, run this with a new, strong password (not your project password):

```sql
alter role rental_agent with login password 'CHOOSE-A-STRONG-PASSWORD';
```

### 3.4 Build the connection URL

1. Click **Connect** at the top of the project page.
2. Under **Session pooler**, copy the connection string. It looks like
   `postgresql://postgres.abcdefghijklmnop:[YOUR-PASSWORD]@aws-0-us-east-1.pooler.supabase.com:5432/postgres`.
3. Change it to log in as the app's role. Replace the user `postgres` with `rental_agent`,
   **keeping the `.project-ref` part**, and put in the password from step 3.3:

   ```text
   postgresql://rental_agent.abcdefghijklmnop:CHOOSE-A-STRONG-PASSWORD@aws-0-us-east-1.pooler.supabase.com:5432/postgres
   ```

   If the password contains special characters such as `@ : / ? #`, URL-encode them
   (for example `@` → `%40`), or pick a password made of letters and digits only.

Use the **Session pooler**, not the "Direct connection". The direct address only works over
IPv6, which Docker on a Mac usually can't reach.

### 3.5 Save it in the env file

The app needs the database to check who is signing in, so this one goes in the env file by hand
(the Settings page can change it later). Add this line to `~/.config/rental-agent/rental.env`,
with the URL from step 3.4 in single quotes, then run `make up`:

```text
RENTAL_DB_URL='postgresql://rental_agent.abcdefghijklmnop:...@aws-0-us-east-1.pooler.supabase.com:5432/postgres'
```

### 3.6 Make yourself the owner

Each landlord's data is an **account**. Create yours, with your email as Cloudflare Access signs
you in (`make setup` first, if you haven't):

```bash
make create-account NAME="My rentals" OWNER=you@example.com ADMIN=1
```

`ADMIN=1` also makes you the **platform admin**: the only one who sees the Settings and Prompts
pages, since their keys and instructions are shared by every account. The command prints the
account's id (1 for the first). Reload the app: you are in.

- **More people in your account:** on the **Members** page (owners only), add their email as
  owner, editor or viewer, and add the email to the Access policy (section 2.2). Or run
  `make add-member EMAIL=pat@example.com ROLE=viewer ACCOUNT=1`.
- **Another landlord:** `make create-account NAME="Smith rentals" OWNER=smith@example.com`, then
  add their email to the Access policy. They see an empty account and nothing of yours. Someone
  in several accounts picks one at the bottom of the sidebar.
- **A demo account:** `make create-account NAME="Demo rentals" OWNER=you@example.com`, then
  `make seed-demo ACCOUNT=<its id>`. It adds a made-up house, LLC, tenants, lease and the
  payments since, dated from today. It refuses an account that already has a property.
- **Commands** that work on an account's data take `ACCOUNT=<id>` (default 1), for example
  `make tax-report ACCOUNT=2`.

### 3.7 Upgrading an install from before accounts

Run these once, in this order, after pulling the code:

1. Run [`supabase/schema.sql`](supabase/schema.sql) in the SQL Editor (section 3.2). Your
   existing rows move into a new account 1, "My rentals".
2. Make yourself its owner and the platform admin:

   ```bash
   make add-member EMAIL=you@example.com ROLE=owner ADMIN=1
   ```

3. Move your files into account 1's folders: `artifacts/` and `reference/` into
   `artifacts/account-1/` and `reference/account-1/`, and `memory/memory.md` into the account's
   memory. Nothing is overwritten, and running it again does nothing:

   ```bash
   make move-to-accounts
   ```

4. Run `make up`. Then delete the `memory/` folder; nothing reads it now.

### 3.8 Good to know

- **Pausing:** free Supabase projects pause after about a week without activity. The app pings
  the database once a day while it's running, so keep it running (Docker Desktop open), or
  open the Supabase dashboard now and then. A paused project can be restored from the dashboard.
- **Backups:** Supabase backs up paid projects only. The app makes its own backup once a day;
  see [Backup and restore](#backup-and-restore).
- **Asking Claude about your data:** the same project works with the Supabase connector in
  Claude chat or Duet, if you want to ask questions there too.

## 4. Anthropic / Claude credentials

The app uses Claude for the chat, reading documents, rent and expense emails, and rent
research. Set **one** of these on the **Settings** page.

**Option A: Anthropic API key** (pay as you go)

1. Go to <https://console.anthropic.com> → **Settings → API Keys** → **Create Key**.
2. Add a payment method and, ideally, a monthly spend limit (**Settings → Limits**).
3. **Settings → Anthropic API key**: paste the key (starts with `sk-ant-`) and **Save**.

**Option B: Claude subscription token** (uses your Claude plan)

1. On your Mac, with Claude Code installed, run:

   ```bash
   claude setup-token
   ```

2. Sign in when the browser opens, then copy the token it prints.
3. **Settings → Claude Code OAuth token**: paste it and **Save**.

If both are set, the API key is used. Pick a model per chat in the chat's model menu:
Opus 5.5 is the most capable, and Haiku 5.5 is the fastest and cheapest. The defaults are in
[`config/models.toml`](config/models.toml): `chat` is the model a new chat starts on (Sonnet
5.5) and `jobs` is the model every job uses (Opus 5.5). Edit the file on your Mac; no restart
is needed. The Jobs page shows what each run's Claude calls cost.

## 5. Gmail

The app reads rent and expense emails with **read-only** access. It can't send, delete
or change mail.

### 5.1 Create a Google Cloud project and turn on the Gmail API

1. Open <https://console.cloud.google.com>, click the project picker → **New project**, and
   name it (for example "Rental Agent").
2. Go to **APIs & Services → Library**, search for **Gmail API**, and click **Enable**.

### 5.2 Set up the consent screen

1. Go to **APIs & Services → OAuth consent screen** (on newer consoles: **Google Auth
   Platform → Branding / Audience / Data access**).
2. User type **External**. Fill in the app name and your email.
3. Under **Data access** (scopes), add `https://www.googleapis.com/auth/gmail.readonly`.
4. Under **Audience**, add the Gmail address the rent and expense emails go to as a
   **test user**.

**Publishing status matters.** While the app is in **Testing**, Google expires the Gmail
sign-in after 7 days, so the automatic sync (daily) would stop. After it works once,
go to **Audience** and click **Publish app**. You don't need Google's verification for your own
account. When you sign in you'll see a "Google hasn't verified this app" screen; click
**Advanced → Go to Rental Agent (unsafe)** to continue (it's your own app). If you'd rather
stay in Testing, click **Reconnect Gmail** in Settings once a week.

### 5.3 Create the OAuth client

1. Go to **APIs & Services → Credentials → Create credentials → OAuth client ID**.
2. Application type: **Web application**.
3. Under **Authorized redirect URIs**, add exactly:

   ```text
   https://<your hostname>/oauth/gmail/callback
   ```

   That is `RENTAL_PUBLIC_URL` from section 2.2 followed by `/oauth/gmail/callback`. The
   Settings page shows the address the app sends; it must match this one exactly.

4. Click **Create**, then **Download JSON**.

### 5.4 Connect in the app

1. **Settings → Gmail OAuth client (JSON)**: paste the whole downloaded file and **Save**.
2. In the **Gmail** box, click **Connect Gmail**, sign in with the Gmail account from step 5.2,
   and allow read-only access. You're sent back to Settings with "Gmail connected".

### 5.5 Tell it which emails to read

Edit [`config/email_sources.toml`](config/email_sources.toml) on your Mac with your bank's
rent-alert sender and the vendors that email you receipts. The file is read at the start of
every sync, so no restart is needed. Run **sync-email** from **Jobs** with **Dry run**
checked first, and compare the result with your bank statement. On a normal run,
transactions are staged in **Review** until an owner or editor approves them. Rejected
messages are not imported on later syncs. Pending proposals never affect financial totals.
For existing installations, reapply `supabase/schema.sql` before deploying this version.
Already-imported historical entries remain unchanged; reconcile them separately.

For mail that needs a tighter match, add your own section, such as `[hoa]`, with `senders`
and `subject_all`. It matches only an email from one of those senders whose subject has
every listed phrase.

The **Dashboard** checklist should now show three green ticks: Database URL, Claude
credentials and Gmail connected.

## 6. Add your LLC, property and leases

The jobs need your property, tenants and current lease. You don't type them in: the
**import-document** skill reads your documents and fills the database.

1. Open the chat and attach your LLC's **certificate of formation** with the message
   "import this". Claude shows a card with what it found (name, filing number, members,
   managers, registered agent). Check it and click **Save**. Repeat for the **operating
   agreement** and the **EIN letter**.
2. Attach your current **lease** (and any **extension**) the same way. The card shows the
   property, landlords, tenants, term, rent and deposit. Saving adds the property, links it
   to your LLC, adds the tenants and the lease term, and stores the document's text so the
   chat can answer questions about it later.
3. A lease doesn't state the property's type and size, which rent research and the tax
   protest need. Tell the chat, for example "8705 Empire Blvd is a townhouse with 3 beds, 2.5
   baths and 1,950 sq ft". Claude shows a card with the facts; change anything that is wrong
   and click **Save facts**. For a depreciation estimate in the tax report, also give the
   purchase date and the cost basis of the building, without the land. The **Leases** page
   lists what is saved.

4. Open **Memory** and add your standing rules (for example, which vendors are personal).
5. To fill in past rent and expenses, attach a bank, card or Zelle/Venmo statement export
   (CSV, PDF, OFX or QFX) and say "save the rent and expenses". The **import-statement**
   skill lists the rental transactions in a table; untick anything you don't want and click
   **Save ticked rows**. Rows already recorded (imported before, or the same amount recorded
   by the email sync within 3 days) start unticked, and importing an overlapping statement
   never adds a row twice. Mortgage payments are left out: only the interest is deductible,
   and it comes from your lender's Form 1098 (next step).
6. At year end, attach your lender's **Form 1098**, the county's **property tax statement**
   or receipt, and the **insurance declaration**, each with the message "import this". The
   card lists the expense lines it found (the year's mortgage interest, the tax paid, the
   premium) with a tick box each. **Save** records the ticked lines with the document as the
   receipt and stores its text. A line starts unticked when the same amount is already
   recorded within a year of its date, so money a statement import already saved isn't
   counted twice.

Import LLC documents before leases, so each property is linked to its LLC. Re-importing a
document updates its records instead of duplicating them. The same steps work for a second
property or a second LLC.

**From Claude Code:** in this folder, with the app running, ask Claude Code to import a
document. It follows the same skill
([`agent-plugin/skills/import-document/SKILL.md`](agent-plugin/skills/import-document/SKILL.md)),
previews the result with `make import-document FILE=... DATA=... ACCOUNT=1`, and saves only
after you confirm.

**Optional: load a folder of documents at once.** Put your documents in your account's
folder, `reference/account-1/` (for example `reference/account-1/leases/` and
`reference/account-1/llc/`), run `make reference-sql ACCOUNT=1`, then paste the generated
`reference/account-1/supabase-documents.sql` into the SQL Editor. This stores only the
documents' text for questions; it does not create LLC, property or lease records. For a
scanned PDF with no text, put a transcription next to it as a `.md` file with the same name.
`reference/tenant-screening/` is never included, and private numbers are masked (see
[Private numbers are masked on your Mac](#private-numbers-are-masked-on-your-mac)).

## 7. Using it for your own business

The app works for any small rental LLC, but a few defaults are set for the original owner's
property in Plano, Texas. Check them before relying on the output:

| Default | Where | Change it if |
|---|---|---|
| Renewal notice: 45 days before the lease ends | `NOTICE_DAYS` in [`src/rental_agent/jobs/lease.py`](src/rental_agent/jobs/lease.py) | Your lease's notice clause says otherwise |
| Rent counts as missing from the 12th of its month | `RENT_CHECK_DAY` in [`src/rental_agent/attention.py`](src/rental_agent/attention.py) | Rent isn't due on the 1st |
| A renewal opens 45 days before the notice date: the reminder starts and rent research runs once (one Claude research run) | `RENEWAL_LEAD_DAYS` in [`src/rental_agent/renewal.py`](src/rental_agent/renewal.py) | You want more or less time to renew |
| Lease extension form | [`templates/lease_extension_template.pdf`](templates/lease_extension_template.pdf); where each value is printed: `FIELDS` in [`src/rental_agent/jobs/lease.py`](src/rental_agent/jobs/lease.py) | You're outside Texas or want different wording (have a lawyer review it) |
| Time zone `America/Chicago` (scheduler's "today") | `TZ` in [`docker-compose.yml`](docker-compose.yml) | You're in another time zone |
| Taxes on Schedule E (single-member LLC) | `tax-report` job | Your LLC files a partnership return (Form 1065); ask your CPA |
| Property-tax protest: Collin County's forms, dates and open data | `tax-protest` job: [`src/rental_agent/jobs/tax_protest.py`](src/rental_agent/jobs/tax_protest.py) and [`src/rental_agent/collin_cad.py`](src/rental_agent/collin_cad.py) | Your property is in another county; the job refuses other counties |
| Security deposit: refund and itemized list due 30 days after move-out (Texas Property Code 92.103); the letter cites section 92.104 for Texas properties | `DEADLINE_DAYS` and `letter_blocks` in [`src/rental_agent/move_out.py`](src/rental_agent/move_out.py) | You're outside Texas: check your state's deadline and have a lawyer review the letter |
| Senders to read in Gmail | [`config/email_sources.toml`](config/email_sources.toml) | Always: set your bank and vendors |
| Default models for jobs and the chat | [`config/models.toml`](config/models.toml) | You want lower cost (Sonnet or Haiku for jobs) or a different chat default |
| Agent instructions | [`prompts/agent-prompts.md`](prompts/agent-prompts.md) | You want the assistant to behave differently |

Restart with `make up` after changing code, templates or prompts.

## 8. Where things are stored

| What | Where |
|---|---|
| LLCs, properties, rent, expenses, leases, research, document text, chats, job runs, each account's memory | Supabase, every row tagged with its account |
| Accounts, their members and roles | Supabase (`accounts`, `users`, `memberships`) |
| `artifacts/account-<id>/` (reports, leases, tax files, receipts, chat uploads, backups) | Folder on your Mac, one per account |
| A trace of every Claude call (see [Traces](#traces)) | Langfuse, a separate stack on your Mac with its own data folder |
| `reference/account-<id>/` (your documents; read-only to the app) | Folder on your Mac, one per account |
| `config/` (`email_sources.toml`, `models.toml`) | Folder on your Mac |
| Every secret: database URL, Claude key, Gmail connection, Langfuse API keys, Cloudflare Tunnel token and Access settings | `~/.config/rental-agent/rental.env` on your Mac, in plain text |
| Who can sign in | The Cloudflare Access application's policy (section 2.2), and the account's Members page (section 3.6) |
| Chat session files (safe to lose) | `~/.config/rental-agent/data/account-<id>/` on your Mac |
| Docker volumes | None. Removing the containers or Docker's volumes loses nothing. |
| HTTPS certificate and its private key | `~/.config/rental-agent/tls/` on your Mac |

`artifacts/`, `reference/` and `data/` are excluded from git and from the Docker image.

### Private numbers are masked on your Mac

Before a file, a chat message or an email goes to Claude, the app replaces these numbers with
a tag. This happens on your Mac, inside the app's container.

| Masked | What Claude sees |
|---|---|
| Social Security and taxpayer numbers (SSN, ITIN) | `[SSN]` |
| Bank account and loan numbers | `[ACCOUNT ending 6789]` (the last four digits stay) |
| Card numbers | `[CARD ending 1111]` |
| Bank routing numbers | `[ROUTING NUMBER]` |
| Driver's licence, passport and ID card numbers | `[ID NUMBER]` |
| Dates of birth | `[DATE OF BIRTH]` |

**Not masked, on purpose:** names, addresses, EINs, phone numbers, amounts and other dates.
The imports need them.

What happens to a file you attach in the chat:

1. It is saved under `artifacts/` as before. The file itself is never sent to Claude.
2. The app reads its text. A PDF with typed text is read exactly. A scan or a photo is read
   by OCR (RapidOCR, on the CPU).
3. The private numbers in that text are replaced (Microsoft Presidio, rules only). No model
   decides anything, so the same text always gives the same result.
4. The masked text is saved next to the file as `<name>.masked.txt`, and only that text is
   sent. Under the attachment, the chat shows a **Sent as masked text** link that opens it,
   with a count of what was masked.
5. If the file cannot be read (a PDF with a password, a photo with no readable text), nothing
   from it is sent. Claude is told so, and asks you for a clearer copy.

The same masking runs on what you type in the chat, on the emails that the email sync reads
(subject, body and the text of PDF attachments), on the document text stored for questions,
and on the records that the chat reads from your database.

**Check a document yourself:** `make mask FILE=path/to/1099.pdf` prints exactly the text that
Claude would be sent. Do this with one real document of each kind before you rely on the
masking.

Limits:

- A number is found by its shape (`536-90-4399`, a card number) or by a label right before
  it or on a line above it ("Account number", "SSN", "Routing"). The rules can miss a number
  that has neither, that is split across two lines, that OCR misread, or that is written in
  words.
- OCR reads less exactly than Claude did when it was sent the picture. It can join two words
  or misread a digit. Check the amounts on the confirm card against the original. Handwriting
  is not read, so it is not sent.
- Web pages that Claude fetches for research are not filtered.
- An upload still passes through the Cloudflare Tunnel on its way to your Mac.
- Claude Code (section 6, "From Claude Code") reads files itself. The import skill tells it
  to run `make mask` and read the masked copy. That is an instruction, not a block.
- Chats, stored documents and traces from before this change hold what was sent then.

Good to know:

- The OCR models are part of the Docker image. `make up` fetches them once when it builds
  the image (from modelscope.cn; each file is checked against the hash in the RapidOCR
  package). The running app downloads nothing to read a file.
- ONNX Runtime, the library that runs the OCR models, sends usage events to Microsoft unless
  it is told not to. The app turns this off (`ORT_DISABLE_TELEMETRY=1`, set in the
  `Dockerfile` and in `src/rental_agent/local_text.py`).

**One time, after you upgrade to this version:** delete the chat's old session files. They
hold the PDFs and pictures that earlier chats sent, and a chat that you continue sends them
again. The files are safe to lose: the chat falls back to its saved text history.

```
rm -r ~/.config/rental-agent/data/account-*/claude ~/.config/rental-agent/data/claude
```

(The second folder is from before accounts. It is no longer used and may not be there.)

### Traces

The app sends a trace of every Claude call to [Langfuse](https://langfuse.com). Langfuse is
not part of this repo: it runs as its own stack on this Mac, in `~/claude/langfuse-stack`,
and other projects can send their traces to it too. Its `README.md` has the details.

Set it up once:

1. In `~/claude/langfuse-stack`, run `make init-env` (it asks for a login email and password)
   and then `make up`.
2. Open `~/.config/langfuse-stack/langfuse.env`. Copy the values of
   `LANGFUSE_INIT_PROJECT_PUBLIC_KEY` and `LANGFUSE_INIT_PROJECT_SECRET_KEY` into
   `~/.config/rental-agent/rental.env`, as two new lines:

   ```
   LANGFUSE_PUBLIC_KEY='pk-lf-...'
   LANGFUSE_SECRET_KEY='sk-lf-...'
   ```

3. Run `make up` here.

Open **http://localhost:3000**, sign in with the Langfuse login, and choose the `rental-agent`
project.

| You see | What it holds |
|---|---|
| `job <name>` | One job run: its parameters, summary and result. The run's number on the Jobs page is in its metadata |
| `chat turn` | One message you sent in the chat and the reply. **Sessions** shows a whole chat together |
| `email <id>` | One email of an email sync: the Gmail fetch and the Claude call that read it |
| `gmail search`, `gmail get message`, `gmail get attachment` | Each Gmail call: the search text, and what came back |
| `ClaudeAgentSDK.query` | One Claude call: prompt, reply, model, tokens and cost |
| Under a Claude call | Each tool Claude used (your records, WebSearch, WebFetch, research subagents), with its input and output |

- **Where:** Langfuse keeps everything in `~/claude/langfuse-stack/data` on your Mac. Nothing
  is sent anywhere else, and Langfuse's own usage statistics are turned off.
- **Private data:** the traces hold full prompts and replies: lease text, tenant names, email
  bodies. They are not encrypted, like `artifacts/`.
- **Login:** the Langfuse page is open to this Mac only (not your network, not the Cloudflare
  Tunnel). Its login is separate from the web UI's: changing one does not change the other.
  Change the Langfuse password on the Langfuse page.
- **Cost:** Langfuse works out the cost from its own price list, so it can differ a little
  from the Dashboard's cost card, which uses the amount Claude reports.
- **When Langfuse is stopped:** the app works as usual. The traces of that time are lost.
- **Not in the backup:** the daily backup does not hold the traces.
- **Turn it off:** remove `LANGFUSE_HOST` from `docker-compose.yml`.
- **From the command line:** `make` jobs that run on your Mac are traced only when you set
  `LANGFUSE_HOST=http://localhost:3000` (see `.env.example`). The keys are read from the env
  file.
- **Traces from before the switch to Langfuse:** they are in `traces/phoenix.db`, the file of
  the trace viewer used before (Arize Phoenix). The app no longer reads or backs up that file.
  Delete the `traces/` folder when you no longer need them.

### Backup and restore

Once a day, while the app is running, the scheduler backs up each account to
`artifacts/account-<id>/backups/rental-backup-YYYY-MM-DD.zip`. Run one now with
`make backup ACCOUNT=1` or from the Jobs page. Each zip is a full copy of one account and
restores by itself:

| In the zip | What |
|---|---|
| `db/<table>.csv` | The account's rows of every database table (its memory included), all read at the same moment. Of `accounts`, `users` and `memberships`, only the account and its members. |
| `artifacts/` | The account's reports, leases, receipts and chat uploads |
| `manifest.json` | Row counts and checksums, checked after each backup and before a restore |

- **Kept:** the newest 30 backups, and the first backup of each of the last 12 months.
- **Alerts:** the Dashboard shows a failed backup, or no backup for more than 3 days.
- **Not in the zip:** `reference/` and `config/` (your own files), the traces in Langfuse, and
  `~/.config/rental-agent/` (the env file, the chat's session files). Keep that folder in your
  Mac's own backup.
- **Not encrypted:** the zip holds tenant, LLC and lease details in plain text, like the rest
  of `artifacts/`. The backups sit on the same disk as the app, so keep that folder in your
  Mac's own backup (Time Machine or iCloud).

To restore, for example into a new Supabase project:

1. Run [`supabase/schema.sql`](supabase/schema.sql) in the new project (section 3.2) and set
   the `rental_agent` password (section 3.3). Every table must be empty.
2. Start the app (`make up`) and put the zip in `artifacts/account-1/backups/`.
3. Copy the **Session pooler** connection string for the `postgres` user (section 3.4, without
   changing the user). The restore needs the owner's login because the app's role can't reset
   ID counters. It is used for this one run and is not stored.
4. Run the restore. `read -s` keeps the connection string out of your shell history:

   ```bash
   read -r -s RESTORE_DB_URL && export RESTORE_DB_URL
   make restore-backup FILE=artifacts/account-1/backups/rental-backup-YYYY-MM-DD.zip ACCOUNT=1
   unset RESTORE_DB_URL
   ```

The tables load in one transaction: if anything fails, the database stays empty. Files that
are already on disk with other content are kept and listed; add `OVERWRITE=1` to replace
them. To get back a single file, open the zip in Finder instead.

A restore needs an empty database, so it brings back one account into a new database; it
can't put one account back next to others. A backup made before accounts also holds
`memory/memory.md`, and one made before the switch to Langfuse holds `traces/phoenix.db`. The
restore leaves both in the zip; paste the memory on the Memory page if you need it.

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| `make up` says there is no env file, or a variable isn't set | Run `make init-env` first, then fill in the Cloudflare lines (section 2.2). |
| `https://localhost:8080` doesn't answer | Expected: the app publishes no port. Open your tunnel hostname. |
| "Not signed in. Open …" | The request didn't come through Cloudflare Access, or `CF_ACCESS_TEAM_DOMAIN` / `CF_ACCESS_AUD` don't match the Access application (section 2.2). Correct them in the env file, then run `make up`. |
| Cloudflare refuses your email | Add it to the Access application's policy (section 2.2). |
| "Can't check your access" | Put `RENTAL_DB_URL` in the env file (section 3.5), then run `make up`. |
| "… isn't a member of any account" | An account's owner adds the email on the Members page, or run `make add-member EMAIL=… ROLE=… ACCOUNT=…` (section 3.6). |
| "Only the platform admin can open this page" | Settings and Prompts are the admin's: `make add-member EMAIL=you@example.com ROLE=owner ADMIN=1`. |
| "You can view this account but not change it" | You are a viewer; an owner can make you an editor on the Members page. |
| "Can't reach the database" | Use the **Session pooler** URL with user `rental_agent.<project-ref>` (section 3.4), URL-encode special characters, and check the project isn't paused. |
| "Tenant or user not found" | The username is missing its project ref: it must be `rental_agent.<project-ref>`, not just `rental_agent`. |
| "permission denied", "relation ... does not exist" or "The database is missing a newer table or column" | Run [`supabase/schema.sql`](supabase/schema.sql) again (section 3.2), for example after pulling a newer version. |
| "RENTAL_DB_URL is not set" | Put the database URL in the env file (section 3.5). |
| Chat says "Claude sign-in failed" | Check the API key or token in Settings (section 4). A Claude Code token can expire; run `claude setup-token` again. |
| An import card says "isn't in the database yet" | The lease names an LLC that hasn't been imported. Import the LLC's documents first, or ask the chat to leave the owner blank. |
| Gmail: "redirect_uri_mismatch" | The OAuth client must be a **Web application** with the exact redirect URI from section 5.3. |
| Gmail stops working after a week | The consent screen is in Testing; publish it (section 5.2) or reconnect. |
| Gmail stops working after you change your Google password | Google cancels Gmail access on a password change; click **Reconnect Gmail** in Settings. |
| Gmail: "access blocked" / "not a test user" | Add your Gmail address as a test user (section 5.2). |

---

For development: `make setup` installs dependencies locally, and `make test` runs the tests.
Database tests run when `TEST_DATABASE_URL` (a `rental_agent` login) and
`TEST_ADMIN_DATABASE_URL` (an admin login) point at a test Postgres with
[`supabase/schema.sql`](supabase/schema.sql) applied. Agent prompts are in
[`prompts/agent-prompts.md`](prompts/agent-prompts.md).
