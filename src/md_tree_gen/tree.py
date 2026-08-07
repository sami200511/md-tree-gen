"""Safe, deterministic directory-tree traversal."""

from __future__ import annotations

import os
from pathlib import Path
import stat
from typing import Any, Callable, Iterator


_SYSTEM_SCANDIR = os.scandir


class TraversalError(Exception):
    """A readable directory could not be traversed."""


class ArtifactExcluder:
    """Exclude exactly the active output pathname entries, if encountered."""

    def __init__(self, *artifacts: Path | str) -> None:
        self._artifact_entries = {
            self._entry_identity(artifact)
            for artifact in artifacts
            if artifact is not None
        }

    @staticmethod
    def _entry_identity(path: Path | str) -> str:
        """Return lexical entry identity without resolving a symlink/reparse target."""
        return os.path.normcase(os.path.normpath(os.path.abspath(os.fspath(path))))

    def excludes(self, path: Path) -> bool:
        return self._entry_identity(path) in self._artifact_entries


def _is_link_like(entry: os.DirEntry[str]) -> bool:
    entry_stat = entry.stat(follow_symlinks=False)
    reparse_attribute = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    file_attributes = getattr(entry_stat, "st_file_attributes", 0)
    return stat.S_ISLNK(entry_stat.st_mode) or bool(file_attributes & reparse_attribute)


def iter_tree_lines(
    source: Path | str,
    depth: int | None,
    artifact_excluder: ArtifactExcluder,
    *,
    scandir: Callable[[Path | str], Any] = _SYSTEM_SCANDIR,
) -> Iterator[str]:
    """Yield newline-terminated visual tree lines for *source*."""
    root = Path(source)
    try:
        if not root.is_dir():
            raise TraversalError(f"not a directory: {root}")
    except OSError as error:
        raise TraversalError(f"cannot read directory: {root}") from error

    yield f"{root.absolute().name or root.anchor}\n"
    if depth == 0:
        return

    def visit(directory: Path, prefix: str, level: int) -> Iterator[str]:
        try:
            with scandir(directory) as entries:
                visible = []
                for entry in entries:
                    path = Path(entry.path)
                    if artifact_excluder.excludes(path):
                        continue
                    link_like = _is_link_like(entry)
                    is_directory = not link_like and entry.is_dir(follow_symlinks=False)
                    if (is_directory or link_like) and (
                        entry.name.startswith(".")
                        or entry.name in {".git", "__pycache__", "node_modules", "venv"}
                    ):
                        continue
                    visible.append((entry, path, is_directory))
        except OSError as error:
            raise TraversalError(f"cannot read directory: {directory}") from error

        visible.sort(key=lambda item: (not item[2], item[0].name.casefold(), item[0].name))
        for index, (entry, path, is_directory) in enumerate(visible):
            last = index == len(visible) - 1
            connector = "└── " if last else "├── "
            yield f"{prefix}{connector}{entry.name}\n"
            if is_directory and (depth is None or level < depth):
                continuation = "    " if last else "│   "
                yield from visit(path, prefix + continuation, level + 1)

    yield from visit(root, "", 1)
