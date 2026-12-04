{
  lib,
  appimageTools,
  fetchurl,
  desktop-file-utils,
}: let
  pname = "douyin-data-review";
  version = "1.52.0";
  src = fetchurl {
    url = "https://github.com/ZhangYukwiver/DouyinDataReview/releases/download/v${version}/DouyinDataReview-${version}-x86_64.AppImage";
    hash = "sha256-PPG3h0mADAxuEpzn4qSZXWeua0ZgoSAu0EyndXYFETk=";
  };
  appimageContents = appimageTools.extract {inherit pname version src;};
in
  appimageTools.wrapType2 {
    inherit pname version src;

    extraInstallCommands = ''
      install -Dm644 ${./licenses/douyin-data-review.txt} \
        "$out/share/licenses/${pname}/LICENSE"
      ${desktop-file-utils}/bin/desktop-file-install \
        --dir="$out/share/applications" \
        --set-key=Exec --set-value="${pname} %U" \
        --set-key=Icon --set-value="${pname}" \
        "${appimageContents}/DouyinDataReview.desktop"
      install -Dm644 "${appimageContents}/DouyinDataReview.png" \
        "$out/share/pixmaps/${pname}.png"
    '';

    meta = {
      description = "Douyin chat data collection and review tool";
      homepage = "https://github.com/ZhangYukwiver/DouyinDataReview";
      license = lib.licenses.mit;
      mainProgram = pname;
      platforms = ["x86_64-linux"];
    };
  }
