{
  pkgs,
  lib,
  ...
}: {
  users.defaultUserShell = pkgs.bashInteractive;
  programs.zsh.enable = false;

  nix = {
    # settings.substituters = [ https://mirrors.tuna.tsinghua.edu.cn/nix-channels/store ];
    # settings.substituters = [ "https://mirror.nju.edu.cn/nix-channels/store" ];
    settings.experimental-features = ["nix-command" "flakes"];
    settings.auto-optimise-store = true;

    gc = {
      automatic = true;
      dates = "weekly";
      options = "--delete-older-than 7d";
    };
  };
}
