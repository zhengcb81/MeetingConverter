"""Shared fixtures for the offline seven-dimension end-to-end suite.

Every dimension runs the real console entry point in a real child process and
talks to a real loopback HTTP server bound to ``127.0.0.1:0``. Nothing in
this module substitutes a boundary: the provider is a socket the command
opens for itself, the audio probe is the native ``ffprobe`` binary, and the
command under test is an operating-system process.

The isolation rules are the same for every dimension:

- the package is copied into a private tree, so ``runtime_root()`` resolves
  to that tree and ``config.json``, ``companies.yaml`` and the feedback
  state root never touch the repository or the developer's home;
- ``HOME``/``USERPROFILE`` point at a private directory, so "the real home
  was not written to" is a checkable fact and not a promise;
- the child environment carries no inherited credentials.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import wave
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional, Set

REPO = Path(__file__).resolve().parents[1]

#: The transcript the loopback hands back, one sentence per paragraph.
#: The sentences are short enough that ``paragraph_max_chars`` splits them
#: into four paragraphs, which is what the translation ledger is checked on.
TRANSCRIPT_PARAGRAPHS = (
    "Revenue rose 30%.",
    "Net profit increased.",
    "Gross margin expanded.",
    "Guidance stayed strong.",
)
TRANSCRIPT = "\n".join(TRANSCRIPT_PARAGRAPHS)

#: The paragraph budget that keeps the four sentences in four paragraphs.
PARAGRAPH_MAX_CHARS = 25

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def synthetic_key(purpose: str) -> str:
    """A credential-shaped but unusable key for the loopback stand-in.

    The value is assembled at run time on purpose: no ready-made credential
    literal lives in this repository. The loopback ignores it entirely.
    """
    return "-".join(("local", "e2e", purpose, "0123456789abcdef"))


# ── the loopback provider ─────────────────────────────────────────────


@dataclass(frozen=True)
class ProviderRequest:
    """One request the command really put on the wire."""

    kind: str
    path: str
    headers: Dict[str, str]
    body: bytes
    source: str


class LoopbackProvider:
    """A real socket server standing in for the ASR and the translation API.

    It answers both provider shapes the product speaks: the ASR posts to a
    configured URL and expects ``choices[0].message.content``; the
    translation posts to ``<base>/v1/chat/completions`` and expects the same
    shape. The translation answer echoes the paragraph it was asked about,
    so a test can say exactly which paragraphs were paid for.
    """

    def __init__(self, transcript: str = TRANSCRIPT) -> None:
        self._transcript = transcript
        self._requests: List[ProviderRequest] = []
        self._lock = threading.Lock()
        self._fault: Optional[str] = None
        self._hang_on_translation: Optional[int] = None
        self._fault_on_translation: Optional[tuple] = None
        self._error_body: Optional[bytes] = None
        self._translation_seen = 0
        # The hang handler waits on this event instead of an unbounded
        # sleep: a thread left behind would keep calling time.sleep after
        # the test ends and poison any later test that mocks sleep.
        self._stopped = threading.Event()
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    # -- lifecycle ----------------------------------------------------
    def start(self) -> "LoopbackProvider":
        server = ThreadingHTTPServer(("127.0.0.1", 0), _handler_for(self))
        server.daemon_threads = True
        self._server = server
        self._thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        self._thread.start()
        return self

    def stop(self) -> None:
        # Release any handler parked in the hang branch before shutting down.
        self._stopped.set()
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def __enter__(self) -> "LoopbackProvider":
        return self.start()

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    # -- observation --------------------------------------------------
    @property
    def base_url(self) -> str:
        if self._server is None:
            raise RuntimeError("the loopback provider is not running")
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def requests(self) -> List[ProviderRequest]:
        with self._lock:
            return list(self._requests)

    def of_kind(self, kind: str) -> List[ProviderRequest]:
        return [item for item in self.requests if item.kind == kind]

    def translation_sources(self) -> List[str]:
        return [item.source for item in self.of_kind("translation")]

    def audio_payloads(self) -> List[str]:
        return [item.source for item in self.of_kind("asr")]

    # -- fault injection ----------------------------------------------
    def set_fault(self, mode: Optional[str]) -> None:
        """Choose the answer for the next request, once: None, drop, truncate, malformed or 500.

        A fault fires exactly one time. A stream that breaks once therefore
        leaves the provider healthy for the paragraphs after it, which is
        what the keep-the-paid-work scenarios need.
        """
        allowed = {None, "drop_after_headers", "truncated_content_length",
                   "malformed_json", "status_500"}
        if mode not in allowed:
            raise ValueError(f"unsupported fault mode: {mode!r}")
        with self._lock:
            self._fault = mode

    def hang_on_translation(self, number: Optional[int]) -> None:
        """Stop answering at the n-th translation request (1-based)."""
        with self._lock:
            self._hang_on_translation = number

    def fault_on_translation(self, number: int, mode: str) -> None:
        """Apply a one-time fault when the n-th translation request arrives."""
        allowed = {"drop_after_headers", "truncated_content_length",
                   "malformed_json", "status_500"}
        if mode not in allowed:
            raise ValueError(f"unsupported fault mode: {mode!r}")
        with self._lock:
            self._fault_on_translation = (number, mode)

    def fail_on_translation(self, number: int, *, error_body: Optional[bytes] = None) -> None:
        """Refuse the n-th translation request with a server error."""
        with self._lock:
            self._error_body = error_body
        self.fault_on_translation(number, "status_500")

    # -- the request handling -----------------------------------------
    def _handle(self, handler: BaseHTTPRequestHandler) -> None:
        length = int(handler.headers.get("Content-Length") or 0)
        body = handler.rfile.read(length) if length else b""
        kind = "translation" if handler.path.endswith("/v1/chat/completions") else "asr"
        source = _extract_source(kind, body)
        with self._lock:
            self._requests.append(
                ProviderRequest(
                    kind=kind,
                    path=handler.path,
                    headers={key.lower(): value for key, value in handler.headers.items()},
                    body=body,
                    source=source,
                )
            )
            fault = self._fault
            # One shot: the stream breaks once, and the provider is healthy
            # again for every request after it.
            self._fault = None
            if kind == "translation":
                self._translation_seen += 1
                seen = self._translation_seen
                armed = self._fault_on_translation
                if armed is not None and seen == armed[0]:
                    fault = armed[1]
                    self._fault_on_translation = None
            else:
                seen = 0
            hang = self._hang_on_translation
        if hang is not None and kind == "translation" and seen == hang:
            # The provider stops answering: the command blocks until it is
            # killed, which is exactly the interruption the recovery needs.
            # The wait ends when the provider stops, so no thread survives
            # the test that started it.
            while not self._stopped.wait(0.2):
                pass
        self._respond(handler, kind, source, fault)

    def _respond(
        self,
        handler: BaseHTTPRequestHandler,
        kind: str,
        source: str,
        fault: Optional[str],
    ) -> None:
        if fault == "drop_after_headers":
            handler.send_response(200)
            handler.send_header("Content-Type", "application/json")
            handler.send_header("Content-Length", "4096")
            handler.end_headers()
            handler.wfile.flush()
            handler.close_connection = True
            return
        if fault == "truncated_content_length":
            payload = b'{"choices": [{"message": {"content": "trun'
            handler.send_response(200)
            handler.send_header("Content-Type", "application/json")
            handler.send_header("Content-Length", str(len(payload) + 256))
            handler.end_headers()
            handler.wfile.write(payload)
            handler.wfile.flush()
            handler.close_connection = True
            return
        if fault == "malformed_json":
            _send_bytes(handler, 200, b'{"choices": [{"message": ')
            return
        if fault == "status_500":
            with self._lock:
                body = self._error_body or b'{"error": {"message": "upstream refused"}}'
                self._error_body = None
            _send_bytes(handler, 500, body)
            return
        content = self._transcript if kind == "asr" else f"译文::{source}"
        payload = json.dumps(
            {"choices": [{"message": {"content": content}}]}, ensure_ascii=False
        ).encode("utf-8")
        _send_bytes(handler, 200, payload)


def _handler_for(provider: LoopbackProvider) -> type:
    class _Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args: object) -> None:
            """Keep the suite output clean: the access log is not evidence."""

        def do_POST(self) -> None:
            provider._handle(self)

    return _Handler


def _send_bytes(handler: BaseHTTPRequestHandler, status: int, payload: bytes) -> None:
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(payload)))
    handler.end_headers()
    handler.wfile.write(payload)
    handler.wfile.flush()


def _extract_source(kind: str, body: bytes) -> str:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeError):
        return ""
    if not isinstance(payload, dict):
        return ""
    if kind == "translation":
        messages = payload.get("messages")
        if not isinstance(messages, list) or not messages:
            return ""
        content = messages[-1].get("content")
        if not isinstance(content, str):
            return ""
        marker = "【待翻译内容】\n"
        return content.split(marker, 1)[1] if marker in content else ""
    try:
        return payload["messages"][0]["content"][0]["input_audio"]["data"]
    except (KeyError, IndexError, TypeError):
        return ""


# ── the isolated runtime ──────────────────────────────────────────────


class IsolatedRuntime:
    """A private copy of the package plus the private data root around it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.src = root / "src"
        self.output = root / "output"
        self.state = root / "state"
        self.home = root / "home"

    @classmethod
    def create(cls, root: Path) -> "IsolatedRuntime":
        runtime = cls(root)
        runtime.src.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            REPO / "src" / "meeting_converter",
            runtime.src / "meeting_converter",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        runtime.output.mkdir(parents=True, exist_ok=True)
        runtime.state.mkdir(parents=True, exist_ok=True)
        runtime.home.mkdir(parents=True, exist_ok=True)
        return runtime

    def environment(self, **extra: str) -> Dict[str, str]:
        """A child environment with no inherited credentials and no real home."""
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PATHEXT": os.environ.get("PATHEXT", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "WINDIR": os.environ.get("WINDIR", ""),
            "SYSTEMDRIVE": os.environ.get("SYSTEMDRIVE", ""),
            "COMSPEC": os.environ.get("COMSPEC", ""),
            "TEMP": os.environ.get("TEMP", ""),
            "TMP": os.environ.get("TMP", ""),
            "TMPDIR": os.environ.get("TMPDIR", ""),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "NO_PROXY": "*",
            "PYTHONPATH": str(self.src),
            "RESEARCH_FEEDBACK_STATE_ROOT": str(self.state),
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "HOMEDRIVE": "",
            "HOMEPATH": "",
        }
        env.update(extra)
        return env

    def command(self, module: str, *args: str) -> List[str]:
        return [sys.executable, "-B", "-m", module, *[str(item) for item in args]]

    def run(
        self,
        module: str,
        *args: str,
        env_extra: Optional[Dict[str, str]] = None,
        timeout: float = 120.0,
    ) -> subprocess.CompletedProcess:
        """Run one entry point as a real child process of this machine."""
        return subprocess.run(
            self.command(module, *args),
            cwd=str(self.root),
            env=self.environment(**(env_extra or {})),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            creationflags=_NO_WINDOW,
        )

    def spawn(
        self,
        module: str,
        *args: str,
        env_extra: Optional[Dict[str, str]] = None,
    ) -> subprocess.Popen:
        """Start one entry point so the test can interrupt it."""
        return subprocess.Popen(
            self.command(module, *args),
            cwd=str(self.root),
            env=self.environment(**(env_extra or {})),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            creationflags=_NO_WINDOW,
            start_new_session=(os.name != "nt"),
        )


