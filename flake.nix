{
  description = "NixOS Flake Configuration";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";
    home-manager.url = "github:nix-community/home-manager";
    home-manager.inputs.nixpkgs.follows = "nixpkgs";
    agent-skills-nix = {
      url = "github:Kyure-A/agent-skills-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    nix-skills = {
      url = "github:olafkfreund/nix-skills";
      flake = false;
    };
    stylix = {
      url = "github:danth/stylix";
      inputs.nixpkgs.follows = "nixpkgs";
      # Firefox Color is disabled in config/firefox.nix; avoid its NUR input.
      inputs.nur.follows = "";
    };

    hermes-agent.url = "git+https://github.com/NousResearch/hermes-agent.git?ref=refs/tags/v1.0.1&shallow=1";
    
    # Pin the source archive directly to avoid GitHub API rate limits.
    codex-desktop-linux.url = "https://codeload.github.com/ilysenko/codex-desktop-linux/tar.gz/ced5b577ab24df0360959fe86a83a26b97eabfbd";

    hypruse = {
      url = "github:IlyasKhallouki/hypruse";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    disko = {
      url = "https://codeload.github.com/nix-community/disko/tar.gz/2e99380b326b8007a24c3ab27551a9de8c652e1c";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    agenix = {
      url = "github:ryantm/agenix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    comin = {
      url = "github:nlewo/comin";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    emacs-overlay = {
      url  = "github:nix-community/emacs-overlay";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # Personal secrets
    mysecrets = {
      url = "git+ssh://git@github.com/fymen/secrets?ref=main";
      flake = false;
    };

  };

  outputs = { nixpkgs, home-manager, ... } @inputs:
    let
      # Share non-secret host metadata with the offline planner and Make.
      hosts = builtins.fromJSON (builtins.readFile ./inventory/hosts.json);
      mkHost = hostname: {
        system, username, useHomeManager, useStylix, useAgenix,
        allowSystemSubstitutes, useComin, ci, ...
      }:
        nixpkgs.lib.nixosSystem {
          inherit system;
          specialArgs = {
            inherit system inputs username;
            host = hostname;
          };
          modules = [
            ./hosts/${hostname}/configuration.nix
          ]
          ++ nixpkgs.lib.optionals allowSystemSubstitutes [
            # Reuse complete systems published by the VPS cache workflow.
            { system.systemBuilderArgs.allowSubstitutes = true; }
          ]
          ++ nixpkgs.lib.optionals useComin [
            inputs.comin.nixosModules.comin
            ./system/comin-acceptance.nix
            {
              services.comin = {
                enable = true;
                exporter = {
                  listen_address = "127.0.0.1";
                  port = 4243;
                  openFirewall = false;
                };
                remotes = [{
                  name = "origin";
                  url = "https://github.com/fymen/play-with-nixOS.git";
                  branches = {
                    main = {
                      name = "deploy/${hostname}";
                      operation = if ci == "boot" then "boot" else "switch";
                    };
                  } // nixpkgs.lib.optionalAttrs (ci == "boot") {
                    # Never let the default testing branch activate a live session.
                    testing.name = "";
                  };
                }];
              };
            }
          ]
          ++ nixpkgs.lib.optionals useStylix [
            inputs.stylix.nixosModules.stylix
          ]
          ++ nixpkgs.lib.optionals useAgenix [
            inputs.agenix.nixosModules.default
          ]
          ++ nixpkgs.lib.optionals useHomeManager [
            home-manager.nixosModules.home-manager
            {
              home-manager.extraSpecialArgs = {
                inherit username inputs;
                host = hostname;
              };
              home-manager.useGlobalPkgs = true;
              home-manager.useUserPackages = true;
              home-manager.backupFileExtension = "hm_backup";
              home-manager.users.${username} = import ./hosts/${hostname}/home.nix;
            }
          ];
        };
    in
    {
      nixosConfigurations = builtins.mapAttrs mkHost hosts;
      lib.hostChecks = builtins.mapAttrs (name: spec: import ./checks/hosts.nix {
        inherit name spec;
        inherit (nixpkgs) lib;
        host = inputs.self.nixosConfigurations.${name};
      }) hosts;

      # Only the desktop toplevel requires mysecrets. Keep the actual modules
      # and assertions in public CI without substituting a fake input.
      lib.publicHostChecks =
        assert builtins.attrNames hosts == [ "104-vps" "desktop" "laptop" "oracle-vps" "racknerd-vps" "vps" ];
        builtins.mapAttrs (name: result:
          if name == "desktop" then
            assert builtins.all (a: a.assertion) inputs.self.nixosConfigurations.desktop.config.assertions;
            { inherit (result) checks; scope = "assertions"; }
          else result // { scope = "toplevel"; }
        ) inputs.self.lib.hostChecks;

      packages.x86_64-linux =
        let
          system = "x86_64-linux";
          pkgs = import nixpkgs {
            inherit system;
            overlays = [ inputs.emacs-overlay.overlay ];
          };
        in {
          inherit (pkgs) gitleaks;
          configured-emacs = import ./config/emacs/package.nix { inherit pkgs; };
          relay-tools = pkgs.buildEnv {
            name = "relay-tools";
            paths = [ pkgs.python3 pkgs.age pkgs.openssl.bin pkgs.qrencode ];
            pathsToLink = [ "/bin" ];
          };
          # Opt-in local integration tests. Public checks need no desktop secrets.
          desktop-tests = import ./checks/desktop.nix {
            desktop = inputs.self.nixosConfigurations.desktop;
          };
          douyin-data-review = pkgs.callPackage ./packages/douyin-data-review.nix { };
          douyin-open-cli = (import nixpkgs {
            inherit system;
            config.allowUnfreePredicate = pkg: nixpkgs.lib.getName pkg == "douyin-open-cli";
          }).callPackage ./packages/douyin-open-cli.nix { };
          yxer = (import nixpkgs {
            inherit system;
            config.allowUnfreePredicate = pkg: nixpkgs.lib.getName pkg == "yxer";
          }).callPackage ./packages/yxer.nix { };
          hypruse = import ./packages/hypruse.nix {
            inherit (inputs) hypruse;
            inherit system;
          };
          strata-qwen4-service = import ./packages/strata-qwen4-service.nix {
            pkgs = import nixpkgs {
              inherit system;
              config.allowUnfreePredicate = pkg: nixpkgs.lib.getName pkg == "strata-q4-lite-cuda13";
            };
          };
          rex = (import nixpkgs {
            inherit system;
            config.allowUnfreePredicate = pkg: nixpkgs.lib.getName pkg == "rex";
          }).callPackage ./packages/rex.nix { };
          v2raya = pkgs.callPackage ./packages/v2raya.nix { };
          wofi-pass = pkgs.callPackage ./packages/wofi-pass.nix { };
        };

      checks.x86_64-linux.script-tests =
        let
          pkgs = import nixpkgs { system = "x86_64-linux"; };
          python = pkgs.python3.withPackages (ps: [ ps.defusedxml ps.requests ]);
        in
        pkgs.runCommand "offline-script-tests" {
          nativeBuildInputs = [ python pkgs.gnumake pkgs.gitMinimal ];
          RELAY_MONITOR = ./system/relay-monitor/monitor.py;
          XIANYU_BOOTSTRAP = ./deploy/xianyu-ubuntu/xianyu-bootstrap.py;
        } ''
          export PYTHONDONTWRITEBYTECODE=1
          export HOME="$TMPDIR"
          # Mirror only the public files used by the offline test suite.
          # Keep the checkout distinct from TMPDIR for private export tests.
          mkdir checkout
          cd checkout
          cp -r ${./scripts} scripts
          ln -s ${./inventory} inventory
          ln -s ${./Makefile} Makefile
          python -m unittest discover -s scripts -p 'test_*.py'
          touch "$out"
        '';

      checks.x86_64-linux.bootstrap-lint =
        let pkgs = import nixpkgs { system = "x86_64-linux"; };
        in pkgs.runCommand "bootstrap-config-lint" { nativeBuildInputs = [ pkgs.statix ]; } ''
          statix check ${./config/misc.nix}
          touch "$out"
        '';

      checks.x86_64-linux.workflow-lint =
        let pkgs = import nixpkgs { system = "x86_64-linux"; };
        in pkgs.runCommand "workflow-lint" { nativeBuildInputs = [ pkgs.actionlint ]; } ''
          mkdir -p .git .github
          cp -r ${./.github/workflows} .github/workflows
          actionlint .github/workflows/*.yml
          touch "$out"
        '';

      devShells.x86_64-linux.default =
        let pkgs = import nixpkgs { system = "x86_64-linux"; };
        in pkgs.mkShell {
          packages = [
            (pkgs.python3.withPackages (ps: [ ps.defusedxml ps.requests ]))
            pkgs.statix
            pkgs.alejandra
            pkgs.gnumake
          ];
        };
    };

}
