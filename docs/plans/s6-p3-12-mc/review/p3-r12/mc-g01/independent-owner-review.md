# MC-G01 最终源码独立验收

2026-12-02。接收复验使用 `C:/Temp/s6a/mc-g01-root` 中的精确候选 `cf7cb467743b91e3b1902ac95c958e1c3b8f7a5b`。源码 `21ce3457e5a45218764a6b9a6efe3bba65cfee3e` 与首位审查员验收的 `6c07be49` 之间，生产字节一致，增量只增加测试和审查证据。最终交接提交随后只改文档。允许合并。

| 验证 | 实测 |
|---|---|
| 基线 `0cb9861f` 加最终测试，旧设备/旧模型/配置四项对照 | 4 项通过 |
| 同一基线的四个新模型或部分覆盖反例 | 4 项失败，argparse 拒绝后未调用引擎 |
| 精确候选 `pytest -q tests/test_s6_transcribe_backend_options.py tests/test_transcribe_integration.py` | 22 项通过，退出 0 |
| 离线重新构建并安装 wheel，核对真正导入文件在隔离安装根 | SHA-256 `c9493d0e07e1f76c68e6fc9a52c683972047c7eddf88ea360ecf88c15452a55d`，与候选生产源码字节可核对 |
| 真正的安装命令 `meeting-converter … --engine whisper --no-translate --model distil-medium.en --compute-type int8_bfloat16` | 退出 0，离线引擎收到完整参数一次，产出预期文本 |
| 改为替身明确拒绝的 `root_rejected_type` | 退出 1，仍收到一次，反馈可读回 engine_init/ValueError，没有成功文本 |
| 同版正式 CI | Windows、Ubuntu 均通过。[本次 CI](https://github.com/zhengcb81/MeetingConverter/actions/runs/46984414574) |

Ubuntu 首次在下载 69.3 MB 系统原生音频依赖时耗尽工作流时限，测试未开始。Windows 已通过，仅重试 Ubuntu 单个作业，同一源码上真实 ffprobe 及完整测试均通过。

测试使用合成 WAV 和封闭网络的引擎替身，目标是验证真实入口将能力交给引擎及保留失败原由。两个测试组均使用无窗入口，各自隔离根已经移除。原始音频在两次安装入口验证前后哈希一致。全局现有 Miniconda 没有改动。
