# P3-12 调查

- `_RECORDERS` 用公开目的地和 caller 坐标复用一个写对象，忽略此次调用的恢复根。两个真实入口共享不可用目标时，后者的本地 I/O 失败实际落在前者的记录里，而且其复用对象已结束交付。
- 一个 CLI 启动生成一次 FeedbackSession，显式传入批处理和文件处理。原写入器、实际恢复及公开格式持续使用。独立调用另建 recorder。没有进程级全局缓存。
- 独立冷读能够取回各自的原证据和未改动的公开坐标。旧 owner 的 terminal 选择只识别 publication-outcome，同一条真实 startup-outcome 仍显示 unconfirmed。这是后续同仓小切片，当前没有更改结算语义。
