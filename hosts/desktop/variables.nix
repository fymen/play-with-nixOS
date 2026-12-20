{
  # Match the display across connector changes. At 150% the workspace is 2560x1440.
  hdrMonitor = {
    output = "desc:Samsung Electric Company Odyssey G7 HNBX501702";
    mode = "3840x2160@165";
    position = "0x0";
    scale = 1.5;
    bitdepth = 10;
    cm = "hdr";
    sdr_max_luminance = 100;
    sdrbrightness = 1.0;
    sdrsaturation = 1.0;
  };

  extraMonitorSettings = ''
    -- Composite the pointer with the desktop to avoid an overly bright HDR cursor.
    hl.config({ cursor = { no_hardware_cursors = 1 } })
  '';

  wallpaper = "Rainnight.jpg";
}
