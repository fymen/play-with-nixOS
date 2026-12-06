# Repository Guidelines

## Project Overview

Declarative NixOS systems and Home Manager environments for `desktop`, `laptop`,
`vps`, `oracle-vps`, `racknerd-vps`, and `104-vps` (all `x86_64-linux`).
Read [agents.org](agents.org) for detailed guidance and the matching guide under
`skills/{nixos-config,emacs-config,hyprland-desktop}/SKILL.md`. For package
searches, follow the [Nix package search brief](skills/nixos-config/SKILL.md#nix-搜包简报).
Current code and `Makefile` take precedence over historical documentation.

## File Links in TRAMP Sessions

当我在会话中注明 TRAMP 时，把仓库文件引用写成 Markdown 链接，目标使用相对于仓库根目录的路径，例如 [Emacs 配置](config/emacs/emacs.org#L2026)。

## Architecture & Data Flow

- `flake.nix` maps the `hosts` capability records through `mkHost` into
  `nixosConfigurations`. Each system imports `hosts/<host>/configuration.nix`;
  Home Manager, Stylix, and agenix are appended only when enabled for that host.
- Home Manager hosts import `hosts/<host>/home.nix` and share system `pkgs` and
  overlays. NixOS injects `system`, `inputs`, `username`, and `host` through
  `specialArgs`; Home Manager receives the latter three through `extraSpecialArgs`.
  Use `pkgs.stdenv.hostPlatform.system` in user modules.
- Imports compose configuration; they do not necessarily enable it. Shared
  modules expose typed options and guard configuration with `lib.mkIf`.
  New modules and packages need explicit imports or `pkgs.callPackage` callers.
- Evaluation produces derivations; builds realize packages/configuration without
  applying them. Activation links files and runs mutable hooks; systemd then owns
  long-running services. Build success does not prove activation or runtime success.
- Emacs follows `emacs.org` → `emacsWithPackagesFromUsePackage` → packaged init and
  dependencies. Edit active Org source blocks, never generated init/store files.
  Encrypted secrets enter services through runtime paths, not plaintext Nix strings.

## Key Directories

- `hosts/`: host-specific system/user composition, hardware, variables, secrets.
- `system/`: shared system settings/services; `modules/`: reusable driver options.
- `config/`: Home Manager applications, graphical-session services, desktop assets.
- `packages/`: custom derivations/patches; `scripts/`: packaged helpers and Python tests.
- `deploy/xianyu-ubuntu/`: separate Ubuntu Docker Compose deployment, not a flake host.
- `docs/`, root `Readme.org`, and `skills/`: operational notes and focused workflows;
  `samples/` contains examples, not the main development environment.

## Development Commands

Run from the repository root; select the affected host explicitly:

```sh
nix develop --no-update-lock-file
make                              # Help only
make eval HOST=desktop             # Evaluate without activation
make build HOST=desktop            # Build; no activation, lock update, or result link
make check-host HOST=desktop       # Script tests + focused lint + host evaluation
make check                        # Flake checks + evaluation of all seven hosts
python3 -B -m unittest discover -s scripts -p 'test_*.py' -v
statix check config/misc.nix       # Example focused lint
alejandra path/to/changed.nix      # Format only relevant files
```

`make test HOST=desktop` **temporarily activates the system**, not unit tests.
`make install HOST=desktop` permanently switches it. `make test_deploy HOST=oracle-vps`
and `make deploy HOST=oracle-vps` activate remotely; override `DEPLOY_HOST` and
`BUILD_HOST` as needed. Empty/`localhost` `BUILD_HOST` builds locally.
Activation/deployment requires explicit task authorization.

`make update` updates all inputs; prefer `nix flake update <input>` for scoped
changes. `make update-secrets` updates only `mysecrets`. Cleanup targets delete
rollback history. Do not use updates or cleanup as validation.

## Code Conventions & Common Patterns

- Use two-space Nix indentation, descriptive kebab-case filenames, and nearby
  conventions. Follow existing `nixpkgs.follows` choices; preserve unrelated changes,
  hardware identities, and `system.stateVersion`/`home.stateVersion`.
- Reuse namespaced options (`modules.editors.emacs`, `drivers.nvidia`) with
  `mkEnableOption`/`mkOption`, `cfg`, and `mkIf`; use `mkDefault` for overridable defaults.
- Home activation uses `lib.hm.dag.entryAfter`; graphical user services can reuse
  `config/session-service.nix`. Do not mix NixOS's `serviceConfig`/`wantedBy` syntax
  with Home Manager's `Service`/`Install` units.
- Inject script dependencies and executable paths through Nix wrappers. Escape shell
  interpolation inside Nix strings as `''${...}`; preserve existing shell strict mode.
- Python helpers use explicit timeouts, temporary-file replacement for state, and
  restrictive credential permissions. Daily reports use locking/idempotency markers;
  only mark delivery successful after the external command succeeds. Preserve mocked
  external boundaries in tests. The Weixin login helper bridges async APIs with
  `asyncio.run`; do not introduce a repository-wide async framework.
- Keep mutable login/session state outside the Nix store. Keep credentials encrypted
  with agenix/private `mysecrets`; never expose plaintext in code, logs, or commits.
  Prefer focused Conventional Commits such as `fix: correct desktop scaling`.

## Important Files

- `flake.nix`, `flake.lock`: composition, pinned inputs, checks, and development shell.
- `Makefile`: command side effects and deployment defaults.
- `hosts/<host>/{configuration,home,variables}.nix`: relevant host wiring where present.
- `config/emacs/{default.nix,emacs.org}`: Emacs packaging and literate source.
- `config/{hermes,misc}.nix`: runtime dependency injection, scheduler
  activation, and graphical-login repository bootstrap. Existing clone paths are preserved.
- `hosts/<host>/secrets/default.nix`: encrypted secret references where present.

## Runtime/Tooling Preferences

Use Nix with `nix-command`/flakes and Bash for Make recipes. The development shell
supplies Python with `requests`/`defusedxml`, Statix, Alejandra, and GNU Make;
`make debug` additionally needs `nom`. There is no root Node/Bun package workflow.
Follow individual derivations for application-specific runtimes.

Declare desktop user Python libraries through `python3.withPackages` in
`hosts/desktop/home.nix`, not pip into the managed environment. Use project-local
dependency files/dev shells for unrelated projects. Private `mysecrets` fetches
require SSH access; report access or input/lock mismatches rather than substituting
fake secrets or silently refreshing dependencies. Git-backed flakes may omit
untracked new files.

## Testing & QA

- `scripts/test_*.py` uses standard-library `unittest`, temporary directories, and
  mocked HTTP/model/subprocess/adapter calls. Tests must remain offline and avoid
  real login, message delivery, or persistent user-state writes.
- Flake `script-tests` supplies Python dependencies, isolates `HOME`, and disables
  bytecode. `bootstrap-lint` checks only `config/misc.nix`;
  it is not repository-wide lint. No coverage threshold is configured.
- Run the narrowest relevant test, then evaluate/build affected hosts. Shared
  modules may require multiple hosts. Full system builds are separate from
  `make check`; acquiring Nix inputs can still require network access.
- For Emacs changes, also check active Lisp blocks with the reader/`check-parens`.
  Verify visible UI changes on the actual surface when authorized. Report evaluation,
  build, activation, and runtime results separately.
- Do not execute deployment bootstrap scripts as harmless checks:
  `deploy/xianyu-ubuntu/xianyu-bootstrap.py` mutates credentials/database state.