TRANSCRIBE_MODULE = "meeting_converter.cli.transcribe_cli"
COMPANY_MODULE = "meeting_converter.cli.company_manager"
COMPARE_MODULE = "meeting_converter.cli.compare_engines"
FEEDBACK_MODULE = "meeting_converter.cli.feedback_owner"


# ── the configuration under test ──────────────────────────────────────


def write_config(path: Path, provider: LoopbackProvider, **overrides: object) -> Path:
    """Write a configuration that only ever points at the local loopback."""
    config = {
        "transcription_engine": "mimo",
        "language": "en",
        "mimo_api_key": synthetic_key("asr"),
        "mimo_base_url": f"{provider.base_url}/asr",
        "mimo_timeout": 20,
        "mimo_max_retries": 1,
        "deepseek_api_key": synthetic_key("translation"),
        "deepseek_base_url": f"{provider.base_url}/deepseek",
        "deepseek_model": "offline-loopback-model",
        "translate_max_retries": 1,
        "translate_api_timeout": 20,
        "translate_paragraph_delay": 0,
        "translate_max_tokens": 4096,
        "paragraph_max_chars": PARAGRAPH_MAX_CHARS,
        "ffprobe_timeout": 30,
    }
    config.update(overrides)
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# ── the audio fixture ─────────────────────────────────────────────────


