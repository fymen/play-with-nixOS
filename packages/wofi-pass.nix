{lib, rofi, wofi-pass}: let
  rofiExe = lib.getExe rofi;

  autoMenuItem = ''field_list=("auto" "''${field_list[@]}")'';
in
wofi-pass.overrideAttrs (old: {
  postPatch = (old.postPatch or "") + ''
    # Use the session's Rofi theme for both menus. Wofi hotkey flags are
    # incompatible with Rofi, so leave selection to the menu's default keys.
    substituteInPlace wofi-pass \
      --replace-fail 'wofi "''${@}"' '${rofiExe} -no-custom "''${@}"' \
      --replace-fail 'FLAG_HOTKEYS_SUPPORTED=1' 'FLAG_HOTKEYS_SUPPORTED=0' \
      --replace-fail 'wofi_args+=("--dmenu")' 'wofi_args+=("-dmenu")' \
      --replace-fail 'wofi_args+=("--insensitive")' 'wofi_args+=("-i")' \
      --replace-fail 'elif [ ''${FLAG_TYPE} -eq 0 ] && [ ''${FLAG_COPY} -eq 0 ]; then
          printf "neither -c/--copy or -t/--type passed. Defaulting to copying with %s.\n" "''${CMD_COPY}" >&2
      fi' 'fi' \
      --replace-fail 'type the selection instead of copying to clipboard.' \
        'type the selection into the focused input (default).' \
      --replace-fail 'output_field "''${passname}" "''${field}"' \
        '# Keep the default menu unchanged and type the selected field.
    if [ "''${FLAG_COPY}" -eq 0 ]; then
        FLAG_TYPE=1
    fi

    # Let the compositor restore focus after the picker closes.
    if [ "''${FLAG_TYPE}" -eq 1 ] || [ "''${field}" = "auto" ]; then
        sleep 0.15
    fi

    output_field "''${passname}" "''${field}"' \
      --replace-fail 'if [ ''${ret} -eq 0 ] || [ ''${ret} -ge 10 ] && [ ''${ret} -le 13 ]; then' \
        'if [ "''${ret}" -eq 0 ]; then' \
      --replace-fail 'printf "%s" "$(printf '"'%s\n'"' "''${field_list[@]}" | _wofi --dmenu)"' \
        'printf '"'%s\n'"' "''${field_list[@]}" | _wofi -dmenu' \
      --replace-fail 'printf "%s\n" "''${field_list[@]}"' \
        'if [ "''${has_username}" -eq 1 ]; then
      ${autoMenuItem}
  fi

  printf "%s\n" "''${field_list[@]}"' \
      --replace-fail 'cmd_output="$(get_output_cmd)"' \
        'if [ "''${field}" = "auto" ]; then
      local username password
      username="$(pass_get "''${passname}" "''${PASS_FIELD_USERNAME}")"
      password="$(pass_get "''${passname}" "password")"
      if [ -z "''${username}" ] || [ -z "''${password}" ]; then
          notify-send "wofi-pass" "Auto-fill requires a username and password."
          return 1
      fi

      printf "%s" "''${username}" | wtype -
      press_key Tab
      printf "%s" "''${password}" | wtype -
      return
  fi

  cmd_output="$(get_output_cmd)"'
  '';
})
