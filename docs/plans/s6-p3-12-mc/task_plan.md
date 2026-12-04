# S6 P3-R12 MeetingConverter

## 2026-12-04 · 模块定向检查与发布批次

沿用 [S6 总控模块提交与批次发布规则](https://github.com/zhengcb81/company-wiki/blob/master/docs/plans/ecosystem-quality-audit-2026-11-27/priority-and-dispatch-20261202.md#模块提交与批次发布)。以下为 G8 复盘后的本仓执行口径。

1. **初版和返修。** 初版以实际目标分支为基线，用最小公开入口复现原失败，覆盖正常行为及本次改动的直接消费者。返修以最近实际通过、能够证明相关范围的受测树为基线，合跑本轮差异、上一轮失败组及变动的公开接缝。目标分支、依赖、夹具、工具链或对端变化时补验实际影响。缺少可比证据时扩大到能证明影响的范围。
2. **MeetingConverter 的定向入口。** 用 `python .github/scripts/ci_scope.py test --base <基线>` 选择测试，以 `tests/test_provider_exchange_contract.py` 作为现行默认 smoke。用 `meeting-converter`、`meeting-converter-feedback` 及真实媒体夹具验证媒体发现、解码、切片终态和原输出，沿原作业冷读失败回告。中断恢复按原作业标识重试查询，计数验证新增转录、外部请求与费用均为零。音频、子进程或退出边界变动覆盖实际平台及 UTF-8 I/O。回告协议改动加 F4 公开接收和冷读合同。
3. **冻结和正式发布。** 受影响的媒体、转录和反馈定向通过，现有关键节点独审收口后记录冻结 SHA。已有覆盖充分的正式回执时直接用。需要运行时，由发布负责人对冻结版触发一次 [`ci.yml`](../../../.github/workflows/ci.yml) 的 `workflow_dispatch`。Windows、Ubuntu Python 3.13 运行纳入范围的 owner 清单，从独立目录核对原生音频夹具及实际节点回执。专用发布 ref 仅承载冻结版本。定向和正式统一运行时、UTF-8 进程边界及夹具条件。正式失败先合并平台共因并定向复验，再冻结新版本。
4. **复用和交接。** 用本仓可信成功运行核对实际受测树及测试夹具、依赖锁定、工具链、平台、对端版本和运行步骤。PR 的实际 checkout 可能为合并树，单独的 PR head SHA 只作定位。充分覆盖的同版回执可跨 GitHub 触发事件共用，补跑回执未覆盖的独有检查。失败和取消仅用于分诊。只改 PWF 的合并核对文档、链接、差异及现有轻量 CI。

现行普通 PR 自动选择仍比较整个 PR 与目标分支。本地可用 `--base` 指定最近已验候选，用 `--target` 明确用例，或在普通 PR 使用 `S6-Tests:` 补充直接公开用例。手工证据复用按上面的规则执行，跨普通检查和发布的自动去重留在工程改造中。

## 当前

独立切片 MC-G01 已由总控验收并入 `master` 的 `65937a38092b3d8b5298cd76803b1a3947abcda4`。本仓后续发布源码应使用正式包，部署状态须独立验证。[PR #7](https://github.com/zhengcb81/MeetingConverter/pull/7) · [切片交接](review/p3-r12/mc-g01/handoff.md)

## 下一步

将 MC-G01 的固化证据汇入 P3-R12，继续本仓剩余门禁和相应公开接口复验。合并记录已明确分开源码、候选和主线版本。Miniconda 的既有 editable 安装来源见 [findings.md](findings.md)。
