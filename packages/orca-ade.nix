{
  lib,
  fetchurl,
  appimageTools,
  buildFHSEnv,
  symlinkJoin,
}: let
  pname = "orca-ade";
  version = "1.4.291";
  src = fetchurl {
    url = "https://github.com/stablyai/orca/releases/download/v${version}/orca-linux.AppImage";
    hash = "sha256-Mm0hrACwVc3hQqeTqCDo6aLSWkr7QtYadHkWZBeyu5s=";
  };
  contents = appimageTools.extract {inherit pname version src;};
  desktop = appimageTools.wrapType2 {
    inherit pname version src;
    extraInstallCommands = ''
      install -Dm644 "${contents}/orca-ide.desktop" "$out/share/applications/orca-ade.desktop"
      substituteInPlace "$out/share/applications/orca-ade.desktop" \
        --replace-fail 'Exec=AppRun' "Exec=$out/bin/orca-ade" \
        --replace-fail 'Icon=orca-ide' "Icon=$out/share/icons/hicolor/256x256/apps/orca-ide.png"
      cp -r "${contents}/usr/share/icons" "$out/share/"
    '';
  };
  # The upstream CLI runs Electron in Node mode and connects to the live app.
  # Give it the same libraries as the GUI without relying on host nix-ld.
  cli = buildFHSEnv (appimageTools.defaultFhsEnvArgs
    // {
      name = "orca-ide";
      runScript = "${contents}/resources/bin/orca-ide";
    });
in
  symlinkJoin {
    name = "${pname}-${version}";
    inherit version;
    paths = [desktop cli];
    passthru = {inherit src contents desktop cli;};
    meta = {
      description = "Orca agent development environment and CLI";
      homepage = "https://github.com/stablyai/orca";
      license = lib.licenses.unfree;
      platforms = ["x86_64-linux"];
      mainProgram = "orca-ade";
    };
  }
