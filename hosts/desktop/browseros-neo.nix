{ lib, appimageTools, fetchurl }:

let
  pname = "browseros-neo";
  version = "0.53.0.4";
  src = fetchurl {
    # https://cdn.browseros.com/releases/browserclaw/0.53.0.4/linux/release.json
    url = "https://cdn.browseros.com/releases/browserclaw/${version}/linux/BrowserOS_neo_v${version}_x64.AppImage";
    hash = "sha256-VoCe4uE4jHDIUgpiSVdBk7e18q+iYQx1NErAI0bYdH8=";
  };
  appimageContents = appimageTools.extract { inherit pname version src; };
in
appimageTools.wrapType2 {
  inherit pname version src;

  extraInstallCommands = ''
    install -Dm644 "${appimageContents}/browserclaw.desktop" "$out/share/applications/browseros-neo.desktop"
    substituteInPlace "$out/share/applications/browseros-neo.desktop" \
      --replace-fail 'Exec=AppRun' 'Exec=browseros-neo'
    cp -r "${appimageContents}/usr/share/icons" "$out/share/"
  '';

  meta = {
    description = "Chromium-based browser with an MCP server for agents";
    homepage = "https://www.browseros.com/";
    license = lib.licenses.agpl3Only;
    mainProgram = pname;
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
    platforms = [ "x86_64-linux" ];
  };
}
