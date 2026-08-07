"""Portable support utilities for installed-command tests."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sysconfig
from typing import Sequence


def installed_script_path(script_name: str) -> Path:
    """Return an installed script path using the active interpreter's scheme."""
    scripts_dir = sysconfig.get_path("scripts")
    suffix = sysconfig.get_config_var("EXE") or ""
    return Path(scripts_dir) / f"{script_name}{suffix}"


def run_installed_script(
    script_name: str, arguments: Sequence[str], *, cwd: Path | str
) -> subprocess.CompletedProcess[str]:
    """Run an installed command with platform-neutral subprocess options."""
    return subprocess.run(
        [str(installed_script_path(script_name)), *arguments],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