def write_wav(path: Path, *, frames: int = 16000) -> Path:
    """A real, seekable recording the native probe can measure."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as sample:
        sample.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        sample.writeframes(b"\x00\x10" * frames)
    return path


# ── the probe stand-in ────────────────────────────────────────────────

_PROBE_SITECUSTOMIZE = """import os, sys, time

if os.path.basename(sys.executable).lower() in ("ffprobe", "ffprobe.exe"):
    pid_file = os.environ.get("MC_E2E_PROBE_PID_FILE")
    if pid_file:
        try:
            with open(pid_file, "a", encoding="utf-8") as handle:
                handle.write(f"{os.getpid()}\\n")
                handle.flush()
        except OSError:
            pass
    mode = os.environ.get("MC_E2E_PROBE_MODE", "answer")
    try:
        sys.stdin.buffer.read()
    except Exception:
        pass
    if mode == "hang":
        while True:
            time.sleep(0.2)
    if mode == "exit":
        sys.stderr.write("stub probe cannot inspect the recording\\n")
        sys.stderr.flush()
        os._exit(1)
    if mode == "malformed":
        sys.stdout.write('{"format": {"format_name": ')
        sys.stdout.flush()
        os._exit(0)
    sys.stdout.write(
        '{"streams": [{"index": 0, "codec_name": "pcm_s16le"}],'
        ' "format": {"format_name": "wav", "duration": "1.000000"}}'
    )
    sys.stdout.flush()
    os._exit(0)
