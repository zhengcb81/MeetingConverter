# MeetingConverter - 投资者会议音频转文字引擎 v2

基于 MiMo-V2.5-ASR / faster-whisper + DeepSeek LLM，支持段落合并、翻译、公司背景知识注入和三文件输出。

## 架构概览

运行包位于 src/meeting_converter。命令负责解析参数并开启原作业记录，然后调用转写流程及各自的存储、音频和供应商组件。

| 包 | 职责 |
|---|---|
| cli | 转写、公司资料、回告查询及引擎对比命令 |
| pipeline | 单文件处理、批量调度、公司资料与产物输出 |
| engines、translation | 转写协议、供应商适配和文本翻译 |
| feedback | 原始操作证据、回告交付与恢复、SQLite 回执 |
| audio、core | 本地音频工具、配置、异常归因和指标 |

## 快速开始

```bash
# 安装运行包
python -m pip install .

# 配置 API 密钥
cp config.example.json config.json
# 编辑 config.json，填入 mimo_api_key 和 deepseek_api_key

# 转写单个文件（自动选择引擎）
python transcribe.py meeting.mp3

# 批量转写目录
python transcribe.py input/

# 指定语言(更快更准)
python transcribe.py meeting.mp3 -l zh    # 中文
python transcribe.py meeting.mp3 -l en    # 英文

# 仅转写，不翻译
python transcribe.py meeting.mp3 --no-translate

# 强制使用 Whisper
python transcribe.py meeting.mp3 --engine whisper

# 强制使用 MiMo
python transcribe.py meeting.mp3 --engine mimo

# 详细日志
python transcribe.py meeting.mp3 -v

# 强制重新处理已完成的文件
python transcribe.py meeting.mp3 --force
```

已安装的命令为 meeting-converter、meeting-converter-company、meeting-converter-feedback 和 meeting-converter-compare。安装模式从当前目录读取 config.json 和 companies.yaml。转写也可用 --config 指定文件。从源码目录执行现有的 Python 脚本时，继续读取仓库里同名的资料。

## 引擎选择

| 引擎 | 说明 | 支持格式 | 适用场景 |
|------|------|----------|----------|
| **MiMo-V2.5-ASR** | 小米 MiMo ASR API | WAV、MP3 可直接发送，其他可解码的单文件录音自动转码 | 默认引擎，高质量转写 |
| **faster-whisper** | 本地 Whisper 模型 | PyAV 可解码的单文件录音或含音轨的视频 | 离线使用，隐私保护 |

引擎选择逻辑（`--engine auto`）：
1. 配置了 `mimo_api_key` → 使用 MiMo
2. 未配置或音频格式不支持 → 回退到 Whisper
3. MiMo 调用失败 → 自动回退到 Whisper

## 输出

三个文件（默认输出到 `output/` 目录）：

| 文件 | 说明 |
|------|------|
| `{name}_原文.txt` | 原始转写文本（按段落） |
| `{name}_翻译.txt` | 中文翻译 |
| `{name}_中英对照.txt` | 一段原文 + 一段翻译 |

使用 `--no-translate` 时仅输出 `{name}_原文.txt`。

## 公司背景知识

自动从文件名识别公司名，加载背景知识用于翻译上下文和纠正规则。

```bash
# 查看所有公司
python company_manager.py list

# 查看公司详情
python company_manager.py show 小米集团

# 添加公司
python company_manager.py add 小米集团 --en "Xiaomi Corporation" --ticker 1810.HK --sector "消费电子/智能汽车/AI"

# 添加纠正规则（Whisper 误识别修正）
python company_manager.py correct 小米集团 --from U7 --to YU7

# 批量导入纠正规则
python company_manager.py import-corr 小米集团 --file corrections.txt
```

公司数据存储在 `companies.yaml`，支持：
- 中英文名、别名匹配
- 纠正规则（Whisper 误识别修正）
- 公司背景知识注入翻译上下文

### 补充翻译上下文

在 MeetingConverter 的 `companies.yaml` 对应公司条目内填写可选的 `position` 和 `sectors`。此前存在旧 wiki graph 的值可按需复制到这个条目。

```yaml
示例公司:
  en: "Example Company"
  ticker: "EXAMPLE"
  sector: "系统"
  aliases: ["ExampleCall"]
  position: "系统和服务供应商"
  sectors: ["软件", "服务"]
```

## 配置

`config.json` 配置项：

| 键 | 说明 | 默认值 |
|----|------|--------|
| `mimo_api_key` | MiMo ASR API 密钥 | (必填，MiMo 引擎) |
| `mimo_base_url` | MiMo 完整请求地址 | `https://api.xiaomimimo.com/v1/chat/completions` |
| `transcription_engine` | 引擎选择 | `auto` |
| `deepseek_api_key` | DeepSeek 翻译 API 密钥 | (必填，翻译功能) |
| `deepseek_base_url` | DeepSeek API 地址 | `https://api.deepseek.com` |
| `deepseek_model` | 翻译模型 | `deepseek-v4-flash` |
| `whisper_model` | Whisper 模型 | `small` |
| `whisper_device` | 运算设备 | `cpu` |
| `whisper_compute_type` | 计算精度 | `int8` |
| `language` | 语言 | (自动检测) |
| `paragraph_merge_gap_sec` | 段落合并间隔(秒) | `2.0` |
| `paragraph_max_chars` | 段落最大字符数 | `2000` |
| `translate_max_retries` | 翻译重试次数 | `3` |
| `translate_api_timeout` | API 超时(秒) | `120` |
| `translate_paragraph_delay` | 段落间延迟(秒) | `0.3` |
| `translate_max_tokens` | 单次翻译请求 token 上限 | `8192` |
| `corrections` | 全局纠正规则 | `{}` |

## 模型选择（Whisper）

| 模型 | 参数量 | 内存 | 速度(CPU) | 中文质量 | 推荐场景 |
|------|--------|------|-----------|----------|----------|
| tiny | 39M | ~1GB | 最快 | 一般 | 快速预览 |
| base | 74M | ~1GB | 快 | 良好 | 日常使用 |
| small | 244M | ~2GB | 中等 | 较好 | 默认 |
| medium | 769M | ~5GB | 较慢 | 很好 | 高质量需求 |
| large-v3 | 1550M | ~6GB | 最慢 | 最佳 | 最高精度 |
| turbo | 809M | ~3GB | 较快 | 很好 | 速度与质量平衡 |

## 依赖

- Python 3.8+
- faster-whisper（Whisper 引擎）
- PyYAML（公司知识库）
- ffmpeg（音频处理）

```bash
pip install -r requirements.txt
```

## 测试

```bash
# 运行测试
pytest tests/

# 运行测试并生成覆盖率报告
pytest tests/ --cov=. --cov-report=term-missing

# 详细输出
pytest tests/ -v
```

## 项目结构

- src/meeting_converter 包含运行代码。
- 根目录的 transcribe.py、company_manager.py、feedback_owner.py 和 compare_engines.py 提供原命令入口。
- config.example.json 是配置示例，companies.yaml 保存可维护的公司资料。
- tests 包含离线、原生 Windows 和公开契约测试。用 python -m pip install -e ".[dev]" 安装开发依赖。

## 许可证

MIT
