"""Resolve the existing owner identity and project only safe execution diagnostics."""

from __future__ import annotations

import hashlib
import os
import re
import sys
import uuid
from contextlib import suppress
from contextvars import ContextVar, Token
from pathlib import Path
from typing import Any, Mapping

from ..core.error_attribution import cause_types
from ..core.exceptions import AudioProcessError, ConfigError
from ..core.paths import runtime_root

ADAPTER_VERSION = "meeting-converter-feedback/1.1.0"
FEEDBACK_OUT_ENV = "RESEARCH_FEEDBACK_OUT"
FEEDBACK_DIR_ENV = "RESEARCH_FEEDBACK_DIR"
FEEDBACK_STATE_ROOT_ENV = "RESEARCH_FEEDBACK_STATE_ROOT"
FEEDBACK_RUN_ID_ENV = "RESEARCH_FEEDBACK_RUN_ID"
FEEDBACK_ATTEMPT_ID_ENV = "RESEARCH_FEEDBACK_ATTEMPT_ID"

_PACKAGE_ROOT = Path(__file__).resolve().parents[1]

# ── 凭据脱敏 ──────────────────────────────────────────────────────────────
# 折行：真实空白与 repr 转义（\r \n \t）都算折行，凭据可以跨行出现。
_FOLD = r"(?:[ \t\r\n]|\\{1,4}[rnt])"
_FOLDS = rf"{_FOLD}*"
_FOLD_REQ = rf"{_FOLD}+"
# 续行：真实换行与转义换行都算；续行内容到下一个换行为止。
_REAL_NEWLINE = r"(?:\r\n|\r|\n)"
_ESCAPED_NEWLINE = r"\\{1,4}[rn](?:\\{1,4}[rn])?"
_ANY_NEWLINE = rf"(?:{_REAL_NEWLINE}|{_ESCAPED_NEWLINE})"
_LEADING_SPACE = r"(?:[ \t]+|\\{1,4}[t])"
_LINE_CONTENT = r"(?:(?!\\{1,4}[rn])[^\r\n\"'])*"
_CONTINUATION = rf"(?:[ \t]*{_ANY_NEWLINE}{_LEADING_SPACE}{_LINE_CONTENT})*"
# 显式 Authorization + scheme 后的凭据：允许短至 6 字符（如 Bearer abc123），
# 排除已脱敏占位符 "[redacted]" 使用的方括号。
_AUTH_SCHEME_CREDENTIAL = r"(?![=:\[\]])[A-Za-z0-9_\-+/=.~]{6,}"
# 显式 Authorization 无 scheme 时的凭据：至少 8 个字符，且含下划线、连字符、等号或数字。
# 普通英文词（"earnings"）因此不会被当成凭据。
_CREDENTIAL = (
    r"(?=[A-Za-z0-9_\-+/=.~]{8,})"
    r"(?![=:])"
    r"(?=[A-Za-z+/.~]*[_\-=0-9])"
    r"[A-Za-z0-9_\-+/=.~]{8,}"
)
# 无 Authorization 头时的裸 scheme 凭据：更严格的长度下限，避免误伤
# "Basic EPS_2026"、"Basic Understanding"、"Bearer shares"、"bearer bond" 等正文。
_BARE_CREDENTIAL = (
    r"(?=[A-Za-z0-9_\-+/=.~]{12,})"
    r"(?![=:])"
    r"(?=[A-Za-z+/.~]*[_\-=0-9])"
    r"[A-Za-z0-9_\-+/=.~]{12,}"
)
_SCHEME = r"(?:bearer|basic|token|digest|negotiate)"
_HEADER = r"(?:proxy-)?authorization"
# 键值对里的敏感键名：键名必须整体落在敏感词上（"token_count" 不是 "token"）。
_SECRET_NAME = (
    r"(?:password|passwd|pwd|secret|client[_-]?secret|api[_-]?secret"
    r"|secret[_-]?access[_-]?key|secret[_-]?key|access[_-]?key"
    r"|api[_-]?key|apikey|x[_-]api[_-]?key|access[_-]?token|refresh[_-]?token"
    r"|id[_-]?token|auth[_-]?token|session[_-]?token|session[_-]?id"
    r"|csrf[_-]?token|csrftoken|token|private[_-]?key|api[_-]?token)"
)
_SECRET_PREFIX = r"(?:[A-Za-z0-9]{1,32}[_-]){0,4}"
# 供应商自有前缀：短 key 也按凭据处理。
_PROVIDER = (
    r"(?:sk-[A-Za-z0-9_\-]{6,}|tvly-[A-Za-z0-9_\-]{8,}"
    r"|gh[pousr]_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_\-]{10,})"
)

