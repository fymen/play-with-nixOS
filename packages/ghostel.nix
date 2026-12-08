{
  lib,
  trivialBuild,
  fetchFromGitHub,
  fetchurl,
  compat,
}:
trivialBuild rec {
  pname = "ghostel";
  version = "0.68.0";

  src = fetchFromGitHub {
    owner = "dakra";
    repo = "ghostel";
    rev = "5e84f96b8c157d407b4dde0e0d53cefd50af9675";
    hash = "sha256-HkvBuLGQIayE97UHECIAlcyXiCeR46DegN45wsnWieo=";
  };

  packageRequires = [compat];

  preBuild = ''
    cp lisp/*.el .
  '';

  postInstall = let
    nativeModule = fetchurl {
      url = "https://github.com/dakra/ghostel/releases/download/v${version}/ghostel-module-x86_64-linux.so";
      sha256 = "702105178762519de6ff8dab178b9b131610dd9ee0d44626bd0197f121d96536";
    };
  in ''
    siteLisp="$out/share/emacs/site-lisp"
    install -m755 ${nativeModule} "$siteLisp/ghostel-module.so"
    printf '%s\n' ${version} > "$siteLisp/ghostel-module.version"
    cp -r etc "$siteLisp/"
  '';

  meta = {
    description = "Emacs terminal emulator powered by libghostty";
    homepage = "https://github.com/dakra/ghostel";
    license = lib.licenses.gpl3Plus;
    platforms = ["x86_64-linux"];
    sourceProvenance = with lib.sourceTypes; [fromSource binaryNativeCode];
  };
}
