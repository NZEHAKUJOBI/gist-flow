"""Shared set-up: put the source folder on the import path and keep every test offline."""
import os
import socket
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

KEY_VARIABLES = ("ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY")
for _name in KEY_VARIABLES:                 # a developer's real key must never reach a test
    os.environ.pop(_name, None)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Fail any test that tries to open a network connection or that could see a real API key."""
    for name in KEY_VARIABLES:
        monkeypatch.delenv(name, raising=False)

    def refuse(*_args, **_kwargs):
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)


desktop = pytest.mark.skipif(bool(os.environ.get("CI")) or sys.platform != "win32",
                             reason="needs a Windows desktop session")
