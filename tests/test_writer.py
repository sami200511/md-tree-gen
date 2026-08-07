"""Tests for atomic artifact publication."""

from __future__ import annotations

from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch


class AtomicWriterSuccessTests(unittest.TestCase):
    def test_real_filesystem_replaces_target_with_utf8_lf_content_and_removes_stage(self) -> None:
        from md_tree_gen.writer import _WriterOps, write_atomic

        class RecordingOps(_WriterOps):
            def __init__(self) -> None:
                self.stage: Path | None = None

            def create_stage(self, destination: Path):
                stage, stream = super().create_stage(destination)
                self.stage = stage
                assert stage.parent == destination.parent
                return stage, stream

        with tempfile.TemporaryDirectory() as temporary_directory:
            destination = Path(temporary_directory) / "tree.md"
            destination.write_bytes(b"old target\n")
            ops = RecordingOps()

            write_atomic(destination, lambda _excluder: iter(["root\n", "└── child\n"]), ops=ops)

            self.assertEqual(destination.read_bytes(), "root\n└── child\n".encode("utf-8"))
            self.assertIsNotNone(ops.stage)
            assert ops.stage is not None
            self.assertFalse(ops.stage.exists())

    def test_orders_writes_then_finalize_then_replace_exactly_once(self) -> None:
        from md_tree_gen.writer import _WriterOps, write_atomic

        events: list[object] = []

        class Stream:
            def write(self, line: str) -> int:
                events.append(("write", line))
                return len(line)

            def flush(self) -> None:
                events.append("flush")

            def fileno(self) -> int:
                events.append("fileno")
                return 42

            def close(self) -> None:
                events.append("close")

        class Ops(_WriterOps):
            def create_stage(self, destination: Path):
                events.append("create")
                return destination.parent / ".concrete-stage", Stream()

            def fsync(self, descriptor: int) -> None:
                events.append(("fsync", descriptor))

            def replace(self, stage: Path, destination: Path) -> None:
                events.append(("replace", stage, destination))

        with tempfile.TemporaryDirectory() as temporary_directory:
            destination = Path(temporary_directory) / "tree.md"
            write_atomic(destination, lambda _excluder: ["one\n", "two\n"], ops=Ops())

        self.assertEqual(
            events,
            [
                "create", ("write", "one\n"), ("write", "two\n"), "flush", "fileno",
                ("fsync", 42), "close", ("replace", Path(temporary_directory) / ".concrete-stage", Path(temporary_directory) / "tree.md"),
            ],
        )


