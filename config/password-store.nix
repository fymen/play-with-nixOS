{
  pkgs,
  config,
  lib,
  host,
  ...
}: let
  rofi = lib.getExe config.programs.rofi.finalPackage;
  autoMenuItem =
    if host == "laptop"
    then ''field_list=("auto" "''${field_list[@]}")''
    else ''field_list+=("auto")'';
  wofiPass = pkgs.wofi-pass.overrideAttrs (old: {
    postPatch = (old.postPatch or "") + ''
      # Use the session's Rofi theme for both menus. Wofi hotkey flags are
      # incompatible with Rofi, so leave selection to the menu's default keys.
      substituteInPlace wofi-pass \
        --replace-fail 'wofi "''${@}"' '${rofi} -no-custom "''${@}"' \
        --replace-fail 'FLAG_HOTKEYS_SUPPORTED=1' 'FLAG_HOTKEYS_SUPPORTED=0' \
        --replace-fail 'wofi_args+=("--dmenu")' 'wofi_args+=("-dmenu")' \
        --replace-fail 'wofi_args+=("--insensitive")' 'wofi_args+=("-i")' \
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
  });
  copyPassword = pkgs.writeShellScript "wofi-pass-copy" ''
    # Keep clipboard ownership for at most 45 seconds.
    ${pkgs.coreutils}/bin/timeout 45 ${pkgs.wl-clipboard}/bin/wl-copy --foreground
    status=$?
    if [ "$status" -ne 0 ] && [ "$status" -ne 124 ]; then
      exit "$status"
    fi
  '';
in {
  home.packages = [wofiPass];
  xdg.configFile."wofi-pass/config".text = ''
    PASS_FIELD_USERNAME="login"
    CMD_COPY="${copyPassword}"
  '';

  programs.password-store = {
    enable = true;
    package = pkgs.pass.withExtensions (exts: [
      # support for one-time-password (OTP) tokens
      # NOTE: Saving the password and OTP together runs counter to the purpose of secondary verification!
      # exts.pass-otp

      exts.pass-import # a generic importer tool from other password managers
      exts.pass-update # an easy flow for updating passwords
    ]);
    # See the “Environment variables” section of pass(1) and the extension man pages for more information about the available keys.
    settings = {
      PASSWORD_STORE_DIR = "${config.home.homeDirectory}/.password-store";
      # Overrides the default gpg key identification set by init.
      # Hexadecimal key signature is recommended.
      # Multiple keys may be specified separated by spaces.
      PASSWORD_STORE_KEY = lib.strings.concatStringsSep " " [
        "6AA6021324A86861"
      ];

      PASSWORD_STORE_CLIP_TIME = "45";
      PASSWORD_STORE_GENERATED_LENGTH = "25";
      PASSWORD_STORE_ENABLE_EXTENSIONS = "true";
    };
  };

  # password-store extensions for browsers
  # you need to install the browser extension for this to work
  # https://github.com/browserpass/browserpass-extension
  programs.browserpass = {
    enable = true;
    browsers = [
      "chromium"
      "firefox"
    ];
  };
}
