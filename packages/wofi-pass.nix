{lib, rofi, wofi-pass}: let
  rofiExe = lib.getExe rofi;
in
wofi-pass.overrideAttrs (old: {
  postPatch = (old.postPatch or "") + ''
    # Rofi only accepts menu selections. Never interpret its exit codes as hotkeys.
    substituteInPlace wofi-pass \
      --replace-fail 'wofi "''${@}"' '${rofiExe} -no-custom "''${@}"' \
      --replace-fail 'FLAG_HOTKEYS_SUPPORTED=1' 'FLAG_HOTKEYS_SUPPORTED=0' \
      --replace-fail 'wofi_args+=("--dmenu")' 'wofi_args+=("-dmenu")' \
      --replace-fail 'wofi_args+=("--insensitive")' 'wofi_args+=("-i")' \
      --replace-fail 'if [ ''${ret} -eq 0 ] || [ ''${ret} -ge 10 ] && [ ''${ret} -le 13 ]; then' \
        'if [ "''${ret}" -eq 0 ]; then' \
      --replace-fail 'printf "%s" "$(printf '"'%s\n'"' "''${field_list[@]}" | _wofi --dmenu)"' \
        'printf '"'%s\n'"' "''${field_list[@]}" | _wofi -dmenu' \
      --replace-fail 'elif [ "''${line}" = "autotype_always" ]; then
                FLAG_AUTOTYPE=1' \
        'elif [[ "$line" == auto || "$line" == autotype_always ]]; then
                continue' \
      --replace-fail 'if [ ''${FLAG_TYPE} -eq 1 ] && [ ''${has_username} -eq 1 ]; then' \
        'if [[ "$FLAG_COPY" == 0 && "$has_username" == 1 ]]; then' \
      --replace-fail 'field_list=("autotype"' 'field_list=("auto"' \
      --replace-fail '        -a, --autotype    autotype whatever entry is chosen' \
        '        Select auto to type login and password. Other fields copy for up to 45 seconds.' \
      --replace-fail '        -c, --copy=[cmd]  copy to clipboard. Defaults to wl-copy if no cmd is given.' \
        '        -c, --copy        hide the auto action' \
      --replace-fail '        -t, --type=[cmd]  type the selection instead of copying to clipboard.
                              Defaults to wtype if no cmd is given.' "" \
      --replace-fail '[ -n "''${2}" ] && CMD_COPY="''${2}"' '[[ -z "$2" ]] || exit 1'

    # Remove upstream's configurable output paths, including legacy autotype.
    sed -i '/^function pass_field() {/,/^}/d' wofi-pass
    sed -i '/^function verify_flags() {/,/^}/c\function verify_flags() { [[ "$FLAG_TYPE" == 0 && "$FLAG_AUTOTYPE" == 0 ]]; }' wofi-pass
    sed -i '/^function get_output_cmd() {/,/^function main() {/{
      /^function get_output_cmd() {/r ${../scripts/wofi-pass-output.sh}
      /^function main() {/!d
    }' wofi-pass
    bash -n wofi-pass
    grep -q '^function output_field()' wofi-pass
    # Exercise the patched menu, including reserved names, without a real store.
    WOFI_PASS_TESTING=1 bash <<'CHECK'
    source ./wofi-pass
    PASS_FIELD_USERNAME=login
    _pass() { printf '%s\n' demo 'login: test' 'auto: ignored' autotype_always 'a.b: one' 'axb: two'; }
    [[ "$(parse_fields demo)" == $'auto\npassword\nlogin\na.b\naxb' ]]
    [[ "$(pass_get demo a.b)" == one ]]
    FLAG_COPY=1
    [[ "$(parse_fields demo)" == $'password\nlogin\na.b\naxb' ]]
    FLAG_TYPE=1
    if verify_flags; then exit 1; fi
    FLAG_TYPE=0 FLAG_AUTOTYPE=1
    if verify_flags; then exit 1; fi
    CHECK
  '';
})
