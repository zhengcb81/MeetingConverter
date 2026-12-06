"""Decode one explicitly selected local recording for either engine."""

from __future__ import annotations

import subprocess
import tempfile
import time
from io import BytesIO
from pathlib import Path

from ..core.exceptions import AudioProcessError


def run_local_media(command, path, output_args, *, format_name=None, timeout=None):
    """Run a decoder on the selected, seekable recording without exposing file URLs."""
    demuxer = format_name.split(",")[0] if format_name else None
    options = []
    if command[0] == "ffprobe" or demuxer == "mov":
        options.extend(("-enable_drefs", "0"))
    if demuxer:
        options.extend(("-f", demuxer))

    deadline = time.monotonic() + timeout if timeout is not None else None
    with Path(path).open("rb") as source:
        def run(input_args, *, cwd=None):
            remaining = max(0.0, deadline - time.monotonic()) if deadline is not None else None
            completed = subprocess.run(
                [*command, *options, *input_args, *output_args],
                stdin=source, capture_output=True, timeout=remaining, cwd=cwd,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            # The probe's own stderr is read here: nothing is captured and then
            # dropped without a decision.
            if completed.returncode and b"fd:: Protocol not found" in (completed.stderr or b""):
                # Older FFmpeg versions can seek in a private cache over the same input.
                source.seek(0)
                with tempfile.TemporaryDirectory(prefix="meeting_avio_") as directory:
                    return run(["-protocol_whitelist", "cache,pipe", "-read_ahead_limit", "-1",
                                "-i", "cache:pipe:0"], cwd=directory)
            return completed

        return run(["-protocol_whitelist", "fd", "-i", "fd:"])


def _refuse_another_input(_url, _flags, _options):
    raise PermissionError("A recording may only open its selected input")


def _open_whisper_media(open_container, stream):
    options = {"protocol_whitelist": "none", "enable_drefs": "0"}
    try:
        return open_container(stream, mode="r", options=options, io_open=_refuse_another_input,
                              metadata_errors="ignore")
    except TypeError as error:
        # PyAV 19 removed the optional metadata decoding keyword.
        if "unexpected keyword argument 'metadata_errors'" not in str(error):
            raise
    return open_container(stream, mode="r", options=options, io_open=_refuse_another_input)


def decode_whisper_audio(path):
    """Return PCM samples through the same single-recording decoder policy."""
    import av
    import numpy as np

    resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
    samples = BytesIO()
    try:
        with Path(path).open("rb") as stream, _open_whisper_media(av.open, stream) as source:
            if not source.streams.audio:
                raise AudioProcessError("No audio stream in selected media", "prepare_media", process="pyav")
            for packet in source.demux(audio=0):
                try:
                    frames = packet.decode()
                except av.error.InvalidDataError:
                    continue
                for frame in frames:
                    frame.pts = None
                    for converted in resampler.resample(frame):
                        samples.write(converted.to_ndarray())
            for converted in resampler.resample(None):
                samples.write(converted.to_ndarray())
    except (OSError, av.FFmpegError) as exc:
        raise AudioProcessError("Cannot decode selected media", "prepare_media", process="pyav") from exc
    if not samples.tell():
        raise AudioProcessError("Selected media contains no audio samples", "prepare_media", process="pyav")
    result = np.frombuffer(samples.getbuffer(), dtype=np.int16).astype(np.float32)
    result /= 32768.0
    return result
