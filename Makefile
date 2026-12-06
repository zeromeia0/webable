RESTART_HELPER_UNIT := /etc/systemd/system/webable-restart-helper.service
RELEASE_HELPER_UNIT := $(HOME)/.config/systemd/user/webable-release-helper.service

.PHONY: test css css-check windows-exe windows-release install-release-helper uninstall-release-helper release-helper-logs install-restart-helper uninstall-restart-helper restart-helper-logs setup install run run-local ai ai-run ai-down ai-logs up down logs restart update ps config backup migrate safe-update up-image up-image-ai up-watchtower

# --- Compose file sets (core vs optional AI) ---
COMPOSE ?= docker compose
COMPOSE_CORE := $(COMPOSE) -f docker-compose.yml
COMPOSE_AI := $(COMPOSE) -f docker-compose.yml -f docker-compose.ai.yml
COMPOSE_IMAGE := $(COMPOSE) -f docker-compose.image.yml
COMPOSE_IMAGE_AI := $(COMPOSE) -f docker-compose.image.yml -f docker-compose.ai.yml

WEBABLE_VERSION ?= $(shell tr -d '\n\r' < VERSION 2>/dev/null || echo latest)

# --- Default workflow (no AI downloads) ---

# Linux: install Docker if needed, start Webable, wait until it's up
setup:
	bash scripts/webable-linux-setup.sh

install:
	bash scripts/webable-install.sh

run: up

run-local:
	@test -d .venv || (echo "Run 'make install' first." && exit 1)
	.venv/bin/python -m uvicorn webapp:app --host 127.0.0.1 --port 8000 --reload

# --- Development ---

# Run the test suite (installs test tools into .venv the first time).
test:
	@test -d .venv || python3 -m venv .venv
	@.venv/bin/python -c "import pytest" 2>/dev/null || .venv/bin/python -m pip install -q -r requirements-dev.txt
	.venv/bin/python -m pytest -q

# Rebuild app/static/css/tailwind.css after changing templates (pages fall back to the CDN without it).
css:
	bash scripts/build-css.sh

# CI: fail if the committed Tailwind CSS is out of date.
css-check: css
	git diff --exit-code -- app/static/css/tailwind.css

up:
	$(COMPOSE_CORE) up -d --build

down:
	$(COMPOSE_CORE) down

logs:
	$(COMPOSE_CORE) logs -f

restart: down up

update:
	git pull && $(COMPOSE_CORE) up -d --build

ps:
	$(COMPOSE_CORE) ps

config:
	$(COMPOSE_CORE) config

# --- Optional AI (isolated from install/run) ---

ai:
	bash scripts/webable-ai-setup.sh

ai-run:
	$(COMPOSE_AI) up -d --build

ai-down:
	$(COMPOSE_AI) stop ollama

ai-logs:
	$(COMPOSE_AI) logs -f ollama

# --- GHCR image deploy (no local build) ---

up-image:
	WEBABLE_VERSION=$(WEBABLE_VERSION) $(COMPOSE_IMAGE) up -d

up-image-ai:
	WEBABLE_VERSION=$(WEBABLE_VERSION) $(COMPOSE_IMAGE_AI) up -d

up-watchtower:
	WEBABLE_VERSION=$(WEBABLE_VERSION) $(COMPOSE_IMAGE) -f docker-compose.watchtower.yml up -d

# --- Data / migrations ---

backup:
	bash scripts/webable-backup.sh

migrate:
	bash scripts/webable-migrate.sh

safe-update:
	bash scripts/webable-safe-update.sh

# --- Windows installer (VirtualBox VM) ---

# Build + test the installer in the VM from your uncommitted code; output in dist/windows/. Doesn't publish.
windows-exe:
	bash scripts/windows/vm-build.sh --worktree

# Build the committed code and publish a GitHub release (what the in-app "generate_exe" button does).
windows-release:
	bash scripts/windows/vm-build.sh --publish

# In-app "generate_exe" button: host-side helper, runs as YOUR user (VirtualBox, gh and the VM key are per-user).
install-release-helper:
	mkdir -p $(dir $(RELEASE_HELPER_UNIT))
	sed 's|@REPO_DIR@|$(CURDIR)|g' scripts/webable-release-helper.service > $(RELEASE_HELPER_UNIT)
	systemctl --user daemon-reload
	@# Lets the helper open the VirtualBox window in your desktop session (else it runs headless).
	-systemctl --user import-environment DISPLAY WAYLAND_DISPLAY XAUTHORITY
	systemctl --user enable --now webable-release-helper.service
	@echo "Release helper installed. The 'generate_exe' button in the app is now active."

uninstall-release-helper:
	-systemctl --user disable --now webable-release-helper.service
	rm -f $(RELEASE_HELPER_UNIT)
	systemctl --user daemon-reload

release-helper-logs:
	journalctl --user -u webable-release-helper.service -f

# --- In-app "Restart server" button: host-side helper (needs root for Docker) ---
install-restart-helper:
	sed 's|@REPO_DIR@|$(CURDIR)|g' scripts/webable-restart-helper.service > $(RESTART_HELPER_UNIT)
	systemctl daemon-reload
	systemctl enable --now webable-restart-helper.service
	@echo "Restart helper installed. The 'Restart server' button in the app is now active."

uninstall-restart-helper:
	-systemctl disable --now webable-restart-helper.service
	rm -f $(RESTART_HELPER_UNIT)
	systemctl daemon-reload

restart-helper-logs:
	journalctl -u webable-restart-helper.service -f
