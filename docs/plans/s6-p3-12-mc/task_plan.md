# S6 P3-R12 MeetingConverter

## 2026-12-04 · 模块定向检查与发布批次

执行[S6 总控规则](https://github.com/zhengcb81/company-wiki/blob/master/docs/plans/ecosystem-quality-audit-2026-11-27/priority-and-dispatch-20261202.md#模块提交与批次发布)。本仓版本和测试入口如下。

- 普通 PR 用 `python .github/scripts/ci_scope.py test --base <基线>`，模块烟测为 `tests/test_provider_exchange_contract.py`，并加原问题回归和直接受影响的公开合同。首轮以目标分支为基线，返工以最近已验证候选为基线，保留上轮失败组。目标基线、测试输入、共享依赖或公开接口变动时，重验受影响部分。用转录与反馈 owner 的公开命令复验切片终态、失败回告同一运行和原输出。修改回告或恢复协议时加 F4 总控的接收与冷读合同。音频、子进程或进程退出边界变动时，使用实际受影响平台的音频夹具并核对 UTF-8。
- 发布负责人在实际发布分支用 [`ci.yml`](../../../.github/workflows/ci.yml) 的 `workflow_dispatch` 对冻结版本做一轮全量。Python 3.13 的 Windows、Ubuntu 完成纳入范围的 owner 清单，从独立目录核对原生音频夹具及实际节点收据。定向与全量使用一致的运行时、UTF-8 进程边界和夹具条件。
- 引用成功批次的运行链接、受测候选、输入指纹、用例范围、平台及相关对端版本。实际输入相同且成功回执覆盖所需范围时，沿用冻结批次，包括同一覆盖的普通检查、受测内容相同的合并以及纯计划、交接更新。回执缺失或覆盖不同则补验缺项；失败或取消记录用于分诊。
- 当前 PR 工作流仍以 PR 目标分支为自动选择基线。owner 可用 `--base` 指明最近已验证候选，并以 `--target` 或 PR 的 `S6-Tests:` 补入对应的公开用例。现有 `receipt.py` 已可复用同发布线的等价成功全量回执，跨普通检查与发布的自动去重待另行接线。纯本仓 PWF 修改走说明检查。

## 当前

独立切片 MC-G01 已由总控验收并入 `master` 的 `65937a38092b3d8b5298cd76803b1a3947abcda4`。本仓后续发布源码应使用正式包，部署状态须独立验证。[PR #7](https://github.com/zhengcb81/MeetingConverter/pull/7) · [切片交接](review/p3-r12/mc-g01/handoff.md)

## 下一步

将 MC-G01 的固化证据汇入 P3-R12，继续本仓剩余门禁和相应公开接口复验。合并记录已明确分开源码、候选和主线版本。Miniconda 的既有 editable 安装来源见 [findings.md](findings.md)。
