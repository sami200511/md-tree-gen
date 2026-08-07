"""Command-line orchestration for Markdown tree generation."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Callable, Iterable

from .tree import ArtifactExcluder, TraversalError, iter_tree_lines
from .writer import AtomicWriteError, write_atomic


Writer = Callable[[Path, Callable[[ArtifactExcluder], Iterable[str]]], None]
Traversal = Callable[[Path, int | None, ArtifactExcluder], Iterable[str]]


@dataclass(frozen=True)
class _CliDeps:
    """The private operational dependencies of the CLI."""

    write_atomic: Writer
    iter_tree_lines: Traversal


_SYSTEM_CLI_DEPS = _CliDeps(write_atomic, iter_tree_lines)


def _depth(value: str) -> int:
    try:
        depth = int(value, 10)
    except ValueError as error:
        raise argparse.ArgumentTypeError("depth must be a base-10 integer") from error
    if depth < 0:
        raise argparse.ArgumentTypeError("depth must be greater than or equal to zero")
    return depth


def build_parser() -> argparse.ArgumentParser:
    """Build the public command-line parser."""
    parser = argparse.ArgumentParser(prog="md-tree-gen")
    parser.add_argument("source_directory", type=Path, metavar="SOURCE_DIRECTORY")
    parser.add_argument("-o", "--output", type=Path, metavar="OUTPUT_PATH")
    parser.add_argument("--depth", type=_depth, metavar="N")
    return parser


def _source_error(source: Path) -> str | None:
    try:
        if not source.is_dir():
            return f"not a directory: {source}"
    except OSError:
        return f"cannot read directory: {source}"
    return None


def _run(argv: list[str] | None, *, deps: _CliDeps) -> int:
    """Parse, validate, traverse, and atomically publish one tree artifact."""
    arguments = build_parser().parse_args(argv)
    source = arguments.source_directory
    destination = arguments.output if arguments.output is not None else Path.cwd() / "tree.md"

    error = _source_error(source)
    if error is not None:
        print(f"md-tree-gen: {error}", file=sys.stderr)
        return 1

    def produce_lines(excluder: ArtifactExcluder) -> Iterable[str]:
        return deps.iter_tree_lines(source, arguments.depth, excluder)

    try:
        deps.write_atomic(destination, produce_lines)
    except (TraversalError, AtomicWriteError) as error:
        print(f"md-tree-gen: {error}", file=sys.stderr)
        return 1
    return 0


def main(argv=None) -> int:
    """Run the installed command with production dependencies."""
    return _run(argv, deps=_SYSTEM_CLI_DEPS)
