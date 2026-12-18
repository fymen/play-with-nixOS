{ pkgs }:
pkgs.stdenvNoCC.mkDerivation {
  pname = "daestudio";
  version = "2.1.1";
  src = pkgs.fetchurl {
    url = "https://codeload.github.com/skylink9119/DaeStudio/tar.gz/refs/tags/v2.1.1";
    name = "source.tar.gz";
    hash = "sha256-zxVc2iR9v64pc77I3uxJWAYXnYWXurtTcxSBnOFd5Xc=";
  };
  nativeBuildInputs = [ pkgs.go ];
  patches = [ ./probe-direct.patch ];
  # Only systemd may spawn, stop or reload the privileged daemon. The panel
  # uses the upstream compiler and persistent state, never its installer.
  postPatch = ''
    cp ${./mark_linux_test.go} internal/prober/mark_linux_test.go
    sed -i -E '
      /"syscall"/d
      /^func .* startCurrentConfig\(/,/^}/d
      /^func .* Stop\(/,/^}/d
      /^func .* reloadCurrentConfig\(/,/^}/d
    ' internal/daemon/manager.go
    cp ${./systemd.go} internal/daemon/systemd.go
    mkdir -p cmd/seed
    cp ${./seed.go} cmd/seed/main.go
    sed -i -E '/mux.HandleFunc\("POST \/api\/v1\/(core\/|panel\/|geodata\/|settings\/reset|openclash\/)/d' internal/api/server.go
    sed -i '/go s.runGeoDataScheduler()/d; /go s.runStartupEnvBootstrap()/d' internal/api/server.go
  '';
  buildPhase = ''
    export GOCACHE=$TMPDIR/cache GOTOOLCHAIN=local GOPROXY=off CGO_ENABLED=0
    go test -count=1 -timeout 45s ./internal/prober
    go build -trimpath -o daestudio ./cmd/daed-next
    go build -trimpath -o seed ./cmd/seed
  '';
  installPhase = ''
    install -Dm755 daestudio "$out/bin/daestudio"
    install -Dm755 seed "$out/bin/daestudio-seed"
  '';
}
