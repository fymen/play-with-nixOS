{ lib, config, pkgs, ... }:
let
  c = config.lib.theme.colors;
in {
  # Keep host colors out of the shared Emacs package and its dependencies.
  home.file.".emacs.d/early-init.el" = lib.mkIf config.modules.editors.emacs.enable {
    source = pkgs.runCommand "desktop-early-init.el" {
      org = pkgs.writeText "desktop-theme.org" (builtins.replaceStrings
        (map (name: "@${name}@") (builtins.attrNames c))
        (builtins.attrValues c)
        (builtins.readFile ./emacs.org));
    } ''
      export HOME="$TMPDIR"
      cp "$org" theme.org
      ${lib.getExe pkgs.emacs-pgtk} -Q --batch -l org \
        --eval '(org-babel-tangle-file "theme.org")'
      cp theme.el "$out"
    '';
  };

  # GTK maps blue to accent and magenta to warning by default.
  stylix.targets.gtk.extraCss = ''
    @define-color accent_color #${c.accent};
    @define-color accent_bg_color #${c.accent};
    @define-color warning_color #${c.warning};
    @define-color warning_bg_color #${c.warning};
  '';

  wayland.windowManager.hyprland.settings.config = {
    general = {
      "col.active_border" = lib.mkForce "rgb(${c.accent})";
      "col.inactive_border" = lib.mkForce "rgb(${c.border})";
    };
    group = {
      "col.border_active" = lib.mkForce "rgb(${c.accent})";
      "col.border_inactive" = lib.mkForce "rgb(${c.border})";
      groupbar."col.active" = lib.mkForce "rgb(${c.selected})";
      groupbar."col.inactive" = lib.mkForce "rgb(${c.surface})";
    };
  };

  # Apply after Stylix's include. Its base03 selection is too light for base05.
  programs.kitty.extraConfig = lib.mkAfter ''
    selection_background #${c.selected}
    selection_foreground #${c.onSelected}
    cursor #${c.accent}
    active_border_color #${c.focus}
    inactive_border_color #${c.border}
    color8 #${c.muted}
  '';

  home.file.".tmux.conf".text = lib.mkAfter ''
    set -g status-style "bg=#${c.panel},fg=#${c.secondary}"
    set -g window-status-current-style "bg=#${c.selected},fg=#${c.onSelected},bold"
    set -g message-style "bg=#${c.surface},fg=#${c.accent}"
    set -g pane-border-style "fg=#${c.border}"
    set -g pane-active-border-style "fg=#${c.focus}"
    set -g mode-style "bg=#${c.selected},fg=#${c.onSelected}"
  '';

  # Retain the existing Firefox profile, extensions and tab layout.
  programs.firefox.profiles.${config.home.username} = {
    settings."toolkit.legacyUserProfileCustomizations.stylesheets" = true;
    userChrome = lib.mkAfter ''
      :root {
        --lwt-accent-color: #${c.background} !important;
        --lwt-text-color: #${c.text} !important;
        --toolbar-bgcolor: #${c.panel} !important;
        --toolbar-color: #${c.text} !important;
        --toolbar-field-background-color: #${c.surface} !important;
        --toolbar-field-color: #${c.text} !important;
        --toolbar-field-focus-background-color: #${c.hover} !important;
        --toolbar-field-focus-color: #${c.onSelected} !important;
        --tab-selected-bgcolor: #${c.selected} !important;
        --tab-selected-textcolor: #${c.onSelected} !important;
        --focus-outline-color: #${c.accent} !important;
      }
    '';
  };

  programs.wlogout.style = lib.mkAfter ''
    window { background-color: alpha(#${c.background}, 0.75); }
    button {
      background-color: #${c.panel};
      border-color: #${c.border};
      color: #${c.text};
    }
    button:focus, button:active, button:hover {
      background-color: #${c.selected};
      border-color: #${c.accent};
      color: #${c.onSelected};
    }
  '';
}