_AUTH_HEADER = re.compile(
    rf"(?i)(?<![A-Za-z0-9_-])(?:\"{_HEADER}\"|'{_HEADER}'|{_HEADER})(?![A-Za-z0-9_-])"
    rf"{_FOLDS}[:=]{_FOLDS}(?:[\"']{_FOLDS})?"
    rf"(?:{_SCHEME}\b{_FOLD_REQ}(?P<scheme_cred>{_AUTH_SCHEME_CREDENTIAL}{_CONTINUATION})"
    rf"|(?P<raw_cred>{_CREDENTIAL}{_CONTINUATION}))"
)
_BARE_SCHEME = re.compile(
    rf"(?i)\b{_SCHEME}\b{_FOLD_REQ}(?P<credential>{_BARE_CREDENTIAL}{_CONTINUATION})"
)
_COOKIE_DICT_HEADER = re.compile(
    rf"(?i)(?:\"(?:set-)?cookie\"|'(?:set-)?cookie'){_FOLDS}:{_FOLDS}"
    r"(?:\"(?P<dq>(?:\\.|[^\"\\\r\n])*)\"|'(?P<sq>(?:\\.|[^'\\\r\n])*)')"
)
_COOKIE_HEADER = re.compile(
    rf"(?i)(?<![\"'A-Za-z0-9_-])(?:set-)?cookie(?![\"'A-Za-z0-9_-]){_FOLDS}:{_FOLDS}"
    rf"(?P<value>[^\r\n]*(?:{_REAL_NEWLINE}[ \t]+[^\r\n]*)*)"
)
_COOKIE_PAIR = re.compile(
    r"(?i)(?<![A-Za-z0-9_.\-])(?P<name>[A-Za-z0-9_.\-]{1,128})="
    r"(?!\s*(?:[\"']|\\\")?\[redacted\](?:[\]\s;,\"'\}\)\\]|$))"
    r"(?P<value>\"(?:\\.|[^\"\\\r\n])*\"|'(?:\\.|[^'\\\r\n])*'"
    r"|\\\"(?:[^\"\\\r\n]|\\(?!\"))*\\\"|[^\s;,\"'\}\)\]\\]+)"
)
_COOKIE_OPAQUE = re.compile(
    r"(?i)(?P<keep>\[redacted\])"
    r"|(?P<value>\"(?:\\.|[^\"\\\r\n])*\"|'(?:\\.|[^'\\\r\n])*'|[^\s;,\"'\}\)\]\[\\]+)"
)
_URL_USERINFO = re.compile(
    r"(?i)(?<![A-Za-z0-9+.\-])(?P<scheme>[a-z0-9][a-z0-9+.\-]{0,31})://(?P<userinfo>[^\s/@]+)@"
)
_SECRET_PAIR = re.compile(
    rf"(?i)(?<![A-Za-z0-9_-])"
    rf"(?P<key>(?:\"{_SECRET_PREFIX}{_SECRET_NAME}\"|'{_SECRET_PREFIX}{_SECRET_NAME}'"
    rf"|{_SECRET_PREFIX}{_SECRET_NAME}){_FOLDS}[:=]{_FOLDS})"
    rf"(?!\[redacted\](?:[\]\s,;&}}\)\"']|$))"
    rf"(?P<value>\"(?:\\.|[^\"\\\r\n])*\"|'(?:\\.|[^'\\\r\n])*'|[^\s,;&}}\]\)\"']+)"
)
_PROVIDER_TOKEN = re.compile(rf"(?<![A-Za-z0-9_]){_PROVIDER}(?![A-Za-z0-9])")
_ALREADY_REDACTED = re.compile(r"(?i)^\s*\[redacted\]+\s*$")
_NON_SECRET_TOKEN_KEY = re.compile(
    r"(?i)^(?:max|min|num|total|input|output|prompt|completion|context"
    r"|cached|reasoning|budget|target|avg|limit|n)(?:_[a-z0-9]+)*_token$"
)
_SUMMARY_LIMIT = 500
_BOUNDARY_LIMIT = 4
#: 本仓自己拥有的异常类型：只有它们的摘要消息进入诊断日志。
_OWN_PACKAGE = "meeting_converter"

