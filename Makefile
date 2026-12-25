SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

repo_dir := $(dir $(lastword $(MAKEFILE_LIST)))
include $(repo_dir)inventory/hosts.mk

ifneq ($(word 2,$(filter test boot install test_deploy deploy,$(MAKECMDGOALS))),)
$(error Select one activation target per invocation)
endif

delivery_goals := worktree review draft-pr
maintenance_goals := merge-plan inspect impact issue-queue weekly weekly-verify lint unit cost verify check-public check-all scan-secrets cost-report cost-gate $(delivery_goals)
ifneq ($(filter $(maintenance_goals),$(MAKECMDGOALS)),)
ifneq ($(words $(MAKECMDGOALS)),1)
$(error Run maintenance checks separately from other goals)
endif
override export REVIEW_NUMBER := $(if $(filter command line,$(origin PR)),$(value PR))
override export MAINT_FORMAT := $(or $(value FORMAT),text)
override export MAINT_CACHE := $(or $(value CACHE),0)
ifneq ($(filter $(delivery_goals),$(MAKECMDGOALS)),)
# Never turn inherited shell settings into write requests.
override export DELIVERY_TASK := $(if $(filter command line,$(origin TASK)),$(value TASK))
override export DELIVERY_BASE := $(if $(filter command line,$(origin BASE)),$(value BASE))
override export DELIVERY_CREATE := $(if $(filter command line,$(origin CREATE)),$(value CREATE))
override export DELIVERY_ISSUE_TASK := $(if $(filter command line,$(origin ISSUE_TASK)),$(value ISSUE_TASK))
override export DELIVERY_PUBLISH := $(if $(filter command line,$(origin PUBLISH)),$(value PUBLISH))
endif
endif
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
local_checks := doctor rollout-plan rollout-test
ifneq ($(filter $(local_checks),$(MAKECMDGOALS)),)
ifneq ($(words $(MAKECMDGOALS)),1)
$(error Run local checks and trials one at a time)
endif
override export DOCTOR_FORMAT := $(or $(value FORMAT),text)
endif
ifneq ($(filter rollout-test,$(MAKECMDGOALS)),)
ifneq ($(origin HOST)/$(origin TARGET)/$(origin RESTORE),command line/command line/command line)
$(error rollout-test requires explicit HOST, TARGET and RESTORE from rollout-plan)
endif
override export ROLLOUT_TARGET := $(value TARGET)
override export ROLLOUT_RESTORE := $(value RESTORE)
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
local_name := $(shell hostname)
LOCAL_HOST := $(or $(local.$(local_name)),$(local_name))
ifeq ($(remote_goals),)
HOST ?= $(LOCAL_HOST)
endif

ifneq ($(filter verify cost eval build check-host $(local_checks) debug test install boot deploy test_deploy plan,$(MAKECMDGOALS)),)
ifneq ($(words $(HOST)),1)
$(error Specify exactly one HOST explicitly)
endif
ifeq ($(filter $(HOSTS),$(HOST)),)
$(error Unknown HOST. Choose one of $(HOSTS))
endif
endif

ifneq ($(filter $(local_checks),$(MAKECMDGOALS)),)
ifneq ($(HOST),$(LOCAL_HOST))
$(error Local check requires HOST=$(LOCAL_HOST))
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
DEPLOY_HOST ?= $(default.$(HOST))
DEPLOY_ELEVATION := $(elevation.$(HOST))

