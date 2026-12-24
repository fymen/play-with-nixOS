{ pkgs, username, ... }:

let
  # SHA-256 of the verified NetworkManager profile UUID, without a newline.
  # Keep the connection name and wireless credentials outside this checkout.
  homeProfile = "3eeaf595ff023c128a4d183ad97a28af63d9a8cd012c9e247241100ff1205bcd";
  mediaFirewall = pkgs.writeShellScript "laptop-media-firewall" ''
    export PATH=${pkgs.lib.makeBinPath [ pkgs.coreutils pkgs.iptables pkgs.networkmanager ]}
    exec ${pkgs.util-linux}/bin/flock -w 15 /run/laptop-media-firewall.lock \
      ${pkgs.bash}/bin/bash ${../../scripts/laptop-media.sh} ${homeProfile} "$@"
  '';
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

  # Never grant Wi-Fi access solely because of an overlapping subnet.
  networking.firewall.interfaces.tailscale0.allowedTCPPorts = [ 8096 ];
  networking.firewall.extraCommands = ''
    # Block surviving conntrack entries after a move to another Wi-Fi profile.
    # The hook inserts a verified home exception above this rule.
    iptables -w 5 -I nixos-fw 1 -i wlp1s0 -p tcp -m multiport --dports 445,8096 -j DROP
    if ! ${mediaFirewall}; then
      echo "Home media remains closed on Wi-Fi: firewall hook failed" >&2
    fi
  '';
  networking.networkmanager.dispatcherScripts = map (type: {
    inherit type;
    source = mediaFirewall;
  }) [ "pre-up" "pre-down" "basic" ];
}
