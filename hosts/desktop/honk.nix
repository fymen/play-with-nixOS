{ pkgs, ... }:
let
  honk = import ../../packages/honk-core.nix { inherit pkgs; };
in
{
  environment.systemPackages = [ honk ];

  # Restore /var/lib/honk before first start, including the private config,
  # GeoIP and GeoSite files, and Doona settings in state/honk.db.
  # Keep wan_interface: eno1 and lan_interface: tailscale0 in Doona's config.dae.
  systemd.services.honk-core = {
    description = "Honk transparent proxy for desktop and Tailscale exit traffic";
    wantedBy = [ "multi-user.target" ];
    wants = [ "network-online.target" "sys-subsystem-net-devices-eno1.device" ];
    # Honk retries binding tailscale0 if it appears late or is recreated.
    # Keep local proxying available even if tailscaled fails to start.
    after = [
      "network-online.target"
      "sys-subsystem-net-devices-eno1.device"
      "tailscaled.service"
    ];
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
