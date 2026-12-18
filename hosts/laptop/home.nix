{ pkgs, username, ... }:

{
  imports = [
    ../../config/bash.nix
    ../../config/git.nix
  ];

  home = {
    inherit username;
    homeDirectory = "/home/${username}";
    stateVersion = "25.05";

    packages = with pkgs; [
      bat
      dust
      fd
      ripgrep
      rsync
      tmux
    ];
  };

  programs.ssh = {
    enable = true;
    enableDefaultConfig = false;
    settings."*".serverAliveInterval = 60;
  };

  # Keep a small editor available over SSH, independent of the KDE session.
  programs.emacs = {
    enable = true;
    package = pkgs.emacs-nox;
  };
}
