{hypruse, system}:
# GUI/systemd callers may not inherit the compositor's PATH.
(hypruse.packages.${system}.default.override {
  withHyprctl = true;
}).overrideAttrs (old: {
  # Upstream's source filter omits this file, but its metadata test needs it.
  postPatch = (old.postPatch or "") + ''
    cp ${hypruse}/uv.lock uv.lock
  '';
})
