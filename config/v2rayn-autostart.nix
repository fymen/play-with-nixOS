{ pkgs, ... }:
{
  systemd.user.services.v2rayn =
    import ./session-service.nix "v2rayN" "${pkgs.v2rayn}/bin/v2rayN";
}
