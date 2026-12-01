{
  programs.mpv = {
    enable = true;
    config = {
      vo = "gpu";
      profile = "high-quality";
      hwdec = "auto-safe";
      gpu-context = "wayland";
      ytdl-format = "bestvideo+bestaudio";
      volume-max = 200;
      fs = true;
      screen = 0;
      save-position-on-quit = true;
      osc = true;

      scale = "ewa_lanczossharp";
      cscale = "ewa_lanczossharp";
      video-sync = "display-resample";
      interpolation = true;
      tscale = "oversample";
    };
  };

}
