{
  # Hyprland Settings
  extraMonitorSettings = ''
    local function set_internal_refresh(rate)
      hl.monitor({ output = "eDP-1", mode = "2880x1800@" .. rate, position = "0x0", scale = 1.5 })
    end
    set_internal_refresh(120)
    hl.bind("SUPER + CTRL + F11", function() set_internal_refresh(60) end, { description = "Laptop display: 60 Hz" })
    hl.bind("SUPER + CTRL + F12", function() set_internal_refresh(120) end, { description = "Laptop display: 120 Hz" })
  '';

  wallpaper = "naraka.jpeg";
}
