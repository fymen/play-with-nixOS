{
  pkgs,
  username,
  ...
}:
{
  imports = [
    ../../config/desktop-home.nix
    ../../config/v2rayn-autostart.nix
    ../../config/clipboard-history.nix
  ];

  modules.desktop = {
    hyprland = {
      inherit (import ./variables.nix) extraMonitorSettings;
      batteryDisplayTimeout = true;
      internalDisplay = "eDP-1";
    };
    backlightDevice = "amdgpu_bl1";
    rofi = { inherit (import ./variables.nix) wallpaper; };
  };

  stylix.targets.gnome.enable = false;

  # Reach the Xianyu admin panel over the local Tailnet route.
  programs.firefox.profiles.${username}.settings."network.proxy.no_proxies_on" =
    "xianyu-ubuntu.taila41d9.ts.net:9443";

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

  # The home.packages option allows you to install Nix packages into your
  # environment.
  home.packages = with pkgs; [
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
    nvtopPackages.amd # Monitor GPU processes
    starship
    fd # Alternative to "find"
    lazygit # Magit alternative
    glow # Markdown viewer in command line

    grc # Colorize command output

    ydotool # Desktop automation tool, move mouse or something
    autojump # Jump around directories fastly

    hyfetch

    font-manager
    # Terminal
    tmux

    # python311Packages.pygments

    # Image viewer
    feh
    eog
    # Editor

    # Data visualization
    gnuplot
    yt-dlp
    ripgrep

    multimarkdown
    graphviz

    gimp
    imagemagick

    gdb

    evince

    libreoffice
    # Sound volume control
    pavucontrol
    guvcview
    v4l-utils

    # nix-alien
    gcc
    cmake
    libtool
    #    clang-tools_15

    parallel

    # youtube-music
    ani-cli # Watch animation from cli
    rnnoise-plugin

    # Download
    deluge
    qrencode
    calibre
    #    zoom-us
    #    discord
    telegram-desktop
    #    spotify
    nautilus

    appimage-run
    tailcat
    tsukimi
    # tor-browser
    herdr
    # easyeffects

    alejandra
    statix

    # electrum

    # Diagram Editor
    dia
    # obs-studio                  # Recorder and streaming

    #    vmware-workstation

    opencc

    kitty
  ];

  modules.clipboardHistory.recordText = false;

  programs.hyprlock.settings.auth."fingerprint:enabled" = true;

  services.udiskie = {
    enable = false;
    automount = true;
    tray = "always";
  };

  programs.ssh.settings = {
    "111.229.80.181" = {
      user = "ubuntu";
      proxyCommand = "none";
      proxyJump = "none";
    };
    "vps" = {
      hostname = "23.95.85.103";
      port = 22;
    };
  };

  xdg.mimeApps = {
    enable = true;

    associations.added = {
      "image/png" = "feh.desktop";
    };

    defaultApplications = {
      "application/pdf" = ["org.gnome.Evince.desktop"];
      "text/html" = "firefox.desktop";
      "application/xhtml+xml" = "firefox.desktop";
      "application/vnd.mozilla.xul+xml" = "firefox.desktop";
      "x-scheme-handler/http" = "firefox.desktop";
      "x-scheme-handler/https" = "firefox.desktop";
      "x-scheme-handler/about" = "firefox.desktop";
      "x-scheme-handler/unknown" = "firefox.desktop";
      "default-web-browser" = "firefox.desktop";
      "default-url-scheme-handler" = "firefox.desktop";
      "scheme-handler/http" = "firefox.desktop";
      "scheme-handler/https" = "firefox.desktop";
      "default-url-scheme-handler/http" = "firefox.desktop";
      "default-url-scheme-handler/https" = "firefox.desktop";

      "x-scheme-handler/magnet" = "deluge.desktop";

      "image/png" = "org.gnome.eog.desktop";

      "video/x-matroska" = "mpv.desktop";
      "x-scheme-handler/tg" = "userapp-Telegram Desktop-FHZGI2.desktop";
    };
  };
}
