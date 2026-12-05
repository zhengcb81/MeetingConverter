# S6 P3-R12 MeetingConverter

## 2026-12-05 · 本仓验证与发布入口（SSOT 精简版）

> **全局规则单一事实源（SSOT）**：整仓一卡（1 仓 1 PR）、分级独审（纯 `REMOVE` 免独审 / 单仓 `RELAX` 最多 1 轮 P0/P1 独审）、免切旧版录 RED、废弃审批一刀切（死守落盘历史数据）、PR 即回执（免四件套与事后文档 PR）、开发快检 + 合并前 1 次双平台全量及 4 条底线，统一遵循 [S6 总控执行规则（SSOT）](https://github.com/zhengcb81/company-wiki/blob/master/docs/plans/ecosystem-quality-audit-2026-11-27/priority-and-dispatch-20261202.md#模块提交与批次发布)。本仓只维护下方特有入口，不再复制粘贴总规。

- **开发快检与定向**：`python .github/scripts/ci_scope.py test --base <最近已验基线>`（默认 smoke：`tests/test_provider_exchange_contract.py`；PR 补测用 `S6-Tests:`）。
- **核心公开入口与接缝**：`meeting-converter`、`meeting-converter-feedback`（真实媒体发现/解码/断点续译/原作业冷读与零重复转录费用）；回告协议变动测 F4 合同。
- **合并前双平台全量（1 次）**：[`ci.yml`](../../../.github/workflows/ci.yml) `workflow_dispatch`（Python 3.13 Windows + Ubuntu 离线全量与原生音频夹具；同输入回执复用）。

## 当前

独立切片 MC-G01 已由总控验收并入 `master` 的 `65937a38092b3d8b5298cd76803b1a3947abcda4`。本仓后续发布源码应使用正式包，部署状态须独立验证。[PR #7](https://github.com/zhengcb81/MeetingConverter/pull/7) · [切片交接](review/p3-r12/mc-g01/handoff.md)

## 下一步

将 MC-G01 的固化证据汇入 P3-R12，继续本仓剩余门禁和相应公开接口复验。合并记录已明确分开源码、候选和主线版本。Miniconda 的既有 editable 安装来源见 [findings.md](findings.md)。
