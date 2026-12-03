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

- Linux 识别待纠正夹具。旧用例把 Windows 根路径视作普遍不可写，Linux 会把它当作合法的相对文件。现使用真实文件作为旁路父路径，验证主任务与旧文件字节均保留。Windows、Linux 原生各 1 项通过。已从隔离工区定点清理该旧夹具产生的四个文件。
- Linux 洁净 wheel 已通过。Linux 全矩阵需要托管环境提供已声明依赖。本机隔离版缺失 ctranslate2 的离线构建依赖，未将环境缺依赖当作业务验证通过。

## Phase 3 正式发布

2026-11-29，双平台托管回归和总控独审均通过后，将与候选相同的 3e3135ab309387d7905d30e3ad9c0ae66dde2971 正常快进至远端 master，并读回确认。Windows 原生全组 423 项全过。洁净 wheel 从独立空目录运行四条公开命令。静态检查扫描 54 个生产文件，零环、零跨文件私有穿透，最长 480 行，回告仓储的公开能力为两项。保留每个作业的诊断上下文和启动回告成功写入以后才加载命令的顺序。两项均有故障复现用途。正式宿主未在本卡触发。

[同版 Windows 与 Linux CI](https://github.com/zhengcb81/MeetingConverter/actions/runs/46249545345)

## MC-G02 至 G04 暂停交接

- 候选先以原入口独立验证 79 项通过。补真实 M4A 错后缀回归，原版本 1 项失败、3 项过。单媒体解码重构后的重点组合 100 项通过。其中含真实 FFmpeg 改名文件、成功和供应商失败分别清理转换件、Whisper 关闭翻译使用小段落值、F4 原日志复读和虚拟时钟。
- Windows 长路径先重现一项原故障，再以同一真正子进程用例验证通过。只是测试冷读错报，生产回告明细和原异常类别仍在，无需改 F4 协议。
- 当前本地候选待最终测试记录和正式版本冻结。未调用真实供应商、未启动模型、未部署正式宿主。恢复时复用本工区，无需重开施工目录。

- 暂停前无 HTTP 测试服务的 Windows 整组首跑为 428 通过、10 失败。根因是后端选项夹具用非音频、一个长路径断言未规范化两侧、原 finished 明细漏沿用本仓安全的解码器诊断投影。修复后本组的全部失败项及相关对照 14 项通过；更新后的整组和正式双平台 CI 保留为恢复后的验收，未把两批结果合称全套通过。

## 2026-12-03 续接与独立复核

- 核对远端发布基线 `8696670`，恢复原 G02–G04 隔离工区。独立复现的四个拒绝分别来自 Wave64、WavPack 与两个引擎的组合。文件内容探测和转换已修正。
- Windows 重点组 77 项通过。包含真实媒体、旧工具缺少 fd 协议时切换至真实可寻址管道、输出清理、原件保留、短段落、关闭翻译和禁网 CLI。未加载真实模型或使用付费供应商。完整收据保存在 `C:/Temp/s6a/mrvujqwo7x/q.xml`。

- 本机无监听夹具整组在容器修正后一次完成，446 项通过、5 项回环 HTTP 夹具按运行限制由托管 CI 执行。收据为 `C:/Temp/s6a/mrvujqwo7x/w.xml`。随后针对成品段长的两项测试在两个引擎都得到一段，故障保存在 `pr.xml`；修正后配置、工厂和流水线相关 51 项通过，收据为同目录 `pg.xml`。
- 候选 `9607ce9` 的媒体、CLI、供应商诊断 85 项通过，含真实 MPEG Layer II 的错误后缀与编码转换，收据为同目录 `cg.xml`。以上本机分组对应各次修订，不相加作为最终完整矩阵。
- 候选 `9607ce9` 离线构建 wheel SHA-256 `1f8080ebb408860a8870ec45c8dd0b7a1c3de5017c9a2e3cdd71f33a0dd3fc04`。在源码外的安装目录运行真正的 `meeting-converter.exe`，MiMo 将改名 MP3 的 M4A 转为可由独立 FFprobe 识别的 3573 字节 MP3，传输替身收到一次请求；Whisper 从改名的 WavPack 读取 16000 个 float32 样本交给离线模型替身。20 字配置产出分别为 19/12 字与 12/19 字。两个原件 SHA 均相同，临时转换件均回收。原始证据为 `C:/Temp/s6a/mrvujqwo7x/wheel2/proof.json`。
- 冻结前对 100 个源码、测试和构建配置文件按路径和本机原始字节取 SHA-256，得到 `2c70b207540397292a5404e90ef97fa2c43a0ed2e1d9bc794a358981fad98761`。合并裁定以该候选提交在两平台的完整收据和主线关系为准。[本候选的 PR、双平台检查和合并记录](https://github.com/zhengcb81/MeetingConverter/pull/8)

### 双平台 CI 的依赖兼容修正

`9607ce9` 在 Windows 与 Linux 各有 26 项失败。两平台安装 PyAV 19.0.2、旧主机使用 PyAV 17.0.1；新版本已经删除 `av.open` 的可选 `metadata_errors` 参数。修复沿用原始单文件和协议限制，新签名使用其默认元数据处理，旧签名继续容忍非 UTF-8 元数据。其他打开失败保留原始错误。 [两平台原始失败](https://github.com/zhengcb81/MeetingConverter/actions/runs/47183039977)

修正后的本机 44 项覆盖两平台的失败路径，旧版真实库和新签名替身都解码出相同 PCM。最终离线 wheel SHA-256 为 `2875c0e054e79d4f69c98ddf63a33f8d978bd9185e0d5e7f35298c1bbf096aab`。独立安装后复验 MiMo 和 Whisper 两个公开命令，原件 SHA、MP3、16000 个 PCM 样本与 20 字段落实测均保持。收据为 `C:/Temp/s6a/mrvujqwo7x/av.xml` 和 `C:/Temp/s6a/mrvujqwo7x/release/proof.json`。更新提交的最终托管矩阵见 [PR #8 的检查](https://github.com/zhengcb81/MeetingConverter/pull/8/checks)。

## 2026-12-03 正式合并与最终验收

ROOT 在独立复核与 CI 通过后接收 PR #8。候选 `5a80fc1e22b311ddeced7a8a8804015a221dddd2` 和远端 master 合并提交 `05ab0d6aed9523b6a1033d94511597db4917ce1b` 的 Git 树均为 `49a57667b52a60c226f534e6cdc120c5863c0d38`。原主线父提交为 `869667004e364759a21a8ea15c5acb83b36603e3`。 [正式合并](https://github.com/zhengcb81/MeetingConverter/pull/8)

- 完整托管矩阵使用 PyAV 19.0.2。Windows 455 个测试全部通过，Ubuntu 451 个通过，按既有策略排除 4 个 Windows 专属测试。两平台还各通过 26 个覆盖工具自检，已上传与候选 SHA 绑定的采集、实际执行节点收据。 [Windows](https://github.com/zhengcb81/MeetingConverter/actions/runs/47184355030/job/144532063160) · [Ubuntu](https://github.com/zhengcb81/MeetingConverter/actions/runs/47184355030/job/144532062352)
- IQS 独立复核员另制 307451 字节、2 秒、44.1 kHz 双声道 ALAC MOV，mdat 和 moov 的零基字节偏移分别为 32 和 306629。带中文、空格、未知后缀的同一文件经实际公开入口送达两个引擎。MiMo 传输替身收到 32853 字节的真实 MP3，Whisper 模型替身收到 32000 个 float32 样本。将段长设为 6 后，实际原文段长分别为 6/6/4 和 6/6。两条真实可寻址缓存回退均清理完成。
- 独审用 FFmpeg 验证了相邻录音的播放清单有效，两个引擎均在供应商或模型边界前拒绝引用其他文件。四份输入的 SHA-256 和修改时间均保留，真实网络连接、模型和付费调用均为 0。本机 PyAV 17.0.1 和新签名替身沿用同一文件打开规则，非参数兼容问题引起的 TypeError 仍原样上报。完整收据 `C:/Temp/s6a/iqs-review-mc-native-5a80fc1.json`。
- MC-G02、G03、G04 均按原卡完整关闭。最终 wheel 收据在 `C:/Temp/s6a/mrvujqwo7x/release/proof.json`。G05、G06、G07 仍按各自的验收条件推进。
