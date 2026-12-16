"""Checks that need a real Windows desktop: the Projects page, the import dialog, the self-test.

Each runs in its own process with the user-profile folder pointed at a temporary directory, so
nothing is read from or written to the real Documents folder. Skipped when ``CI`` is set.
"""
import json
import os
import subprocess
import sys

import pytest

from conftest import ROOT, desktop

pytestmark = [pytest.mark.desktop, desktop]


def _run(args, home):
    env = dict(os.environ, USERPROFILE=str(home), HOME=str(home), PYTHONPATH=ROOT)
    for name in ("ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY", "OneDrive", "OneDriveConsumer",
                 "OneDriveCommercial"):
        env.pop(name, None)
    return subprocess.run([sys.executable, *args], cwd=str(home), env=env, capture_output=True, text=True,
                          timeout=300)


def test_projects_page_and_import_dialog(tmp_path):
    """Drives the real widgets with synthetic mouse events; see projects_ui_checks.py."""
    done = _run([os.path.join(ROOT, "tests", "projects_ui_checks.py"), str(tmp_path)], tmp_path)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    assert " UI checks passed" in done.stdout


def test_selftest_imports_everything(tmp_path):
    out = tmp_path / "selftest.json"
    done = _run([os.path.join(ROOT, "app.py"), "--selftest", str(out)], tmp_path)
    report = json.loads(out.read_text(encoding="utf-8"))
    failed = {name: m.get("error") for name, m in report["modules"].items() if not m["ok"]}
    assert not failed and report["ok"] and done.returncode == 0, failed
    settings = tmp_path / "Documents" / "Gist Flow" / "Settings"
    assert not settings.exists() or not any(settings.iterdir())      # the self-test saves no settings
