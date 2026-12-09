"""D7: a clean install of the built wheel runs every entry point for real.

The wheel is built offline from this very tree, installed with no network
into a fresh virtual environment, and then driven from an empty working
directory with an empty ``PYTHONPATH``. All four console scripts must start,
and the transcription entry must walk the whole chain through the loopback
provider - as installed code, not as this checkout.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from e2e_harness import (
    LoopbackProvider,
    synthetic_key,
    write_wav,
)

pytestmark = pytest.mark.e2e_offline

REPO = Path(__file__).resolve().parents[1]
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@pytest.fixture(scope="module")
def installed(tmp_path_factory):
    """Build the wheel offline and install it into a fresh environment."""
    work = tmp_path_factory.mktemp("d7-clean-install")
    tree = work / "tree"
    tree.mkdir()
    # Build from a copy: the build leaves artifacts a clean tree must not keep.
    shutil.copy2(REPO / "pyproject.toml", tree / "pyproject.toml")
    shutil.copy2(REPO / "README.md", tree / "README.md")
    shutil.copytree(REPO / "src", tree / "src", ignore=shutil.ignore_patterns("__pycache__"))

    dist = work / "dist"
    built = subprocess.run(
        [sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation",
         "-w", str(dist), str(tree)],
        capture_output=True, text=True, encoding="utf-8", timeout=600,
        env={**os.environ, "PYTHONUTF8": "1", "NO_PROXY": "*"},
        creationflags=_NO_WINDOW,
    )
    assert built.returncode == 0, built.stdout + built.stderr
    wheels = list(dist.glob("meetingconverter-*.whl"))
    assert len(wheels) == 1, wheels

    venv = work / "venv"
    created = subprocess.run(
        [sys.executable, "-m", "venv", "--system-site-packages", str(venv)],
        capture_output=True, text=True, encoding="utf-8", timeout=300,
        creationflags=_NO_WINDOW,
    )
    assert created.returncode == 0, created.stdout + created.stderr

    python = venv / ("Scripts" if os.name == "nt" else "bin") / (
        "python.exe" if os.name == "nt" else "python"
    )
    installed_package = subprocess.run(
        [str(python), "-m", "pip", "install", "--no-index", "--no-deps",
         "--no-input", str(wheels[0])],
        capture_output=True, text=True, encoding="utf-8", timeout=300,
        creationflags=_NO_WINDOW,
    )
    assert installed_package.returncode == 0, (
        installed_package.stdout + installed_package.stderr
    )
    return {"work": work, "venv": venv, "python": python, "wheel": wheels[0]}


def _script(venv: Path, name: str) -> Path:
    bindir = "Scripts" if os.name == "nt" else "bin"
    exe = venv / bindir / (f"{name}.exe" if os.name == "nt" else name)
    assert exe.exists(), (exe, sorted(item.name for item in (venv / bindir).iterdir()))
    return exe


def _launch(installed, cwd: Path, *args: str, timeout: float = 120.0):
    return subprocess.run(
        [str(_script(installed["venv"], args[0])), *args[1:]],
        cwd=str(cwd),
        env={
            "PATH": os.environ.get("PATH", ""),
            "PATHEXT": os.environ.get("PATHEXT", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "WINDIR": os.environ.get("WINDIR", ""),
            "SYSTEMDRIVE": os.environ.get("SYSTEMDRIVE", ""),
            "COMSPEC": os.environ.get("COMSPEC", ""),
            "TEMP": os.environ.get("TEMP", ""),
            "TMP": os.environ.get("TMP", ""),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "NO_PROXY": "*",
            "PYTHONPATH": "",
            "RESEARCH_FEEDBACK_STATE_ROOT": str(cwd / ".state"),
            "HOME": str(cwd / ".home"),
            "USERPROFILE": str(cwd / ".home"),
        },
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        creationflags=_NO_WINDOW,
    )


def _site_packages(python: Path) -> Path:
    probe = subprocess.run(
        [str(python), "-c", "import meeting_converter, sys; print(meeting_converter.__file__)"],
        capture_output=True, text=True, encoding="utf-8", timeout=120,
        creationflags=_NO_WINDOW,
    )
    assert probe.returncode == 0, probe.stderr
    return Path(probe.stdout.strip())


def test_d7_the_install_is_the_wheel_not_this_checkout(installed):
    """The imported package comes from the venv, never from this tree."""
    location = _site_packages(installed["python"])
    assert "site-packages" in str(location).lower().replace("\\", "/")
    assert str(REPO).lower() not in str(location).lower()
    assert (installed["venv"] in Path(location).parents or
            installed["venv"] in Path(location).parents[0].parents)


def test_d7_every_console_script_starts_for_real(installed, tmp_path):
    """All four [project.scripts] entries launch and answer as installed."""
    cwd = tmp_path / "empty"
    cwd.mkdir(parents=True, exist_ok=True)

    company = _launch(
        installed, cwd, "meeting-converter-company",
        "add", "示例公司", "--en", "Example Co", "--ticker", "0001.HK",
    )
    assert company.returncode == 0, (company.stdout, company.stderr)
    assert (cwd / "companies.yaml").exists()
    listed = _launch(installed, cwd, "meeting-converter-company", "list")
    assert listed.returncode == 0, (listed.stdout, listed.stderr)
    assert "示例公司" in listed.stdout

    feedback = _launch(
        installed, cwd, "meeting-converter-feedback",
        "--db", str(cwd / "owner.sqlite"), "get-action", "d7-no-such-action",
    )
    assert feedback.returncode == 0, (feedback.stdout, feedback.stderr)
    assert json.loads(feedback.stdout) == {}

    compare = _launch(installed, cwd, "meeting-converter-compare", "--help")
    assert compare.returncode == 0, (compare.stdout, compare.stderr)

    transcribe = _launch(installed, cwd, "meeting-converter", "--help")
    assert transcribe.returncode == 0, (transcribe.stdout, transcribe.stderr)
    assert "MeetingConverter" in transcribe.stdout


def test_d7_the_installed_chain_walks_the_whole_pipeline(installed, tmp_path):
    """From an empty directory, the installed command runs the real chain."""
    cwd = tmp_path / "chain"
    cwd.mkdir(parents=True, exist_ok=True)
    recording = write_wav(cwd / "meeting.wav")

    with LoopbackProvider() as provider:
        config = {
            "transcription_engine": "mimo",
            "language": "en",
            "mimo_api_key": synthetic_key("asr"),
            "mimo_base_url": f"{provider.base_url}/asr",
            "mimo_max_retries": 1,
            "deepseek_api_key": synthetic_key("translation"),
            "deepseek_base_url": f"{provider.base_url}/deepseek",
            "deepseek_model": "offline-loopback-model",
            "translate_max_retries": 1,
            "translate_paragraph_delay": 0,
            "paragraph_max_chars": 25,
        }
        (cwd / "config.json").write_text(
            json.dumps(config, ensure_ascii=False), encoding="utf-8"
        )

        result = _launch(
            installed, cwd, "meeting-converter", str(recording), "--config", "config.json",
        )

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert provider.of_kind("asr") and len(provider.of_kind("translation")) == 4
    output = cwd / "output"
    produced = sorted(
        item.name for item in output.iterdir() if not item.name.startswith(".")
    )
    assert produced == [
        "meeting_中英对照.txt",
        "meeting_原文.txt",
        "meeting_翻译.txt",
    ]
    original = (output / "meeting_原文.txt").read_text(encoding="utf-8")
    assert original.splitlines()[0] == "音频文件: meeting.wav"
