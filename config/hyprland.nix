{
  pkgs,
  lib,
  username,
  host,
  config,
  ...
}:

let
  cfg = config.modules.desktop.hyprland;
  lockAvatar = if host == "desktop" then "rainnight-owl.png" else "sylvanas_1500x2070.jpeg";
  terminal = "kitty -o remember_window_size=no -e tmux";
  browser = "firefox";
  playerctl = lib.getExe pkgs.playerctl;
  wpctl = lib.getExe' pkgs.wireplumber "wpctl";
  sdrLevels = lib.optionals (cfg.hdrMonitor != null) (lib.sort builtins.lessThan
    (lib.unique [ 80 100 120 140 160 180 203 cfg.hdrMonitor.sdr_max_luminance ]));
  sessionService = import ./session-service.nix;
  polkitDisplay = pkgs.writeShellScript "polkit-wayland-ready" ''
    # An abruptly terminated compositor can leave its socket and target behind.
    [ -n "''${WAYLAND_DISPLAY:-}" ] || exit 1
    ${pkgs.coreutils}/bin/timeout -k 1s 3s ${pkgs.wayland-utils}/bin/wayland-info >/dev/null 2>&1 && exit 0
    case "$?" in
      124|137) exit 255 ;; # A slow compositor can recover. Allow a retry.
      *) exit 1 ;;         # ExecCondition skips this start, including on a stale socket.
    esac
  '';
