{ pkgs, ... }:
{
  services.v2raya = {
    enable = true;
    # The existing SQLite state requires the newer server and matching core.
    package = pkgs.callPackage ../packages/v2raya.nix { };
  };

  systemd.services.v2raya = {
    environment = {
      V2RAYA_ADDRESS = "127.0.0.1:2017";
      V2RAYA_CONFIG = "/etc/v2raya";
      V2RAYA_NFTABLES_SUPPORT = "off";
    };
    # The proxy service must not inherit a proxy pointing at itself.
    serviceConfig.UnsetEnvironment = [
      "http_proxy" "https_proxy" "all_proxy" "ftp_proxy"
      "HTTP_PROXY" "HTTPS_PROXY" "ALL_PROXY" "FTP_PROXY"
    ];
  };
}
