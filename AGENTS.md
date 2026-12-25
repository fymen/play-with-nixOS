# 仓库维护入口

先读 [维护索引](agents.org) 与任务对应的指南。当前实现、锁定输入和求值结果优先于历史文档。
查看 `git status --short`、已暂存和未暂存的差异，保留用户和其他任务的修改。
若用户注明 TRAMP，仓库文件使用根目录相对 Markdown 链接，例如 [Emacs 配置](config/emacs/emacs.org#L2026)。

## 先确定范围

- `make inspect` 查看 [主机清单](inventory/hosts.json) 的能力与发布方式，`make impact` 检查工作树相对 HEAD 的影响范围。继续核对对应的 imports、调用方和跨主机引用。
- NixOS、Home Manager 与包搜索使用 [nixos-config](skills/nixos-config/SKILL.md)，搜包遵循 [搜包简报](skills/nixos-config/SKILL.md#nix-搜包简报)。Emacs、Hyprland、网络及发布按 [技能索引](agents.org) 选取指南。
- 遵循 [模块与脚本约定](docs/conventions.org)。不要顺带修改硬件标识、stateVersion 或无关的 flake 输入。Git 模式会忽略未跟踪的新文件，按任务授权处理索引。

## 自动维护身份

按 [ADR 0014](docs/decisions/0014-agent-identities.org) 区分 Developer、Reviewer 和 Maintainer。仅已安装的运行器可调用对应受限服务。禁止代发本人批准、借个人凭证兜底或让机器人放宽保护。L5 仍需本人批准。人工 PR 参见[审查说明](docs/review.org)。

## 验证和交付

- 独立任务按 [交付流程](docs/agent-workflow.org) 处理。用 `make worktree TASK=<slug>` 预览，`make review FORMAT=json` 核对已提交和未提交的差异，`make draft-pr` 预览草稿。分别确认建树、提交、推送、创建 PR 和合并权限。路径等级仅提示复核范围。
- [ADR 0012](docs/decisions/0012-agent-autonomy.org) 的持续授权仅适用于本机已安装的日常流程。本人明确实施的 Issue 和本机已核实的主动提案可在 L5 以下按分工交付。仅规划、暂停、撤销和原始范围优先。L5、无法判断的风险及规则自身的改动始终交本人审批。普通交互任务不能借用持续授权。
- 日常开发与观察不具备合并权限。仅已安装的[独立控制器](docs/review.org)可在本机授权范围内审查、修复及合并。用 `make merge-plan PR=编号` 只读预检，不得手工模拟控制器写入。
- 先运行相关单测。选定主机后用 `make verify HOST=desktop FORMAT=json` 做语法、离线单测和系统求值，按实际范围替换主机名。共享变更逐台核对。构建前用 `make cost HOST=desktop` 查看离线预览。
- 本机只读诊断使用 `make doctor HOST=desktop FORMAT=json`。分阶段预检使用 `make rollout-plan HOST=desktop FORMAT=json`。仅在本机临时激活与指定路径回退均获授权后才可执行 `rollout-test`，详见[部署说明](docs/deployment.org)。禁止将预检通过视为授权。
- 具体覆盖范围见 [验证说明](docs/testing.org)。Emacs 源码需按 tangle 顺序检查 reader 和括号。桌面行为在获准时验证实际界面。交付时分别说明求值、构建、激活和运行状态。
- `make test` 临时激活系统，`make install` 永久切换，`make boot` 改变下次启动。远程目标 `test_deploy` 和 `deploy` 也会激活系统。先查 [部署说明](docs/deployment.org) 和 [Makefile](Makefile)。
- 以本次授权为准。提交推送、激活部署、清理历史、修改权限或凭证需要对应授权。不要通过更新输入、清理 store 或执行部署引导脚本来排障。不要将凭证、明文或登录状态写进仓库、Nix store 或日志。详见 [安全边界](docs/security.org)。

## 自动维护

已安装的每日运行器按 [ADR 0013](docs/decisions/0013-project-evolution.org) 采集脱敏证据并生成本地草稿。普通开发会话不能继承控制器的 SSH、合并或发布授权。治理修改和运行器更新需本人批准。仅受限的新增 JSON 示例可按[审查规则](docs/review.org)自动交付。
