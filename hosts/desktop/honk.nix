{ pkgs, ... }:
let
  honk = import ../../packages/honk-core.nix { inherit pkgs; };
  release = "202612172205";
  rule = name: hash: pkgs.fetchurl {
    url = "https://github.com/Loyalsoldier/v2ray-rules-dat/releases/download/${release}/${name}";
    inherit name hash;
  };
  assets = pkgs.linkFarm "honk-geodata-${release}" {
    "geoip.dat" = rule "geoip.dat" "sha256-zP+vedPXbgR0699cmrwzzWkS9ooiiYq93zLIwGPw7u8=";
    "geosite.dat" = rule "geosite.dat" "sha256-MHTP39/RLN6CJF9N4UzB/8Es3sjmd+BWp/OqM8Etqr4=";
  };
in
{
  environment.systemPackages = [ honk ];

  # Restore config.dae and its private api.dae include under /var/lib/honk
  # on a new host. Doona owns subsequent edits outside the Nix store.
  systemd.services.honk-core = {
    description = "Honk transparent proxy on eno1 with embedded Doona";
    wantedBy = [ "multi-user.target" ];
    wants = [ "network-online.target" "sys-subsystem-net-devices-eno1.device" ];
    after = [ "network-online.target" "sys-subsystem-net-devices-eno1.device" ];
    path = [ pkgs.iproute2 pkgs.nftables pkgs.util-linux pkgs.kmod pkgs.procps ];
    # Honk uses this upstream variable to discover geoip.dat and geosite.dat.
    environment.DAE_LOCATION_ASSET = "${assets}";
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
