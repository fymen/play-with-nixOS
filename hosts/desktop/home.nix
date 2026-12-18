{
  config,
  lib,
  pkgs,
  inputs,
  username,
  ...
}:
let
  douyin-open-cli = pkgs.callPackage ../../packages/douyin-open-cli.nix { };
  yxer = pkgs.callPackage ../../packages/yxer.nix { };
  # Set to false to reserve the GPU for Motion across reboots.
  strataAutostart = true;
  strataQwen4 = import ../../packages/strata-qwen4-service.nix { inherit pkgs; };
  strataUnit = "${strataQwen4}/share/systemd/user/strata-qwen4.service";
  cudaPkgs = import inputs.nixpkgs {
    inherit (pkgs.stdenv.hostPlatform) system;
    config = {
      allowUnfree = true;
      cudaSupport = true;
    };
  };

in
{
  imports = [
    ../../config/hermes.nix
    ../../config/voxtype.nix
    inputs.omp.homeManagerModules.default
    ../../config/desktop-home.nix
  ];

  modules.desktop = {
    hyprland = {
      inherit (import ./variables.nix) extraMonitorSettings;
      compactAnimations = true;
      showVoxtypeBinding = true;
    };
    waybar.compact = true;
    rofi = { inherit (import ./variables.nix) wallpaper; };
  };

  # The desktop launcher uses Kitty; let Stylix apply its fonts and colors too.
  programs.kitty = {
    enable = true;
    settings.window_padding_width = 8;
  };

  dconf.enable = true;

  dconf.settings = {
    "org/gnome/system/proxy".mode = "none";
    "org/gnome/desktop/interface" = {
      toolkit-accessibility = true;
    };
  };

  programs.omp.enable = true;

  # Keep Codex's mutable settings (models, login and other MCP servers) intact.
  # Register the pinned Hyprland server again when its Nix store path changes.
  # Skills are managed separately; activation must not overwrite read-only skills.
  home.activation.codexComputerUse = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
    run ${lib.getExe pkgs.codex} mcp add hypruse \
      --env HYPRUSE_SCREENSHOT_MODE=image \
      -- ${lib.getExe config.programs.hypruse.package}
  '';

  stylix.targets.fcitx5.enable = false;

  programs.firefox.profiles.${username}.settings = {
    # Follow Wayland's 150% display scale instead of forcing a 1.2 pixel ratio.
    "layout.css.devPixelsPerPx" = "-1.0";
    # CSS pixels; override Stylix's terminal-sized monospace default here.
    "font.size.variable.x-western" = lib.mkForce 16;
    "font.size.monospace.x-western" = lib.mkForce 14;
    "font.minimum-size.x-western" = 12;
    "font.size.variable.zh-CN" = 16;
    "font.size.monospace.zh-CN" = 14;
    "font.minimum-size.zh-CN" = 12;
    "font.size.variable.zh-TW" = 16;
    "font.size.monospace.zh-TW" = 14;
    "font.minimum-size.zh-TW" = 12;
    "font.size.variable.zh-HK" = 16;
    "font.size.monospace.zh-HK" = 14;
    "font.minimum-size.zh-HK" = 12;
  };

  # Both local models use the same llama.cpp router.
  # Keep Pi's settings/auth files writable and preserve the default cloud model.
  # home.file.".pi/agent/models.json".text = builtins.toJSON {
  #   "$schema" = "https://pi.dev/schemas/models.schema.json";
  #   providers.local-llama = {
  #     name = "Local llama.cpp";
  #     baseUrl = "http://127.0.0.1:8080/v1";
  #     api = "openai-completions";
  #     # Local-only service credential, shared with services.llama-cpp.
  #     apiKey = "minicpm-local";
  #     authHeader = true;
  #     models = [
  #       {
  #         id = "minicpm-v-4.7-35b-a3b";
  #         name = "MiniCPM-V 4.7 35B-A3B (local)";
  #         reasoning = false;
  #         input = [ "text" "image" ];
  #         contextWindow = 65536;
  #         maxTokens = 8192;
  #         cost = { input = 0; output = 0; cacheRead = 0; cacheWrite = 0; };
  #         compat = {
  #           supportsStore = false;
  #           supportsDeveloperRole = false;
  #           supportsReasoningEffort = false;
  #           maxTokensField = "max_tokens";
  #         };
  #       }
  #       {
  #         id = "inkling";
  #         name = "inkling(local)";
  #         reasoning = false;
  #         input = [ "text" "image" ];
  #         contextWindow = 65536;
  #         maxTokens = 8192;
  #         cost = { input = 0; output = 0; cacheRead = 0; cacheWrite = 0; };
  #         compat = {
  #           supportsStore = false;
  #           supportsDeveloperRole = false;
  #           supportsReasoningEffort = false;
  #           maxTokensField = "max_tokens";
  #         };
  #       }

  #     ];

  #   };

  # };


  # Supply a complete icon theme for GTK trays and application launchers.
  gtk.iconTheme = {
    name = "Papirus-Dark";
    package = pkgs.papirus-icon-theme;
  };

  # This value determines the Home Manager release that your configuration is
  # compatible with. This helps avoid breakage when a new Home Manager release
  # introduces backwards incompatible changes.
  #
  # You should not change this value, even if you update Home Manager. If you do
  # want to update the value, then make sure to first check the Home Manager
  # release notes.
  home.stateVersion = "25.05"; # Please read the comment before changing.

  # Home Manager is pretty good at managing dotfiles. The primary way to manage
  # plain files is through 'home.file'.
  # Place Files Inside Home Directory
  # home.file.".face.icon".source = ../../config/face.jpg;
  # home.file.".config/face.jpg".source = ../../config/face.jpg;

  # Keep a declarative CLI entry available for narrowly scoped local deployment.
  home.file.".local/bin/douyin-open-cli".source = lib.getExe douyin-open-cli;
  home.file.".local/bin/yxer".source = lib.getExe yxer;

  # The home.packages option allows you to install Nix packages into your
  # environment.
  home.packages = with pkgs; [
    mihomo
    gemini-cli
    douyin-open-cli
    yxer
    strataQwen4
    nix-output-monitor
    nix-tree
    nil
    nix-index
    nix-prefetch-git
    nix-prefetch-scripts

    mesa

    dust # Modernized "du"
    bat # Alternative to "cat"
    btop # Alternative to "top"
    nvtopPackages.nvidia # Monitor GPU process
    fd # Alternative to "find"
    lazygit # Magit alternative
    glow # Markdown viewer in command line

    grc # Colorize command output

    ydotool # Desktop automation tool, move mouse or something

    hyfetch

    font-manager
    # Terminal
    tmux

    # python311Packages.pygments

    python3

    # Image viewer
    eog
    # Editor

    # Data visualization
    gnuplot
    ffmpeg
    nodejs_24 # Node.js and npm for Remotion/TypeScript projects
    whisper-cpp # Provides whisper-cli for local speech transcription
    yt-dlp
    tailcat
    ripgrep

    multimarkdown
    graphviz

    gimp
    cudaPkgs.blender
    imagemagick
    tesseract

    gdb

    evince

    libreoffice
    # Sound volume control
    pavucontrol

    # nix-alien
    gcc
    cmake
    libtool
    #    clang-tools_15

    parallel

    # Download
    qrencode
    calibre
    #    zoom-us
    #    discord
    telegram-desktop
    #    spotify
    nautilus

    poppler-utils

    appimage-run

    # tor-browser
    tsukimi

    # easyeffects

    net-tools

    alejandra
    statix

    # electrum

    # obs-studio                  # Recorder and streaming

    #    vmware-workstation

    opencc

    wl-clipboard
    cliphist
    pinta

    hugo
    localsend

    inkscape
  ];

  xdg.configFile = lib.mkIf strataAutostart {
    "systemd/user/strata-qwen4.service".source = strataUnit;
    # The desktop user's lingering manager reaches default.target at boot.
    "systemd/user/default.target.wants/strata-qwen4.service".source = strataUnit;
  };

  # Retire the temporary user links once Home Manager owns the launcher.
  home.activation.strataManagedLinks = lib.hm.dag.entryAfter [ "linkGeneration" ] ''
    old="$HOME/.local/share/strata-qwen4/nix-service"
    units="$HOME/.local/share/systemd/user"
    if [[ "$(readlink "$HOME/.local/bin/strata-qwen4")" == "$old/bin/strata-qwen4" ]]; then
      run unlink "$HOME/.local/bin/strata-qwen4"
    fi
    if [[ "$(readlink "$units/strata-qwen4.service")" == "$old/share/systemd/user/strata-qwen4.service" ]]; then
      if [[ "$(readlink "$units/default.target.wants/strata-qwen4.service")" == ../strata-qwen4.service ]]; then
        run unlink "$units/default.target.wants/strata-qwen4.service"
      fi
      run unlink "$units/strata-qwen4.service"
    fi
  '';

  # Opt-in proxy only. Keep the editable config and API secret outside the store.
  systemd.user.services.mihomo = {
    Unit.Description = "Mihomo with Zashboard (loopback only)";
    Service = {
      UMask = "0077";
      NoNewPrivileges = true;
      Environment = "SAFE_PATHS=${pkgs.zashboard}";
      UnsetEnvironment = "http_proxy https_proxy all_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY";
      ExecStartPre = pkgs.writeShellScript "mihomo-init" ''
        set -eu
        dir="$HOME/.config/mihomo"
        ${pkgs.coreutils}/bin/mkdir -p "$dir"
        if [ ! -e "$dir/config.yaml" ]; then
          secret=$(${pkgs.openssl}/bin/openssl rand -hex 32)
          tmp=$(${pkgs.coreutils}/bin/mktemp "$dir/config.XXXXXXXX")
          ${pkgs.coreutils}/bin/cat > "$tmp" <<EOF
        mixed-port: 17890
        bind-address: 127.0.0.1
        allow-lan: false
        external-controller: 127.0.0.1:19090
        secret: "$secret"
        mode: rule
        tun:
          enable: false
        dns:
          enable: false
        proxies:
          - {name: Local-20171, type: http, server: 127.0.0.1, port: 20171}
        proxy-groups:
          - {name: Proxy, type: select, proxies: [DIRECT, Local-20171]}
        rules:
          - IP-CIDR,127.0.0.0/8,DIRECT,no-resolve
          - IP-CIDR,100.64.0.0/10,DIRECT,no-resolve
          - IP-CIDR6,::1/128,DIRECT,no-resolve
          - IP-CIDR6,fd7a:115c:a1e0::/48,DIRECT,no-resolve
          - MATCH,Proxy
        EOF
          ${pkgs.coreutils}/bin/mv -n "$tmp" "$dir/config.yaml"
        fi
      '';
      ExecStart = "${lib.getExe pkgs.mihomo} -d %h/.config/mihomo -ext-ui ${pkgs.zashboard}";
      Restart = "on-failure";
      RestartSec = 5;
    };
    Install.WantedBy = [ "default.target" ];
  };

  services.udiskie = {
    enable = true;
    automount = true;
    tray = "always";
  };

  modules = {
    editors = {
      emacs.enable = true;
      emacs.personal.enable = false;
      emacs.service.enable = true;
    };

    misc.enable = true;
  };

  programs = {
    # Easy shell environments
    direnv = {
      enable = true;
      enableZshIntegration = false;
      enableBashIntegration = true;
      nix-direnv.enable = true;
    };

    # Replacement for ls
    eza = {
      enable = true;
      enableZshIntegration = false;
      enableBashIntegration = true;
    };

    # Fuzzy finder
    fzf = {
      enable = true;
      enableZshIntegration = false;
      enableBashIntegration = true;
    };

    ssh = {
      enable = true;
      enableDefaultConfig = false;
      settings = {
        "mylaptop" = {
          hostname = "100.85.105.99";
          user = "oscar";
        };
        "oracle-vps" = {
          hostname = "130.162.149.210";
          user = "oscar";
        };
        "racknerd-vps" = {
          hostname = "23.238.90.9";
          user = "root";
          identityFile = "~/.ssh/id_ed25519";
          proxyCommand = "${lib.getExe' pkgs.netcat-openbsd "nc"} -X connect -x 127.0.0.1:20171 %h %p";
        };
        "raksmart-vps" = {
          hostname = "104.233.232.14";
          user = "root";
        };
        "tencent-vps" = {
          hostname = "111.229.80.181";
          user = "ubuntu";
        };
        "vps" = {
          hostname = "47.79.20.252";
          port = 22;
        };
      };
    };
  };

  # xdg.mimeApps = {
  #   enable = true;

  #   associations.added = {
  #     "image/png" = "feh.desktop";
  #   };

  #   defaultApplications = {
  #     "application/pdf" = ["org.gnome.Evince.desktop"];
  #     "text/html" = "firefox.desktop";
  #     "application/xhtml+xml" = "firefox.desktop";
  #     "application/vnd.mozilla.xul+xml" = "firefox.desktop";
  #     "x-scheme-handler/http" = "firefox.desktop";
  #     "x-scheme-handler/https" = "firefox.desktop";
  #     "x-scheme-handler/about" = "firefox.desktop";
  #     "x-scheme-handler/unknown" = "firefox.desktop";
  #     "default-web-browser" = "firefox.desktop";
  #     "default-url-scheme-handler" = "firefox.desktop";
  #     "scheme-handler/http" = "firefox.desktop";
  #     "scheme-handler/https" = "firefox.desktop";
  #     "default-url-scheme-handler/http" = "firefox.desktop";
  #     "default-url-scheme-handler/https" = "firefox.desktop";

  #     "x-scheme-handler/magnet" = "deluge.desktop";

  #     "image/png" = "org.gnome.eog.desktop";

  #     "video/x-matroska" = "mpv.desktop";
  #     "x-scheme-handler/tg" = "userapp-Telegram Desktop-FHZGI2.desktop";
  #   };
  # };
}
