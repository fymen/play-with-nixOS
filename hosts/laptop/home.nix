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
      emacs-nox # SSH editor without Home Manager's Emacs package wrapper.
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
}
