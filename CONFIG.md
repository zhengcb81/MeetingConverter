# 配置参考

## 配置文件位置

配置文件 `config.json` 应放在项目根目录。

```bash
cp config.example.json config.json
```

转写 CLI 中，显式引擎、语言、模型、设备与计算精度参数覆盖配置文件。其余字段沿用文件值，再使用默认值。显式 `--engine auto` 仍按配置的可用引擎选择。

## 完整配置示例

```json
{
    "deepseek_api_key": "sk-xxx",
    "deepseek_base_url": "https://api.deepseek.com",
    "deepseek_model": "deepseek-v4-flash",
    "mimo_api_key": "tp-xxx",
    "mimo_base_url": "https://token-plan-cn.xiaomimimo.com/v1/chat/completions",
    "mimo_model": "mimo-v2.5-asr",
    "mimo_timeout": 300,
    "mimo_max_retries": 3,
    "mimo_max_base64_mb": 4.0,
    "ffprobe_timeout": 30,
    "transcription_engine": "auto",
    "whisper_model": "small",
    "whisper_device": "cpu",
    "whisper_compute_type": "int8",
    "whisper_beam_size": 5,
    "whisper_vad_filter": true,
    "language": null,
    "paragraph_merge_gap_sec": 2.0,
    "paragraph_max_chars": 2000,
    "translate_max_retries": 3,
    "translate_api_timeout": 120,
    "translate_paragraph_delay": 0.3,
    "translate_max_tokens": 8192,
    "translate_temperature": 0.3
}
```

## 配置项详解

### DeepSeek 翻译配置

| 键 | 类型 | 必填 | 默认值 | 说明 |
|----|------|------|--------|------|
| `deepseek_api_key` | string | 是 | - | DeepSeek API 密钥 |
| `deepseek_base_url` | string | 否 | `https://api.deepseek.com` | API 地址 |
| `deepseek_model` | string | 否 | `deepseek-v4-flash` | 翻译模型 |

### MiMo ASR 配置

| 键 | 类型 | 必填 | 默认值 | 说明 |
|----|------|------|--------|------|
| `mimo_api_key` | string | MiMo引擎必填 | - | MiMo ASR API 密钥 |
| `mimo_base_url` | string | 否 | `https://api.xiaomimimo.com/v1/chat/completions` | 完整请求地址，显式值优先 |
| `mimo_model` | string | 否 | `mimo-v2.5-asr` | MiMo ASR 模型名 |
| `mimo_timeout` | int | 否 | `300` | 单次 MiMo API 请求超时（秒） |
| `mimo_max_retries` | int | 否 | `3` | 正整数为总尝试次数，`0` 表示只尝试一次 |
| `mimo_max_base64_mb` | float | 否 | `4.0` | 单次请求的 Base64 体积上限（MiB），超出则按静音切片 |
| `ffprobe_timeout` | int | 否 | `30` | 本地 `ffprobe` 探测超时（秒） |

上方样例显式选择了 token-plan 地址。省略此字段时使用表中的开放平台地址。

### Whisper 配置

| 键 | 类型 | 必填 | 默认值 | 说明 |
|----|------|------|--------|------|
| `whisper_model` | string | 否 | `small` | 模型大小：tiny/base/small/medium/large-v3/turbo |
| `whisper_device` | string | 否 | `cpu` | 运算设备：cpu/cuda/auto |
| `whisper_compute_type` | string | 否 | `int8` | 计算精度：int8/float16/float32 |
| `whisper_beam_size` | int | 否 | `5` | 束搜索宽度（正整数） |
| `whisper_vad_filter` | bool | 否 | `true` | 是否启用静音检测（VAD）过滤 |

### 转写配置

| 键 | 类型 | 必填 | 默认值 | 说明 |
|----|------|------|--------|------|
| `transcription_engine` | string | 否 | `auto` | 引擎选择：auto/mimo/whisper |
| `language` | string | 否 | `null` | 语言代码：zh/en/null(自动检测) |
| `paragraph_merge_gap_sec` | float | 否 | `2.0` | 段落合并间隔（秒），>此值则分段 |
| `paragraph_max_chars` | int | 否 | `2000` | 段落最大字符数 |

### 翻译配置

| 键 | 类型 | 必填 | 默认值 | 说明 |
|----|------|------|--------|------|
| `translate_max_retries` | int | 否 | `3` | 正整数为总尝试次数，`0` 表示只尝试一次 |
| `translate_api_timeout` | int | 否 | `120` | API 超时（秒） |
| `translate_paragraph_delay` | float | 否 | `0.3` | 段落间延迟（秒） |
| `translate_max_tokens` | int | 否 | `8192` | 单次翻译请求的 token 上限 |
| `translate_temperature` | float | 否 | `0.3` | 翻译采样温度（0.0 ~ 2.0） |

## 配置验证

整份配置由 `Config.load()` 校验。CLI 在实际入口校验转写公共字段，并在创建对应提供方时校验该提供方的配置。仅转写时可保留未启用的翻译配置；历史配置中残留的未知键（如已移除的 `translate_batch_size`）会被忽略。

- `deepseek_api_key` 不能为 `YOUR_API_KEY_HERE`
- URL 必须以 `http://` 或 `https://` 开头
- `mimo_model` 必须为非空字符串，`mimo_timeout` 和 `ffprobe_timeout` 必须 >= 1，`mimo_max_retries` 必须 >= 0，`mimo_max_base64_mb` 必须为有限正数
- `whisper_beam_size` 必须 >= 1，`whisper_vad_filter` 必须为布尔值
- `paragraph_merge_gap_sec` 必须 >= 0
- `paragraph_max_chars` 接受大于等于 1 的整数。MiMo 按此长度拆分文本。Whisper 在带时间戳的识别段之间分段，单个识别段会保留其完整时间范围和文本。
- `translate_max_tokens` 必须 >= 1，`translate_temperature` 必须为 `[0.0, 2.0]` 内的有限数值
- 数值字段拒绝布尔值，翻译超时为正整数，段落间延迟为有限非负数

验证失败会抛出 `ConfigError` 异常。

## 使用配置类

代码中推荐使用 `Config` 数据类：

```python
from meeting_converter.core.config import Config

# 加载并验证
cfg = Config.load()

# 类型安全访问
print(cfg.deepseek_api_key)
print(cfg.whisper_model)

# 从字典构造
cfg = Config.from_dict({"deepseek_api_key": "sk-xxx"})
```

## 环境变量

当前不支持环境变量配置，所有配置必须通过 `config.json` 文件。

## 多环境配置

可通过命令行参数指定配置文件：

```bash
python transcribe.py input.mp3 --config /path/to/config.json
```

（注：此功能需在 transcribe.py 中添加 --config 参数）