# 调用身份：显式绑定在当前上下文里，库模式的并发调用互不共享。
_Scope = tuple[str, str, str]
_RUN_IDENTITY: ContextVar[_Scope | None] = ContextVar("meeting_run_identity", default=None)


def _redact_auth_header(match: re.Match[str]) -> str:
    group = "scheme_cred" if match.group("scheme_cred") is not None else "raw_cred"
    return match.group(0)[: match.start(group) - match.start(0)] + "[redacted]"


def _redact_credential(match: re.Match[str]) -> str:
    return match.group(0)[: match.start("credential") - match.start(0)] + "[redacted]"


def _redact_pair(match: re.Match[str]) -> str:
    key_raw = match.group("key")
    head = key_raw.split(":", 1)[0].split("=", 1)[0].strip(" \"'\t\r\n").lower()
    key_name = re.sub(r"[^a-z0-9]+", "_", head).strip("_")
    if _NON_SECRET_TOKEN_KEY.match(key_name):
        return match.group(0)
    value = match.group("value")
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        if _ALREADY_REDACTED.match(value[1:-1]):
            return match.group(0)
        return f"{key_raw}{value[0]}[redacted]{value[0]}"
    if _ALREADY_REDACTED.match(value):
        return match.group(0)
    return f"{key_raw}[redacted]"


def _redact_cookie_pair(match: re.Match[str]) -> str:
    name = match.group("name")
    value = match.group("value")
    if value.startswith('\\"') and value.endswith('\\"') and len(value) >= 4:
        if _ALREADY_REDACTED.match(value[2:-2]):
            return match.group(0)
        return f'{name}=\\"[redacted]\\"'
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        if _ALREADY_REDACTED.match(value[1:-1]):
            return match.group(0)
        return f"{name}={value[0]}[redacted]{value[0]}"
    if _ALREADY_REDACTED.match(value):
        return match.group(0)
    return f"{name}=[redacted]"


def _redact_opaque_cookie(match: re.Match[str]) -> str:
    if match.group("keep") is not None:
        return match.group(0)
    value = match.group("value")
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        if _ALREADY_REDACTED.match(value[1:-1]):
            return match.group(0)
        return f"{value[0]}[redacted]{value[0]}"
    return "[redacted]"


def _redact_cookie_value(value: str) -> str:
    if "=" in value:
        return _COOKIE_PAIR.sub(_redact_cookie_pair, value)
    return _COOKIE_OPAQUE.sub(_redact_opaque_cookie, value)


def _redact_cookie_dict(match: re.Match[str]) -> str:
    group = "dq" if match.group("dq") is not None else "sq"
    raw = match.group(group)
    prefix = match.group(0)[: match.start(group) - match.start(0)]
    suffix = match.group(0)[match.end(group) - match.start(0) :]
    return prefix + _redact_cookie_value(raw) + suffix


