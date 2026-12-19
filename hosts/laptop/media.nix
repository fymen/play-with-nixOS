{ pkgs, username, ... }:

let
  mediaDirs = [
    "/srv/media"
    "/srv/media/movies"
    "/srv/media/tvshows"
    "/srv/media/documentaries"
    "/srv/media/anime"
    "/srv/media/concerts"
    "/srv/media/music"
    "/srv/media/home-videos"
  ];
in
{
  users.groups.media = { };
  users.users.jellyfin.extraGroups = [ "media" "render" ];
  systemd.tmpfiles.rules = map (dir: "d ${dir} 2750 ${username} media -") mediaDirs;

  services.jellyfin = {
    enable = true;
    hardwareAcceleration = {
      enable = true;
      type = "vaapi";
      device = "/dev/dri/renderD128";
    };
    transcoding = {
      enableHardwareEncoding = true;
      hardwareEncodingCodecs.hevc = true;
      hardwareDecodingCodecs = {
        h264 = true;
        hevc = true;
        hevc10bit = true;
        vp9 = true;
        av1 = true;
      };
    };
  };
  systemd.services.jellyfin.environment.XDG_CACHE_HOME = "/var/cache/jellyfin";
  systemd.services.jellyfin.serviceConfig.ReadOnlyPaths = [ "/srv/media" ];
  environment.systemPackages = [ pkgs.libva-utils ];

  services.samba = {
    enable = true;
    nmbd.enable = false;
    winbindd.enable = false;
    settings = {
      global = {
        "server role" = "standalone server";
        "server min protocol" = "SMB2_10";
        "smb ports" = "445";
        "map to guest" = "Never";
        "load printers" = "no";
        "disable spoolss" = "yes";
      };
      Media = {
        path = "/srv/media";
        "valid users" = username;
        "guest ok" = "no";
        "read only" = "no";
        "create mask" = "0640";
        "force create mode" = "0640";
        "directory mask" = "2750";
        "force directory mode" = "2750";
      };
    };
  };

  # Limit SMB to home Wi-Fi. Jellyfin also accepts authenticated tailnet peers.
  networking.firewall.interfaces.tailscale0.allowedTCPPorts = [ 8096 ];
  networking.firewall.extraCommands = ''
    iptables -A nixos-fw -i wlp1s0 -s 192.168.1.0/24 -p tcp --dport 445 -j nixos-fw-accept
    iptables -A nixos-fw -i wlp1s0 -s 192.168.1.0/24 -p tcp --dport 8096 -j nixos-fw-accept
  '';
}
