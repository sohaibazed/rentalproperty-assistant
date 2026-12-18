# Entry points for setup, checks, and each agent job.
# Secrets come from ~/.config/rental-agent/rental.env (make init-env) or the environment.

PY := uv run python -m rental_agent
# The account the job and data targets work in (its id in the accounts table). 1 is the
# account the single-owner data moved into; pass ACCOUNT=2 and so on for the others.
ACCOUNT ?= 1
IN_ACCOUNT := --account $(ACCOUNT)

.PHONY: setup test lint gmail-auth sync-email sync-email-dry tax-report generate-lease research-rent \
        tax-protest reference-sql import-document mask backup restore-backup \
        create-account add-member seed-demo move-to-accounts init-env env-file tls-cert up down logs

setup:  ## Create .venv and install dependencies
	uv sync

test:
	uv run pytest -q

lint:
	uv run ruff check src tests

gmail-auth:  ## One-time browser consent for read-only Gmail access
	$(PY) gmail-auth

sync-email:  ## Import rent/expense emails since the last successful run
	$(PY) sync-email $(IN_ACCOUNT)

sync-email-dry:  ## Show what sync-email would import, without writing anything
	$(PY) sync-email $(IN_ACCOUNT) --dry-run

tax-report:  ## Year-end Schedule E summary; override with YEAR=2026
	$(PY) tax-report $(IN_ACCOUNT) $(if $(YEAR),--year $(YEAR))

generate-lease:  ## Yearly lease extension: make generate-lease PROPERTY=1 RENT=2600 [DRY=1]
	$(PY) generate-lease $(IN_ACCOUNT) --property-id $(PROPERTY) $(if $(RENT),--rent $(RENT)) $(if $(DRY),--dry-run)

research-rent:  ## Rent recommendation from comps: make research-rent PROPERTY=1 [YEAR=2027] [DRY=1]
	$(PY) research-rent $(IN_ACCOUNT) --property-id $(PROPERTY) $(if $(YEAR),--year $(YEAR)) $(if $(DRY),--dry-run)

tax-protest:  ## Collin County protest evidence, forms and dates: make tax-protest PROPERTY=1 [YEAR=2027] [CAD_ID=123456] [HEARING=2027-06-10]
	$(PY) tax-protest $(IN_ACCOUNT) --property-id $(PROPERTY) $(if $(YEAR),--year $(YEAR)) $(if $(CAD_ID),--cad-id $(CAD_ID)) $(if $(HEARING),--hearing-date $(HEARING))

reference-sql:  ## Build reference/account-<id>/supabase-documents.sql from an account's lease and LLC documents
	uv run python scripts/build_reference_sql.py $(ACCOUNT)

import-document:  ## Preview a document import; APPLY=1 saves. FILE= and DATA= under artifacts/account-<id>/imports/
	@test -n "$(FILE)" -a -n "$(DATA)" || { echo "Usage: make import-document FILE=artifacts/account-1/imports/x.pdf DATA=artifacts/account-1/imports/x.json [APPLY=1] [ACCOUNT=1]"; exit 1; }
	docker exec rental-agent python -m rental_agent import-document $(IN_ACCOUNT) "/app/$(FILE)" --data "/app/$(DATA)" $(if $(APPLY),--apply)

mask:  ## Show the masked text of a file, which is all of it that Claude is sent: make mask FILE=path/to/1099.pdf
	@test -n "$(FILE)" || { echo "Usage: make mask FILE=path/to/file.pdf"; exit 1; }
	$(PY) mask "$(FILE)"

backup:  ## Back up one account's data and artifacts/ now (the scheduler does this daily)
	docker exec rental-agent python -m rental_agent backup $(IN_ACCOUNT)

# RESTORE_DB_URL is read from your shell and passed by name, so it never shows in a command line.
restore-backup:  ## Load a backup into an empty database: RESTORE_DB_URL=... make restore-backup FILE=artifacts/account-1/backups/x.zip [OVERWRITE=1]
	@test -n "$(FILE)" -a -n "$$RESTORE_DB_URL" || { echo "Usage: RESTORE_DB_URL=<owner connection string> make restore-backup FILE=artifacts/account-1/backups/rental-backup-YYYY-MM-DD.zip [OVERWRITE=1] [ACCOUNT=1]"; exit 1; }
	docker exec -e RESTORE_DB_URL rental-agent python -m rental_agent restore-backup $(IN_ACCOUNT) "/app/$(FILE)" $(if $(OVERWRITE),--overwrite)

# --- Accounts --------------------------------------------------------------------------------
create-account:  ## Add an account and its owner: make create-account NAME="Smith rentals" OWNER=smith@example.com [ADMIN=1]
	@test -n "$(NAME)" -a -n "$(OWNER)" || { echo 'Usage: make create-account NAME="Smith rentals" OWNER=smith@example.com [ADMIN=1]'; exit 1; }
	$(PY) create-account --name "$(NAME)" --owner-email "$(OWNER)" $(if $(ADMIN),--admin)

