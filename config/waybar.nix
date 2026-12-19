{
  pkgs,
  lib,
  config,
  ...
}:

let
  betterTransition = "all 0.3s cubic-bezier(.55,-0.68,.48,1.682)";
  inherit (config.modules.desktop.waybar) compact;
in
with lib;
{
  # Configure & Theme Waybar
  programs.waybar = {
    enable = true;
    systemd = {
      enable = true;
      targets = [ "graphical-session.target" ];
    };
    package = pkgs.waybar;
    settings = [
      {
        layer = "top";
        height = if compact then 28 else 0;
        position = "top";
        modules-center = [ "hyprland/window" ];
        modules-left = [
          "custom/startmenu"

          "cpu"
          "memory"
          "ext/workspaces"
          # "hyprland/workspaces"

        ];
        modules-right = [
          "tray"
          "pulseaudio"
          # "custom/hyprbindings"
          "custom/notification"
          "battery"
          "idle_inhibitor"
          "custom/exit"
          "clock"
        ];

        "ext/workspaces" = {
          on-click = "activate";
          all-outputs = false;
        };

        "hyprland/workspaces" = {
          format = "{name}";
          format-icons = {
            default = " ";
            active = " ";
            urgent = " ";
          };
          "on-click" = "activate";
          on-scroll-up = "hyprctl dispatch 'hl.dsp.focus({ workspace = \"e+1\" })'";
          on-scroll-down = "hyprctl dispatch 'hl.dsp.focus({ workspace = \"e-1\" })'";
        };
        "clock" = {
          format = '' {:L%H:%M}'';
          tooltip = true;
          tooltip-format = "<big>{:%A, %d.%B %Y }</big>\n<tt><small>{calendar}</small></tt>";
        };
        "hyprland/window" = {
          max-length = 80;
          separate-outputs = false;
          rewrite = {
            "" = " 🙈 No Windows? ";
          };
        };
        "memory" = {
          interval = 5;
          format = " {}%";
          tooltip = true;
        };
        "cpu" = {
          interval = 5;
          format = " {usage:2}%";
          tooltip = true;
        };
        "disk" = {
          format = " {free}";
          tooltip = true;
        };
        "network" = {
          format-icons = [
            "󰤯"
            "󰤟"
            "󰤢"
            "󰤥"
            "󰤨"
          ];
          format-ethernet = " {bandwidthDownOctets}";
          format-wifi = "{icon} {signalStrength}%";
          format-disconnected = "󰤮";
          tooltip = false;
        };
        "tray" = {
          spacing = if compact then 8 else 12;
          icon-size = if compact then 16 else 20;
        };
        "pulseaudio" = {
          format = "{icon} {volume}% {format_source}";
          format-bluetooth = "{volume}% {icon} {format_source}";
          format-bluetooth-muted = " {icon} {format_source}";
          format-muted = " {format_source}";
          format-source = " {volume}%";
          format-source-muted = "";
          format-icons = {
            headphone = "";
            hands-free = "";
            headset = "";
            phone = "";
            portable = "";
            car = "";
            default = [
              ""
              ""
              ""
            ];
          };
          on-click = "sleep 0.1 && pavucontrol";
        };
        "custom/exit" = {
          tooltip = false;
          format = "";
          on-click = "sleep 0.1 && wlogout";
        };
        "custom/startmenu" = {
          tooltip = false;
          format = "";
          # exec = "rofi -show drun";
          on-click = "sleep 0.1 && rofi-launcher";
        };
        "custom/hyprbindings" = {
          tooltip = false;
          format = "󱕴";
          on-click = "sleep 0.1 && list-hypr-bindings";
        };
        "idle_inhibitor" = {
          format = "{icon}";
          format-icons = {
            activated = "";
            deactivated = "";
          };
          tooltip = "true";
        };
        "custom/notification" = {
          tooltip = false;
          format = "{icon} {text}";
          format-icons = {
            notification = "<span foreground='red'><sup></sup></span>";
            none = "";
            dnd-notification = "<span foreground='red'><sup></sup></span>";
            dnd-none = "";
            inhibited-notification = "<span foreground='red'><sup></sup></span>";
            inhibited-none = "";
            dnd-inhibited-notification = "<span foreground='red'><sup></sup></span>";
            dnd-inhibited-none = "";
          };
          return-type = "json";
          exec-if = "which swaync-client";
          exec = "swaync-client -swb";
          on-click = "sleep 0.1 && task-waybar";
          escape = true;
        };
        "battery" = {
          states = {
            warning = 30;
            critical = 15;
          };
          format = "{icon} {capacity}%";
          format-charging = "󰂄 {capacity}%";
          format-plugged = "󱘖 {capacity}%";
          format-icons = [
            "󰁺"
            "󰁻"
            "󰁼"
            "󰁽"
            "󰁾"
            "󰁿"
            "󰂀"
            "󰂁"
            "󰂂"
            "󰁹"
          ];
          on-click = "";
          tooltip = false;
        };
      }
    ];
    style = concatStrings [
      ''
        * {
          font-family: JetBrainsMono Nerd Font Mono;
          font-size: 16px;
          border-radius: 0px;
          border: none;
          min-height: 0px;
        }
        window#waybar {
          background: rgba(0,0,0,0);
        }
        #workspaces {
          color: #${config.lib.stylix.colors.base00};
          background: #${config.lib.stylix.colors.base01};
          margin: 4px 4px;
          padding: 5px 5px;
          border-radius: 16px;
        }
        #workspaces button {
          font-weight: bold;
          padding: 0px 5px;
          margin: 0px 3px;
          border-radius: 16px;
          color: #${config.lib.stylix.colors.base00};
          background: linear-gradient(45deg, #${config.lib.stylix.colors.base08}, #${config.lib.stylix.colors.base0D});
          opacity: 0.5;
          transition: ${betterTransition};
          }
        #workspaces button.active {
          font-weight: bold;
          padding: 0px 5px;
          margin: 0px 3px;
          border-radius: 16px;
          color: #${config.lib.stylix.colors.base00};
          background: linear-gradient(45deg, #${config.lib.stylix.colors.base08}, #${config.lib.stylix.colors.base0D});
          transition: ${betterTransition};
          opacity: 1.0;
          min-width: 40px;
          }
        #workspaces button:hover {
          font-weight: bold;
          border-radius: 16px;
          color: #${config.lib.stylix.colors.base00};
          background: linear-gradient(45deg, #${config.lib.stylix.colors.base08}, #${config.lib.stylix.colors.base0D});
          opacity: 0.8;
          transition: ${betterTransition};
          }
        tooltip {
          background: #${config.lib.stylix.colors.base00};
          border: 1px solid #${config.lib.stylix.colors.base08};
          border-radius: 12px;
        }
        tooltip label {
          color: #${config.lib.stylix.colors.base08};
        }
        #window {
          font-weight: bold;
          margin: 4px 0px;
          margin-left: 7px;
          padding: 0px 18px;
          background: #${config.lib.stylix.colors.base04};
          color: #${config.lib.stylix.colors.base00};
          border-radius: 12px;
        }
        #cpu, #memory {
          font-weight: bold;
          margin: 4px 0px;
          margin-left: 7px;
          padding: 0px 18px;
          background: #${config.lib.stylix.colors.base04};
          color: #${config.lib.stylix.colors.base00};
          border-radius: 24px 10px 24px 10px;
        }
        #custom-startmenu {
          color: #${config.lib.stylix.colors.base00};
          background: #${config.lib.stylix.colors.base02};
          font-size: 28px;
          margin: 0px;
          padding: 0px 30px 0px 15px;
          border-radius: 0px 0px 40px 0px;
        }
        #custom-hyprbindings, #network, #battery,
        #custom-notification, #tray, #custom-exit, #idle_inhibitor, #pulseaudio {
          font-weight: bold;
          background: #${config.lib.stylix.colors.base0F};
          color: #${config.lib.stylix.colors.base00};
          margin: 4px 0px;
          margin-right: 7px;
          border-radius: 10px 24px 10px 24px;
          padding: 0px 18px;
        }
        #clock {
          font-weight: bold;
          color: #0D0E15;
          background: linear-gradient(90deg, #${config.lib.stylix.colors.base0E}, #${config.lib.stylix.colors.base0C});
          margin: 0px;
          padding: 0px 15px 0px 30px;
          border-radius: 0px 0px 0px 40px;
          }
      ''
      (optionalString compact ''
        /* Compact logical-pixel sizing for the desktop's 150% scale. */
        * { font-size: 13px; }
        #workspaces { margin: 1px 4px; padding: 1px 4px; }
        #tray {
          background: #${config.lib.stylix.colors.base01};
          color: #${config.lib.stylix.colors.base05};
        }
        #custom-startmenu { font-size: 18px; padding: 0px 14px 0px 10px; }
        #cpu, #memory, #window,
        #custom-notification, #tray, #custom-exit, #idle_inhibitor, #pulseaudio {
          padding: 0px 10px;
          margin-top: 1px;
          margin-bottom: 1px;
        }
        #battery { margin-top: 1px; margin-bottom: 1px; }
        #clock { padding: 0px 10px 0px 14px; }
      '')
      (optionalString (config.lib ? theme) (let
        c = config.lib.theme.colors;
      in ''
        window#waybar, #workspaces, #tray { background: #${c.background}; }
        #window, #cpu, #memory, #custom-notification, #custom-exit,
        #idle_inhibitor, #pulseaudio, #battery, #custom-startmenu, #clock {
          background: #${c.surface};
          color: #${c.text};
        }
        #cpu, #pulseaudio { color: #${c.info}; }
        #memory { color: #${c.memory}; }
        #custom-notification { color: #${c.notification}; }
        #custom-exit { color: #${c.destructive}; }
        #custom-startmenu, #clock { color: #${c.accent}; }
        #workspaces button, .modules-left #workspaces button {
          opacity: 1;
          background: #${c.surface};
          color: #${c.secondary};
        }
        .modules-left #workspaces button:hover, #custom-startmenu:hover,
        #custom-notification:hover, #pulseaudio:hover, #clock:hover {
          background: #${c.hover};
          color: #${c.onSelected};
        }
        .modules-left #workspaces button.active, .modules-left #workspaces button.focused {
          background: linear-gradient(110deg, #${c.gradientStart}, #${c.highlight});
          color: #${c.onAccent};
        }
        .modules-left #workspaces button.urgent { background: #${c.error}; color: #${c.onAccent}; }
        tooltip { background: #${c.panel}; border-color: #${c.outline}; }
        tooltip label { color: #${c.text}; }
      ''))
    ];
  };
}
