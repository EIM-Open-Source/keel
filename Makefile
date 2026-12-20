# Keel — common tasks. Run `make` or `make help` to see them all.

PYTHON ?= python3
VENV   ?= .venv
BIN    := $(VENV)/bin
PROFILE := context/business-profile.md

.DEFAULT_GOAL := help
.PHONY: help setup venv install profile env auth check test list ui package-skills blog event chat mcp install-desktop desktop-config db-info db-up db-down packs pack-add pack-new pack-update tools tool-new tool-check deploy-aws deploy-gcp deploy-do mcpb app-dev app dmg icons clean distclean

PG_URL := postgresql+psycopg://agents:agents@localhost:5432/keel

help: ## Show this help
	@echo "Keel"
	@echo ""
	@echo "Usage: make <target> [BRIEF=\"...\"]"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "First time? Run: make setup"

setup: install profile env check ## One-step setup: venv, dependencies, business profile, .env
	@echo ""
	@echo "✅ Setup complete. Next steps:"
	@echo "   1. Edit $(PROFILE) with your business details"
	@echo "   2. Sign in to Claude: make auth   (or put ANTHROPIC_API_KEY in .env)"
	@echo "   3. Connect Claude Desktop: make install-desktop   (then restart Claude Desktop)"
	@echo "   4. See your agents and runs: make ui"

$(BIN)/python:
	@$(PYTHON) -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ required"' \
		|| { echo "❌ Python 3.11+ is required (found: $$($(PYTHON) --version))"; exit 1; }
	$(PYTHON) -m venv $(VENV)
	$(BIN)/pip install --quiet --upgrade pip

venv: $(BIN)/python ## Create the virtual environment

install: venv ## Install the package and dev dependencies into the venv
	$(BIN)/pip install --quiet -e ".[dev]"
	@echo "✅ Installed. Activate with: source $(BIN)/activate"

profile: ## Create context/business-profile.md from the template (won't overwrite)
	@if [ -f $(PROFILE) ]; then echo "• $(PROFILE) already exists, leaving it alone"; \
	else cp context/business-profile.example.md $(PROFILE) && echo "✅ Created $(PROFILE) — fill it in"; fi

env: ## Create .env from .env.example (won't overwrite)
	@if [ -f .env ]; then echo "• .env already exists, leaving it alone"; \
	else cp .env.example .env && echo "✅ Created .env"; fi

auth: ## Sign in to the Claude API in your browser (needs the `ant` CLI)
	@command -v ant >/dev/null 2>&1 \
		&& ant auth login \
		|| echo "The 'ant' CLI isn't installed. Either install it, or set ANTHROPIC_API_KEY in .env"

check: ## Check that credentials and the business profile are in place
	@if [ -n "$$ANTHROPIC_API_KEY" ] || grep -qE '^ANTHROPIC_API_KEY=.+' .env 2>/dev/null; then echo "✅ ANTHROPIC_API_KEY is set"; \
	elif command -v ant >/dev/null 2>&1 && ant auth status >/dev/null 2>&1; then echo "✅ Signed in with ant"; \
	else echo "⚠️  No Claude credentials yet: run 'make auth' or set ANTHROPIC_API_KEY in .env"; fi
	@[ -f $(PROFILE) ] && echo "✅ $(PROFILE) exists" || echo "⚠️  No business profile: run 'make profile'"

# The CLI reads .env-style variables from the environment; load .env if present.
RUN = set -a; [ -f .env ] && . ./.env; set +a; $(BIN)/keel

test: install ## Run the test suite (no API key needed)
	$(BIN)/pytest -q

list: install ## List the available agents
	@$(RUN) list

ui: install ## Open the local web UI (browse, visualize and edit agents)
	@$(RUN) ui $(if $(PORT),--port $(PORT))

package-skills: install ## Zip each skill into dist/skills/ for Claude Desktop / Claude.ai
	@$(BIN)/keel package-skills

blog: install ## Run the blogging agent:  make blog BRIEF="..."
	@$(RUN) run blog-agent $(if $(BRIEF),--brief "$(BRIEF)")

event: install ## Run the event agent:     make event BRIEF="..."
	@$(RUN) run event-agent $(if $(BRIEF),--brief "$(BRIEF)")

chat: install ## Talk to the orchestrator, which picks the right agent
	@$(RUN) chat

mcp: install ## Run the MCP server on stdio (for debugging; Claude Desktop starts it itself)
	@$(RUN) mcp

install-desktop: install ## Connect the MCP server to Claude Desktop (edits its config, keeps a backup)
	@$(RUN) install-desktop

desktop-config: install ## Print the Claude Desktop config snippet instead of installing it
	@$(RUN) install-desktop --print

db-info: install ## Show which database is in use and how many runs it holds
	@$(RUN) db

db-up: install ## Start Postgres in Docker and switch this project to it
	@command -v docker >/dev/null 2>&1 || { echo "❌ Docker is not installed. SQLite (the default) needs nothing."; exit 1; }
	$(BIN)/pip install --quiet -e ".[postgres]"
	docker compose up -d --wait postgres
	@[ -f .env ] || cp .env.example .env
	@sed -i.bak '/^BUSINESS_AGENTS_DATABASE_URL=/d' .env && rm -f .env.bak
	@if grep -qE '^KEEL_DATABASE_URL=' .env; then sed -i.bak 's#^KEEL_DATABASE_URL=.*#KEEL_DATABASE_URL=$(PG_URL)#' .env && rm -f .env.bak; \
	else echo 'KEEL_DATABASE_URL=$(PG_URL)' >> .env; fi
	@$(RUN) db
	@echo "✅ Using Postgres. Run 'make install-desktop' again so Claude Desktop uses it too."
	@echo "   (Runs saved in the SQLite file are not copied over.)"

