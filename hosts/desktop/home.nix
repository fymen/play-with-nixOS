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
  strataAutostart = false;
  strataQwen4 = import ../../packages/strata-qwen4-service.nix { inherit pkgs; };
  strataUnit = "${strataQwen4}/share/systemd/user/strata-qwen4.service";
  vps104Peer = "100.81.103.90";
  racknerdIPv6 = (builtins.fromJSON (builtins.readFile ../racknerd-vps/cloudflare.json)).direct_ipv6.content;
  racknerdSSH = {
    hostKeyAlias = "23.238.90.9";
    identitiesOnly = true;
    connectTimeout = 12;
    strictHostKeyChecking = "yes";
    updateHostKeys = false;
    forwardAgent = false;
  };
  mkSshTunnel = host: name: description: forwards: let
    viaTailscale = host == "104-vps-oscar";
    waitForPeer = lib.optionalString viaTailscale ''
      # The lingering user manager can start before the system tailscaled unit.
      # Wait for this peer's route without holding up default.target.
      until ${pkgs.iproute2}/bin/ip -4 route get ${vps104Peer} 2>/dev/null |
          ${pkgs.gnugrep}/bin/grep -qw 'dev tailscale0'; do
        ${pkgs.coreutils}/bin/sleep 3
      done
    '';
    tunnel = pkgs.writeShellScript name ''
      ${waitForPeer}exec ${pkgs.openssh}/bin/ssh -NT -F ${config.home.file.".ssh/config".source} \
        -o ExitOnForwardFailure=yes -o ServerAliveInterval=20 -o ServerAliveCountMax=3 \
        ${lib.concatMapStringsSep " " (f: "-L 127.0.0.1:${f.local}:127.0.0.1:${f.remote}") forwards} \
        ${lib.optionalString (!viaTailscale) "-o BatchMode=yes "}${host}
    '';
  in {
    Unit = {
      Description = "${description} via SSH over ${if viaTailscale then "Tailscale" else "IPv6"}";
      # Edits to unrelated hosts change the shared SSH config's store path.
      # Keep live 104 forwards until they reconnect or are explicitly restarted.
      X-RestartIfChanged = lib.mkIf viaTailscale false;
      StartLimitIntervalSec = 0;
    };
    Service = {
      Type = "exec";
      ExecStart = tunnel;
      Restart = "always";
      RestartSec = "5s";
      RestartSteps = 4;
      RestartMaxDelaySec = "45s";
    };
    Install.WantedBy = [ "default.target" ];
  };

  mkVps104Tunnel = mkSshTunnel "104-vps-oscar";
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
    ../../config/desktop-home.nix
  ];

  modules.desktop = {
    hyprland = {
      inherit (import ./variables.nix) extraMonitorSettings hdrMonitor;
      compactAnimations = true;
      # Keep the household Tailscale exit node available while the display is off.
      suspendOnIdle = false;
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
    "moe/tsukimi" = {
      threads = 4; # Concurrent media library requests
      mpv-hwdec = 1; # auto-safe
      is-rec2100-pq-enabled = true;
      mpv-cache-size = 1200; # MiB
      mpv-cache-time = 180; # seconds
      mpv-config = true;
      mpv-config-path = "${config.xdg.configHome}/tsukimi/mpv";
    };
    "org/gnome/system/proxy".mode = "none";
    "org/gnome/desktop/interface" = {
      toolkit-accessibility = true;
    };
  };

  # Keep streaming settings separate from the standalone mpv profile.
  home.file."${config.xdg.configHome}/tsukimi/mpv/mpv.conf".text = ''
    # Allow nearby audio/video reads to reuse data without a new HTTP seek.
    stream-buffer-size=64MiB
    demuxer-max-back-bytes=128MiB
  '';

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
    (pkgs.callPackage ./browseros-neo.nix { })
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

    ydotool # Desktop automation tool, move mouse or something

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

  systemd.user.services.racknerd-monitor-tunnel =
    mkSshTunnel "racknerd-vps" "racknerd-monitor-tunnel" "RackNerd relay monitor" [
      { local = "9091"; remote = "9091"; }
    ];

  systemd.user.services."104-vps-monitor-tunnel" =
    mkVps104Tunnel "104-vps-monitor-tunnel" "104 VPS relay monitor" [
      { local = "9092"; remote = "9092"; }
    ];

  services.udiskie = {
    enable = true;
    automount = true;
    tray = "always";
  };

  modules = {
    editors = {
      emacs.enable = true;
      emacs.personal.enable = false;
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
        "laptop mylaptop" = {
          # Resolve the tailnet name even with --accept-dns=false on desktop.
          hostname = "laptop";
          user = "oscar";
          proxyCommand = "${pkgs.tailscale}/bin/tailscale nc laptop %p";
          # Require the same host key already verified on the home LAN.
          hostKeyAlias = "192.168.1.7";
          strictHostKeyChecking = "yes";
          updateHostKeys = false;
        };
        "oracle-vps" = {
          hostname = "130.162.149.210";
          user = "oscar";
        };
        "104-vps-oscar" = {
          hostname = vps104Peer;
          user = "oscar";
          # Keep the pre-existing SSH host key for the same VPS.
          hostKeyAlias = "104.233.232.14";
          bindInterface = "tailscale0";
          identitiesOnly = true;
          identityFile = "~/.ssh/id_ed25519";
          batchMode = true;
          connectTimeout = 12;
          strictHostKeyChecking = "yes";
          updateHostKeys = false;
          forwardAgent = false;
        };
        "racknerd-vps" = racknerdSSH // {
          # Keep the trusted IPv4 host key when dialing the same server via IPv6.
          hostname = lib.mkForce racknerdIPv6;
          # A literal IPv6 destination keeps the remote path IPv6-only.
          # AddressFamily must also allow the local 127.0.0.1 forward.
        };
        "racknerd-vps-via-104" = racknerdSSH // {
          hostname = racknerdSSH.hostKeyAlias;
          user = "root";
          identityFile = "~/.ssh/id_ed25519";
          proxyJump = "104-vps-oscar";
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

  # Keep mimeapps.list writable for other applications.
  home.activation.defaultFileManager = lib.hm.dag.entryAfter [ "linkGeneration" ] ''
    run ${pkgs.xdg-utils}/bin/xdg-mime default org.gnome.Nautilus.desktop inode/directory
  '';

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
