"""Real import isolation of the installed package's pure modules."""

from pathlib import Path
import sys

from subprocess_support import fixture_environment, run_child

REPO = Path(__file__).resolve().parents[1]


def test_pure_modules_run_behind_blocked_provider_and_io_imports(tmp_path):
    program = """\
import importlib.abc
import sys

class BlockOwner(importlib.abc.MetaPathFinder):
    denied = (
        'sqlite3', 'requests', 'urllib.request', 'httpx', 'faster_whisper',
        'fitz', 'playwright', 'meeting_converter.cli', 'meeting_converter.pipeline',
        'meeting_converter.audio', 'meeting_converter.engines.mimo',
        'meeting_converter.feedback.action_store', 'meeting_converter.feedback.local_diagnostics',
    )

    def find_spec(self, fullname, path=None, target=None):
        if any(fullname == name or fullname.startswith(name + '.') for name in self.denied):
            raise ImportError('blocked owner dependency ' + fullname)

sys.meta_path.insert(0, BlockOwner())
from meeting_converter.core.config import normalize_config
from meeting_converter.core.error_attribution import cause_types
from meeting_converter.engines.base import Segment
from meeting_converter.feedback.action_ports import ActionStore
from meeting_converter.feedback import schema
from meeting_converter.feedback.publication_state import PublicationState

assert normalize_config({'ffprobe_timeout': 19}).ffprobe_timeout == 19
error = RuntimeError('masked')
error.__cause__ = TimeoutError('masked')
assert cause_types(error) == ['TimeoutError']
assert Segment(0, 1, 'fixture').text == 'fixture'
state = PublicationState(schema.MODE_ORIGINAL_ONLY, False, False, False,
                         schema.STAGE_OUTPUT, False,
                         {schema.ROLE_ORIGINAL: schema.WRITER_COMMITTED}, False)
assert state.publication_actual() == schema.PUBLISHED_CURRENT
assert set(ActionStore.__dict__) >= {'read', 'transaction'}
"""
    env = {**fixture_environment(), "PYTHONPATH": str(REPO / "src")}
    result = run_child([sys.executable, "-B", "-c", program], cwd=tmp_path,
                       env=env, timeout=15, capture_output=True)
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
