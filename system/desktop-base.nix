# Shared system settings for desktop and laptop.
{ config, host, lib, pkgs, username, ... }:
let
  hyprland = config.home-manager.users.${username}.wayland.windowManager.hyprland.package;
  portalDir = "/run/current-system/sw/share/xdg-desktop-portal/portals";
in
{
  imports = [ ./v2raya.nix ];

  nix.settings = {
    substituters = [
      "https://nix-community.cachix.org"
      "https://fymen.cachix.org?priority=60"
    ];
    trusted-public-keys = [
      "nix-community.cachix.org-1:mB9FSh9qf2dCimDSUo8Zy7bkq5CX+/rkCWyvRCYg3Fs="
      "fymen.cachix.org-1:9wkRG9Fo1/Nohq48Duqa+NnJjuKsjAvgNhTX+/PsVnY="
    ];
  };

  stylix.targets.nixos-icons.enable = false;

  # Expose the Home Manager Firefox package system-wide.
  environment.systemPackages = [
    config.home-manager.users.${username}.programs.firefox.finalPackage
  ];

  networking.networkmanager.enable = true;
  environment.localBinInPath = true;

  time.timeZone = "Asia/Shanghai";
  i18n = {
    glibcLocales = pkgs.glibcLocales;
    defaultLocale = "en_US.UTF-8";
    extraLocaleSettings = {
      LC_ADDRESS = "zh_CN.UTF-8";
      LC_IDENTIFICATION = "zh_CN.UTF-8";
      LC_MEASUREMENT = "zh_CN.UTF-8";
      LC_MONETARY = "zh_CN.UTF-8";
      LC_NAME = "zh_CN.UTF-8";
      LC_NUMERIC = "zh_CN.UTF-8";
      LC_PAPER = "zh_CN.UTF-8";
      LC_TELEPHONE = "zh_CN.UTF-8";
      LC_TIME = "zh_CN.UTF-8";
    };
  };

  hardware.graphics.enable = true;
  security.pam.services.greetd.enableGnomeKeyring = true;
  security.rtkit.enable = true;
  services = {
    # Home Manager owns Hyprland; greetd runs the login UI.
    greetd = {
      enable = true;
      useTextGreeter = true;
      settings.default_session = {
        user = "greeter";
        command = "${lib.getExe pkgs.tuigreet} --time${lib.optionalString (host == "desktop") " --remember"} --cmd ${hyprland}/bin/start-hyprland";
      };
    };
    gnome.gnome-keyring.enable = true;
    pulseaudio.enable = false;
    pipewire = {
      enable = true;
      alsa = {
        enable = true;
        support32Bit = true;
      };
      pulse.enable = true;
    };
    openssh = {
      enable = true;
      settings = {
        PermitRootLogin = "no";
        PasswordAuthentication = false;
      };
    };
  };

  xdg.portal = {
    enable = true;
    extraPortals = [ pkgs.xdg-desktop-portal-hyprland pkgs.xdg-desktop-portal-gtk ];
    config.common.default = [ "hyprland" "gtk" ];
    config.hyprland = {
      default = [ "hyprland" "gtk" ];
      "org.freedesktop.impl.portal.Settings" = [ "gtk" ];
      "org.freedesktop.impl.portal.Inhibit" = [ "gtk" ];
      "org.freedesktop.impl.portal.FileChooser" = [ "gtk" ];
    };
  };

  home-manager.users.${username} = {
    home.packages = [ pkgs.herdr-desktop ];

    # NixOS owns the portal services and backend registration.
    xdg.portal.enable = lib.mkForce false;
    home.sessionVariables.NIX_XDG_DESKTOP_PORTAL_DIR = portalDir;
    systemd.user.sessionVariables.NIX_XDG_DESKTOP_PORTAL_DIR = portalDir;
  };

  programs = {
    chromium = {
      enable = true;
      extraOpts.WebRtcIPHandling = "default";
    };
    dconf.enable = true;
  };
}
