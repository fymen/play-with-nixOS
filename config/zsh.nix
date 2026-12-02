{lib, ...}: {
  programs.zsh = {
    enable = true;
    autosuggestion.enable = true;
    syntaxHighlighting.enable = true;

    # Keep the existing history path; retain more history without repeated entries.
    history = {
      size = 50000;
      save = 50000;
      saveNoDups = true;
      findNoDups = true;
      expireDuplicatesFirst = true;
      extended = true;
    };

    initContent = lib.mkBefore ''
      # TRAMP uses TERM=dumb and needs a plain prompt with ZLE disabled.
      if [[ $TERM == dumb ]]; then
        unsetopt zle
        PS1='$ '
        return
      fi
    '';

    oh-my-zsh = {
      enable = true;
      theme = "robbyrussell";
    };

    shellAliases = {
      q = "exit";
      c = "clear";

      # Keep standard cat/grep semantics; opt in to the alternative tools.
      bcat = "bat --style=plain --paging=never";
      rgrep = "rg";
    };
  };
}
