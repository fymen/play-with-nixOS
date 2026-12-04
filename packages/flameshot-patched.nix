{flameshot}:
flameshot.overrideAttrs (old: {
  patches = (old.patches or []) ++ [./patches/flameshot-native-dpr.patch];
})
