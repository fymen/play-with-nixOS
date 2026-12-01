{
  pkgs,
  config,
  lib,
  host,
  ...
}: {
  # Firefox Color requires the NUR input disabled in flake.nix.
  stylix.targets.firefox.colorTheme.enable = false;

  programs.firefox = {
    enable = true;
    configPath = ".mozilla/firefox";

    # Privacy about:config settings
    profiles.${config.home.username} = {
      isDefault = true;
      #       extensions = with config.nur.repos.rycee.firefox-addons; [
      # #        decentraleyes
      # #        ublock-origin
      # #        clearurls
      # #        sponsorblock

      # #        h264ify
      # #        df-youtube

      # #        darkreader
      # #        dictionaries
      # #        grammarly
      # ];
      settings = {
        "browser.startup.homepage" = "https://search.nixos.org/packages";
        "browser.urlbar.placeholderName" = "Google";
        "media.peerconnection.enabled" = false;

        #   "browser.send_pings" = false;
        #   "browser.urlbar.speculativeConnect.enabled" = false;
        #   "dom.event.clipboardevents.enabled" = true;
        #   "media.navigator.enabled" = false;
        #   "network.cookie.cookieBehavior" = 1;
        #   "network.http.referer.XOriginPolicy" = 2;
        #   "network.http.referer.XOriginTrimmingPolicy" = 2;
        #   "beacon.enabled" = false;
        #   "browser.safebrowsing.downloads.remote.enabled" = false;
        #   "network.IDN_show_punycode" = true;
        #   "extensions.activeThemeID" = "default-theme@mozilla.org";
        #   "app.shield.optoutstudies.enabled" = false;
        #   "dom.security.https_only_mode_ever_enabled" = true;
        #   "toolkit.legacyUserProfileCustomizations.stylesheets" = true;
        #   "browser.toolbars.bookmarks.visibility" = "never";
        #   "geo.enabled" = false;

        #   # Disable telemetry
        #   "browser.newtabpage.activity-stream.feeds.telemetry" = false;
        #   "browser.ping-centre.telemetry" = false;
        #   "browser.tabs.crashReporting.sendReport" = false;
        #   "devtools.onboarding.telemetry.logged" = false;
        #   "toolkit.telemetry.enabled" = false;
        #   "toolkit.telemetry.unified" = false;
        #   "toolkit.telemetry.server" = "";

        #   # Disable Pocket
        #   "browser.newtabpage.activity-stream.feeds.discoverystreamfeed" = false;
        #   "browser.newtabpage.activity-stream.feeds.section.topstories" = false;
        #   "browser.newtabpage.activity-stream.section.highlights.includePocket" = false;
        #   "browser.newtabpage.activity-stream.showSponsored" = false;
        #   "extensions.pocket.enabled" = false;

        #   # Disable prefetching
        #   "network.dns.disablePrefetch" = true;
        #   "network.prefetch-next" = false;

        #   # Disable JS in PDFs
        #   "pdfjs.enableScripting" = true;

        #   # Harden SSL
        #   "security.ssl.require_safe_negotiation" = true;

        #   # Extra
        #   "identity.fxaccounts.enabled" = false;
        #   "browser.search.suggest.enabled" = true;
        #   "browser.urlbar.shortcuts.bookmarks" = true;
        #   "browser.urlbar.shortcuts.history" = true;
        #   "browser.urlbar.shortcuts.tabs" = true;
        #   "browser.urlbar.suggest.bookmark" = true;
        #   "browser.urlbar.suggest.engines" = true;
        #   "browser.urlbar.suggest.history" = true;
        #   "browser.urlbar.suggest.openpage" = true;
        #   "browser.urlbar.suggest.topsites" = true;
        #   "browser.urlbar.showSearchSuggestionsFirst" = false;
        #   "browser.uidensity" = 1;
        #   "media.autoplay.enabled" = false;
        "toolkit.zoomManager.zoomValues" = ".8,.90,.95,1,1.1,1.2";
        "layout.css.devPixelsPerPx" = "1.2";  # UI zoom 120%

        #   "privacy.firstparty.isolate" = true;
        #   "network.http.sendRefererHeader" = 0;
      } // lib.optionalAttrs (host == "desktop") {
        # Follow Wayland's 150% display scale instead of forcing a 1.2 pixel ratio.
        "layout.css.devPixelsPerPx" = "-1.0";
        # CSS pixels; override Stylix's terminal-sized monospace default here.
        "font.size.variable.x-western" = lib.mkForce 16;
        "font.size.monospace.x-western" = lib.mkForce 14;
        "font.minimum-size.x-western" = 12;
        "font.size.variable.zh-CN" = 16;
        "font.size.monospace.zh-CN" = 14;
        "font.minimum-size.zh-CN" = 12;
        "font.size.variable.zh-TW" = 16;
        "font.size.monospace.zh-TW" = 14;
        "font.minimum-size.zh-TW" = 12;
        "font.size.variable.zh-HK" = 16;
        "font.size.monospace.zh-HK" = 14;
        "font.minimum-size.zh-HK" = 12;
      };

      # userChome.css to make it look better
      userChrome = "
                    * {
                        box-shadow: none !important;
                        border: 0px solid !important;
                    }

                    #tabbrowser-tabs {
                        --user-tab-rounding: 8px;
                    }

                    .tab-background {
                        border-radius: var(--user-tab-rounding) var(--user-tab-rounding) 0px 0px !important; /* Connected */
                        margin-block: 1px 0 !important; /* Connected */
                    }
                    #scrollbutton-up, #scrollbutton-down { /* 6/10/2021 */
                        border-top-width: 1px !important;
                        border-bottom-width: 0 !important;
                    }

                    .tab-background:is([selected], [multiselected]):-moz-lwtheme {
                        --lwt-tabs-border-color: rgba(0, 0, 0, 0.5) !important;
                        border-bottom-color: transparent !important;
                    }
                    [brighttext='true'] .tab-background:is([selected], [multiselected]):-moz-lwtheme {
                        --lwt-tabs-border-color: rgba(255, 255, 255, 0.5) !important;
                        border-bottom-color: transparent !important;
                     }

                    /* Container color bar visibility */
                    .tabbrowser-tab[usercontextid] > .tab-stack > .tab-background > .tab-context-line {
                        margin: 0px max(calc(var(--user-tab-rounding) - 3px), 0px) !important;
                    }

                    #TabsToolbar, #tabbrowser-tabs {
                        --tab-min-height: 29px !important;
                    }
                    #main-window[sizemode='true'] #toolbar-menubar[autohide='true'] + #TabsToolbar,
                    #main-window[sizemode='true'] #toolbar-menubar[autohide='true'] + #TabsToolbar #tabbrowser-tabs {
                        --tab-min-height: 30px !important;
                    }
                    #scrollbutton-up,
                    #scrollbutton-down {
                        border-top-width: 0 !important;
                        border-bottom-width: 0 !important;
                    }

                    #TabsToolbar, #TabsToolbar > hbox, #TabsToolbar-customization-target, #tabbrowser-arrowscrollbox  {
                        max-height: calc(var(--tab-min-height) + 1px) !important;
                    }
                    #TabsToolbar-customization-target toolbarbutton > .toolbarbutton-icon,
                    #TabsToolbar-customization-target .toolbarbutton-text,
                    #TabsToolbar-customization-target .toolbarbutton-badge-stack,
                    #scrollbutton-up,#scrollbutton-down {
                        padding-top: 7px !important;
                        padding-bottom: 6px !important;
                    }
                ";
    };
  };
}