# Compare known aliases and addresses without opening an SSH connection.
# Custom SSH destinations are allowed when no other host claims them.
ssh_name = $(shell bash '$(repo_dir)scripts/ssh-name.sh' '$(subst ','"'"',$(1))')
alias_key = $(if $(findstring :,$(1)),$(call ssh_name,$(1)),$(1))
destination := $(call ssh_name,$(DEPLOY_HOST))
ifeq ($(destination),)
$(error Missing or invalid DEPLOY_HOST. Provide a host or user@address for HOST=$(HOST))
endif
other_hosts := $(filter-out $(HOST),$(HOSTS))
ifneq ($(filter localhost 127.% ::1 [::1],$(destination)),)
$(error Refusing a loopback DEPLOY_HOST. Use a local activation target)
endif
ifneq ($(filter $(foreach h,$(other_hosts),$(h) $(foreach a,$(aliases.$(h)),$(call alias_key,$(a)))),$(destination)),)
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

.PHONY: $(maintenance_goals)
$(delivery_goals):
	@python3 -B scripts/delivery.py '$@'

merge-plan:
	@python3 -I -B scripts/pr_review.py

issue-queue:
	@python3 -I -B scripts/issue_queue.py list

weekly weekly-verify:
	@python3 -I -B scripts/weekly.py '$@'

check-public:
	@nix eval --no-update-lock-file --option allow-import-from-derivation false --json '.#lib.publicHostChecks'

check-all:
	@nix eval --offline --no-update-lock-file --option allow-import-from-derivation false --json '.#lib.hostChecks'

scan-secrets:
	@nix shell --no-update-lock-file --option allow-import-from-derivation false '.#gitleaks' --command python3 -I -B scripts/ci_checks.py scan

cost-gate:
	@python3 -I -B scripts/ci_checks.py gate

cost-report:
	@python3 -I -B scripts/ci_checks.py cost

inspect impact lint unit:
	@python3 -B scripts/maintenance.py '$@'

verify cost:
	@python3 -B scripts/maintenance.py '$@' '$(HOST)'

empty :=
space := $(empty) $(empty)
help:
	@printf '%s\n' \
	  'Usage: make <target> [HOST=$(subst $(space),|,$(HOSTS))]' \
	  '  help / all       Show this help (default; no system changes)' \
	  '  inspect / impact Show inventory or affected hosts for current Git changes' \
	  '  lint / unit      Check syntax and inventory or run offline Python tests' \
	  '  cost             Preview HOST build plan (offline, CACHE=1 queries caches)' \
	  '  verify           Lint, run offline tests and evaluate HOST without building' \
	  '  worktree         Preview codex/TASK at origin/master. CREATE=1 adds the worktree.' \
	  '  review           Compare the task with BASE=origin/master, including local edits' \
	  '  draft-pr         Preview a draft on codex/ including local edits. Publishing needs a clean tree.' \
	  'Use FORMAT=json for maintenance commands. See docs/agent-workflow.org before publishing.' \
	  '  issue-queue      Read owner-authorized GitHub issues without posting or changing labels' \
	  '  weekly           Report GitHub CI, open PRs and public dependencies (read only)' \
	  '  weekly-verify    Verify a weekly patch, package dry run and release digest' \
	  '  check-public     Check six hosts, with assertion-only desktop evaluation' \
	  '  check-all        Evaluate all six toplevels offline with real inputs' \
	  '  scan-secrets     Scan the checkout and optional CI_BASE..HEAD with Gitleaks' \
	  '  cost-report      Compare system plans against CI_BASE or origin/master' \
	  '  cost-gate        Stop automatic delivery on heavy or unknown additions' \
	  '  user-list / user-add NAME=... / user-rotate USER=client-N / user-remove USER=client-N' \
	  '  user-export USER=client-N|all [OUTPUT=...]  Export private VLESS links and QR codes' \
	  '  User commands require HOST=104-vps or HOST=racknerd-vps. Local only, never deploy.' \
	  '  eval             Evaluate HOST without building or changing the lock' \
	  '  build            Build HOST without activation or lock updates' \
	  '  check            Run offline script checks and evaluate all hosts' \
	  '  check-host       Run script tests, focused lint, and evaluate HOST' \
	  '  check-desktop    Test Hyprland shortcuts, packaged Emacs and Org PDF locally' \
	  '  doctor           Inspect this host only, text or FORMAT=json, no activation' \
	  '  rollout-plan     Check local health and preview a pinned system without building' \
	  '  rollout-test     Temporarily activate TARGET with automatic fallback to RESTORE (sudo)' \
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
	  'Remote targets require HOST. Local targets default to the hostname.' \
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
	nix eval --no-update-lock-file --option allow-import-from-derivation false --json '.#lib.hostChecks.$(HOST)'

check-desktop:
	nix build --no-update-lock-file --no-link -L '.#desktop-tests'

doctor:
	@python3 -I -B scripts/doctor.py '$(HOST)'

.PHONY: rollout-plan rollout-test
rollout-plan rollout-test:
	@python3 -I -B scripts/rollout.py '$@' '$(HOST)'

all: help

eval:
	nix eval --no-update-lock-file '.#nixosConfigurations.$(HOST).config.system.build.toplevel.drvPath'

build:
	nix build --no-update-lock-file --no-link --print-out-paths '.#nixosConfigurations.$(HOST).config.system.build.toplevel'

debug:
	nix build --no-update-lock-file --no-link --show-trace --option eval-cache false '.#nixosConfigurations.$(HOST).config.system.build.toplevel' |& nom

test install boot:
	sudo nixos-rebuild $(if $(filter install,$@),switch,$@) --flake '.#$(HOST)' --no-update-lock-file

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
