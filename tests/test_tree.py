"""Tests for deterministic, safe directory-tree traversal."""

from __future__ import annotations

from pathlib import Path
import os
import stat
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch


class TreeLayoutTests(unittest.TestCase):
    def test_filesystem_anchor_root_has_nonempty_display_name(self) -> None:
        from md_tree_gen.tree import ArtifactExcluder, iter_tree_lines

        root = Path(tempfile.gettempdir()).anchor

        self.assertEqual(
            list(iter_tree_lines(root, 0, ArtifactExcluder())),
            [f"{Path(root).name or Path(root).anchor}\n"],
        )

    def test_renders_root_and_nested_connectors_with_newlines(self) -> None:
        from md_tree_gen.tree import ArtifactExcluder, iter_tree_lines

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "project"
            (root / "alpha" / "nested").mkdir(parents=True)
            (root / "alpha" / "child.txt").write_text("x", encoding="utf-8")
            (root / "zeta.txt").write_text("x", encoding="utf-8")

            lines = list(iter_tree_lines(root, None, ArtifactExcluder()))

        self.assertEqual(
            lines,
            [
                "project\n",
                "├── alpha\n",
                "│   ├── nested\n",
                "│   └── child.txt\n",
                "└── zeta.txt\n",
            ],
        )

    def test_source_symlink_alias_is_accepted_and_rendered_once(self) -> None:
        from md_tree_gen.tree import ArtifactExcluder, iter_tree_lines

        with tempfile.TemporaryDirectory() as temporary_directory:
            container = Path(temporary_directory)
            target = container / "target"
            target.mkdir()
            (target / "child.txt").write_text("x", encoding="utf-8")
            alias = container / "source-alias"
            try:
                alias.symlink_to(target, target_is_directory=True)
            except (NotImplementedError, OSError) as error:
                self.skipTest(f"filesystem does not permit source symlink fixture: {error}")

            lines = list(iter_tree_lines(alias, None, ArtifactExcluder()))

        self.assertEqual(lines, ["source-alias\n", "└── child.txt\n"])


class ArtifactIdentityTests(unittest.TestCase):
    def test_source_cwd_omits_only_exact_final_and_stage_entries(self) -> None:
        from md_tree_gen.tree import ArtifactExcluder, iter_tree_lines

        with tempfile.TemporaryDirectory() as temporary_directory:
            source = Path(temporary_directory)
            destination = source / "tree.md"
            stage = source / ".tree-stage"
            for filename in ("tree.md", ".tree-stage", "tree.md.bak", "tree.md-notes"):
                (source / filename).write_text("x", encoding="utf-8")

            original_cwd = Path.cwd()
            try:
                os.chdir(source)
                lines = list(
                    iter_tree_lines(
                        Path("."), None, ArtifactExcluder(destination, stage)
                    )
                )
            finally:
                os.chdir(original_cwd)

        self.assertEqual(
            lines,
            ["%s\n" % source.name, "├── tree.md-notes\n", "└── tree.md.bak\n"],
        )


class DepthAndFilterTests(unittest.TestCase):
    def test_depth_is_root_counted_and_none_is_unlimited(self) -> None:
        from md_tree_gen.tree import ArtifactExcluder, iter_tree_lines

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "root"
            (root / "directory" / "child" / "deep.txt").mkdir(parents=True)
            (root / "directory" / "child" / "deep.txt" / "leaf.txt").write_text(
                "x", encoding="utf-8"
            )
            expected = {
                0: ["root\n"],
                1: ["root\n", "└── directory\n"],
                2: ["root\n", "└── directory\n", "    └── child\n"],
                None: [
                    "root\n",
                    "└── directory\n",
                    "    └── child\n",
                    "        └── deep.txt\n",
                    "            └── leaf.txt\n",
                ],
            }
            for depth, lines in expected.items():
                with self.subTest(depth=depth):
                    self.assertEqual(
                        list(iter_tree_lines(root, depth, ArtifactExcluder())), lines
                    )

    def test_sorts_real_directories_before_leaves_by_casefold_then_original_name(self) -> None:
        from md_tree_gen.tree import ArtifactExcluder, iter_tree_lines

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "root"
            root.mkdir()
            for name in ("beta", "Alpha", "alpha"):
                (root / name).mkdir()
            for name in ("z.txt", "Beta.txt", "alpha.txt"):
                (root / name).write_text("x", encoding="utf-8")

            lines = list(iter_tree_lines(root, 1, ArtifactExcluder()))

        self.assertEqual(
            lines,
            [
                "root\n",
                "├── Alpha\n",
                "├── alpha\n",
                "├── beta\n",
                "├── alpha.txt\n",
                "├── Beta.txt\n",
                "└── z.txt\n",
            ],
        )

    def test_excludes_only_containers_by_name_and_keeps_hidden_regular_files(self) -> None:
        from md_tree_gen.tree import ArtifactExcluder, iter_tree_lines

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "root"
            root.mkdir()
            (root / ".hidden-directory" / "secret.txt").mkdir(parents=True)
            for name in (".git", "__pycache__", "node_modules", "venv"):
                (root / name / "sentinel.txt").mkdir(parents=True)
            (root / ".visible_file").write_text("x", encoding="utf-8")
            (root / "shown.txt").write_text("x", encoding="utf-8")

            lines = list(iter_tree_lines(root, None, ArtifactExcluder()))

        self.assertEqual(lines, ["root\n", "├── .visible_file\n", "└── shown.txt\n"])