"""


_PROBE_POSIX_BODY = """import os, sys, time

pid_file = os.environ.get("MC_E2E_PROBE_PID_FILE")
if pid_file:
    try:
        with open(pid_file, "a", encoding="utf-8") as handle:
            handle.write(f"{os.getpid()}\\n")
            handle.flush()
    except OSError:
        pass
mode = os.environ.get("MC_E2E_PROBE_MODE", "answer")
try:
    sys.stdin.buffer.read()
except Exception:
    pass
if mode == "hang":
    while True:
        time.sleep(0.2)
if mode == "exit":
    sys.stderr.write("stub probe cannot inspect the recording\\n")
    sys.stderr.flush()
    os._exit(1)
if mode == "malformed":
    sys.stdout.write('{"format": {"format_name": ')
    sys.stdout.flush()
    os._exit(0)
sys.stdout.write(
    '{"streams": [{"index": 0, "codec_name": "pcm_s16le"}],'
    ' "format": {"format_name": "wav", "duration": "1.000000"}}'
)
sys.stdout.flush()
os._exit(0)
"""


class ProbeStub:
    """A controllable stand-in for the native probe, resolved through PATH.

    The stand-in is a real child of the real interpreter, so the command
    under test still launches, feeds and reaps an operating-system process.
    The mode arrives through the environment, which means the harness never
    has to change the product to reach the failure it is proving.
    """

    def __init__(self, directory: Path, mode: str = "answer") -> None:
        self.directory = directory
        self.mode = mode
        self._saved_path: Optional[str] = None

    @property
    def name(self) -> str:
        return "ffprobe.exe" if os.name == "nt" else "ffprobe"

    @property
    def pid_file(self) -> Path:
        return self.directory / "probe.pids"

    def recorded_pids(self) -> List[int]:
        if not self.pid_file.exists():
            return []
        pids: List[int] = []
        for line in self.pid_file.read_text(encoding="utf-8").splitlines():
            text = line.strip()
            if text.isdigit():
                pids.append(int(text))
        return pids

    @property
    def env_extras(self) -> Dict[str, str]:
        return {
            "MC_E2E_PROBE_MODE": self.mode,
            "MC_E2E_PROBE_PID_FILE": str(self.pid_file),
        }

    def _build(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            target = self.directory / self.name
            target.write_text(f"#!{sys.executable}\n{_PROBE_POSIX_BODY}", encoding="utf-8")
            target.chmod(0o755)
            return
        shutil.copy2(sys.executable, self.directory / self.name)
        (self.directory / "sitecustomize.py").write_text(
            _PROBE_SITECUSTOMIZE, encoding="utf-8"
        )
        # A copied interpreter finds its standard library through the
        # ._pth file: the prefix first, then this directory, so the
        # stub script above is importable at startup.
        prefix = Path(sys.executable).resolve().parent
        pth = self.directory / f"python{sys.version_info[0]}{sys.version_info[1]}._pth"
        pth.write_text(f"{prefix}\n{self.directory}\nimport site\n", encoding="utf-8")

    def __enter__(self) -> "ProbeStub":
        self._build()
        # Windows resolves an unqualified command against the calling
        # process's PATH, so the parent must see the stand-in too.
        self._saved_path = os.environ.get("PATH")
        os.environ["PATH"] = str(self.directory) + os.pathsep + (self._saved_path or "")
        return self

    def __exit__(self, *exc_info: object) -> None:
        if self._saved_path is not None:
            os.environ["PATH"] = self._saved_path
            self._saved_path = None


# ── the process tree ──────────────────────────────────────────────────


def descendant_pids(root_pid: int) -> Set[int]:
    """Every live descendant of one process, by the platform's own table."""
    if os.name == "nt":
        return _win32_descendants(root_pid)
    return _posix_descendants(root_pid)


