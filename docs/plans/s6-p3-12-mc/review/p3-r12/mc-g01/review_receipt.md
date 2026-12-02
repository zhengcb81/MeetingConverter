# MC-G01 独立审查回执（review_receipt）

- **门禁 ID**：MC-G01（REMOVE · `--model`/`--compute-type` argparse `choices=` 误拒）
- **审查员**：独立审查 agent（MC-G01 独立审查员），与本卡 harness 非同一执行者
- **冻结源码 SHA**：`6c07be49c30b66f49d943192f9148e6f72f5a447`（分支 `codex/s6-p3-r12-mc-remediation`，基线 `0cb9861f37478845b1023af8f16fd4583d1908e1`）
- **冷复跑时间**：2026-12-02 20:50–20:55（本地时间）
- **工作树状态**：`git rev-parse HEAD` = `6c07be49c30b66f49d943192f9148e6f72f5a447`；`git status --porcelain` 为空（无未提交改动）

## 1. 实际运行的命令与退出码

| # | 命令（均在 `C:/Temp/s6a/mc-r12` 或注明处） | 退出码 |
|---|---|---|
| 1 | `git rev-parse HEAD && git status --porcelain` | 0 |
| 2 | `git diff 0cb9861f..6c07be49 -- src/meeting_converter/cli/transcribe_command.py tests/` | 0（diff 审阅） |
| 3 | `/c/Miniconda/python.exe -B -m pytest -q tests/test_s6_transcribe_backend_options.py tests/test_transcribe_integration.py` | 0，`20 passed in 20.22s` |
| 4 | `git show --stat 6c07be4`（提交全貌核对） | 0 |
| 5 | `git grep -n -E "choices=\[\"tiny\"\|choices=\[\"int8\"" -- src/meeting_converter/` | 0，**零命中** |
| 6 | 公开入口：`cd C:/Temp/s6a/mc-g01-review-r7x2 && PYTHONPATH=<stub> C:/Miniconda/Scripts/meeting-converter.exe audio.wav -o out --engine whisper --no-translate --model large-v3-turbo --compute-type int8_float16` | **0** |

## 2. 预期与实际

### 2.1 diff 范围（命令 #2/#4）
- 提交仅含 5 个文件：`transcribe_command.py`（±9 行）、新增 `tests/test_s6_transcribe_backend_options.py`（258 行）、3 个证据 JSON。未触碰 `src/` 其他文件。
- `--model` 与 `--compute-type` 的 `choices=` 已删除，替换为 help 文案；`--device` 的 `choices=["cpu","cuda","auto"]` 原样保留；`--engine`、输出格式、CLI 优先级逻辑、付费调用路径均未改动。符合卡面"能力判定交由 faster-whisper/CTranslate2"。

### 2.2 冷复跑测试（命令 #3）
- 预期：9 个新用例 + 集成测试全绿。
- 实际：`20 passed in 20.22s`，退出码 0。与 green_run_receipt.json（20 passed）一致。

### 2.3 RED 证据核对（red_run_receipt.json）
- 基线上 6 failed / 3 passed，失败均为 `exit_code: 2, calls: []`，stderr 含 `invalid choice: 'large-v3-turbo' (choose from tiny, base, small, medium, large-v3, turbo)`，与台账 MC-G01 行描述的误拒行为一致。

### 2.4 公开入口冷复跑（命令 #6）
- 环境：源码目录以外的临时目录 `C:/Temp/s6a/mc-g01-review-r7x2/`，合成 `audio.wav`（任意字节），本地 faster_whisper 替身（stub 目录 `faster_whisper.py`，`atexit` 写 `calls.json`），`PYTHONPATH` 指向 stub 目录，替身零网络访问。
- 预期：exit 0，引擎 owner 恰好收到 `model=large-v3-turbo, compute_type=int8_float16`。
- 实际：exit 0；`calls.json` 恰好 1 条 `local_engine` 记录 `{"model": "large-v3-turbo", "device": "cpu", "compute_type": "int8_float16"}` + 1 条 `local_transcription`；stdout 显示转写完成 1 段并输出 `out\audio_原文.txt`。**验收观察量达成**。
- 复验后已删除本人临时根（零残留确认）。

## 3. 测试质量与漏测审查

已锁定的关键行为（均合格）：
- **CLI 优先于已配置默认值**：`test_cli_flags_override_the_configured_defaults` 在 config 写 `whisper_model=medium/whisper_compute_type=int8` 后传 CLI 新值，断言引擎实参为 `large-v3-turbo/int8_float16`，优先级被真实锁住。
- **失败反例**：两个反例断言 exit 1 + stderr 含原生 `ValueError` + 诊断日志 `stage=engine_init, error_type=ValueError` 可读回 + 输出文件不存在（不假装成功）。
- **网络与缓存隔离**：子进程内封禁 `socket.connect/connect_ex/create_connection/getaddrinfo`；替身经 `sys.modules` 注入；环境变量白名单化。零下载、零付费。
- **零用户目录污染**：`RESEARCH_FEEDBACK_DIR`/`RESEARCH_FEEDBACK_STATE_ROOT` 均指向 `tmp_path`，且子进程 `config.runtime_root` 被替换到 `tmp_path`，`cwd=tmp_path`。

发现的问题（无阻断）：

| 级别 | 问题 |
|---|---|
| 阻断 | 无 |
| 建议 | `tests/test_s6_transcribe_backend_options.py:184-191`（原值用例）传了 `--device cuda`，但缺少 `--device` 无效值仍被 argparse 拒绝的反例——`--device` choices 属其他卡范围，此处不阻断，建议后续补一条防误删的回归护栏。 |
| 建议 | `test_cli_flags_override_the_configured_defaults` 未覆盖"部分覆盖"场景（CLI 只传 `--model`、compute_type 回落 config 值），属测试完备性增强项。 |

## 4. 独审结论

**PASS**

- diff 范围精确匹配 MC-G01 卡面，`--device`/`--engine`/付费路径未触碰；
- 命令 #3 冷复跑 20/20 通过（exit 0），命令 #6 公开入口 exit 0 且引擎 owner 实参精确匹配；
- 残留检查（命令 #5）零命中；
- RED/GREEN 证据与台账描述一致，测试隔离干净、无用户目录污染、零网络依赖。
- 未做任何 git commit / push；`src/` 与 `tests/` 零改动（本回执为本任务唯一写入）。
