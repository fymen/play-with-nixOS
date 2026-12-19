{ colors, palette, name, slug }:
{
  inherit slug;
  scheme = name;
  author = "Catppuccin contributors (adapted)";
  base00 = colors.background;
  base01 = colors.surface;
  base02 = colors.selected;
  base03 = colors.muted;
  base04 = colors.secondary;
  base05 = colors.text;
  base06 = colors.highlight;
  base07 = colors.onSelected;
  base08 = colors.error;
  base09 = palette.peach;
  base0A = colors.warning;
  base0B = colors.success;
  base0C = palette.teal;
  base0D = palette.blue;
  base0E = colors.accent;
  base0F = palette.flamingo;
}
