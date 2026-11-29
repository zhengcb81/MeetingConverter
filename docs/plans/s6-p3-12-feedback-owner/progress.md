# P3-12 实施与证据

- Windows 原生 RED 以两个实际 transcribe.main 启动造成类型不同的真实配置故障。第一条在正确恢复根冷读为 done，第二条冷读为 unknown。没有调用任何转录或付费供应商。回执 `C:/Temp/s6a/mc-p3-session-proof/red.xml`。
- GREEN 60 项。F4 两个恢复根都冷读为 done，逐一保持原 step 和证据引用。真实 JSONDecodeError 与 FileNotFoundError 分开保留，发布标记只绑定各自事件，原成本状态保持未知。包含原输出、显式目的地、脱敏和静态边界回归。回执 `C:/Temp/s6a/mc-p3-session-proof/native-final.xml`。
- 测试用的临时资料已清理。此提交交总控按精确源码独审，未启动线上服务或部署。

## P3-12d 原启动终态

- 用真实 CLI 保留的启动拒绝及原 run-started 复现：两种原 F4 查询都落为未确认。仅用 --help 的启动接受对照保持未确认。收据 `C:/Temp/s6a/mc-p3-terminal-proof/red.xml`。
- 修复后 24 项通过。只有同一原坐标、证据和版本下的真实启动失败才作为终态，半条记录和从未派发的情况保留原信息。费用仍未知。未改写原文件或触发实际转录。收据 `C:/Temp/s6a/mc-p3-terminal-proof/final.xml`。

## P3-12e 与 P3-12f 候选验收

- 发布基线 305c3d5f 的真实 pip wheel 在不可导入的 setuptools 私有构建入口失败。候选使用标准构建入口和明确的 src 生产包，pytest 系列移至开发依赖。本次验收从无源码、无 PYTHONPATH 的空目录运行四个实际安装的命令。真实坏配置已记录原错误，查不存在的回告未建 SQLite，未调用任何转录或翻译供应商。离线 wheel SHA256 为 1c95fd4946d66381a85959e85bec95eb2d3567f8c8522afee53ee8dd30e42e54，收据 C:/Temp/s6a/mc12-installed-final.log。
- 一份回告按观察记录、交付、运行会话、启动终态、操作和纯结果投影拆开。实际 SQLite 表、锁和事务由同一存储组件负责，F4 高层只获得两个已声明的能力。裸存储替身与真实 SQLite CLI 给出相同裁定，重复请求仅持久化一次，原资料字节保持一致。
- 公司资料写入的 RED 复现同步失败仍覆盖原文件。统一使用真实原子写入组件，原文件遇失败保留，Windows 目标占用使用有上限的重试。原始转写输出和冻结文件的现有原生断言均保留。
- 完整原生 Windows 离线集 423 项全部通过，93.43 秒。包含真实 F4 原作业冷读、阻断高层导入、共享存储端口、受控供应商窗口、强停复用以及新公司资料同步失败。收据 C:/Temp/s6a/mc12-native-win-final.xml。
- 扫描全部 54 个生产文件和源码入口，运行依赖环为 0，最长文件 480 行。诊断用的线程上下文和启动收据落地后才加载业务命令，各留一条明示观察。退役原三个引擎内部延迟导入与 CLI 直接访问 SQLite 的记录。
