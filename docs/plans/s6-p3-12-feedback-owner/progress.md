# P3-12 实施与证据

- Windows 原生 RED 以两个实际 transcribe.main 启动造成类型不同的真实配置故障。第一条在正确恢复根冷读为 done，第二条冷读为 unknown。没有调用任何转录或付费供应商。回执 `C:/Temp/s6a/mc-p3-session-proof/red.xml`。
- GREEN 60 项。F4 两个恢复根都冷读为 done，逐一保持原 step 和证据引用。真实 JSONDecodeError 与 FileNotFoundError 分开保留，发布标记只绑定各自事件，原成本状态保持未知。包含原输出、显式目的地、脱敏和静态边界回归。回执 `C:/Temp/s6a/mc-p3-session-proof/native-final.xml`。
- 测试用的临时资料已清理。此提交交总控按精确源码独审，未启动线上服务或部署。

## P3-12d 原启动终态

- 用真实 CLI 保留的启动拒绝及原 run-started 复现：两种原 F4 查询都落为未确认。仅用 --help 的启动接受对照保持未确认。收据 `C:/Temp/s6a/mc-p3-terminal-proof/red.xml`。
- 修复后 24 项通过。只有同一原坐标、证据和版本下的真实启动失败才作为终态，半条记录和从未派发的情况保留原信息。费用仍未知。未改写原文件或触发实际转录。收据 `C:/Temp/s6a/mc-p3-terminal-proof/final.xml`。
