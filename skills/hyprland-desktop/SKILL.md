---
name: hyprland-desktop
description: 维护本仓库通过 Home Manager 管理的 Hyprland 桌面，包括显示器、缩放、快捷键、Waybar、启动器、通知、锁屏和配套脚本。用于 desktop 的 Hyprland 行为与外观修改。
---

# Hyprland 桌面配置

从 `hosts/<host>/home.nix` 的 imports 和 `hosts/<host>/variables.nix` 确认目标主机。当前仅 desktop 导入该桌面模块。laptop 使用 Plasma 6，用 `make inspect` 和实际导入关系核对目标。

## 修改位置

- `hosts/desktop/variables.nix` 管理 hdrMonitor、extraMonitorSettings 和 wallpaper。终端和浏览器在 `config/hyprland.nix` 中声明。
- `config/hyprland.nix`：通过 `wayland.windowManager.hyprland.extraConfig` 中的 Nix 字符串生成 Hyprland 配置，含按键、窗口规则、自启动、环境变量；同一文件还配置 Hyprlock、Hypridle、壁纸链接和截图设置。
- `config/waybar.nix`：Waybar 模块、事件命令和样式。
- `config/rofi.nix`、`config/swaync.nix`、`config/wlogout.nix`、`config/fcitx.nix`：启动器、通知、注销与输入法。
- `scripts/*.nix`：以 `pkgs.writeShellScriptBin` 等方式打包的辅助命令；是否安装取决于调用方，新增脚本需要接入 `home.packages` 或其他实际使用处。

## 保持配置联动

新增或修改快捷键时，查找同一组合是否重复，检查绑定使用的命令是否已安装。`terminal` 可能是带参数的命令（当前为带选项的 Kitty 启动 tmux），不要无意间当成单个可执行文件路径引用。

`scripts/list-hypr-bindings.nix` 是手工维护的帮助窗口，与实际快捷键可能存在旧差异。以 `config/hyprland.nix` 为事实来源，同步本次涉及的帮助条目，不顺带改动无关快捷键。

修改 Nix 多行字符串中的 shell 时区分 Nix 插值 `${...}` 和 shell 插值；在 Nix 缩进字符串中，shell 的 `${var}` 通常需写成 `''${var}`。检查传给 launcher、Waybar 的引号和参数边界。

先读 [主题决策](../../docs/decisions/0002-theme-system.org)，再核对 `config/themes/`、`config/desktop-home.nix` 和应用自身的覆盖。仅修改壁纸时保留主题。

显卡差异来自系统配置：desktop 启用 NVIDIA，laptop 启用 AMD。涉及驱动、输出端口或渲染故障时查看 `hosts/<host>/configuration.nix` 和实际驱动开关；不从导入了哪些驱动模块推断实际启用状态。

## 验证与会话应用

先运行 `make verify HOST=desktop` 和 `make cost HOST=desktop`。需要时用 `make check-desktop` 检查生成的 Lua 和依赖。以下命令会构建完整系统。

```sh
nix build --no-update-lock-file --no-link .#nixosConfigurations.desktop.config.system.build.toplevel
```

`make` 只显示帮助；`make build HOST=<host>` 只构建、不激活、不更新锁文件。只有明确授权时才运行 `make test`、`make install` 或部署目标；普通桌面修改不应顺带更新依赖。

运行中的桌面不一定加载了新配置。仅在任务授权的范围内重载或重启相关组件；本任务若只是编辑配置，交付文件与验证结果即可。不要直接改写 Home Manager 管理的生成文件来代替持久修改。

如果执行了运行时验证，区分配置错误、缺失命令、服务失败和不存在 Wayland 会话的环境限制。说明哪些结果来自静态检查或构建，哪些来自实际桌面观察。