class AtomicWriterFailureTests(unittest.TestCase):
    def test_create_stage_failure_is_mapped_and_does_not_publish_or_leave_target(self) -> None:
        from md_tree_gen.writer import AtomicWriteError, _WriterOps, write_atomic

        class Ops(_WriterOps):
            def __init__(self) -> None:
                self.calls: list[str] = []

            def create_stage(self, destination: Path):
                self.calls.append("create")
                raise OSError("mkstemp failed")

            def replace(self, stage: Path, destination: Path) -> None:
                self.calls.append("replace")

        with tempfile.TemporaryDirectory() as temporary_directory:
            destination = Path(temporary_directory) / "tree.md"
            ops = Ops()
            producer_called = False

            def produce(_excluder):
                nonlocal producer_called
                producer_called = True
                return ["new\n"]

            with self.assertRaises(AtomicWriteError):
                write_atomic(destination, produce, ops=ops)
            self.assertFalse(destination.exists())
            self.assertEqual(list(Path(temporary_directory).iterdir()), [])
            self.assertFalse(producer_called)
        self.assertEqual(ops.calls, ["create"])

    def test_fdopen_failure_after_mkstemp_cleans_internal_stage_and_maps_error(self) -> None:
        from md_tree_gen.writer import AtomicWriteError, write_atomic

        with tempfile.TemporaryDirectory() as temporary_directory:
            destination = Path(temporary_directory) / "tree.md"
            with patch("md_tree_gen.writer.os.fdopen", side_effect=OSError("fdopen failed")):
                with self.assertRaises(AtomicWriteError):
                    write_atomic(destination, lambda _excluder: ["new\n"])

            self.assertFalse(destination.exists())
            self.assertEqual(list(Path(temporary_directory).iterdir()), [])

    def test_prepublication_failures_clean_exact_stage_preserve_old_target_and_skip_replace(self) -> None:
        from md_tree_gen.writer import AtomicWriteError, _WriterOps, write_atomic

        for failure in ("producer", "write", "flush", "fsync", "close"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as temporary_directory:
                destination = Path(temporary_directory) / "tree.md"
                destination.write_bytes(b"old bytes")
                stage = Path(temporary_directory) / ".exact-stage"
                stage.write_bytes(b"partial")
                events: list[object] = []

                class Stream:
                    def write(self, line: str) -> int:
                        events.append("write")
                        if failure == "write":
                            raise OSError("write failed")
                        return len(line)

                    def flush(self) -> None:
                        events.append("flush")
                        if failure == "flush":
                            raise OSError("flush failed")

                    def fileno(self) -> int:
                        events.append("fileno")
                        return 12

                    def close(self) -> None:
                        events.append("close")
                        if failure == "close":
                            raise OSError("close failed")

                class Ops(_WriterOps):
                    def create_stage(self, ignored: Path):
                        return stage, Stream()

                    def fsync(self, descriptor: int) -> None:
                        events.append("fsync")
                        if failure == "fsync":
                            raise OSError("fsync failed")

                    def replace(self, stage_path: Path, ignored: Path) -> None:
                        events.append("replace")

                    def unlink(self, stage_path: Path) -> None:
                        events.append(("unlink", stage_path))
                        stage_path.unlink()

                producer = (lambda _excluder: (_ for _ in ()).throw(RuntimeError("producer failed"))) if failure == "producer" else (lambda _excluder: ["new\n"])
                with self.assertRaises(AtomicWriteError):
                    write_atomic(destination, producer, ops=Ops())

                self.assertEqual(destination.read_bytes(), b"old bytes")
                self.assertFalse(stage.exists())
                self.assertNotIn("replace", events)
                self.assertEqual(events.count(("unlink", stage)), 1)

    def test_replace_failure_cleans_exact_stage_and_preserves_old_target(self) -> None:
        from md_tree_gen.writer import AtomicWriteError, _WriterOps, write_atomic

        with tempfile.TemporaryDirectory() as temporary_directory:
            destination = Path(temporary_directory) / "tree.md"
            destination.write_bytes(b"old bytes")
            stage = Path(temporary_directory) / ".exact-stage"
            stage.write_bytes(b"new bytes")
            calls: list[object] = []

            class Stream:
                def write(self, line: str) -> int: return len(line)
                def flush(self) -> None: pass
                def fileno(self) -> int: return 12
                def close(self) -> None: pass

            class Ops(_WriterOps):
                def create_stage(self, ignored: Path): return stage, Stream()
                def fsync(self, descriptor: int) -> None: pass
                def replace(self, stage_path: Path, ignored: Path) -> None:
                    calls.append(("replace", stage_path))
                    raise OSError("replace failed")
                def unlink(self, stage_path: Path) -> None:
                    calls.append(("unlink", stage_path))
                    stage_path.unlink()

            with self.assertRaises(AtomicWriteError):
                write_atomic(destination, lambda _excluder: ["new\n"], ops=Ops())
            self.assertEqual(destination.read_bytes(), b"old bytes")
            self.assertFalse(stage.exists())
            self.assertEqual(calls, [("replace", stage), ("unlink", stage)])

    def test_invalid_destination_parent_and_directory_destination_raise_atomic_write_error(self) -> None:
        from md_tree_gen.writer import AtomicWriteError, write_atomic

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            with self.assertRaises(AtomicWriteError):
                write_atomic(root / "missing" / "tree.md", lambda _excluder: [])
            with self.assertRaises(AtomicWriteError):
                write_atomic(root, lambda _excluder: [])


class WriterTraversalIntegrationTests(unittest.TestCase):
    def test_live_destination_and_concrete_stage_are_excluded_before_tree_production(self) -> None:
        from md_tree_gen.tree import iter_tree_lines
        from md_tree_gen.writer import _WriterOps, write_atomic

        with tempfile.TemporaryDirectory() as temporary_directory:
            source = Path(temporary_directory)
            destination = source / "tree.md"
            stage = source / ".known-live-stage"
            destination.write_text("old artifact", encoding="utf-8")
            stage.write_text("stage", encoding="utf-8")
            (source / "tree.md.bak").write_text("lookalike", encoding="utf-8")
            (source / "neighbor.txt").write_text("neighbor", encoding="utf-8")
            received = []
            state = {"created": False, "replaced": None}

            class Ops(_WriterOps):
                def create_stage(self, ignored: Path):
                    state["created"] = True
                    return stage, stage.open("w", encoding="utf-8", newline="\n")

                def replace(self, stage_path: Path, target: Path) -> None:
                    state["replaced"] = stage_path
                    os.replace(stage_path, target)

            def produce(excluder):
                self.assertTrue(state["created"])
                received.append(excluder)
                return iter_tree_lines(source, None, excluder)

            write_atomic(destination, produce, ops=Ops())

            self.assertEqual(len(received), 1)
            self.assertTrue(received[0].excludes(destination))
            self.assertTrue(received[0].excludes(stage))
            output = destination.read_text(encoding="utf-8")
            self.assertNotIn("tree.md\n", output)
            self.assertNotIn(".known-live-stage", output)
            self.assertIn("tree.md.bak", output)
            self.assertIn("neighbor.txt", output)
            self.assertEqual(state["replaced"], stage)


if __name__ == "__main__":
    unittest.main()
