# Convert sRGB to Oklab, scale chroma at fixed hue, then clip to sRGB.
# https://bottosson.github.io/posts/oklab/
{ lib, accent }:
let
  cube = x: x * x * x;
  # All inputs are in [0,1]. Nix lacks fractional powers.
  root = power: value:
    let
      bisect = n: lo: hi:
        let mid = (lo + hi) / 2.0;
        in if n == 0 then mid
           else if power mid < value then bisect (n - 1) mid hi
           else bisect (n - 1) lo mid;
    in bisect 36 0.0 1.0;
  pow5 = x: cube x * x * x;
  pow12 = x: let y = cube x; in y * y * y * y;
  decode = offset:
    let x = (lib.trivial.fromHexString (builtins.substring offset 2 accent)) / 255.0;
    in if x <= 0.04045 then x / 12.92 else root pow5 (pow12 ((x + 0.055) / 1.055));
  encode = value:
    let
      x = lib.max 0.0 (lib.min 1.0 value);
      y = if x <= 0.0031308 then 12.92 * x else 1.055 * (root pow12 (pow5 x)) - 0.055;
    in lib.toLower (lib.fixedWidthString 2 "0" (lib.toHexString (builtins.floor (255 * y + 0.5))));
  r = decode 0;
  g = decode 2;
  b = decode 4;
  l = root cube (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  m = root cube (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  s = root cube (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  aAxis = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s;
  bAxis = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s;
  shade = lightness: chroma:
    let
      a = chroma * aAxis;
      b' = chroma * bAxis;
      x = cube (lightness + 0.3963377774 * a + 0.2158037573 * b');
      y = cube (lightness - 0.1055613458 * a - 0.0638541728 * b');
      z = cube (lightness - 0.0894841775 * a - 1.291485548 * b');
    in encode (4.0767416621 * x - 3.3077115913 * y + 0.2309699292 * z)
     + encode (2.6097574011 * y - 1.2684380046 * x - 0.3413193965 * z)
     + encode (1.707614701 * z - 0.0041960863 * x - 0.7034186147 * y);
in {
  l18 = shade 0.18 0.23;
  l22 = shade 0.22 0.28;
  l27 = shade 0.27 0.38;
  l32 = shade 0.32 0.49;
  l39 = shade 0.39 0.68;
  l46 = shade 0.46 0.76;
  l53 = shade 0.53 0.85;
  l63 = shade 0.63 0.94;
  l72 = shade 0.72 1.0;
  l80 = shade 0.80 1.0;
  l88 = shade 0.88 0.60;
  l96 = shade 0.96 0.20;
}
