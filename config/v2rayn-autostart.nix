{ config, lib, pkgs, ... }:
{
  options.modules.v2rayn.package = lib.mkOption {
    type = lib.types.package;
    default = pkgs.v2rayn;
    description = "v2rayN client package installed for the user.";
  };

  config = {
    home.packages = [ config.modules.v2rayn.package ];
    # Keep the client and its cores on the same flake-locked package set.
    # v2rayN looks for these executables beneath its writable data directory.
    xdg.dataFile = {
      "v2rayN/bin/sing_box/sing-box" = {
        source = lib.getExe pkgs.sing-box;
        force = true;
      };
      "v2rayN/bin/xray/xray" = {
        source = lib.getExe pkgs.xray;
        force = true;
      };
    };
  };
}
