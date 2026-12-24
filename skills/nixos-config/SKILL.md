---
name: nixos-config
description: 维护 play-with-nixOS 仓库的多主机 NixOS 与 Home Manager 配置，包括搜包、软件包、服务、主机接入、flake 输入和构建故障。用于搜包或系统及用户环境配置任务；纯 Emacs Lisp 或桌面交互配置优先使用对应的仓库 skill。
---

# NixOS 与 Home Manager 配置

从仓库根目录执行命令。先运行 `make inspect` 和 `make impact`，再查 `inventory/hosts.json`、`flake.nix` 和对应 imports，需要架构背景时查 `agents.org`。文档与实现不一致时，以实现为准。检查已有 diff，保留用户正在进行的修改。

## 确定配置归属

- `mkHost` 读取清单中的能力开关。desktop 使用 Hyprland 和 Stylix，laptop 使用 Plasma 6，没有启用 Stylix。服务器分别核实 Home Manager、agenix 和 Comin。
- 系统服务、启动、网络和系统软件包：`hosts/<host>/configuration.nix`，或其导入的 `system/*.nix`、`modules/*.nix`。
- 用户软件包和应用设置：`hosts/<host>/home.nix`，共享应用模块放在 `config/`。创建模块后要接入实际 imports，不能只创建文件。
- `system/`、`modules/`、`config/` 的文件不会自动导入；先查调用方，确认影响范围。桌面模块可能依赖 `hosts/<host>/variables.nix`，不能直接导入缺少这些变量的 VPS。
- NixOS 模块通过 `specialArgs` 获取 `system`、`inputs`、`username`、`host`；Home Manager 通过 `extraSpecialArgs` 获取 `inputs`、`username`、`host`。Home Manager 需要架构时可沿用 `pkgs.stdenv.hostPlatform.system`。

沿用两空格 Nix 缩进和附近的模块风格。不要顺带更新 `system.stateVersion`、`home.stateVersion`、硬件探测文件或无关主机设置。

## 软件包与输入

本机安装或更新软件包时，使用本仓库的 NixOS 或 Home Manager 声明式配置，禁止使用 `nix profile`。

软件包和选项应匹配 `flake.lock` 锁定的 nixpkgs/Home Manager。检查当前定义或锁定版本的源码；搜包需要对照当前上游时，将上游结果与锁定版本分开报告。包名变更时同步检查所有受影响的主机。

新增输入时，检查是否需要沿用现有 `inputs.<name>.inputs.nixpkgs.follows` 模式，并只更新任务涉及的输入。修改后检查 `flake.lock` 的 diff，避免顺带刷新其他依赖。

`mysecrets` 是私有 SSH 输入，`flake = false`。agenix 引用见对应主机的配置和 secrets 目录，部分密文直接随本仓库管理。保持秘密为加密文件引用，不将解密内容放进仓库或诊断输出。私有输入不可访问时，报告具体受阻步骤，不用占位 secrets 替换真实配置。

### Nix 搜包简报

- 首次回报列明实际检索的来源：项目锁定包集（注明修订或目标平台，如适用）、当前上游、NUR 或其他第三方包集。明确标注未查的来源；按任务范围选取来源。
- 对每项结论标明实际证据：属性求值确认属性能否解析，源码搜索只说明匹配情况，构建和运行验证分别报告。源码搜索无命中只表示在所查范围未找到匹配。
- 达到用户指定的停止条件就结束调查。若用户说“无现成包就算了”，报告已查范围与结果，然后停止；自行打包、安装或更改配置需要相应授权。

## 新增主机

在 `hosts/<name>/` 创建所需配置，按 [主机指南](../../docs/hosts.org) 更新清单、重新生成 Make 表并验证发布范围。只在启用 Home Manager 时添加并接入 `home.nix`；只有导入桌面模块时才需要相应 `variables.nix`。硬件配置来自目标机器或用户提供的信息，不复制其他主机的磁盘 UUID、显卡总线 ID 或网络设置。

## 验证与激活

使用构建或部署目标时核对 `Makefile` 的对应配方。

- `make`、`make all`：只显示帮助，无系统变更。
- `make eval HOST=<host>`：只求值；`make build HOST=<host>`：只构建，不激活、不更新锁文件。
- `make debug HOST=<host>`：构建并输出 trace/nom 摘要，不激活；管道失败会正确返回错误。
- `make test HOST=<host>`：临时激活；`make install HOST=<host>`：永久切换。
- `make update`：只更新全部输入；`make update-secrets`：只更新 `mysecrets`，均不激活。
- `make boot HOST=<host>`：配置下次启动的系统，不切换当前系统。本地激活目标要求 `HOST` 与本机对应的 flake 名一致（`vivobook-nixos` 映射到 `laptop`），可用 `ALLOW_HOST_MISMATCH=1` 显式覆盖。
- 远程目标必须显式指定 `HOST`。先用 `make plan HOST=oracle-vps` 核对配置和目的地。`make deploy HOST=oracle-vps` 和 `make test_deploy HOST=oracle-vps` 分别执行远程 `switch` 和 `test`。可覆盖 `DEPLOY_HOST` 和 `BUILD_HOST`，其中 `HOST=vps` 和 `HOST=desktop` 需要显式指定 `DEPLOY_HOST`。
- `make clean`、`make cleanup`：清理历史或 store，不激活，会减少可回滚代数。
- 本地目标未指定 `HOST` 时使用本机对应的 flake 名。普通验证和激活目标均禁止自动更新锁文件。

普通修改先用 `make verify HOST=desktop` 和 `make cost HOST=desktop`，按任务范围选择主机。若需直接求值或实际构建，可分别使用以下命令。

```sh
nix eval --no-update-lock-file .#nixosConfigurations.desktop.config.system.build.toplevel.drvPath
nix build --no-update-lock-file --no-link .#nixosConfigurations.desktop.config.system.build.toplevel
```

共享模块影响多个主机时，验证实际导入它的主机；不需要为仅修改说明文字构建整个系统。Nix flake 可能忽略新建但未跟踪的文件；遇到路径缺失先检查 `git status`，说明原因并依照任务已有的暂存授权处理。

构建、求值、激活和远程部署是不同的结果。仅在任务已授权相应操作时激活或部署；已有授权无需再次询问。构建遇到下载、SSH 或权限限制时准确报告，不将这些限制描述成配置错误。最终说明影响的主机、实际完成的验证和仍未验证的部分。