add-member:  ## Give an email a role in an account: make add-member EMAIL=you@example.com ROLE=owner [ACCOUNT=1] [ADMIN=1]
	@test -n "$(EMAIL)" -a -n "$(ROLE)" || { echo "Usage: make add-member EMAIL=you@example.com ROLE=owner|editor|viewer [ACCOUNT=1] [ADMIN=1]"; exit 1; }
	$(PY) add-member $(IN_ACCOUNT) --email "$(EMAIL)" --role "$(ROLE)" $(if $(ADMIN),--admin)

seed-demo:  ## Fill an empty account with made-up data: make seed-demo ACCOUNT=2
	$(PY) seed-demo $(IN_ACCOUNT)

move-to-accounts:  ## One time: move artifacts/, reference/ and memory/memory.md into account 1
	$(PY) move-to-accounts $(IN_ACCOUNT)

# --- Web UI in Docker ---------------------------------------------------------------------
# Every secret and login is in one plain-text file on this Mac, outside the repo:
# ~/.config/rental-agent/rental.env (see src/rental_agent/envfile.py). `make init-env` creates
# it. Docker Compose reads it, and the app container mounts its folder, so what you save on
# the Settings page lands in the same file. Nothing is kept in Keychain or in a Docker volume.
# The HTTPS certificate is in the same folder, under tls/, next to data/ (the chat's session
# files). No Docker volume is used.
RENTAL_CONFIG_DIR ?= $(HOME)/.config/rental-agent
RENTAL_ENV_FILE := $(RENTAL_CONFIG_DIR)/rental.env
RENTAL_TLS_DIR := $(RENTAL_CONFIG_DIR)/tls
COMPOSE := RENTAL_CONFIG_DIR="$(RENTAL_CONFIG_DIR)" docker compose --env-file "$(RENTAL_ENV_FILE)"

init-env:  ## One time: create the env file (generates its random secrets)
	@RENTAL_ENV_FILE="$(RENTAL_ENV_FILE)" $(PY) init-env

# HTTPS inside Docker uses a self-signed certificate. The certificate and its private key
# reach the container as Docker secrets. The key is not a login secret: it only encrypts the
# hop between the Cloudflare Tunnel container and the app, both on this Mac.
tls-cert:  ## Create the self-signed HTTPS certificate if there is none (make up runs this)
	@if [ -f "$(RENTAL_TLS_DIR)/cert.pem" ] && [ -f "$(RENTAL_TLS_DIR)/key.pem" ]; then \
	   echo "HTTPS certificate already in $(RENTAL_TLS_DIR)."; \
	 else \
	   mkdir -p "$(RENTAL_TLS_DIR)" && chmod 700 "$(RENTAL_TLS_DIR)" && umask 077 \
	   && out="$$(openssl req -x509 -newkey rsa:2048 -nodes -days 825 \
	        -keyout "$(RENTAL_TLS_DIR)/key.pem" -out "$(RENTAL_TLS_DIR)/cert.pem" \
	        -subj "/CN=localhost" \
	        -addext "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:::1" \
	        -addext "extendedKeyUsage=serverAuth" 2>&1)" \
	   || { echo "$$out"; echo "Could not create the HTTPS certificate."; exit 1; }; \
	   echo "Created a self-signed HTTPS certificate in $(RENTAL_TLS_DIR), valid for 825 days."; \
	 fi

# The Cloudflare Tunnel and Access settings the app can't start without (SETUP.md, section 2).
REQUIRED_ENV := CLOUDFLARE_TUNNEL_TOKEN RENTAL_PUBLIC_URL CF_ACCESS_TEAM_DOMAIN CF_ACCESS_AUD

env-file:
	@test -f "$(RENTAL_ENV_FILE)" || { echo "No $(RENTAL_ENV_FILE). Run make init-env first."; exit 1; }
	@missing=""; for name in $(REQUIRED_ENV); do \
	   grep -Eq "^$$name='.+'" "$(RENTAL_ENV_FILE)" || missing="$$missing $$name"; \
	 done; \
	 test -z "$$missing" || { echo "Set$$missing in $(RENTAL_ENV_FILE) (SETUP.md, section 2)."; exit 1; }

up: env-file tls-cert  ## Build and start the web UI and its Cloudflare Tunnel
	@# Created here, owner-only, so Docker does not create it with open permissions.
	@mkdir -p "$(RENTAL_CONFIG_DIR)/data" && chmod 700 "$(RENTAL_CONFIG_DIR)/data"
	$(COMPOSE) up -d --build
	@echo "Open the tunnel hostname (RENTAL_PUBLIC_URL in $(RENTAL_ENV_FILE)); Cloudflare Access signs you in"
	@echo "Traces of every Claude call: http://localhost:3000 (Langfuse; see SETUP.md, Traces)"

down: env-file  ## Stop the web UI (your settings stay in the env file)
	$(COMPOSE) down

logs: env-file  ## Follow the web UI's logs
	$(COMPOSE) logs -f
