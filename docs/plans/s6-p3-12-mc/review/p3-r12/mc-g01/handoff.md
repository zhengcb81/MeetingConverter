# MC-G01 交接（handoff）— 转录模型与计算类型透传

## 卡片与门禁

| 项 | 值 |
|---|---|
| 门禁 ID | `MC-G01`（REMOVE 类；门禁台账：company-wiki 仓 `docs/plans/ecosystem-quality-audit-2026-11-27/p3-runtime-gate-relaxation.md` M12 第 1 行，跨仓无法相对链接） |
| 所属整卡 | P3-R12 MeetingConverter 第一梯队返工卡（`p3-r12-mc-remediation.md`） |
| harness 卡 | `harness_lanes/g8-mc-engine-options.md` |
| 旧版 SHA（基线） | `0cb9861f37478845b1023af8f16fd4583d1908e1`（`master` 发布基线） |
| 源码 SHA（候选） | `21ce3457e5a45218764a6b9a6efe3bba65cfee3e`（工作树 `C:/Temp/s6a/mc-r12`，分支 `codex/s6-p3-r12-mc-remediation`） |
| 分支 / PR | `codex/s6-p3-r12-mc-remediation`，[PR #7](https://github.com/zhengcb81/MeetingConverter/pull/7) 已合入 `master` 的 `65937a38092b3d8b5298cd76803b1a3947abcda4` |
| 独审 | **PASS**（独立 agent 从冻结提交冷复跑，回执：[review_receipt.md](review_receipt.md)） |

## 变更内容

1. `src/meeting_converter/cli/transcribe_command.py`：删除 `-m/--model` 的 `choices=["tiny","base","small","medium","large-v3","turbo"]` 与 `--compute-type` 的 `choices=["int8","float16","float32"]`，改为开放参数并注明能力由 faster-whisper/CTranslate2 判定。`--device`/`--engine` 的 choices 未动（其他 owner 范围）。
2. 新增 `tests/test_s6_transcribe_backend_options.py`（12 用例，全部零网络、零下载、零付费、tmp_path 隔离、引擎替身记录最终入参）。替身沿用本仓既有子进程内嵌 faster_whisper 双身模式（`tests/test_config_cli.py` 的 `CLI_CHILD`）；conftest 的 `mock_whisper_model`（MagicMock）无法跨越子进程边界，故在子进程内按同一模式复刻，记录最终入参并实现"拒绝值抛 ValueError"的注入点。
3. 证据目录 `docs/plans/s6-p3-12-mc/review/p3-r12/mc-g01/`：`evidence_summary.json`、`red_run_receipt.json`、`green_run_receipt.json`、`green_run_receipt_r2.json`、`review_receipt.md`。

## 旧版复现（RED 依据，基线 0cb9861f）

- 命令：真实 CLI 路径 `transcribe_cli.main()` + `--model large-v3-turbo --compute-type int8_float16`（私有不可见控制台，`private_console_verified=true`）
- **实际（旧）**：`SystemExit 2`；stderr：`argument -m/--model: invalid choice: 'large-v3-turbo' (choose from tiny, base, small, medium, large-v3, turbo)`；**引擎调用 0 次**
- **预期（新）**：值透传到引擎 owner，由 faster-whisper/CTranslate2 判定能力
- RED 套件在基线提交上：6 失败 / 3 通过——失败项全部命中 argparse exit 2 + `invalid choice`（新值透传 4 项 + 引擎拒绝反例 2 项），通过项为旧值、打包默认值、纯 config 路径（config 路径从未被 argparse 拦截）

## GREEN（候选 21ce345）

| 命令 | 退出码 | 结果 |
|---|---|---|
| `python -B -m pytest -q tests/test_s6_transcribe_backend_options.py tests/test_transcribe_integration.py`（各自 tmp 临时根） | 0 | 初版 **20 passed**（`green_run_receipt.json`）；独审建议补测后终版 **22 passed**（`green_run_receipt_r2.json`） |
| `git grep -n -E "choices=\[\"tiny\"\|choices=\[\"int8\"" -- src/meeting_converter/` | 1（零命中） | 零残留 |
| 公开入口 `C:/Miniconda/Scripts/meeting-converter.exe audio.wav -o out --engine whisper --no-translate --model large-v3-turbo --compute-type int8_float16`（cwd 在源码目录以外，本地 faster_whisper 替身经 PYTHONPATH 注入，不访问外部网络） | 0 | 引擎 owner 恰好收到 `model=large-v3-turbo, compute_type=int8_float16`；转写完成、失败 0、产物 `out/audio_原文.txt` |

测试覆盖面：`large-v3-turbo`+`int8_float16`、`distil-large-v3`+`auto`、本地模型目录路径、原值（tiny/cuda/float32）、打包默认（small/cpu/int8）、CLI 覆盖已配置默认、CLI 部分覆盖回落 config、config 单独选新值、`--device tpu` 仍被 argparse 拒绝（守门未越界护栏）、引擎拒绝 `float64` / 无效模型名 → **exit 1 + stderr 可见 `ValueError` + 诊断日志 `engine_init`/`ValueError` 可读回 + 无假装成功的转写产物**。

## 独审（PASS）

独立审查 agent 从冻结提交 `6c07be49`（后补测至 `21ce345`）冷复跑全部正反例与公开入口，审查 diff 范围与漏测事项，结论 PASS、无阻断；两条建议（`--device` 无效值护栏、部分覆盖回落）已采纳并补测重验（22 passed）。详见 [review_receipt.md](review_receipt.md)。

## 范围与边界

- 未触碰：转写输出格式、CLI 对已配置默认值的优先级、付费/外部调用路径、`--device`/`--engine` 的既有 choices、`engines/whisper.py`（无第二处同类白名单，无需联动）。
- 旧回归核对：`tests/test_feedback_owner.py` 的 `invalid choice` 断言属于 feedback-owner CLI 凭据脱敏测试，与本卡无关；无旧测试断言本卡的误拒。
- 环境备注：`C:/Temp/s6a/p3-win-private-tree-v2.ps1` 依赖 pwsh 7 且 `ProcessStartInfo.ArgumentList` 在 Windows PowerShell 5.1 不存在，本机无 pwsh；本 lane 使用语义等价的 5.1 兼容副本 `C:/Temp/s6a/mc-g01/p3-win-private-tree-mcg01.ps1`（不可见控制台分配与所有权校验逻辑未变）。
- 本地安装：为验收公开入口以 `pip -e --no-deps --no-build-isolation` 安装 `meetingconverter 2.0.0` 至 Miniconda（PEP 660；wheel 全量安装被沙箱 bulk-delete 保护拦截，可复验时可改用 wheel 路径）。

## PWF 回填

- 本卡交接链接：`docs/plans/s6-p3-12-mc/review/p3-r12/mc-g01/handoff.md`（本文件）
- 按派工规则"施工中不写同伴仓、总控文档或生产数据"，harness 不写 wiki 整卡；MeetingConverter 仓内本轮（P3-R12）尚无 PWF 文件。回填链接已在此写明，待总控/ROOT 在主仓 PWF 与本仓 P3-R12 PWF 建立时落入。

## 状态

- [x] 旧版复现（RED 依据）
- [x] 新测试 + 实现修复（GREEN 22/22）
- [x] 零残留机检
- [x] 源码目录以外公开入口复验
- [x] 独审 PASS
- [x] 候选提交并推送（分支 `codex/s6-p3-r12-mc-remediation`，SHA `21ce3457`）
- [x] ROOT 签收并并线；冷复跑结果见[最终源码独审](independent-owner-review.md)。