def _redact_cookie(match: re.Match[str]) -> str:
    value = _redact_cookie_value(match.group("value"))
    return match.group(0)[: match.start("value") - match.start(0)] + value


def redact_diagnostic(text: str) -> str:
    """Remove credentials from diagnostic text without touching ordinary words.

    Covered families: authorization headers (bare, folded and repr-escaped),
    cookies, URL userinfo, secret key/value pairs and provider key prefixes.
    """
    result = _AUTH_HEADER.sub(_redact_auth_header, text)
    result = _BARE_SCHEME.sub(_redact_credential, result)
    result = _COOKIE_DICT_HEADER.sub(_redact_cookie_dict, result)
    result = _COOKIE_HEADER.sub(_redact_cookie, result)
    result = _URL_USERINFO.sub(r"\g<scheme>://[redacted]@", result)
    result = _SECRET_PAIR.sub(_redact_pair, result)
    return _PROVIDER_TOKEN.sub("[redacted]", result)


def safe_identity(identity: str) -> str:
    """Preserve ordinary coordinates and map credential-bearing ones deterministically."""
    if redact_diagnostic(identity) == identity:
        return identity
    return "redacted-" + hashlib.sha256(identity.encode("utf-8", errors="surrogatepass")).hexdigest()


def default_state_root() -> Path:
    return runtime_root() / "output" / ".feedback"


def _configured_destination(environ: Mapping[str, str], key: str) -> str:
    """Read one configured diagnostic destination as a trimmed string."""
    value = environ.get(key)
    return value.strip() if isinstance(value, str) else ""


def _is_usable_destination(value: str) -> bool:
    """Report whether a configured destination can name a path at all.

    A control character in a path is illegal on every platform this product
    supports: Windows forbids it outright, and a diagnostic destination has no
    business carrying one. Such a destination is illegal configuration, not a
    temporarily unwritable one.
    """
    return not any(character < " " for character in value)


def validate_feedback_environment(environ: Mapping[str, str]) -> None:
    """Reject a diagnostic destination that no filesystem could ever accept.

    A destination that is merely unwritable stays a degraded mode: the command
    keeps its business result. A destination that cannot name a path is an
    illegal environment value and must stop the command before any work.
    """
    for key in (FEEDBACK_STATE_ROOT_ENV, FEEDBACK_DIR_ENV, FEEDBACK_OUT_ENV):
        value = _configured_destination(environ, key)
        if value and not _is_usable_destination(value):
            raise ConfigError(f"{key} 不是一个合法的路径")


def resolve_state_root(environ: Mapping[str, str]) -> Path:
    value = _configured_destination(environ, FEEDBACK_STATE_ROOT_ENV)
    if value and _is_usable_destination(value):
        return Path(value)
    return default_state_root()


def _new_run_id() -> str:
    return "run-" + uuid.uuid4().hex[:12]


def resolve_run_identity(environ: Mapping[str, str]) -> tuple[str, str]:
    """Read the caller's identity from the environment, or mint one for this call."""
    run_id = environ.get(FEEDBACK_RUN_ID_ENV)
    attempt_id = environ.get(FEEDBACK_ATTEMPT_ID_ENV)
    return (
        safe_identity(run_id) if isinstance(run_id, str) and run_id else _new_run_id(),
        safe_identity(attempt_id) if isinstance(attempt_id, str) and attempt_id else "attempt-1",
    )


def bind_run_identity(identity: tuple[str, str], scope: str) -> Token[_Scope | None]:
    """Bind one explicit identity to the current context and return its reset token.

    ``invocation`` covers a whole command, ``operation`` covers one library
    call. Library calls therefore never share a process-wide identifier.
    """
    return _RUN_IDENTITY.set((identity[0], identity[1], scope))


def reset_run_identity(token: Token[_Scope | None]) -> None:
    """Restore the previous context identity when an invocation scope ends."""
    _RUN_IDENTITY.reset(token)


