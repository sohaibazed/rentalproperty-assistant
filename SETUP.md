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
- **Review**: rent payments, mortgage payments and expenses the email sync or a statement import wasn't sure
  about. Fix a row, confirm it, or remove it, here or by telling the chat what is wrong.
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
- **Memory**: `memory/memory.md` holds your standing rules for every chat and job.

It runs in Docker on your Mac at <https://localhost:8080>. Data lives in Supabase (Postgres),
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
- Accounts: [Supabase](https://supabase.com) (free plan is fine),
  [Google Cloud](https://console.cloud.google.com) (free), and either an
  [Anthropic API key](https://console.anthropic.com) or a Claude subscription with
  [Claude Code](https://docs.claude.com/en/docs/claude-code) installed.

## 2. Start the app

From the project folder:

```bash
make init-env
```

This runs once. It asks for the email and password you will sign in with, and creates the
**env file**, `~/.config/rental-agent/rental.env`. That one file holds every secret and login:

| In the env file | What it is |
|---|---|
| `RENTAL_UI_USERNAME`, `RENTAL_UI_PASSWORD` | The email and password you sign in with. You choose them. |
| `RENTAL_SECRET_KEY` | A random value that signs your login session. Generated for you. |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Optional: the keys the app sends its traces with. You copy them in (section [Traces](#traces)). |
| `RENTAL_DB_URL`, `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN`, `GMAIL_CLIENT_CONFIG`, `GMAIL_TOKEN` | What you save later on the **Settings** page (sections 3 to 5). |

- **Plain text.** The file is not encrypted. Anyone who can read it has your database, your
  Claude key and your password. It is readable by your Mac user only, and it is outside the
  project folder, so it can't be committed to git. Keep it out of shared or synced folders.
- **One file, wherever you start from.** It is not in a Docker volume, so removing volumes or
  starting the app from another copy of the project never loses your settings.
- **Editing it.** The Settings page saves into it. You can also edit it by hand: one
  `NAME='value'` per line, in single quotes (a value can't hold a single quote), then run
  `make up`. To change your login email or password, edit those two lines.
- **Back it up.** It is not in the app's own backup. Your Mac's backup (Time Machine) covers it.

Then build and start:

```bash
make up
```

Open <https://localhost:8080> and sign in. The app only listens on your Mac (`127.0.0.1`).
Other commands: `make down` (stop), `make logs` (follow logs).
Run `make up` again after pulling new code or editing the env file.

**The certificate warning.** The app uses HTTPS with a self-signed certificate: the first
`make up` creates it in `~/.config/rental-agent/tls/`, next to the env file. No certificate authority vouches for it, so your browser says the connection is not
private. Continue anyway: **Advanced → Proceed to localhost** in Chrome, **Show Details →
visit this website** in Safari. The browser asks again from time to time. The old
`http://localhost:8080` address no longer answers, so update your bookmark.

The certificate is valid for 825 days. To make a new one, delete the two files in that folder
and run `make up`.

### Phone access with a Cloudflare Tunnel (optional)

A [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/)
lets your phone open the app at a name on your own domain, for example
`https://rental.example.com`, with a real certificate and no browser warning. `make up`
starts a `cloudflared` container next to the app. It only makes outbound connections to
Cloudflare: no port is opened on your Mac or your router.

Unlike `https://localhost:8080`, that name is on the public internet. Steps 2 and 3 put
**Cloudflare Access** in front of it: Cloudflare asks for a one-time code sent to your email
before anyone reaches the app's own login page. Do them before step 4, so the app is never
open without it.

You need a domain on your Cloudflare account. Everything below is in the Cloudflare
dashboard under **Zero Trust** (the free plan is enough).

1. **Create the tunnel.** Under **Networks > Tunnels**, create a tunnel of type
   **Cloudflared** and name it `rental-agent`. The next page shows an install command that
   ends in a long token starting with `eyJ`. Copy only the token. It lets anyone run your
   tunnel, so treat it like a password.
2. **Add the hostname.** On the tunnel's **Public Hostname** tab, add a hostname:
   - **Subdomain** and **Domain**: the name you want, for example `rental` on `example.com`.
   - **Service**: type `HTTPS`, URL `rental-agent:8080`.
   - Under **Additional application settings > TLS**, turn on **No TLS Verify**. The app's
     certificate is self-signed; this hop stays inside Docker on your Mac.
3. **Restrict it to you.** Under **Access > Applications**, add a **Self-hosted**
   application for the same hostname. Give it one policy with action **Allow** and the rule
   **Include > Emails >** your email address. Leave everything else off; with no other
   policy, everyone else is refused.
4. **Start it.** Open the env file. Its top has two lines for the tunnel: put the token in
   the first and remove the `# ` from both, so they read:

   ```
   CLOUDFLARE_TUNNEL_TOKEN='eyJ...'
   COMPOSE_PROFILES='cloudflare'
   ```

   Then run `make up`. It starts the container only when both lines are there. Check it with
   `docker logs rental-agent-cloudflared`; the tunnel shows as **Healthy** in the dashboard.
5. **Open it.** On your phone, open the hostname. Cloudflare asks for your email and sends a
   code; after that, sign in to the app as usual. From a browser that is not signed in to
   Access, check that you get Cloudflare's page and not the app's login page.

**Connect Gmail** sends Google one return address, built from `RENTAL_PUBLIC_URL`
(`https://localhost:8080` by default). To connect Gmail through the tunnel, add this line to
the env file with your hostname, run `make up`, and use
`https://<your hostname>/oauth/gmail/callback` as the redirect URI in section 5.3:

```
RENTAL_PUBLIC_URL='https://rental.example.com'
```

Then click **Connect Gmail** from that hostname, not from localhost: Google sends the browser
back there, and only a browser signed in at that hostname gets through. To turn phone access off, put `# ` back in front of the
two lines in the env file, run `make up` and `docker rm -f rental-agent-cloudflared`, and
delete the tunnel in the dashboard.

The rest of the setup happens on the **Settings** page.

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

### 3.5 Save it in the app

**Settings → Supabase database URL**: paste the URL, click **Save**, then **Test connection**.

### 3.6 Good to know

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
   https://localhost:8080/oauth/gmail/callback
   ```

   If you set `RENTAL_PUBLIC_URL` for the Cloudflare Tunnel (section 2), use
   `https://<your hostname>/oauth/gmail/callback` instead. The Settings page shows the
   address the app sends; it must match this one exactly.

4. Click **Create**, then **Download JSON**.

### 5.4 Connect in the app

1. **Settings → Gmail OAuth client (JSON)**: paste the whole downloaded file and **Save**.
2. In the **Gmail** box, click **Connect Gmail**, sign in with the Gmail account from step 5.2,
   and allow read-only access. You're sent back to Settings with "Gmail connected".

### 5.5 Tell it which emails to read

Edit [`config/email_sources.toml`](config/email_sources.toml) on your Mac with your bank's
rent-alert sender and the vendors that email you receipts. The file is read at the start of
every sync, so no restart is needed. Run **sync-email** from **Jobs** with **Dry run**
checked first, and compare the result with your bank statement.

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
previews the result with `make import-document FILE=... DATA=...`, and saves only after you
confirm.

**Optional: load a folder of documents at once.** Put your documents in `reference/` (for
example `reference/leases/` and `reference/llc/`), run `make reference-sql`, then paste the
generated `reference/supabase-documents.sql` into the SQL Editor. This stores only the
documents' text for questions; it does not create LLC, property or lease records. For a
scanned PDF with no text, put a transcription next to it as a `.md` file with the same name.
`reference/tenant-screening/` is never included, and SSNs are redacted.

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
| LLCs, properties, rent, expenses, leases, research, document text, chats, job runs | Supabase |
| `memory/` (your rules) | Folder on your Mac |
| `artifacts/` (reports, leases, tax files, receipts, chat uploads) | Folder on your Mac |
| A trace of every Claude call (see [Traces](#traces)) | Langfuse, a separate stack on your Mac with its own data folder |
| `reference/` (your documents; read-only to the app) | Folder on your Mac |
| `config/` (`email_sources.toml`, `models.toml`) | Folder on your Mac |
| Every secret and login: database URL, Claude key, Gmail connection, login email and password, Langfuse API keys, Cloudflare Tunnel token (optional) | `~/.config/rental-agent/rental.env` on your Mac, in plain text |
| Chat session files (safe to lose) | `~/.config/rental-agent/data/` on your Mac |
| Docker volumes | None. Removing the containers or Docker's volumes loses nothing. |
| HTTPS certificate and its private key | `~/.config/rental-agent/tls/` on your Mac |

`memory/`, `artifacts/`, `reference/` and `data/` are excluded from git and from the
Docker image.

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

Once a day, while the app is running, the scheduler writes
`artifacts/backups/rental-backup-YYYY-MM-DD.zip`. Run one now with `make backup` or from the
Jobs page. Each zip is a full copy and restores by itself:

| In the zip | What |
|---|---|
| `db/<table>.csv` | Every database table, all read at the same moment |
| `artifacts/` | Reports, leases, receipts and chat uploads |
| `memory/` | `memory.md` |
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
2. Start the app (`make up`) and put the zip in `artifacts/backups/`.
3. Copy the **Session pooler** connection string for the `postgres` user (section 3.4, without
   changing the user). The restore needs the owner's login because the app's role can't reset
   ID counters. It is used for this one run and is not stored.
4. Run the restore. `read -s` keeps the connection string out of your shell history:

   ```bash
   read -r -s RESTORE_DB_URL && export RESTORE_DB_URL
   make restore-backup FILE=artifacts/backups/rental-backup-YYYY-MM-DD.zip
   unset RESTORE_DB_URL
   ```

The tables load in one transaction: if anything fails, the database stays empty. Files that
are already on disk with other content are kept and listed; add `OVERWRITE=1` to replace
them. To get back a single file, open the zip in Finder instead.

A backup made before the switch to Langfuse also holds `traces/phoenix.db`. The restore
leaves that file in the zip.

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| `make up` says there is no env file, or a variable isn't set | Run `make init-env` first. |
| The browser says the connection is not private | Expected: the certificate is self-signed (section 2). Continue to the site. |
| `http://localhost:8080` shows an error or an empty response | The app answers only on `https://localhost:8080`. |
| Can't sign in | Check `RENTAL_UI_USERNAME` and `RENTAL_UI_PASSWORD` in `~/.config/rental-agent/rental.env`, correct them there, then run `make up`. |
| "Can't reach the database" | Use the **Session pooler** URL with user `rental_agent.<project-ref>` (section 3.4), URL-encode special characters, and check the project isn't paused. |
| "Tenant or user not found" | The username is missing its project ref: it must be `rental_agent.<project-ref>`, not just `rental_agent`. |
| "permission denied", "relation ... does not exist" or "The database is missing a newer table or column" | Run [`supabase/schema.sql`](supabase/schema.sql) again (section 3.2), for example after pulling a newer version. |
| "RENTAL_DB_URL is not set" | Save the database URL in Settings. |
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
