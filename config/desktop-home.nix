{ inputs, lib, username, pkgs, ... }:
let
  orca-ade = pkgs.callPackage ../packages/orca-ade.nix { };
in
{
  imports = [
    inputs.agent-skills-nix.homeManagerModules.default
    ./hyprland.nix
    ./waybar.nix
    ./swaync.nix
    ./rofi.nix
    ./wlogout.nix
    ./emacs
    ./tmux.nix
    ./bash.nix
    ./git.nix
    ./firefox.nix
    ./chromium.nix
    ./mpv.nix
    ./gnupg.nix
    ./password-store.nix
    ./fcitx.nix
    ./misc.nix
    ./v2rayn-autostart.nix
    ./clipboard-history.nix
  ];

  options.modules.desktop = {
    hyprland = {
      extraMonitorSettings = lib.mkOption {
        type = lib.types.lines;
        default = "";
        description = "Lua configuration for displays attached to this host.";
      };
      compactAnimations = lib.mkEnableOption "shorter Hyprland animations";
      batteryDisplayTimeout = lib.mkEnableOption "the shorter display timeout when running on battery";
      internalDisplay = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        description = "Internal output used by the display power shortcut and keybinding help.";
      };
      showVoxtypeBinding = lib.mkEnableOption "the Voxtype entry in the keybinding help";
    };
    waybar.compact = lib.mkEnableOption "the compact Waybar layout";
    rofi.wallpaper = lib.mkOption {
      type = lib.types.str;
      description = "Wallpaper filename shown by the app launcher.";
    };
    backlightDevice = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = "Backlight device used by the notification center.";
    };
  };

  config = {
    home = {
      inherit username;
      homeDirectory = "/home/${username}";
      packages = [
        (pkgs.callPackage ../packages/browseros-neo.nix { })
        orca-ade
        pkgs.bubblewrap
        pkgs.devenv
      ];
      file = {
        ".local/bin/orca-ade".source = lib.getExe orca-ade;
        # Expose bwrap to Orca FHS processes through their inherited PATH.
        ".local/bin/bwrap".source = lib.getExe pkgs.bubblewrap;
        ".local/share/applications/orca-ade.desktop".source =
          "${orca-ade}/share/applications/orca-ade.desktop";
      };
      sessionVariables.EDITOR = "${pkgs.vim}/bin/vim";
    };

    stylix.targets = {
      rofi.enable = false;
      swaync.enable = false;
      emacs.enable = false;
      firefox.profileNames = [ username ];
      qt.platform = "qtct";
    };

    modules.editors.emacs = {
      enable = true;
      service.enable = true;
    };
    modules.misc.enable = true;
    services.ssh-agent.enable = true;

    programs = {
      home-manager.enable = true;
      agent-skills = {
        enable = true;
        sources.nix-skills = {
          input = "nix-skills";
          subdir = "skills";
        };
        skills.enable = [ "nixpkgs-development" ];
        targets.codex = {
          enable = true;
          dest = ".codex/skills";
          # Manage the selected skill without syncing the entire skills directory.
          structure = "link";
        };
      };

      direnv = {
        enable = true;
        enableZshIntegration = false;
        enableBashIntegration = true;
        nix-direnv.enable = true;
      };
      eza = {
        enable = true;
        enableZshIntegration = false;
        enableBashIntegration = true;
      };
      fzf = {
        enable = true;
        enableZshIntegration = false;
        enableBashIntegration = true;
      };
      ssh = {
        enable = true;
        enableDefaultConfig = false;
        settings = rec {
          oracle-vps = {
            hostname = "130.162.149.210";
            user = "oscar";
          };
          racknerd-vps = {
            hostname = "23.238.90.9";
            user = "root";
            identityFile = "~/.ssh/id_ed25519";
          };
          "104-vps" = raksmart-vps;
          raksmart-vps = {
            hostname = "104.233.232.14";
            user = "root";
          };
        };
      };
    };
  };
}
