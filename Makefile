# Keel — common tasks. Run `make` (or `make help`) to see them all.
#
# Each target's `## text` is its help line, and `##@ Name` starts a section in the help.
# Colors switch off when output isn't a terminal, or with NO_COLOR=1.
# Works with GNU make 3.81 (the version macOS ships).

PYTHON  ?= python3
VENV    ?= .venv
BIN     := $(VENV)/bin
PROFILE := context/business-profile.md
PG_URL  := postgresql+psycopg://agents:agents@localhost:5432/keel
# Reinstalled only when pyproject.toml changes, so every target starts fast.
STAMP   := $(VENV)/.installed

.DEFAULT_GOAL := help

# ---- colors: only on a terminal ($(shell) captures stdout, so ask about stderr), and not with NO_COLOR
COLOR ?= $(if $(NO_COLOR),,$(shell [ -t 2 ] && echo 1))
ifneq ($(COLOR),)
  C_RESET := \033[0m
  C_BOLD  := \033[1m
  C_DIM   := \033[2m
  C_CYAN  := \033[36m
  C_GREEN := \033[32m
  C_YELLOW:= \033[33m
  C_RED   := \033[31m
endif
OK   = printf '$(C_GREEN)✔$(C_RESET) %s\n'
WARN = printf '$(C_YELLOW)!$(C_RESET) %s\n'
FAIL = printf '$(C_RED)✘$(C_RESET) %s\n'
NOTE = printf '$(C_DIM)•$(C_RESET) %s\n'
STEP = printf '\n$(C_BOLD)$(C_CYAN)▸ %s$(C_RESET)\n'

# The CLI reads .env-style variables from the environment; load .env if present.
RUN = set -a; [ -f .env ] && . ./.env; set +a; $(BIN)/keel

# Fail with a usage line when a required variable is missing: $(call need,URL,make pack-add URL=...)
need = @[ -n "$($(1))" ] || { $(FAIL) "Missing $(1). Usage: $(2)"; exit 1; }

##@ Getting started

.PHONY: help
help: ## Show this help
	@awk -v c="$(COLOR)" 'BEGIN { FS = ":.*## "; \
	    if (c) { B="\033[1m"; D="\033[2m"; T="\033[36m"; H="\033[1;33m"; R="\033[0m" } \
	    printf "\n%sKeel%s %s— the agent structure under your AI tools%s\n\n", B, R, D, R; \
	    printf "Usage: %smake%s %s<target>%s %s[VAR=value ...]%s\n", B, R, T, R, D, R } \
	  /^##@ / { printf "\n%s%s%s\n", H, substr($$0, 5), R; next } \
	  /^[a-zA-Z0-9_-]+:.*## / { \
	    desc = $$2; opts = ""; i = index(desc, "  "); \
	    if (i) { opts = substr(desc, i); desc = substr(desc, 1, i - 1) } \
	    printf "  %s%-18s%s %s%s%s%s\n", T, $$1, R, desc, D, opts, R } \
	  END { printf "\n%sFirst time? %smake setup%s%s   ·   No colors: NO_COLOR=1%s\n\n", D, T, R, D, R }' $(MAKEFILE_LIST)

.PHONY: setup
setup: install profile env check ## One-step setup: venv, dependencies, business profile, .env
	@$(STEP) "Setup complete. Next:"
	@printf '  1. Edit $(C_BOLD)%s$(C_RESET) with your business details\n' "$(PROFILE)"
	@printf '  2. Sign in to Claude: $(C_CYAN)make auth$(C_RESET)  (or put ANTHROPIC_API_KEY in .env)\n'
	@printf '  3. Connect Claude Desktop: $(C_CYAN)make install-desktop$(C_RESET)  (then restart Claude Desktop)\n'
	@printf '  4. See your agents and runs: $(C_CYAN)make ui$(C_RESET)\n'

$(BIN)/python:
	@$(PYTHON) -c 'import sys; assert sys.version_info >= (3, 11)' 2>/dev/null \
		|| { $(FAIL) "Python 3.11+ is required (found: $$($(PYTHON) --version 2>&1)). Try PYTHON=python3.12"; exit 1; }
	@$(STEP) "Creating the virtual environment in $(VENV)"
	@$(PYTHON) -m venv $(VENV)
	@$(BIN)/pip install --quiet --upgrade pip

$(STAMP): pyproject.toml | $(BIN)/python
	@$(STEP) "Installing Keel and its dev dependencies"
	@$(BIN)/pip install --quiet -e ".[dev]"
	@touch $(STAMP)
	@$(OK) "Installed. Activate with: source $(BIN)/activate"

.PHONY: venv
venv: $(BIN)/python ## Create the virtual environment

.PHONY: install
install: $(STAMP) ## Install the package and dev dependencies (again only when pyproject.toml changes)

.PHONY: reinstall
reinstall: ## Force a reinstall of the package and dependencies
	@rm -f $(STAMP)
	@$(MAKE) --no-print-directory install

.PHONY: profile
profile: ## Create context/business-profile.md from the template (won't overwrite)
	@if [ -f $(PROFILE) ]; then $(NOTE) "$(PROFILE) already exists, leaving it alone"; \
	else cp context/business-profile.example.md $(PROFILE) && $(OK) "Created $(PROFILE) — fill it in"; fi

.PHONY: env
env: ## Create .env from .env.example (won't overwrite)
	@if [ -f .env ]; then $(NOTE) ".env already exists, leaving it alone"; \
	else cp .env.example .env && $(OK) "Created .env"; fi

.PHONY: auth
auth: ## Sign in to the Claude API in your browser (needs the `ant` CLI)
	@command -v ant >/dev/null 2>&1 && ant auth login \
		|| $(WARN) "The 'ant' CLI isn't installed. Install it, or set ANTHROPIC_API_KEY in .env"

.PHONY: check
check: ## Check that credentials and the business profile are in place
	@if [ -n "$$ANTHROPIC_API_KEY" ] || grep -qE '^ANTHROPIC_API_KEY=.+' .env 2>/dev/null; then $(OK) "ANTHROPIC_API_KEY is set"; \
	elif command -v ant >/dev/null 2>&1 && ant auth status >/dev/null 2>&1; then $(OK) "Signed in with ant"; \
	else $(WARN) "No Claude credentials yet (only needed for the CLI runner): make auth, or ANTHROPIC_API_KEY in .env"; fi
	@if [ -f $(PROFILE) ]; then $(OK) "$(PROFILE) exists"; else $(WARN) "No business profile: make profile"; fi

##@ Run agents

.PHONY: ui
ui: $(STAMP) ## Open the dashboard: agents, runs, board, tools, logs  [PORT=8765]
	@$(RUN) ui $(if $(PORT),--port $(PORT))

.PHONY: list
list: $(STAMP) ## List the available agents
	@$(RUN) list

.PHONY: blog
blog: $(STAMP) ## Run the blogging agent in the terminal  [BRIEF="..."]
	@$(RUN) run blog-agent $(if $(BRIEF),--brief "$(BRIEF)")

.PHONY: event
event: $(STAMP) ## Run the event agent in the terminal  [BRIEF="..."]
	@$(RUN) run event-agent $(if $(BRIEF),--brief "$(BRIEF)")

.PHONY: chat
chat: $(STAMP) ## Talk to the orchestrator, which picks the right agent
	@$(RUN) chat

##@ Claude and other AI apps

.PHONY: install-desktop
install-desktop: $(STAMP) ## Connect Keel to Claude Desktop (edits its config, keeps a backup)
	@$(RUN) install-desktop

.PHONY: desktop-config
desktop-config: $(STAMP) ## Print the Claude Desktop config snippet instead of installing it
	@$(RUN) install-desktop --print

.PHONY: mcp
mcp: $(STAMP) ## Run the MCP server on stdio (debugging; Claude Desktop starts it itself)
	@$(RUN) mcp

.PHONY: share
share: $(STAMP) ## Remote connector: put this computer's Keel online  [TUNNEL=tailscale|cloudflare URL=https://...]
	@$(RUN) share $(if $(TUNNEL),--tunnel $(TUNNEL)) $(if $(URL),--url "$(URL)")

.PHONY: connectors
connectors: $(STAMP) ## Remote connector: sign-ins waiting for approval, and connected apps
	@$(RUN) connector list

.PHONY: connector-approve
connector-approve: $(STAMP) ## Approve an app's sign-in  CODE=K7Q-2MX
	$(call need,CODE,make connector-approve CODE=<code on the sign-in page>)
	@$(RUN) connector approve "$(CODE)"

.PHONY: connector-revoke
connector-revoke: $(STAMP) ## Disconnect an app  APP="<name or id>"
	$(call need,APP,make connector-revoke APP="<name or id from make connectors>")
	@$(RUN) connector revoke "$(APP)"

.PHONY: package-skills
package-skills: $(STAMP) ## Zip each skill into dist/skills/ for Claude Desktop / Claude.ai
	@$(BIN)/keel package-skills

##@ Agent packs, tools and extensions

.PHONY: packs
packs: $(STAMP) ## List installed agent packs
	@$(RUN) pack list

.PHONY: pack-add
pack-add: $(STAMP) ## Install an agent pack  URL=git@github.com:org/agents.git (or a folder)
	$(call need,URL,make pack-add URL=<git-url-or-folder>)
	@$(RUN) pack add "$(URL)"

.PHONY: pack-new
pack-new: $(STAMP) ## Create a new pack repo  DIR=~/Code/acme-agents NAME=acme-agents
	$(call need,DIR,make pack-new DIR=<folder> NAME=<pack-name>)
	$(call need,NAME,make pack-new DIR=<folder> NAME=<pack-name>)
	@$(RUN) pack new "$(DIR)" --name "$(NAME)"

.PHONY: pack-update
pack-update: $(STAMP) ## Pull the latest version of every installed pack
	@$(RUN) pack update

.PHONY: tools
tools: $(STAMP) ## List tools, their effects and missing secrets
	@$(RUN) tool list

.PHONY: tool-new
tool-new: $(STAMP) ## Start a new tool  NAME=acme-crm-lookup [PACK=acme-agents] [HTTP=1]
	$(call need,NAME,make tool-new NAME=<tool-name> [PACK=<pack>] [HTTP=1])
	@$(RUN) tool new "$(NAME)" $(if $(PACK),--pack "$(PACK)") $(if $(HTTP),--http)

.PHONY: tool-check
tool-check: $(STAMP) ## Check every tool (or NAME=...) for mistakes
	@$(RUN) tool check $(NAME)

.PHONY: extensions
extensions: $(STAMP) ## Show installed extensions (docs/extensions.md)
	@$(RUN) extensions

##@ Database

.PHONY: db-info
db-info: $(STAMP) ## Show which database is in use and how many runs it holds
	@$(RUN) db

.PHONY: db-up
db-up: $(STAMP) ## Start Postgres in Docker and switch this project to it
	@command -v docker >/dev/null 2>&1 || { $(FAIL) "Docker is not installed. SQLite (the default) needs nothing."; exit 1; }
	@$(BIN)/pip install --quiet -e ".[postgres]"
	docker compose up -d --wait postgres
	@[ -f .env ] || cp .env.example .env
	@sed -i.bak '/^BUSINESS_AGENTS_DATABASE_URL=/d' .env && rm -f .env.bak
	@if grep -qE '^KEEL_DATABASE_URL=' .env; then sed -i.bak 's#^KEEL_DATABASE_URL=.*#KEEL_DATABASE_URL=$(PG_URL)#' .env && rm -f .env.bak; \
	else echo 'KEEL_DATABASE_URL=$(PG_URL)' >> .env; fi
	@$(RUN) db
	@$(OK) "Using Postgres. Run 'make install-desktop' again so Claude Desktop uses it too."
	@$(NOTE) "Runs saved in the SQLite file are not copied over."

.PHONY: db-down
db-down: ## Stop the Postgres container and switch back to SQLite (data stays in a Docker volume)
	-docker compose down
	@[ -f .env ] && sed -i.bak '/^KEEL_DATABASE_URL=/d' .env && rm -f .env.bak || true
	@$(OK) "Switched back to SQLite. Run 'make install-desktop' again so Claude Desktop follows."

##@ Logs

.PHONY: logs
logs: $(STAMP) ## Recent log lines  [Q="words" LEVEL=error SINCE=24h]
	@$(RUN) logs search $(Q) $(if $(LEVEL),--level $(LEVEL)) --since $(or $(SINCE),24h)

.PHONY: logs-tail
logs-tail: $(STAMP) ## Follow the system log live (Ctrl-C to stop)
	@$(RUN) logs tail -f

.PHONY: logs-stats
logs-stats: $(STAMP) ## Errors and warnings by part and agent, top problems  [SINCE=7d]
	@$(RUN) logs stats --since $(or $(SINCE),7d)

.PHONY: logs-export
logs-export: $(STAMP) ## Export log lines for a report  [SINCE=30d OUT=report.csv]
	@$(RUN) logs export --since $(or $(SINCE),30d) --out $(or $(OUT),keel-logs.csv)

.PHONY: logs-backup
logs-backup: $(STAMP) ## Archive old lines, then zip every log line, archive and log file
	@$(RUN) logs prune && $(RUN) logs backup

##@ Cloud server (deploy/README.md)
# make deploy-aws                 create the server (DOMAIN=agents.example.com optional)
# make deploy-aws CMD=credentials show the password and token again (also: ssh, update, info, down)
# DRY_RUN=1 prints the cloud commands without running them.

.PHONY: deploy-aws
deploy-aws: ## Your own server on AWS EC2 (aws CLI)  [CMD=up|credentials|ssh|update|info|down]
	@bash deploy/aws.sh $(or $(CMD),up)

.PHONY: deploy-gcp
deploy-gcp: ## Your own server on Google Cloud (gcloud)  [CMD=...]
	@bash deploy/gcp.sh $(or $(CMD),up)

.PHONY: deploy-do
deploy-do: ## Your own server on DigitalOcean (doctl)  [CMD=...]
	@bash deploy/digitalocean.sh $(or $(CMD),up)

##@ Packaging (for people who don't use a terminal)

.PHONY: mcpb
mcpb: $(STAMP) ## Claude Desktop extension: dist/keel-<version>.mcpb (needs Node)
	$(BIN)/python packaging/build_mcpb.py

.PHONY: app-dev
app-dev: $(STAMP) ## Run the desktop app from source (native window if pywebview is installed)
	@$(BIN)/pip install --quiet -e ".[app]"
	KEEL_APP_MODE=1 $(BIN)/python -m keel.app

.PHONY: app
app: $(STAMP) ## Build the desktop app with PyInstaller (Keel.app on macOS)
	@$(BIN)/pip install --quiet -e ".[app]"
	$(BIN)/python -m PyInstaller --noconfirm --clean --distpath dist --workpath build/pyinstaller packaging/macos/keel.spec

.PHONY: dmg
dmg: $(STAMP) ## macOS only: Keel.app and the drag-to-Applications DMG
	@$(BIN)/pip install --quiet -e ".[app]"
	PATH="$(abspath $(BIN)):$$PATH" packaging/macos/build_dmg.sh

.PHONY: icons
icons: $(STAMP) ## Regenerate packaging/assets/icon.png and icon.icns
	@$(BIN)/pip install --quiet pillow
	$(BIN)/python packaging/make_icon.py

##@ Development

.PHONY: test
test: $(STAMP) ## Run the test suite (no API key needed)  [ARGS="-k logs"]
	$(BIN)/pytest -q $(ARGS)

.PHONY: test-pg
test-pg: $(STAMP) ## Also run the database tests on Postgres (starts it in Docker)
	@command -v docker >/dev/null 2>&1 || { $(FAIL) "Docker is not installed."; exit 1; }
	@$(BIN)/pip install --quiet -e ".[postgres]"
	docker compose up -d --wait postgres
	KEEL_TEST_PG_URL=$(PG_URL) $(BIN)/pytest -q $(ARGS)

.PHONY: version
version: $(STAMP) ## Print Keel's version
	@$(BIN)/keel --version

.PHONY: clean
clean: ## Remove caches and build artifacts (keeps the venv, runs/ and your profile)
	rm -rf build dist *.egg-info src/*.egg-info .pytest_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

.PHONY: distclean
distclean: clean ## Also remove the virtual environment
	rm -rf $(VENV)
