SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

LOCAL_HOST := $(shell hostname)
HOST ?= $(LOCAL_HOST)
ALLOW_HOST_MISMATCH ?= 0
DEPLOY_HOST ?= $(if $(filter racknerd-vps oracle-vps 104-vps,$(HOST)),root@$(HOST))
ifeq ($(HOST),laptop)
DEPLOY_HOST := $(or $(DEPLOY_HOST),oscar@192.168.1.7)
DEPLOY_ELEVATION := --ask-sudo-password
endif
BUILD_HOST ?=
# nixos-rebuild treats --build-host localhost as SSH, not a local build.
BUILD_HOST_FLAGS = $(if $(filter-out localhost,$(strip $(BUILD_HOST))),--build-host '$(BUILD_HOST)')

help:
	@printf '%s\n' \
	  'Usage: make <target> [HOST=desktop|laptop|vps|oracle-vps|racknerd-vps|104-vps]' \
	  '  help / all       Show this help (default; no system changes)' \
	  '  eval             Evaluate HOST without building or changing the lock' \
	  '  build            Build HOST without activation or lock updates' \
	  '  check            Run offline script checks and evaluate all hosts' \
	  '  check-host       Run script tests, focused lint, and evaluate HOST' \
	  '  debug            Build with tracing and nix-output-monitor' \
	  '  test             Temporarily activate HOST (sudo)' \
	  '  install          Switch to HOST permanently (sudo)' \
	  '  boot             Prepare HOST for the next boot (sudo)' \
	  '  update           Update all inputs; do not build or activate' \
	  '  update-secrets   Update only the mysecrets input' \
	  '  archive          Archive the locked flake inputs' \
	  '  list-generations Show system generation history' \
	  '  list-packages    Query available packages with nix-env' \
	  '  clean          Delete system history older than 7d and run GC' \
	  '  cleanup            Delete old system/user generations and run GC' \
	  '  test_deploy      Temporarily activate HOST on DEPLOY_HOST' \
	  '  deploy           Switch HOST on DEPLOY_HOST permanently' \
	  'HOST defaults to racknerd-vps for deployment, otherwise the local hostname.' \
	  'Local activation requires HOST to match the hostname unless ALLOW_HOST_MISMATCH=1.' \
	  'clean / cleanup remove rollback history; neither activates a system.' \
	  'Deployment: make test_deploy HOST=oracle-vps (or make deploy HOST=oracle-vps)' \
	  'Vivobook: make deploy HOST=laptop (prompts for remote sudo password)' \
	  'RackNerd, Oracle and 104 use their configured SSH aliases. For vps, set DEPLOY_HOST explicitly.' \
	  'BUILD_HOST empty or localhost builds locally; set user@builder for remote builds.' \
	  'Override deployment variables: DEPLOY_HOST=user@address BUILD_HOST=user@builder'

check:
	nix flake check --no-update-lock-file

check-host:
	nix build --no-update-lock-file --no-link '.#checks.x86_64-linux.script-tests' '.#checks.x86_64-linux.bootstrap-lint'
	$(MAKE) eval HOST='$(HOST)'

all: help

eval:
	nix eval --no-update-lock-file '.#nixosConfigurations.$(HOST).config.system.build.toplevel.drvPath'

build:
	nix build --no-update-lock-file --no-link '.#nixosConfigurations.$(HOST).config.system.build.toplevel'

debug:
	nix build --no-update-lock-file --no-link --show-trace --option eval-cache false '.#nixosConfigurations.$(HOST).config.system.build.toplevel' |& nom

install: REBUILD_ACTION = switch

test install boot:
	@if [[ '$(HOST)' != '$(LOCAL_HOST)' && '$(ALLOW_HOST_MISMATCH)' != 1 ]]; then \
	  printf 'Refusing local activation of %s on %s. Set ALLOW_HOST_MISMATCH=1 to proceed intentionally.\n' '$(HOST)' '$(LOCAL_HOST)' >&2; \
	  exit 1; \
	fi
	sudo nixos-rebuild $(or $(REBUILD_ACTION),$@) --flake '.#$(HOST)' --no-update-lock-file

update:
	nix flake update

update-secrets:
	nix flake update mysecrets

archive:
	nix flake archive --no-update-lock-file

clean:
	sudo nix profile wipe-history --older-than 7d --profile /nix/var/nix/profiles/system
	sudo nix store gc

cleanup:
	sudo nix-collect-garbage -d # System: removes old generations
	nix-collect-garbage -d # User: removes old generations

list-generations:
	nix profile history --profile /nix/var/nix/profiles/system

list-packages:
	nix-env -qa

# Command-line HOST takes precedence over this deployment default.
test_deploy deploy: HOST = racknerd-vps
test_deploy: REBUILD_ACTION = test
deploy: REBUILD_ACTION = switch

test_deploy deploy:
	@if [[ -z '$(strip $(DEPLOY_HOST))' ]]; then \
	  printf 'Set DEPLOY_HOST=user@address to deploy HOST=%s.\n' '$(HOST)' >&2; \
	  exit 1; \
	fi
	@printf 'Deploying %s to %s (%s)\n' '$(HOST)' '$(DEPLOY_HOST)' '$(REBUILD_ACTION)'
	nixos-rebuild $(REBUILD_ACTION) --flake '.#$(HOST)' --no-update-lock-file --target-host '$(DEPLOY_HOST)' $(BUILD_HOST_FLAGS) $(DEPLOY_ELEVATION) --verbose

.PHONY: help all check check-host eval build debug test install boot update update-secrets archive cleanup clean list-generations list-packages test_deploy deploy
