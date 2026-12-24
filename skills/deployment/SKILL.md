---
name: deployment
description: 核对本地与远程部署目标、预览、授权范围和激活后的验收。
---

# 部署

1. 阅读 [部署流程](../../docs/deployment.org)。核对 HOST、实际目标身份、构建主机、激活动作、清单及 CI 发布方式。保护正在进行的其他改动。
2. 先用 inspect、impact、verify 和 cost。远程目标用 `make plan HOST=<host>` 核对目标，临时激活动作用对应目标的 `make -n` 确认。避免混用多个目标。
3. 记录已知可用的系统代与恢复通道。获得明确授权后执行对应动作。禁止把 test 当成单元测试，也不要用 master 推送代替未经授权的部署。
4. 对比实际运行系统、默认系统和关键服务。区分分支、缓存、激活、运行结果。异常时按 [恢复流程](../../docs/recovery.org) 处理。