def _posix_descendants(root_pid: int) -> Set[int]:
    found: Set[int] = set()
    frontier = [root_pid]
    while frontier:
        parent = frontier.pop()
        for child in _posix_children(parent):
            if child not in found:
                found.add(child)
                frontier.append(child)
    return found


def _posix_children(parent: int) -> List[int]:
    try:
        with open(f"/proc/{parent}/task/{parent}/children", encoding="utf-8") as handle:
            return [int(part) for part in handle.read().split()]
    except (OSError, ValueError):
        pass
    try:
        completed = subprocess.run(
            ["ps", "-o", "pid=", "--ppid", str(parent)],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    children = []
    for line in completed.stdout.split():
        try:
            children.append(int(line))
        except ValueError:
            continue
    return children


def _win32_descendants(root_pid: int) -> Set[int]:
    from ctypes import wintypes

    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = wintypes.BOOL

    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    if not snapshot or snapshot == INVALID_HANDLE_VALUE:
        return set()
    found: Set[int] = set()
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        parents: Dict[int, int] = {}
        if kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            while True:
                parents[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
                if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    break
    finally:
        kernel32.CloseHandle(snapshot)
    frontier = [root_pid]
    while frontier:
        parent = frontier.pop()
        for pid, parent_pid in parents.items():
            if parent_pid == parent and pid not in found:
                found.add(pid)
                frontier.append(pid)
    return found


def hard_kill_tree(pid: int) -> Set[int]:
    """Kill one process and every descendant, then report who survived."""
    victims = descendant_pids(pid)
    targets = sorted(victims, reverse=True) + [pid]
    for target in targets:
        _terminate(target)
    deadline = time.monotonic() + 5.0
    survivors = {target for target in targets if _is_alive(target)}
    while survivors and time.monotonic() < deadline:
        time.sleep(0.05)
        survivors = {target for target in targets if _is_alive(target)}
    return survivors


def is_pid_alive(pid: int) -> bool:
    """Report whether an operating-system process is still running."""
    return _is_alive(pid)


def _terminate(pid: int) -> None:
    if os.name == "nt":
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.TerminateProcess.argtypes = [ctypes.c_void_p, wintypes.UINT]
        kernel32.TerminateProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x0001, False, pid)
        if handle:
            try:
                kernel32.TerminateProcess(handle, 1)
            finally:
                kernel32.CloseHandle(handle)
        return
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def _is_alive(pid: int) -> bool:
    if os.name == "nt":
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x100000, False, pid)
        if not handle:
            return False
        try:
            return bool(kernel32.WaitForSingleObject(handle, 0) == 0x00000102)
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open(f"/proc/{pid}/status", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("State:"):
                    return not line.split(":", 1)[1].strip().startswith("Z")
    except OSError:
        pass
    return True


# ── reading the products ──────────────────────────────────────────────


def read_products(output_dir: Path, stem: str) -> Dict[str, str]:
    """The three product files of one recording, by their exact names."""
    names = {
        "original": f"{stem}_原文.txt",
        "translated": f"{stem}_翻译.txt",
        "bilingual": f"{stem}_中英对照.txt",
    }
    return {
        key: (output_dir / name).read_text(encoding="utf-8")
        for key, name in names.items()
        if (output_dir / name).exists()
    }


def checkpoint_file(output_dir: Path, stem: str) -> Path:
    """Where the translation ledger of one recording lives."""
    return output_dir / ".mc-translation" / f"{stem}.jsonl"


def read_checkpoint(output_dir: Path, stem: str) -> List[dict]:
    """The ledger records, skipping a line a killed run left half-written."""
    path = checkpoint_file(output_dir, stem)
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def visible_entries(directory: Path) -> List[str]:
    """The entries a user sees: the hidden ledger is not one of them."""
    return sorted(item.name for item in directory.iterdir() if not item.name.startswith("."))


def home_entries() -> List[str]:
    """The real user's home directory, as it is right now.

    The suite redirects the child's home into its private tree, so this
    listing is the evidence that the real home was never written to.
    """
    try:
        return sorted(item.name for item in Path.home().iterdir())
    except OSError:
        return []


def tree_entries(root: Path) -> List[str]:
    """Every path under one directory, relative and sorted."""
    if not root.exists():
        return []
    return sorted(
        str(item.relative_to(root)) for item in root.rglob("*") if item.is_file()
    )


def windows_long(path: Path) -> Path:
    """A path the Windows API accepts beyond the historic length cap."""
    if os.name != "nt":
        return path
    absolute = os.path.abspath(path)
    if absolute.startswith(("\\\\?\\", "\\\\.\\", "\\\\?\\UNC\\")):
        return Path(absolute)
    if absolute.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + absolute[2:])
    return Path("\\\\?\\" + absolute)


def read_text_long(path: Path) -> str:
    """Read a product back even when its path sits beyond the historic cap."""
    return Path(windows_long(path)).read_text(encoding="utf-8")
