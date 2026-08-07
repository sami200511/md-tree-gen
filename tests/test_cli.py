"""Public and seam-level tests for the command-line interface."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import inspect
from io import StringIO
from pathlib import Path
import runpy
import tempfile
from typing import Callable, Iterable
import unittest
from unittest.mock import patch

from tests.helpers import run_installed_script


class InstalledCommandTests(unittest.TestCase):
    def assert_success(self, result: object) -> None:
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def test_default_output_excludes_itself_when_source_is_current_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            source = Path(temporary_directory)
            (source / "alpha.txt").write_text("alpha", encoding="utf-8")

            result = run_installed_script("md-tree-gen", ["."], cwd=source)

            self.assert_success(result)
            self.assertEqual(
                (source / "tree.md").read_text(encoding="utf-8"),
                f"{source.name}\n└── alpha.txt\n",
            )

    def test_custom_preexisting_nested_output_excludes_itself(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            source = Path(temporary_directory)
            output = source / "nested" / "tree.md"
            output.parent.mkdir()
            output.write_bytes(b"old artifact")
            (source / "neighbor.txt").write_text("neighbor", encoding="utf-8")

            result = run_installed_script(
                "md-tree-gen", [".", "--output", str(output)], cwd=source
            )

            self.assert_success(result)
            rendered = output.read_text(encoding="utf-8")
            self.assertNotIn("tree.md\n", rendered)
            self.assertIn("nested\n", rendered)
            self.assertIn("neighbor.txt\n", rendered)

    def test_layout_order_depth_and_directory_filtering_are_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            container = Path(temporary_directory)
            source = container / "source"
            source.mkdir()
            for name in ("beta", "Alpha", "alpha"):
                (source / name).mkdir()
            (source / "Alpha" / "inside.txt").write_text("x", encoding="utf-8")
            for name in ("z.txt", "Beta.txt", "alpha.txt", ".visible_file"):
                (source / name).write_text("x", encoding="utf-8")
            (source / ".hidden" / "secret.txt").mkdir(parents=True)
            (source / "node_modules" / "secret.txt").mkdir(parents=True)
            output = container / "result.md"

            result = run_installed_script(
                "md-tree-gen", [str(source), "-o", str(output), "--depth", "1"], cwd=container
            )

            self.assert_success(result)
            self.assertEqual(
                output.read_text(encoding="utf-8"),
                "source\n"
                "├── Alpha\n"
                "├── alpha\n"
                "├── beta\n"
                "├── .visible_file\n"
                "├── alpha.txt\n"
                "├── Beta.txt\n"
                "└── z.txt\n",
            )

    def test_missing_source_is_a_concise_operational_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            source = Path(temporary_directory)
            result = run_installed_script("md-tree-gen", ["missing"], cwd=source)

            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, "")
            self.assertRegex(result.stderr, r"\Amd-tree-gen: .+\n\Z")
            self.assertFalse((source / "tree.md").exists())

    def test_regular_file_source_is_a_concise_operational_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            source = Path(temporary_directory)
            input_file = source / "not-a-directory.txt"
            input_file.write_text("x", encoding="utf-8")
            result = run_installed_script("md-tree-gen", [str(input_file)], cwd=source)

            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, "")
            self.assertRegex(result.stderr, r"\Amd-tree-gen: .+\n\Z")
            self.assertFalse((source / "tree.md").exists())


class CliFailureSeamTests(unittest.TestCase):
    def test_stage_creation_failure_through_cli_returns_one_diagnostic_without_residue(self) -> None:
        from md_tree_gen.cli import _CliDeps, _run
        from md_tree_gen.tree import ArtifactExcluder, iter_tree_lines
        from md_tree_gen.writer import _WriterOps, write_atomic

        class FailingOps(_WriterOps):
            def create_stage(self, destination: Path):
                del destination
                raise OSError("simulated stage creation failure")

        def failing_stage_writer(
            destination: Path,
            producer: Callable[[ArtifactExcluder], Iterable[str]],
        ) -> None:
            write_atomic(destination, producer, ops=FailingOps())

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            target = root / "tree.md"
            stdout, stderr = StringIO(), StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                result = _run(
                    [str(root), "--output", str(target)],
                    deps=_CliDeps(failing_stage_writer, iter_tree_lines),
                )

            self.assertEqual(result, 1)
            self.assertEqual(stdout.getvalue(), "")
            self.assertEqual(
                stderr.getvalue(), f"md-tree-gen: cannot write destination: {target}\n"
            )
            self.assertFalse(target.exists())
            self.assertEqual(list(root.iterdir()), [])

    def test_traversal_failure_during_real_writer_consumption_cleans_stage(self) -> None:
        from md_tree_gen.cli import _CliDeps, _run
        from md_tree_gen.tree import TraversalError
        from md_tree_gen.writer import write_atomic

        def failing_lines(source: Path, depth: int | None, excluder: object):
            del source, depth, excluder
            if False:
                yield ""
            raise TraversalError("simulated traversal failure")

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            target = root / "tree.md"
            stdout, stderr = StringIO(), StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                result = _run(
                    [str(root), "--output", str(target)],
                    deps=_CliDeps(write_atomic, failing_lines),
                )

            self.assertEqual(result, 1)
            self.assertEqual(stdout.getvalue(), "")
            self.assertEqual(stderr.getvalue(), "md-tree-gen: cannot write destination: " + str(target) + "\n")
            self.assertFalse(target.exists())
            self.assertEqual(list(root.iterdir()), [])

    def test_writer_failure_preserves_absent_or_existing_target(self) -> None:
        from md_tree_gen.cli import _CliDeps, _run
        from md_tree_gen.tree import iter_tree_lines
        from md_tree_gen.writer import AtomicWriteError

        def failing_writer(destination: Path, producer: object) -> None:
            del producer
            raise AtomicWriteError(f"injected write failure: {destination}")

        for existing in (False, True):
            with self.subTest(existing=existing), tempfile.TemporaryDirectory() as temporary_directory:
                root = Path(temporary_directory)
                target = root / "tree.md"
                old_bytes = b"previous bytes\x00\xff"
                if existing:
                    target.write_bytes(old_bytes)
                stdout, stderr = StringIO(), StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    result = _run(
                        [str(root), "--output", str(target)],
                        deps=_CliDeps(failing_writer, iter_tree_lines),
                    )

                self.assertEqual(result, 1)
                self.assertEqual(stdout.getvalue(), "")
                self.assertEqual(
                    stderr.getvalue(), f"md-tree-gen: injected write failure: {target}\n"
                )
                if existing:
                    self.assertEqual(target.read_bytes(), old_bytes)
                else:
                    self.assertFalse(target.exists())


class CliPublicEntrypointTests(unittest.TestCase):
    def test_main_keeps_public_signature_and_uses_system_bindings(self) -> None:
        from md_tree_gen.cli import main

        self.assertEqual(list(inspect.signature(main).parameters), ["argv"])
        self.assertEqual(inspect.signature(main).parameters["argv"].default, None)
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            output = root / "tree.md"
            stdout, stderr = StringIO(), StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                result = main([str(root), "--output", str(output)])

            self.assertEqual(result, 0)
            self.assertEqual(stdout.getvalue(), "")
            self.assertEqual(stderr.getvalue(), "")
            self.assertEqual(output.read_text(encoding="utf-8"), f"{root.name}\n")

    def test_module_entrypoint_delegates_to_main(self) -> None:
        with patch("md_tree_gen.cli.main", return_value=7) as main:
            with self.assertRaises(SystemExit) as raised:
                runpy.run_module("md_tree_gen.__main__", run_name="__main__")

        self.assertEqual(raised.exception.code, 7)
        main.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
