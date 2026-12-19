{
  # Hyprland Settings
  extraMonitorSettings = ''
    -- Match the display rather than a connector that can change after reconnecting.
    -- Native 4K at 150% gives a 2560x1440 logical workspace.
    hl.monitor({
      output = "desc:Samsung Electric Company Odyssey G7 HNBX501702",
      mode = "3840x2160@165",
      position = "0x0",
      scale = 1.5,
      bitdepth = 10,
      cm = "hdr",
      sdr_max_luminance = 100,
      sdrbrightness = 1.0,
      sdrsaturation = 1.0,
    })

    -- Composite the pointer with the desktop to avoid an overly bright HDR cursor.
    hl.config({ cursor = { no_hardware_cursors = 1 } })
  '';

  wallpaper = "enrique.jpg";
}