def current_run_identity(environ: Mapping[str, str] | None = None) -> tuple[str, str]:
    """Return this context's identity, binding one on first use."""
    bound = _RUN_IDENTITY.get()
    if bound is not None:
        return bound[0], bound[1]
    env = os.environ if environ is None else environ
    identity = resolve_run_identity(env)
    _RUN_IDENTITY.set((identity[0], identity[1], "operation"))
    return identity


def begin_call_identity(environ: Mapping[str, str] | None = None) -> tuple[str, str]:
    """Bind the identity of one library call.

    A command keeps the identity it was started with; every library call gets
    its own, so concurrent calls never share one process-wide identifier.
    """
    bound = _RUN_IDENTITY.get()
    if bound is not None and bound[2] == "invocation":
        return bound[0], bound[1]
    env = os.environ if environ is None else environ
    identity = resolve_run_identity(env)
    _RUN_IDENTITY.set((identity[0], identity[1], "operation"))
    return identity


def feedback_io_path(path: Path) -> Path:
    """Honor Windows long paths without changing a logical source coordinate."""
    if os.name != "nt":
        return path
    absolute = os.path.abspath(path)
    if absolute.startswith(("\\\\?\\", "\\\\.\\")):
        return Path(absolute)
    return Path("\\\\?\\UNC\\" + absolute[2:] if absolute.startswith("\\\\") else "\\\\?\\" + absolute)


def describe_error(error: BaseException, location: str) -> dict[str, Any]:
    """A redacted exception record: category, redacted cause chain and owner location."""
    facts: dict[str, Any] = {
        "error_type": type(error).__name__,
        "cause_types": cause_types(error),
        "location": location,
    }
    if isinstance(error, AudioProcessError):
        facts.update(process=error.process, process_step=error.stage, process_exit=error.returncode)
    return facts


def _summary_message(error: BaseException) -> str:
    """The redacted summary of an exception this repository raised.

    Third-party and provider exceptions carry payload this repository does not
    own: their message stays out of the journal, while their class and the
    boundary frames remain visible.
    """
    module = getattr(type(error), "__module__", "") or ""
    if not module.startswith(_OWN_PACKAGE):
        return ""
    try:
        message = str(error)
    except Exception:
        # 病理路径：任意异常的 __str__ 都可能自己抛错。走 stderr 受控告警，
        # journal 绝不能因为取摘要而跟着坏。
        with suppress(OSError, ValueError):
            print(
                "meeting-converter diagnostic_log_unavailable error_type=ExceptionSummary",
                file=sys.stderr,
            )
        return ""
    return redact_diagnostic(message[:_SUMMARY_LIMIT])


def _trace_frames(error: BaseException) -> tuple[list[str], list[str]]:
    """Split the traceback into owner frames and the third-party boundary tail."""
    owner: list[str] = []
    boundary: list[str] = []
    cursor = error.__traceback__
    while cursor is not None:
        source = Path(cursor.tb_frame.f_code.co_filename)
        try:
            relative = source.relative_to(_PACKAGE_ROOT)
        except ValueError:
            module = cursor.tb_frame.f_globals.get("__name__") or source.name
            boundary.append(f"{module}:{cursor.tb_lineno}")
        else:
            owner.append(f"{relative.as_posix()}:{cursor.tb_lineno}")
        cursor = cursor.tb_next
    return owner, boundary[-_BOUNDARY_LIMIT:]


def diagnostic_trace(error: BaseException, location: str) -> dict[str, Any]:
    """Keep the redacted summary and the boundary frames without owner stack bodies.

    The delivered projection still carries only categories: this richer record
    stays inside the repository's own diagnostic journal.
    """
    owner, boundary = _trace_frames(error)
    facts = describe_error(error, owner[-1] if owner else location)
    trace: dict[str, Any] = {**facts, "frames": owner, "boundary": boundary}
    summary = _summary_message(error)
    if summary:
        trace["message"] = summary
    return trace
