{ lib }:
let
  palette = import ../config/themes/macchiato.nix;
  template = builtins.readFile ../config/themes/emacs.org;
  check = key:
    let
      accent = palette.${key};
      ramp = import ../config/themes/oklch.nix { inherit lib accent; };
      colors = import ../config/themes/semantic.nix { inherit palette ramp accent; };
      rendered = builtins.replaceStrings
        (map (name: "@${name}@") (builtins.attrNames colors)) (builtins.attrValues colors) template;
      valid = color: builtins.match "[0-9a-fA-F]{6}" color != null;
      # Detect reversed or collapsed shades without requiring a graphics stack.
      channels = value: map (i: lib.trivial.fromHexString (builtins.substring i 2 value)) [ 0 2 4 ];
      brighter = a: b: lib.all (i: builtins.elemAt (channels a) i < builtins.elemAt (channels b) i) [ 0 1 2 ];
    in
    lib.all valid (builtins.attrValues colors ++ builtins.attrValues ramp)
    && colors.accent == accent
    && brighter colors.background colors.surface
    && brighter colors.surface colors.selected
    && brighter colors.selected colors.onSelected
    && !(lib.hasInfix "@" rendered);
in
lib.all check [ "mauve" "blue" "teal" "peach" "pink" ]
