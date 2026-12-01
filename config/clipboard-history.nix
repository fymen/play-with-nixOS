{ config, lib, pkgs, ... }:
let
  cfg = config.modules.clipboardHistory;
  sessionService = import ./session-service.nix;
  cliphist = "${pkgs.cliphist}/bin/cliphist"
    + lib.optionalString (!cfg.recordText) " -db-path ${lib.escapeShellArg "${config.xdg.cacheHome}/cliphist-images/db"}";
  clipboardMenu = pkgs.writeShellScript "hyprland-clipboard-menu" ''
    selection=$(${cliphist} list | ${config.programs.rofi.finalPackage}/bin/rofi -dmenu -no-custom) || exit 0
    [ -n "$selection" ] || exit 0
    printf '%s\n' "$selection" | ${cliphist} decode | ${pkgs.wl-clipboard}/bin/wl-copy
  '';
in
{
  options.modules.clipboardHistory.recordText = lib.mkOption {
    type = lib.types.bool;
    default = true;
    description = "Keep clipboard text as well as images.";
  };

  config = {
    systemd.user.services = {
      clipboard-text = lib.mkIf cfg.recordText (sessionService "Clipboard text history"
        "${pkgs.wl-clipboard}/bin/wl-paste --type text --watch ${pkgs.cliphist}/bin/cliphist store");
      clipboard-image = sessionService "Clipboard image history"
        "${pkgs.wl-clipboard}/bin/wl-paste --type image --watch ${cliphist} store";
    };

    wayland.windowManager.hyprland.extraConfig = lib.mkBefore ''
      hl.bind("SUPER + Y", hl.dsp.exec_cmd("${clipboardMenu}"))
    '';
  };
}
