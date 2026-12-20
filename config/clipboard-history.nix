{ config, lib, pkgs, ... }:
let
  cfg = config.modules.clipboardHistory;
  sessionService = import ./session-service.nix;
  cliphist = "${pkgs.cliphist}/bin/cliphist"
    + lib.optionalString (!cfg.recordText) " -db-path ${lib.escapeShellArg "${config.xdg.cacheHome}/cliphist-images/db"}";
  # Use the state of this exact offer. Looking up the MIME types again could
  # race a subsequent copy. Unknown states must not reach the history DB.
  storeClipboard = pkgs.writeShellScript "cliphist-store-data" ''
    [ "''${CLIPBOARD_STATE:-}" = data ] || exit 0
    exec ${cliphist} store
  '';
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
        "${pkgs.wl-clipboard}/bin/wl-paste --type text --watch ${storeClipboard}");
      clipboard-image = sessionService "Clipboard image history"
        "${pkgs.wl-clipboard}/bin/wl-paste --type image --watch ${storeClipboard}";
    };

    wayland.windowManager.hyprland.extraConfig = lib.mkBefore ''
      hl.bind("SUPER + Y", hl.dsp.exec_cmd("${clipboardMenu}"))
    '';
  };
}
