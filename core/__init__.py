"""core - MeetingConverter 核心业务逻辑。"""

from importlib import import_module

_EXPORT_MODULES = {
    "transcribe_one": ".pipeline",
    "Paragraph": ".pipeline",
    "merge_into_paragraphs": ".pipeline",
    "run_batch": ".batch",
    "get_audio_files": ".batch",
    "write_original": ".output",
    "write_translated": ".output",
    "write_bilingual": ".output",
    "fmt_ts": ".formatter",
}
__all__ = list(_EXPORT_MODULES)


def __getattr__(name: str):
    """Keep library exports while loading only the owner component being used."""
    module = _EXPORT_MODULES.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(module, __name__), name)
