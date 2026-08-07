"""Tests for portable installed-command test support."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch


class InstalledScriptPathTests(unittest.TestCase):
    def test_uses_sysconfig_script_directory_and_executable_suffix(self) -> None:
        from tests.helpers import installed_script_path

        with (
            patch("tests.helpers.sysconfig.get_path", return_value="C:/venv/Scripts") as get_path,
            patch("tests.helpers.sysconfig.get_config_var", return_value=".exe") as get_config_var,
        ):
            path = installed_script_path("md-tree-gen")

        self.assertEqual(path, Path("C:/venv/Scripts") / "md-tree-gen.exe")
        get_path.assert_called_once_with("scripts")
        get_config_var.assert_called_once_with("EXE")


class RunInstalledScriptTests(unittest.TestCase):
    def test_runs_resolved_script_with_portable_subprocess_options(self) -> None:
        from tests.helpers import run_installed_script

        working_directory = Path("C:/work/tree")
        with (
            patch("tests.helpers.installed_script_path", return_value=Path("C:/venv/Scripts/md-tree-gen.exe")),
            patch("tests.helpers.subprocess.run") as run,
        ):
            result = run_installed_script(
                "md-tree-gen", ["source", "--depth", "2"], cwd=working_directory
            )

        self.assertIs(result, run.return_value)
        run.assert_called_once_with(
            ["C:/venv/Scripts/md-tree-gen.exe", "source", "--depth", "2"],
            cwd=working_directory,
            capture_output=True,
            text=True,
            check=False,
        )
