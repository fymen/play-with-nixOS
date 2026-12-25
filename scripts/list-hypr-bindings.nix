{ pkgs, terminal, browser, internalDisplay, showVoxtypeBinding, clipboardText, sdrLevels }:

pkgs.writeShellScriptBin "list-hypr-bindings" ''
  yad --width=800 --height=650 \
  --center \
  --fixed \
  --title="Hyprland Keybindings" \
  --no-buttons \
  --list \
  --column=Key: \
  --column=Description: \
  --column=Command: \
  --timeout=90 \
  --timeout-indicator=right \
  " = Windows/Super/CAPS LOCK" "Modifier Key, used for keybindings" "Doesn't really execute anything by itself." \
  " + ENTER" "Terminal" "${terminal}" \
  " + SHIFT + ENTER" "App Launcher" "rofi" \
  " + SHIFT + P" "Copy field for 45s or auto-fill login" "wofi-pass" \
  " + Q" "Kill Focused Window" "killactive" \
  " + SHIFT + N" "Reload SwayNC Styling" "swaync-client -rs" \
  " + Y" "${if clipboardText then "Clipboard History" else "Image Clipboard History"}" "cliphist" \
  "Volume - / +" "Hold to adjust volume by 5% (max 100%)" "wpctl" \
  "Mute" "Toggle sound once per press" "wpctl" \
  ${pkgs.lib.optionalString (sdrLevels != []) ''
    "Brightness - / + or  + F5 / F6" "SDR white in HDR" "${pkgs.lib.concatMapStringsSep " / " toString sdrLevels} nits" \
  ''}${pkgs.lib.optionalString (internalDisplay != null) ''
    "Fn + F12" "Turn Off Internal Display" "${internalDisplay}" \
    " + CTRL + F11" "Set Internal Display to 60 Hz" "${internalDisplay}" \
    " + CTRL + F12" "Set Internal Display to 120 Hz" "${internalDisplay}" \
  ''}" + W" "Launch Web Browser" "${browser}" \
  " + S" "Take Screenshot" "screenshootin" \
  " + G" "Launch GIMP" "gimp" \
  " + T" "Launch File Browser" "nautilus" \
  " + P" "Pseudo Tiling" "pseudo" \
  " + F" "Toggle Focused Fullscreen" "fullscreen" \
  " + SHIFT + F" "Toggle Focused Floating" "toggle floating" \
  " + SHIFT + ESCAPE" "Quit / Exit Hyprland" "exit" \
  " + Left" "Move Focus To Window On The Left" "movefocus,l" \
  " + Right" "Move Focus To Window On The Right" "movefocus,r" \
  " + Up" "Move Focus To Window On The Up" "movefocus,u" \
  " + Down" "Move Focus To Window On The Down" "movefocus,d" \
  " + SHIFT + Left" "Move Focused Window Left" "movewindow,l" \
  " + SHIFT + Right" "Move Focused Window Right" "movewindow,r" \
  " + SHIFT + Up" "Move Focused Window Up" "movewindow,u" \
  " + SHIFT + Down" "Move Focused Window Down" "movewindow,d" \
  " + H" "Move Focus To Window On The Left" "movefocus,l" \
  " + L" "Move Focus To Window On The Right" "movefocus,r" \
  " + K" "Move Focus To Window On The Up" "movefocus,u" \
  " + J" "Move Focus To Window On The Down" "movefocus,d" \
  " + SHIFT + H" "Move Focused Window Left" "movewindow,l" \
  " + SHIFT + L" "Move Focused Window Right" "movewindow,r" \
  " + SHIFT + K" "Move Focused Window Up" "movewindow,u" \
  " + SHIFT + J" "Move Focused Window Down" "movewindow,d" \
  " + SPACE" "Toggle Special Workspace" "togglespecialworkspace" \
  " + SHIFT + SPACE" "Send Focused Window To Special Workspace" "movetoworkspace,special" \
  " + 1-0" "Move To Workspace 1 - 10" "workspace,X" \
  " + SHIFT + 1-0" "Move Focused Window To Workspace 1 - 10" "movetoworkspace,X" \
  " + MOUSE_LEFT" "Move/Drag Window" "movewindow" \
  " + MOUSE_RIGHT" "Resize Window" "resizewindow" \
  ${pkgs.lib.optionalString showVoxtypeBinding ''
    "RIGHT ALT (hold)" "Voxtype: hold to record, release to transcribe and paste" "Voxtype native push-to-talk" \
  ''}"ALT + TAB" "Cycle Window Focus + Bring To Front" "cyclenext & bringactivetotop" \
  ""
''
