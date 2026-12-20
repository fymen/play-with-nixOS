{
  pkgs,
  config,
  lib,
  ...
}: let
  wofiPass = pkgs.callPackage ../packages/wofi-pass.nix {
    rofi = config.programs.rofi.finalPackage;
  };

  copyPassword = pkgs.writeShellScriptBin "pass-copy-sensitive" ''
    # Read from stdin only. Keep clipboard ownership for at most 45 seconds.
    exec ${pkgs.coreutils}/bin/timeout 45 ${pkgs.wl-clipboard}/bin/wl-copy --foreground --sensitive
  '';
  menuCopy = pkgs.writeShellScript "wofi-pass-copy" ''
    ${lib.getExe copyPassword}
    status=$?
    if [ "$status" -ne 0 ] && [ "$status" -ne 124 ]; then
      exit "$status"
    fi
  '';
in {
  home.packages = [ wofiPass ];
  # Keep password input independent of project-specific PATH entries in Emacs.
  home.file.".local/libexec/pass-copy-sensitive".source = lib.getExe copyPassword;
  xdg.configFile."wofi-pass/config".text = ''
    PASS_FIELD_USERNAME="login"
    CMD_COPY="${menuCopy}"
  '';

  programs.password-store = {
    enable = true;
    # CLI `pass -c` uses its own Wayland clipboard command, independently of wofi-pass.
    package = pkgs.pass.overrideAttrs (old: {
      postPatch = (old.postPatch or "") + ''
        substituteInPlace src/password-store.sh \
          --replace-fail 'local copy_cmd=( wl-copy )' 'local copy_cmd=( ${pkgs.wl-clipboard}/bin/wl-copy --sensitive )'
      '';
    });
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
