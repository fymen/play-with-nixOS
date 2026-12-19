{ pkgs, ... }:
let
  honk = import ../../packages/honk-core.nix { inherit pkgs; };
in
{
  environment.systemPackages = [ honk ];

  # Restore /var/lib/honk before first start, including the private config,
  # GeoIP and GeoSite files, and Doona settings in state/honk.db.
  systemd.services.honk-core = {
    description = "Honk transparent proxy on eno1 with embedded Doona";
    wantedBy = [ "multi-user.target" ];
    wants = [ "network-online.target" "sys-subsystem-net-devices-eno1.device" ];
    after = [ "network-online.target" "sys-subsystem-net-devices-eno1.device" ];
    path = [ pkgs.iproute2 pkgs.nftables pkgs.util-linux pkgs.kmod pkgs.procps ];
    serviceConfig = {
      Type = "notify";
      StateDirectory = "honk";
      StateDirectoryMode = "0700";
      WorkingDirectory = "/var/lib/honk";
      UMask = "0077";
      ProtectHome = true;
      PrivateTmp = true;
      ExecStart = "${pkgs.lib.getExe honk} --config /var/lib/honk/config.dae --data-dir /var/lib/honk --disable-timestamp";
      ExecReload = "${pkgs.lib.getExe honk} reload";
      Restart = "on-failure";
      RestartSec = "5s";
      TimeoutStartSec = "60s";
      TimeoutStopSec = "30s";
      LimitNOFILE = 1048576;
      LimitMEMLOCK = "infinity";
    };
  };
}
