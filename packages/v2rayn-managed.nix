{ lib, v2rayn, sing-box, xray }:

v2rayn.overrideAttrs (old: {
  postPatch = (old.postPatch or "") + ''
    # Resolve the managed cores directly, regardless of old GUI downloads.
    substituteInPlace v2rayN/ServiceLib/Manager/CoreInfoManager.cs \
      --replace-fail \
        'var vName = Utils.GetBinPath(Utils.GetExeName(name), coreInfo.CoreType.ToString());' \
        'var vName = coreInfo.CoreType switch {
            ECoreType.Xray => "${lib.getExe xray}",
            ECoreType.sing_box => "${lib.getExe sing-box}",
            _ => Utils.GetBinPath(Utils.GetExeName(name), coreInfo.CoreType.ToString()),
        };' \
      --replace-fail 'ECoreType.v2rayN => !Utils.IsPackagedInstall(),' 'ECoreType.v2rayN => false,' \
      --replace-fail 'ECoreType.Xray => true,' 'ECoreType.Xray => false,' \
      --replace-fail 'ECoreType.sing_box => true,' 'ECoreType.sing_box => false,'

    # Gate the shared updater too: manual updates otherwise bypass this check.
    substituteInPlace v2rayN/ServiceLib/Services/UpdateService.cs \
      --replace-fail \
        'var result = await GetRemoteVersion(downloadHandle, type, preRelease, blProxy, cancellationToken);' \
        'if (!CoreInfoManager.Instance.IsCheckUpdateSupported(type)) {
            return new UpdateResult(false, ResUI.MsgNotSupport);
        }
        var result = await GetRemoteVersion(downloadHandle, type, preRelease, blProxy, cancellationToken);'
  '';

  postInstall = (old.postInstall or "") + ''
    # .NET stores literals as UTF-16, so retain ASCII references for Nix GC.
    mkdir -p "$out/nix-support"
    printf '%s\n' '${sing-box}' '${xray}' > "$out/nix-support/managed-cores"
  '';

  passthru = (old.passthru or {}) // {
    managedCores = { inherit sing-box xray; };
  };
})
