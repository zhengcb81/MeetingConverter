# MeetingConverter P3-R12 发现

- MC-G01 的两份 argparse 枚举与引擎能力重复。真实旧入口在引擎调用之前退出 2。现在把模型别名、路径和计算类型交给同一个引擎 owner；底层能力拒绝仍按原生错误写入反馈日志。
- 独立验收静态读取了 Miniconda 的安装元数据，发现已有 `meetingconverter 2.0.0` editable 指向作者工作树 `C:/Temp/s6a/mc-r12`。本次实跑使用从最终候选构建的非 editable wheel，未调用、清理或替换 Miniconda 全局安装。该作者目录目前仍被全局入口引用，需在部署任务中定点切换并验证后才能清理。
