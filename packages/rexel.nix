{
  lib,
  trivialBuild,
  fetchFromGitHub,
  ghostel,
  websocket,
}:
trivialBuild {
  pname = "rexel";
  version = "0.7.0";

  src = fetchFromGitHub {
    owner = "dakra";
    repo = "rexel";
    rev = "da3f45691d92d0fc0d12216b47ecc03caf17dfa7";
    hash = "sha256-U1D4BI4YwpwpcyER8AgIQdRsbjZcJyXRaVGkeCmuLXg=";
  };

  packageRequires = [ghostel websocket];

  preBuild = ''
    cp lisp/*.el .
  '';

  meta = {
    description = "Rex multiplexer client for Emacs";
    homepage = "https://github.com/dakra/rexel";
    license = lib.licenses.gpl3Plus;
  };
}
