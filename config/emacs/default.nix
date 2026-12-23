
{
  config,
  pkgs,
  lib,
  ...
}:
with lib; let
  cfg = config.modules.editors.emacs;
  piAgent = pkgs.callPackage ../../packages/pi-coding-agent.nix {};
  metaAgentShell = (pkgs.emacsPackagesFor pkgs.emacs-pgtk).callPackage ../../packages/meta-agent-shell.nix {};

in {

  options.modules.editors.emacs = {
    enable = mkOption {
      type = types.bool;
      default = false;
      description = ''
        Enable emacs configuration.
      '';
    };
    service = {
      enable = mkOption {
        type = types.bool;
        default = false;
        description = ''
          Enable systemd user service for Emacs.
        '';
      };
    };

    personal = rec {
      enable = mkOption {
        type = types.bool;
        default = false;
        description = ''
          Enable to fetch personal emacs configuration from github.
        '';
      };

      forgeUrl = mkOption {
        type = types.str;
        default = "git@github.com:";
      };
      configEmacsRepoUrl = mkOption {
        type = types.str;
        default = "${forgeUrl.default}fymen/.emacs.d.git";
      };
    };
  };

  config = mkIf cfg.enable {

    programs.emacs.package = import ./package.nix {inherit pkgs metaAgentShell;};

    home.file.".emacs.d/emacs.org".source = ./emacs.org;
    home.file.".emacs.d/elfeed.org".source = ./elfeed.org;

    services.emacs = mkIf cfg.service.enable {
      enable = true;
      package = config.programs.emacs.package;
      startWithUserSession = "graphical";
    };

    home.activation = mkIf cfg.personal.enable {
      installPersonalEmacsConfig = hm.dag.entryAfter ["writeBoundary"] ''
        PATH=$PATH:${lib.makeBinPath [pkgs.git]}

        if [ ! -d "$HOME/.emacs.d" ]; then
           git clone ${cfg.personal.configEmacsRepoUrl} $HOME/.emacs.d
        fi
      '';
    };

    home.packages = with pkgs; [
      config.programs.emacs.package

      # Language servers used by the configured C/C++ and TypeScript hooks.
      clang-tools
      typescript-language-server
      typescript
      # agent-shell speaks ACP through this adapter, rather than the Codex CLI.
      codex-acp
      metaAgentShell
      piAgent
      (pi-acp.override { pi-coding-agent = piAgent; })
      codex
      (callPackage ../../packages/rex.nix {})

      # Org's standard preamble, the Chinese article/book classes and wrapped code.
      (texliveSmall.withPackages (ps: with ps; [ wrapfig capt-of ctex xecjk fvextra ]))

      ditaa
      plantuml

      (aspellWithDicts (dicts: [dicts.en]))
      emacs-all-the-icons-fonts

      (pkgs.writeShellScriptBin "espad" ''
        emacsclient --alternate-editor='false' --no-wait --create-frame --frame-parameters='(quote (name . "scratchpad"))'
      '')
    ];

    home.shellAliases = {
      ee = "emacsclient -t";
      ec = "emacsclient -c";
    };
  };
}
