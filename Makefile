SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

HOSTS := desktop laptop vps oracle-vps racknerd-vps 104-vps
relay_goals := user-list user-add user-rotate user-remove user-export
ifneq ($(filter $(relay_goals),$(MAKECMDGOALS)),)
ifneq ($(words $(MAKECMDGOALS)),1)
$(error Run one user operation by itself, never alongside deployment)
endif
ifneq ($(words $(value HOST)),1)
$(error Specify HOST=104-vps or HOST=racknerd-vps)
endif
ifeq ($(filter 104-vps racknerd-vps,$(value HOST)),)
$(error Specify HOST=104-vps or HOST=racknerd-vps)
endif
# Do not treat the login name in the inherited USER variable as a client.
override export RELAY_CLIENT := $(if $(filter command line,$(origin USER)),$(value USER))
override export RELAY_NAME := $(if $(filter command line,$(origin NAME)),$(value NAME))
override export RELAY_OUTPUT := $(if $(filter command line,$(origin OUTPUT)),$(value OUTPUT))
override export RELAY_IDENTITY := $(if $(filter command line,$(origin IDENTITY)),$(value IDENTITY))
endif
.PHONY: $(relay_goals)
$(relay_goals):
	@nix shell --no-update-lock-file .#relay-tools -c python3 -I scripts/relay_users.py $(HOST) $(@:user-%=%)

ALLOW_HOST_MISMATCH ?= 0

# Validate before expanding any recipes, including dry runs. Never infer a
# remote configuration from the local hostname or a target-specific default.
remote_goals := $(filter deploy test_deploy plan,$(MAKECMDGOALS))
ifneq ($(filter doctor,$(MAKECMDGOALS)),)
ifneq ($(words $(MAKECMDGOALS)),1)
$(error Run doctor by itself for a read-only health check)
endif
endif
ifneq ($(filter plan,$(remote_goals)),)
ifneq ($(words $(MAKECMDGOALS)),1)
$(error Run plan by itself to preview without making changes)
endif
endif
ifneq ($(origin HOST),undefined)
override HOST := $(strip $(value HOST))
endif
ifneq ($(origin DEPLOY_HOST),undefined)
override DEPLOY_HOST := $(value DEPLOY_HOST)
endif
override BUILD_HOST := $(value BUILD_HOST)
LOCAL_HOST := $(patsubst vivobook-nixos,laptop,$(shell hostname))
ifeq ($(remote_goals),)
HOST ?= $(LOCAL_HOST)
endif

ifneq ($(filter eval build check-host doctor debug test install boot deploy test_deploy plan,$(MAKECMDGOALS)),)
ifneq ($(words $(HOST)),1)
$(error Specify exactly one HOST explicitly)
endif
ifeq ($(filter $(HOSTS),$(HOST)),)
$(error Unknown HOST. Choose one of $(HOSTS))
endif
endif

ifneq ($(filter doctor,$(MAKECMDGOALS)),)
ifneq ($(HOST),$(LOCAL_HOST))
$(error Doctor only inspects the local host $(LOCAL_HOST))
endif
endif

ifneq ($(filter test install boot,$(MAKECMDGOALS)),)
ifneq ($(HOST),$(LOCAL_HOST))
ifneq ($(ALLOW_HOST_MISMATCH),1)
$(error Refusing local activation of $(HOST) on $(LOCAL_HOST). Set ALLOW_HOST_MISMATCH=1 for an intentional migration)
endif
endif
endif

ifneq ($(remote_goals),)
default.laptop := oscar@192.168.1.7
default.oracle-vps := root@oracle-vps
default.racknerd-vps := root@racknerd-vps
default.104-vps := root@104-vps
DEPLOY_HOST ?= $(default.$(HOST))
DEPLOY_ELEVATION := $(if $(filter laptop,$(HOST)),--ask-sudo-password)

