{ pkgs, ... }:
let
  honk = import ../../packages/honk-core.nix { inherit pkgs; };
  installRules = pkgs.writeShellScript "install-honk-rules" ''
    set -eu
    exec ${pkgs.python3}/bin/python3 -I -B ${../../scripts/honk_rules.py} \
      /var/lib/honk ${pkgs.lib.getExe honk} \
      ${../../config/honk/dns.dae} ${../../config/honk/routing.dae} "$@"
  '';
  # On Linux Tailscale forwards peer DNS to the first resolver it sees.
  exitResolv = pkgs.writeText "tailscaled-resolv.conf" "nameserver 127.0.0.1\n";
in
{
  environment.systemPackages = [ honk ];

  # Keep accept-dns=false. Only tailscaled sees this file, so Honk can
  # bootstrap its own upstreams using the original host resolver.
  systemd.services.tailscaled.serviceConfig.BindReadOnlyPaths = [
    "${exitResolv}:/etc/resolv.conf"
  ];

  # Restore /var/lib/honk before activation, including the private config,
  # generated fragments, GeoIP/GeoSite and Doona settings in state/honk.db.
  # Validate against private groups before a switch. Never embed the entry
  # file in the store or restart the exit node to publish an equivalent split.
  system.preSwitchChecks.honkRules = ''
    ${installRules} --check
  '';
  system.activationScripts.honkRules = {
    deps = [ "etc" ];
    text = ''
      ${installRules}
    '';
  };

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
    # The listener stays in the entry file, including on older generations.
    preStart = ''
      ${pkgs.python3}/bin/python3 -I ${../../scripts/honk_dns.py} /var/lib/honk/config.dae
    '';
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
