"""Atomic UTF-8 artifact publication."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
from typing import Callable, Iterable, TextIO

from .tree import ArtifactExcluder


class AtomicWriteError(Exception):
    """An artifact could not be published atomically."""


class _WriterOps:
    """Filesystem operations used by :func:`write_atomic`."""

    def create_stage(self, destination: Path) -> tuple[Path, TextIO]:
        descriptor, name = tempfile.mkstemp(prefix=f".{destination.name}.", dir=destination.parent)
        stage = Path(name)
        try:
            stream = os.fdopen(descriptor, "w", encoding="utf-8", newline="\n")
        except Exception:
            try:
                os.close(descriptor)
            except OSError:
                pass
            try:
                stage.unlink()
            except OSError:
                pass
            raise
        return stage, stream

    def fsync(self, descriptor: int) -> None:
        os.fsync(descriptor)

    def replace(self, stage: Path, destination: Path) -> None:
        os.replace(stage, destination)

    def unlink(self, path: Path) -> None:
        path.unlink()


_SYSTEM_OPS = _WriterOps()


def write_atomic(
    destination: Path | str,
    produce_lines: Callable[[ArtifactExcluder], Iterable[str]],
    *,
    ops: _WriterOps = _SYSTEM_OPS,
) -> None:
    """Write producer output to a same-parent stage, then atomically replace target."""
    target = Path(destination)
    if not target.parent.is_dir():
        raise AtomicWriteError(f"destination parent is not a directory: {target.parent}")
    if target.is_dir():
        raise AtomicWriteError(f"destination is a directory: {target}")

    stage: Path | None = None
    stream: TextIO | None = None
    published = False
    try:
        stage, stream = ops.create_stage(target)
        excluder = ArtifactExcluder(target, stage)
        for line in produce_lines(excluder):
            stream.write(line)
        stream.flush()
        ops.fsync(stream.fileno())
        stream.close()
        stream = None
        ops.replace(stage, target)
        published = True
    except Exception as error:
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass
        if stage is not None and not published:
            try:
                ops.unlink(stage)
            except Exception:
                pass
        raise AtomicWriteError(f"cannot write destination: {target}") from error