db-down: ## Stop the Postgres container and switch back to SQLite (data is kept in a Docker volume)
	-docker compose down
	@[ -f .env ] && sed -i.bak '/^KEEL_DATABASE_URL=/d' .env && rm -f .env.bak || true
	@echo "Switched back to SQLite. Run 'make install-desktop' again so Claude Desktop follows."

# ---- Agent packs: agents in their own (often private) git repositories -------------
packs: ## List installed agent packs
	@$(RUN) pack list

pack-add: ## Install an agent pack: make pack-add URL=git@github.com:org/agents.git (or a folder)
	@[ -n "$(URL)" ] || { echo 'Usage: make pack-add URL=<git-url-or-folder>'; exit 1; }
	@$(RUN) pack add "$(URL)"

pack-new: ## Create a new pack repo: make pack-new DIR=~/Code/acme-agents NAME=acme-agents
	@[ -n "$(DIR)" ] && [ -n "$(NAME)" ] || { echo 'Usage: make pack-new DIR=<folder> NAME=<pack-name>'; exit 1; }
	@$(RUN) pack new "$(DIR)" --name "$(NAME)"

pack-update: ## Pull the latest version of every installed pack
	@$(RUN) pack update

# ---- Tools: what agents can do (docs/tools.md) -------------------------------------
tools: ## List tools, their effects and missing secrets
	@$(RUN) tool list

tool-new: ## Start a new tool: make tool-new NAME=acme-crm-lookup [PACK=acme-agents] [HTTP=1]
	@[ -n "$(NAME)" ] || { echo 'Usage: make tool-new NAME=<tool-name> [PACK=<pack>] [HTTP=1]'; exit 1; }
	@$(RUN) tool new "$(NAME)" $(if $(PACK),--pack "$(PACK)") $(if $(HTTP),--http)

tool-check: ## Check every tool (or NAME=...) for mistakes
	@$(RUN) tool check $(NAME)

logs: ## Show recent log lines (Q="words" LEVEL=error SINCE=24h)
	@$(RUN) logs search $(Q) $(if $(LEVEL),--level $(LEVEL)) --since $(or $(SINCE),24h)

logs-tail: ## Follow the system log live (Ctrl-C to stop)
	@$(RUN) logs tail -f

logs-stats: ## Summary: errors and warnings by part and agent, most frequent problems (SINCE=7d)
	@$(RUN) logs stats --since $(or $(SINCE),7d)

logs-export: ## Export log lines for a report: make logs-export SINCE=30d OUT=report.csv
	@$(RUN) logs export --since $(or $(SINCE),30d) --out $(or $(OUT),keel-logs.csv)

logs-backup: ## Archive old lines, then zip every log line, archive and log file
	@$(RUN) logs prune && $(RUN) logs backup

# ---- Cloud: your own server on AWS, Google Cloud or DigitalOcean (see deploy/README.md) --
# make deploy-aws                 create the server (DOMAIN=agents.example.com optional)
# make deploy-aws CMD=credentials show the password and token again (also: ssh, update, info, down)
# DRY_RUN=1 prints the cloud commands without running them.
deploy-aws: ## Run your agents on an AWS EC2 server (needs the aws CLI): make deploy-aws [CMD=down]
	@bash deploy/aws.sh $(or $(CMD),up)

deploy-gcp: ## Run your agents on a Google Cloud VM (needs gcloud): make deploy-gcp [CMD=down]
	@bash deploy/gcp.sh $(or $(CMD),up)

deploy-do: ## Run your agents on a DigitalOcean Droplet (needs doctl): make deploy-do [CMD=down]
	@bash deploy/digitalocean.sh $(or $(CMD),up)

# ---- Packaging: things you hand to people who don't use a terminal ------------------
mcpb: install ## Build the Claude Desktop extension: dist/keel-<version>.mcpb (needs Node)
	$(BIN)/python packaging/build_mcpb.py

app-dev: ## Run the desktop app from source (native window if pywebview is installed)
	$(BIN)/pip install --quiet -e ".[app]"
	KEEL_APP_MODE=1 $(BIN)/python -m keel.app

app: install ## Build the desktop app with PyInstaller (Keel.app on macOS)
	$(BIN)/pip install --quiet -e ".[app]"
	$(BIN)/python -m PyInstaller --noconfirm --clean --distpath dist --workpath build/pyinstaller packaging/macos/keel.spec

dmg: install ## macOS only: build Keel.app and the drag-to-Applications DMG
	$(BIN)/pip install --quiet -e ".[app]"
	PATH="$(abspath $(BIN)):$$PATH" packaging/macos/build_dmg.sh

icons: ## Regenerate packaging/assets/icon.png and icon.icns
	$(BIN)/pip install --quiet pillow
	$(BIN)/python packaging/make_icon.py

clean: ## Remove caches and build artifacts (keeps venv, runs/, your profile)
	rm -rf build dist *.egg-info src/*.egg-info .pytest_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

distclean: clean ## Also remove the virtual environment
	rm -rf $(VENV)
