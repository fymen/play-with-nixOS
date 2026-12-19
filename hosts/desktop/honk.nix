{ pkgs, ... }:
let
  honk = import ../../packages/honk-core.nix { inherit pkgs; };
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
    # Doona owns the private file. Add only the missing DNS listener and
    # refuse to silently replace a different listener on a future restart.
    preStart = ''
      ${pkgs.python3}/bin/python3 -I - <<'PY'
      import os, pathlib, re, tempfile
      path = pathlib.Path("/var/lib/honk/config.dae")
      config = path.read_text()
      blocks = list(re.finditer(r"(?m)^[ \t]*dns[ \t]*\{[ \t]*\n", config))
      if len(blocks) != 1:
          raise SystemExit("Expected one dns block in config.dae")
      start = blocks[0].end()
      listener = "tcp+udp://127.0.0.1:53"
      bind = re.search(r"(?m)^[ \t]*bind[ \t]*:[ \t]*(\S+)", config[start:].split("}", 1)[0])
      if bind:
          if bind[1].strip("'\"") != listener:
              raise SystemExit("Honk DNS listener conflicts with tailscaled resolver")
      else:
          with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as tmp:
              tmp.write(config[:start] + f"    bind: '{listener}'\n" + config[start:])
          os.replace(tmp.name, path)
      PY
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
