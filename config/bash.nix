{
  programs.zsh = {
    enable = false;
    oh-my-zsh.enable = false;
  };

  programs.bash = {
    enable = true;
    historySize = 50000;
    historyFileSize = 50000;

    shellAliases = {
      q = "exit";
      c = "clear";

      # Keep standard cat/grep semantics; opt in to the alternative tools.
      bcat = "bat --style=plain --paging=never";
      rgrep = "rg";
    };
  };
}
