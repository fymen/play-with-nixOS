{ config, lib, pkgs, ... }:
{
  options.modules.v2rayn.package = lib.mkOption {
    type = lib.types.package;
    default = pkgs.v2rayn;
    description = "v2rayN package used by the graphical session service.";
  };

  config.systemd.user.services.v2rayn =
    import ./session-service.nix "v2rayN" "${config.modules.v2rayn.package}/bin/v2rayN";
}