class _Entries:
    def __init__(self, entries: list[object]) -> None:
        self._entries = entries

    def __enter__(self) -> list[object]:
        return self._entries

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        return False


class _Entry:
    def __init__(
        self, path: Path, *, is_directory: bool = False, attributes: int = 0
    ) -> None:
        self.name = path.name
        self.path = str(path)
        self._is_directory = is_directory
        self._attributes = attributes

    def stat(self, *, follow_symlinks: bool) -> SimpleNamespace:
        assert not follow_symlinks
        mode = stat.S_IFDIR if self._is_directory else stat.S_IFREG
        return SimpleNamespace(st_mode=mode, st_file_attributes=self._attributes)

    def is_dir(self, *, follow_symlinks: bool) -> bool:
        assert not follow_symlinks
        return self._is_directory


class LinkLikeAndFailureTests(unittest.TestCase):
    def test_injected_reparse_directory_renders_once_and_is_never_scanned(self) -> None:
        from md_tree_gen.tree import ArtifactExcluder, iter_tree_lines

        root = Path.cwd()
        linked_directory = root / "linked-directory"
        reparse_point = 0x400
        calls: list[Path] = []

        def scandir(path: Path) -> _Entries:
            calls.append(path)
            if path == root:
                return _Entries([_Entry(linked_directory, is_directory=True, attributes=reparse_point)])
            raise AssertionError("a link-like descendant must not be scanned")

        with patch.object(stat, "FILE_ATTRIBUTE_REPARSE_POINT", reparse_point, create=True):
            lines = list(iter_tree_lines(root, None, ArtifactExcluder(), scandir=scandir))

        self.assertEqual(lines, [f"{root.name}\n", "└── linked-directory\n"])
        self.assertEqual(calls, [root])

    def test_injected_hidden_and_known_name_links_are_omitted_without_scanning(self) -> None:
        from md_tree_gen.tree import ArtifactExcluder, iter_tree_lines

        root = Path.cwd()
        hidden = root / ".hidden-link"
        ignored = root / "node_modules"
        calls: list[Path] = []

        def scandir(path: Path) -> _Entries:
            calls.append(path)
            if path == root:
                return _Entries(
                    [
                        _Entry(hidden, attributes=0x400),
                        _Entry(ignored, attributes=0x400),
                    ]
                )
            raise AssertionError("excluded link-like objects must not be scanned")

        with patch.object(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400, create=True):
            lines = list(iter_tree_lines(root, None, ArtifactExcluder(), scandir=scandir))

        self.assertEqual(lines, [f"{root.name}\n"])
        self.assertEqual(calls, [root])

    def test_root_and_visible_directory_scan_failures_raise_traversal_error(self) -> None:
        from md_tree_gen.tree import ArtifactExcluder, TraversalError, iter_tree_lines

        root = Path.cwd()
        child = root / "child"

        def root_failure(path: Path) -> _Entries:
            raise OSError("denied")

        def child_failure(path: Path) -> _Entries:
            if path == root:
                return _Entries([_Entry(child, is_directory=True)])
            raise OSError("denied")

        with self.assertRaises(TraversalError):
            list(iter_tree_lines(root, None, ArtifactExcluder(), scandir=root_failure))
        with self.assertRaises(TraversalError):
            list(iter_tree_lines(root, None, ArtifactExcluder(), scandir=child_failure))


class PhysicalLinkTests(unittest.TestCase):
    def test_visible_symlink_is_leaf_and_excluded_symlink_names_are_omitted(self) -> None:
        from md_tree_gen.tree import ArtifactExcluder, iter_tree_lines

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "root"
            target = root / "target"
            target.mkdir(parents=True)
            (target / "sentinel.txt").write_text("x", encoding="utf-8")
            try:
                (root / "visible-link").symlink_to(target, target_is_directory=True)
                (root / ".hidden-link").symlink_to(target, target_is_directory=True)
                (root / "node_modules").symlink_to(target, target_is_directory=True)
            except (NotImplementedError, OSError) as error:
                self.skipTest(f"filesystem does not permit symlink fixture: {error}")

            lines = list(iter_tree_lines(root, None, ArtifactExcluder()))

        self.assertEqual(lines, ["root\n", "├── target\n", "│   └── sentinel.txt\n", "└── visible-link\n"])


class ExactArtifactEntryTests(unittest.TestCase):
    def test_nested_destination_and_existing_destination_symlink_are_exact_entries(self) -> None:
        from md_tree_gen.tree import ArtifactExcluder, iter_tree_lines

        with tempfile.TemporaryDirectory() as temporary_directory:
            source = Path(temporary_directory) / "source"
            nested = source / "out"
            nested.mkdir(parents=True)
            destination = nested / "tree.md"
            stage = nested / ".stage"
            target = source / "actual-target.txt"
            target.write_text("x", encoding="utf-8")
            try:
                destination.symlink_to(target)
            except (NotImplementedError, OSError) as error:
                self.skipTest(f"filesystem does not permit destination symlink fixture: {error}")
            stage.write_text("x", encoding="utf-8")
            (nested / "tree.md.bak").write_text("x", encoding="utf-8")

            lines = list(iter_tree_lines(source, None, ArtifactExcluder(destination, stage)))

        self.assertEqual(
            lines,
            [
                "source\n",
                "├── out\n",
                "│   └── tree.md.bak\n",
                "└── actual-target.txt\n",
            ],
        )


if __name__ == "__main__":
    unittest.main()
