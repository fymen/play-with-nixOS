{ desktop }:
let
  inherit (desktop) pkgs config;
  home = config.home-manager.users.oscar;
  polkit = home.systemd.user.services.desktop-polkit-agent;
  # Check the declared programs, without building the whole desktop profile.
  programs = builtins.filter (p: builtins.elem (pkgs.lib.getName p) [
    "kitty" "tmux" "rofi-launcher" "rofi" "wofi-pass" "SwayNotificationCenter"
    "firefox" "screenshootin" "gimp" "texlive" "wl-clipboard"
  ]) (home.home.packages ++ config.environment.systemPackages);
in
assert builtins.elem "hyprland-session.target" polkit.Install.WantedBy;
assert builtins.elem "hyprland-session.target" polkit.Unit.PartOf;
assert polkit.Service.Restart == "on-failure";
pkgs.runCommand "desktop-tests" {
  FONTCONFIG_FILE = pkgs.makeFontsConf { fontDirectories = config.fonts.packages; };
} ''
  export HOME="$TMPDIR"
  export PATH="${pkgs.lib.makeBinPath programs}:$PATH"
  # A disconnected display must skip the agent, not fail and schedule a restart.
  for display in "" "$TMPDIR/missing-wayland"; do
    result=0
    WAYLAND_DISPLAY="$display" ${polkit.Service.ExecCondition} || result=$?
    test "$result" = 1
  done

  timeout 10 ${pkgs.lua5_5}/bin/lua ${./hyprland.lua} \
    ${home.xdg.configFile."hypr/hyprland.lua".source} > commands
  for command in rofi wl-paste wl-copy xelatex; do echo "$command" >> commands; done
  while read -r command; do
    if ! test -x "$(type -P -- "$command")"; then
      echo "Missing desktop executable: $command" >&2
      exit 1
    fi
  done < commands

  cp ${home.home.file.".emacs.d/emacs.org".source} emacs.org
  cp ${home.home.file.".emacs.d/early-init.el".source} early-init.el
  test -s early-init.el
  export PATH="${home.programs.emacs.package}/bin:$PATH"
  timeout 120 ${home.programs.emacs.package}/bin/emacs -Q --batch -l ${./emacs.el}
  test -s example.pdf
  if grep -E 'Missing character|Overfull' example.log; then exit 1; fi
  ${pkgs.poppler-utils}/bin/pdftotext example.pdf - > example.txt
  tr -d '[:space:]' < example.txt | grep -q '中文测试'
  touch "$out"
''