# Compare known aliases and addresses without opening an SSH connection.
# Custom SSH destinations are allowed when no other host claims them.
aliases.laptop := vivobook-nixos mylaptop 192.168.1.7 100.85.105.99
aliases.vps := 47.79.20.252
aliases.oracle-vps := 130.162.149.210
aliases.racknerd-vps := racknerd-vps-via-104 23.238.90.9 2607:9d00:2000:307::45ce:7c0c 2607:9d00:2000:0307::45ce:7c0c
aliases.104-vps := raksmart-vps 104-vps-oscar 104.233.232.14 100.81.103.90
ssh_name = $(shell endpoint='$(subst ','"'"',$(1))'; \
  pattern='^([a-zA-Z0-9_.][a-zA-Z0-9_.-]*@)?([a-zA-Z0-9_][a-zA-Z0-9_.-]*|[0-9a-fA-F:]*:[0-9a-fA-F:]+|\[[0-9a-fA-F:]+\])$$'; \
  if [[ $$endpoint =~ $$pattern ]]; then name=$${endpoint#*@}; name=$${name%.}; printf '%s' "$${name,,}"; fi)
destination := $(call ssh_name,$(DEPLOY_HOST))
ifeq ($(destination),)
$(error Missing or invalid DEPLOY_HOST. Provide a host or user@address for HOST=$(HOST))
endif
other_hosts := $(filter-out $(HOST),$(HOSTS))
ifneq ($(filter localhost 127.% ::1 [::1],$(destination)),)
$(error Refusing a loopback DEPLOY_HOST. Use a local activation target)
endif
ifneq ($(filter $(foreach h,$(other_hosts),$(h) $(aliases.$(h))),$(destination)),)
$(error DEPLOY_HOST belongs to a different host than HOST=$(HOST))
endif
ifneq ($(BUILD_HOST),)
ifeq ($(call ssh_name,$(BUILD_HOST)),)
$(error Invalid BUILD_HOST. Provide a host or user@builder)
endif
endif
# nixos-rebuild treats --build-host localhost as SSH, not a local build.
BUILD_HOST_FLAGS := $(if $(filter-out localhost,$(BUILD_HOST)),--build-host '$(BUILD_HOST)')
deploy_command = nixos-rebuild $(if $(filter test_deploy,$@),test,switch) \
  --flake '.\#$(HOST)' --no-update-lock-file --target-host '$(DEPLOY_HOST)' \
  $(BUILD_HOST_FLAGS) $(DEPLOY_ELEVATION) --verbose
endif

help:
	@printf '%s\n' \
	  'Usage: make <target> [HOST=desktop|laptop|vps|oracle-vps|racknerd-vps|104-vps]' \
	  '  help / all       Show this help (default; no system changes)' \
	  '  user-list / user-add NAME=... / user-rotate USER=client-N / user-remove USER=client-N' \
	  '  user-export USER=client-N|all [OUTPUT=...]  Export private VLESS links and QR codes' \
	  '  User commands require HOST=104-vps or HOST=racknerd-vps. Local only, never deploy.' \
	  '  eval             Evaluate HOST without building or changing the lock' \
	  '  build            Build HOST without activation or lock updates' \
	  '  check            Run offline script checks and evaluate all hosts' \
	  '  check-host       Run script tests, focused lint, and evaluate HOST' \
	  '  check-desktop    Test Hyprland shortcuts, packaged Emacs and Org PDF locally' \
	  '  doctor           Inspect this host only, without activation or remote probes' \
	  '  debug            Build with tracing and nix-output-monitor' \
	  '  test             Temporarily activate HOST (sudo)' \
	  '  install          Switch to HOST permanently (sudo)' \
	  '  boot             Prepare HOST for the next boot (sudo)' \
	  '  update           Update all inputs; do not build or activate' \
	  '  update-secrets   Update only the mysecrets input' \
	  '  archive          Archive the locked flake inputs' \
	  '  list-generations Show system generation history' \
	  '  list-packages    Query available packages with nix-env' \
	  '  clean            Delete system history older than 7d and run GC' \
	  '  cleanup          Delete old system/user generations and run GC' \
	  '  test_deploy      Temporarily activate HOST on DEPLOY_HOST' \
	  '  deploy           Switch HOST on DEPLOY_HOST permanently' \
	  '  plan             Preview the permanent deployment command without SSH' \
	  'Remote targets require HOST. Local targets default to the hostname (vivobook-nixos maps to laptop).' \
	  'Local activation requires HOST to match the hostname unless ALLOW_HOST_MISMATCH=1.' \
	  'clean / cleanup remove rollback history; neither activates a system.' \
	  'Deployment: make test_deploy HOST=oracle-vps (or make deploy HOST=oracle-vps)' \
	  'Vivobook: make deploy HOST=laptop (prompts for remote sudo password)' \
	  'RackNerd, Oracle and 104 use their configured SSH aliases. For vps and desktop, set DEPLOY_HOST explicitly.' \
	  'BUILD_HOST empty or localhost builds locally; set user@builder for remote builds.' \
	  'Override deployment variables: DEPLOY_HOST=user@address BUILD_HOST=user@builder'

check:
	nix flake check --no-update-lock-file

check-host:
	nix build --no-update-lock-file --no-link '.#checks.x86_64-linux.script-tests' '.#checks.x86_64-linux.bootstrap-lint' '.#checks.x86_64-linux.workflow-lint'
	$(MAKE) eval HOST='$(HOST)'

check-desktop:
	nix build --no-update-lock-file --no-link -L '.#desktop-tests'

doctor:
	@python3 -I -B scripts/doctor.py '$(HOST)'

all: help

eval:
	nix eval --no-update-lock-file '.#nixosConfigurations.$(HOST).config.system.build.toplevel.drvPath'

build:
	nix build --no-update-lock-file --no-link --print-out-paths '.#nixosConfigurations.$(HOST).config.system.build.toplevel'

debug:
	nix build --no-update-lock-file --no-link --show-trace --option eval-cache false '.#nixosConfigurations.$(HOST).config.system.build.toplevel' |& nom

install: REBUILD_ACTION = switch

test install boot:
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

plan:
	@printf '%s\n' "$(deploy_command)"

test_deploy deploy:
	$(deploy_command)

.PHONY: help all check check-host check-desktop doctor eval build debug test install boot update update-secrets archive cleanup clean list-generations list-packages plan test_deploy deploy