in
{
  wayland.windowManager.hyprland = {
    enable = true;
    xwayland.enable = true;
    systemd.enable = true;
    systemd.variables = [
      "DISPLAY" "WAYLAND_DISPLAY" "HYPRLAND_INSTANCE_SIGNATURE"
      "XDG_CURRENT_DESKTOP" "XDG_SESSION_TYPE" "XDG_SESSION_DESKTOP"
      "QT_QPA_PLATFORMTHEME" "QT_QPA_PLATFORM" "GDK_BACKEND"
      "MOZ_ENABLE_WAYLAND" "NIXOS_OZONE_WL"
    ];
    configType = "lua";
    extraConfig = ''
      hl.env("NIXOS_OZONE_WL", "1")
      hl.env("NIXPKGS_ALLOW_UNFREE", "1")
      hl.env("XDG_CURRENT_DESKTOP", "Hyprland")
      hl.env("XDG_SESSION_TYPE", "wayland")
      hl.env("XDG_SESSION_DESKTOP", "Hyprland")
      hl.env("GDK_BACKEND", "wayland,x11")
      hl.env("CLUTTER_BACKEND", "wayland")
      hl.env("QT_QPA_PLATFORM", "wayland;xcb")
      hl.env("QT_WAYLAND_DISABLE_WINDOWDECORATION", "1")
      hl.env("MOZ_ENABLE_WAYLAND", "1")


      hl.monitor({ output = "", mode = "preferred", position = "auto", scale = 1 })
      ${lib.optionalString (cfg.hdrMonitor != null) ''
        -- Reapply the full output rule so changing SDR white preserves HDR and refresh rate.
        local hdr = ${lib.generators.toLua {} cfg.hdrMonitor}
        hl.monitor(hdr)
        local levels = ${lib.generators.toLua { multiline = false; } sdrLevels}
        local level = ${toString (1 + lib.lists.findFirstIndex (n: n == cfg.hdrMonitor.sdr_max_luminance) 0 sdrLevels)}
        local function step_sdr(delta)
          local target = math.max(1, math.min(#levels, level + delta))
          if target ~= level then
            level = target
            hdr.sdr_max_luminance = levels[level]
            hl.monitor(hdr)
          end
          hl.exec_cmd("${pkgs.libnotify}/bin/notify-send -e -t 1200 -h string:x-canonical-private-synchronous:hdr-sdr 'SDR 亮度' '" .. levels[level] .. " nits'")
        end
        local function dim_sdr() step_sdr(-1) end
        local function brighten_sdr() step_sdr(1) end
        hl.bind("XF86MonBrightnessDown", dim_sdr)
        hl.bind("XF86MonBrightnessUp", brighten_sdr)
        hl.bind("SUPER + F5", dim_sdr, { description = "Decrease SDR white level" })
        hl.bind("SUPER + F6", brighten_sdr, { description = "Increase SDR white level" })
      ''}
      ${cfg.extraMonitorSettings}

      -- Screenshot overlays must cover the monitor without entering the layout.
      hl.window_rule({
        -- Qt's capture overlay has an empty app_id on native Wayland.
        match = { title = "^flameshot$" },
        float = true,
        fullscreen = true,
      })

      hl.config({
        general = {
          gaps_in = 1,
          gaps_out = 2,
          border_size = 2,
          layout = "dwindle",
          resize_on_border = true,
        },
        input = {
          kb_layout = "us",
          kb_options = "caps:super",
          follow_mouse = 1,
          touchpad = {
            natural_scroll = true,
            disable_while_typing = true,
            scroll_factor = 0.8,
          },
          sensitivity = 0,
          accel_profile = "flat",
        },
        misc = {
          initial_workspace_tracking = 0,
          mouse_move_enables_dpms = true,
          key_press_enables_dpms = false,
        },
        animations = {
          enabled = true,
        },
        decoration = {
          rounding = 10,
          blur = {
            enabled = true,
            size = 5,
            passes = 3,
            new_optimizations = true,
            ignore_opacity = false,
          },
        },
      })

      hl.curve("wind", { type = "bezier", points = { {0.05, 0.9}, {0.1, 1.05} } })
      hl.curve("winIn", { type = "bezier", points = { {0.1, 1.1}, {0.1, 1.1} } })
      hl.curve("winOut", { type = "bezier", points = { {0.3, -0.3}, {0, 1} } })
      hl.curve("liner", { type = "bezier", points = { {1, 1}, {1, 1} } })

      hl.animation({ leaf = "windows", enabled = true, speed = 6, bezier = "wind", style = "slide" })
      hl.animation({ leaf = "windowsIn", enabled = true, speed = 6, bezier = "winIn", style = "slide" })
      hl.animation({ leaf = "windowsOut", enabled = true, speed = 5, bezier = "winOut", style = "slide" })
      hl.animation({ leaf = "windowsMove", enabled = true, speed = 5, bezier = "wind", style = "slide" })
      hl.animation({ leaf = "border", enabled = true, speed = 1, bezier = "liner" })
      hl.animation({ leaf = "fade", enabled = true, speed = 10, bezier = "default" })
      hl.animation({ leaf = "workspaces", enabled = true, speed = 5, bezier = "wind" })

      ${lib.optionalString cfg.compactAnimations ''
        -- Short, restrained transitions suit the desktop's 165 Hz display.
        hl.curve("desktopEase", { type = "bezier", points = { {0.16, 1}, {0.3, 1} } })
        hl.animation({ leaf = "windows", enabled = true, speed = 3, bezier = "desktopEase", style = "popin 97%" })
        hl.animation({ leaf = "windowsIn", enabled = true, speed = 3, bezier = "desktopEase", style = "popin 97%" })
        hl.animation({ leaf = "windowsOut", enabled = true, speed = 2, bezier = "desktopEase", style = "popin 97%" })
        hl.animation({ leaf = "windowsMove", enabled = true, speed = 3, bezier = "desktopEase", style = "slide" })
        hl.animation({ leaf = "fade", enabled = true, speed = 2, bezier = "desktopEase" })
        hl.animation({ leaf = "workspaces", enabled = true, speed = 3, bezier = "desktopEase", style = "slide" })
      ''}

      hl.bind("SUPER + Return", hl.dsp.exec_cmd("${terminal}"))
      hl.bind("SUPER + SHIFT + Return", hl.dsp.exec_cmd("${pkgs.bash}/bin/bash -c rofi-launcher"))
      hl.bind("SUPER + SHIFT + P", hl.dsp.exec_cmd("wofi-pass"))
      hl.bind("SUPER + SHIFT + N", hl.dsp.exec_cmd("swaync-client -rs"))
      hl.bind("SUPER + W", hl.dsp.exec_cmd("${browser}"))
      hl.bind("SUPER + S", hl.dsp.exec_cmd("screenshootin"))
      hl.bind("Print", hl.dsp.exec_cmd("screenshootin"))
      hl.bind("SUPER + G", hl.dsp.exec_cmd("gimp"))
      hl.bind("SUPER + T", hl.dsp.exec_cmd("${pkgs.nautilus}/bin/nautilus"))
      hl.bind("SUPER + Q", hl.dsp.window.close())
      hl.bind("SUPER + P", hl.dsp.window.pseudo())
      hl.bind("SUPER + F", hl.dsp.window.fullscreen())
      hl.bind("SUPER + SHIFT + F", hl.dsp.window.float({ action = "toggle" }))
      hl.bind("SUPER + SHIFT + ESCAPE", hl.dsp.exit())
      hl.bind("SUPER + SHIFT + left", hl.dsp.window.move({ direction = "left" }))
      hl.bind("SUPER + SHIFT + right", hl.dsp.window.move({ direction = "right" }))
      hl.bind("SUPER + SHIFT + up", hl.dsp.window.move({ direction = "up" }))
      hl.bind("SUPER + SHIFT + down", hl.dsp.window.move({ direction = "down" }))
      hl.bind("SUPER + SHIFT + h", hl.dsp.window.move({ direction = "left" }))
      hl.bind("SUPER + SHIFT + l", hl.dsp.window.move({ direction = "right" }))
      hl.bind("SUPER + SHIFT + k", hl.dsp.window.move({ direction = "up" }))
      hl.bind("SUPER + SHIFT + j", hl.dsp.window.move({ direction = "down" }))
      hl.bind("SUPER + left", hl.dsp.focus({ direction = "left" }))
      hl.bind("SUPER + right", hl.dsp.focus({ direction = "right" }))
      hl.bind("SUPER + up", hl.dsp.focus({ direction = "up" }))
      hl.bind("SUPER + down", hl.dsp.focus({ direction = "down" }))
      hl.bind("SUPER + h", hl.dsp.focus({ direction = "left" }))
      hl.bind("SUPER + l", hl.dsp.focus({ direction = "right" }))
      hl.bind("SUPER + k", hl.dsp.focus({ direction = "up" }))
      hl.bind("SUPER + j", hl.dsp.focus({ direction = "down" }))
      hl.bind("SUPER + 1", hl.dsp.focus({ workspace = 1 }))
      hl.bind("SUPER + 2", hl.dsp.focus({ workspace = 2 }))
      hl.bind("SUPER + 3", hl.dsp.focus({ workspace = 3 }))
      hl.bind("SUPER + 4", hl.dsp.focus({ workspace = 4 }))
      hl.bind("SUPER + 5", hl.dsp.focus({ workspace = 5 }))
      hl.bind("SUPER + 6", hl.dsp.focus({ workspace = 6 }))
      hl.bind("SUPER + 7", hl.dsp.focus({ workspace = 7 }))
      hl.bind("SUPER + 8", hl.dsp.focus({ workspace = 8 }))
      hl.bind("SUPER + 9", hl.dsp.focus({ workspace = 9 }))
      hl.bind("SUPER + 0", hl.dsp.focus({ workspace = 10 }))
      hl.bind("SUPER + SHIFT + SPACE", hl.dsp.window.move({ workspace = "special" }))
      hl.bind("SUPER + SPACE", hl.dsp.workspace.toggle_special())
      hl.bind("SUPER + SHIFT + 1", hl.dsp.window.move({ workspace = 1 }))
      hl.bind("SUPER + SHIFT + 2", hl.dsp.window.move({ workspace = 2 }))
      hl.bind("SUPER + SHIFT + 3", hl.dsp.window.move({ workspace = 3 }))
      hl.bind("SUPER + SHIFT + 4", hl.dsp.window.move({ workspace = 4 }))
      hl.bind("SUPER + SHIFT + 5", hl.dsp.window.move({ workspace = 5 }))
      hl.bind("SUPER + SHIFT + 6", hl.dsp.window.move({ workspace = 6 }))
      hl.bind("SUPER + SHIFT + 7", hl.dsp.window.move({ workspace = 7 }))
      hl.bind("SUPER + SHIFT + 8", hl.dsp.window.move({ workspace = 8 }))
      hl.bind("SUPER + SHIFT + 9", hl.dsp.window.move({ workspace = 9 }))
      hl.bind("SUPER + SHIFT + 0", hl.dsp.window.move({ workspace = 10 }))
      hl.bind("SUPER + CTRL + right", hl.dsp.focus({ workspace = "e+1" }))
      hl.bind("SUPER + CTRL + left", hl.dsp.focus({ workspace = "e-1" }))
      hl.bind("SUPER + mouse_down", hl.dsp.focus({ workspace = "e+1" }))
      hl.bind("SUPER + mouse_up", hl.dsp.focus({ workspace = "e-1" }))
      hl.bind("SUPER + mouse:272", hl.dsp.window.drag(), { mouse = true })
      hl.bind("SUPER + mouse:273", hl.dsp.window.resize(), { mouse = true })
      hl.bind("ALT + Tab", hl.dsp.window.cycle_next())
      hl.bind("ALT + Tab", hl.dsp.window.alter_zorder({ mode = "top" }))
      hl.bind("XF86AudioRaiseVolume", hl.dsp.exec_cmd("${wpctl} set-volume -l 1 @DEFAULT_AUDIO_SINK@ 5%+"), { repeating = true })
      hl.bind("XF86AudioLowerVolume", hl.dsp.exec_cmd("${wpctl} set-volume @DEFAULT_AUDIO_SINK@ 5%-"), { repeating = true })
      hl.bind("XF86AudioMute", hl.dsp.exec_cmd("${wpctl} set-mute @DEFAULT_AUDIO_SINK@ toggle"))
      hl.bind("XF86AudioPlay", hl.dsp.exec_cmd("${playerctl} play-pause"))
      hl.bind("XF86AudioPause", hl.dsp.exec_cmd("${playerctl} play-pause"))
      hl.bind("XF86AudioNext", hl.dsp.exec_cmd("${playerctl} next"))
      hl.bind("XF86AudioPrev", hl.dsp.exec_cmd("${playerctl} previous"))
      ${lib.optionalString (cfg.hdrMonitor == null) ''
        hl.bind("XF86MonBrightnessDown", hl.dsp.exec_cmd("${lib.getExe pkgs.brightnessctl} set 5%-"))
        hl.bind("XF86MonBrightnessUp", hl.dsp.exec_cmd("${lib.getExe pkgs.brightnessctl} set +5%"))
      ''}
      ${lib.optionalString (cfg.internalDisplay != null) ''
        -- On the ASUS Vivobook, Fn+F12 is the MyASUS hotkey.
        hl.bind("XF86Launch1", function()
          hl.timer(function()
            hl.dispatch(hl.dsp.dpms({ monitor = ${builtins.toJSON cfg.internalDisplay}, action = "off" }))
          end, { timeout = 500, type = "oneshot" })
        end, { description = "Turn off the internal display" })
      ''}
    '';

  };

  # Session-owned services replace unmanaged compositor child processes.
  systemd.user.services = {
    desktop-network-applet = sessionService "NetworkManager tray indicator"
      "${pkgs.networkmanagerapplet}/bin/nm-applet --indicator";
    # Hyprland restarts its session target on login, even if the previous
    # compositor exited without running its shutdown hook.
    desktop-polkit-agent = lib.recursiveUpdate
      (sessionService "Desktop PolicyKit authentication agent"
        "${pkgs.lxqt.lxqt-policykit}/bin/lxqt-policykit-agent")
      {
        Unit.PartOf = [ "graphical-session.target" "hyprland-session.target" ];
        Service.ExecCondition = "${polkitDisplay}";
        Install.WantedBy = [ "hyprland-session.target" ];
      };
  };

  # Scripts
  home.packages = [
    pkgs.flameshot
    (import ../scripts/rofi-launcher.nix { inherit pkgs; })
    (import ../scripts/screenshootin.nix { inherit pkgs; })
    (import ../scripts/task-waybar.nix { inherit pkgs; })
    (import ../scripts/list-hypr-bindings.nix {
      inherit pkgs terminal browser sdrLevels;
      inherit (cfg) internalDisplay showVoxtypeBinding;
      clipboardText = config.modules.clipboardHistory.recordText or true;
    })
  ];

  home.file."Pictures/Wallpapers" = {
    source = ./wallpapers;
    recursive = true;
  };

  xdg.configFile."flameshot/flameshot.ini".text = ''
    [General]
    savePath=/home/${username}/Pictures/Screenshots
    savePathFixed=true
  '';

  # Swappy is also used by the Emacs screenshot command.
  home.file.".config/swappy/config".text = ''
    [Default]
    save_dir=/home/${username}/Pictures/Screenshots
    save_filename_format=swappy-%Y%m%d-%H%M%S.png
    show_panel=false
    line_size=5
    text_size=20
    text_font=Ubuntu
    paint_mode=brush
    early_exit=true
    fill_shape=false
  '';

  programs.hyprlock = {
    enable = true;
    settings = {
      general = {
        hide_cursor = true;
      };
      # background = [
      #   {
      #     path = "/home/${username}/Pictures/Wallpapers/city-view.jpeg";
      #     blur_passes = 3;
      #     blur_size = 8;
      #   }
      # ];
      image = [
        {
          path = "/home/${username}/Pictures/Wallpapers/${lockAvatar}";
          size = 150;
          border_size = 4;
          border_color = "rgb(${config.lib.theme.colors.accent or "0C96F9"})";
          rounding = -1; # Negative means circle
          position = "0, 200";
          halign = "center";
          valign = "center";
        }
      ];
      # input-field = [
      #   {
      #     size = "200, 50";
      #     position = "0, -80";
      #     monitor = "";
      #     dots_center = true;
      #     fade_on_empty = false;
      #     font_color = "rgb(CFE6F4)";
      #     inner_color = "rgb(657DC2)";
      #     outer_color = "rgb(0D0E15)";
      #     outline_thickness = 5;
      #     placeholder_text = "Password...";
      #     shadow_passes = 2;
      #   }
      # ];
    };
  };

  services.hypridle = {
    enable = true;
    settings = {
      general = {
        after_sleep_cmd = "hyprctl dispatch 'hl.dsp.dpms({ action = \"enable\" })'";
        ignore_dbus_inhibit = false;
        before_sleep_cmd = "${pkgs.systemd}/bin/loginctl lock-session";
        lock_cmd = "${pkgs.procps}/bin/pidof hyprlock || ${pkgs.hyprlock}/bin/hyprlock";
      };

      listener = [
        {
          timeout = 300;
          on-timeout = "${pkgs.systemd}/bin/loginctl lock-session";
        }
      ] ++ lib.optionals cfg.batteryDisplayTimeout [
        {
          timeout = 420;
          on-timeout = "test \"$(${pkgs.coreutils}/bin/cat /sys/class/power_supply/AC0/online)\" = 0 && hyprctl dispatch 'hl.dsp.dpms({ action = \"disable\" })'";
          on-resume = "hyprctl dispatch 'hl.dsp.dpms({ action = \"enable\" })'";
        }
      ] ++ [
        {
          timeout = 900;
          on-timeout = "hyprctl dispatch 'hl.dsp.dpms({ action = \"disable\" })'";
          on-resume = "hyprctl dispatch 'hl.dsp.dpms({ action = \"enable\" })'";
        }
      ] ++ lib.optionals cfg.suspendOnIdle [
        {
          timeout = 1800;
          on-timeout = "${pkgs.systemd}/bin/systemctl suspend";
        }
      ];
    };
  };

}
