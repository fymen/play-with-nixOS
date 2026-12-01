{ config, lib, pkgs, ... }:
{
  options.modules.v2rayn.package = lib.mkOption {
    type = lib.types.package;
    default = pkgs.callPackage ../packages/v2rayn-managed.nix { };
    description = "v2rayN package installed for the user and run at login.";
  };

  config = {
    home.packages = [ config.modules.v2rayn.package ];
    systemd.user.services.v2rayn =
      import ./session-service.nix "v2rayN" "${config.modules.v2rayn.package}/bin/v2rayN";
  };
}
