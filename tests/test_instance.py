"""
Tests for forwarding a second launch's folders to the running desktop window.

Author: M J Doyle
"""

import os
from pathlib import Path
import subprocess
import sys
import uuid

import pytest


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from ic2v.desktop.instance import SingleInstance, decode_message, encode_message, server_name


SRC = Path(__file__).resolve().parents[1] / "src"


LAUNCHER = """
import sys
from PySide6.QtCore import QCoreApplication
from ic2v.desktop.instance import SingleInstance
app = QCoreApplication([])
key, show, paths = sys.argv[1], sys.argv[2] == "1", sys.argv[3:]
sys.exit(0 if SingleInstance(key).send_to_running(paths, show) else 3)
"""


def launch(key, paths, cwd, show=True):
    """Start a second IC2V process that hands its folders to the running one."""
    env = dict(os.environ, PYTHONPATH=str(SRC))
    return subprocess.Popen(
        [sys.executable, "-c", LAUNCHER, key, "1" if show else "0", *paths], cwd=cwd, env=env)


@pytest.fixture
def key():
    return f"test-{uuid.uuid4().hex}"


def test_names_are_stable_per_key_and_safe_for_sockets(key):
    assert server_name(key) == server_name(key)
    assert server_name(key) != server_name(key + "x")
    assert server_name(key).replace("-", "").isalnum()


def test_messages_round_trip_and_reject_garbage():
    assert decode_message(encode_message(["C:/a b", "/c"], False).strip()) == (["C:/a b", "/c"], False)
    assert decode_message(b"not json") is None
    assert decode_message(b"[1, 2]") is None
    assert decode_message(b'{"paths": [1]}') is None
    assert decode_message(b"\xff") is None


def test_no_running_instance_means_this_launch_starts_the_app(qapp, key):
    assert not SingleInstance(key).send_to_running(["anything"])


def test_second_launch_forwards_absolute_paths_to_the_first(qtbot, key, tmp_path):
    first = SingleInstance(key)
    assert first.listen()
    try:
        # Relative paths are resolved against the launching process's directory.
        with qtbot.waitSignal(first.paths_received, timeout=20000) as blocker:
            process = launch(key, ["frames"], tmp_path, show=False)
        assert blocker.args == [[str(tmp_path / "frames")], False]
        assert process.wait(10) == 0

        # A launch with no folders (Start menu) still reaches the window, to show it.
        with qtbot.waitSignal(first.paths_received, timeout=20000) as blocker:
            process = launch(key, [], tmp_path)
        assert blocker.args == [[], True]
        assert process.wait(10) == 0
    finally:
        first.close()

    assert not SingleInstance(key).send_to_running(["frames"])
