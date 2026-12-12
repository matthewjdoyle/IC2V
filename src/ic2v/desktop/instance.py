"""
Single-instance handoff: a second launch forwards its folders to the running window.

Explorer's Send to, the Start menu, and the login item all start a new process.
When IC2V is already running (often hidden in the tray), the new process sends
its folder paths over a per-user local socket and exits instead of opening a
second window and tray icon.

Author: M J Doyle
"""

from __future__ import annotations

import getpass
import hashlib
import json
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket


CONNECT_TIMEOUT_MS = 500
MAX_MESSAGE_BYTES = 1 << 20


def server_name(key: str = "") -> str:
    """A local socket name unique to this user (and optional key, used by tests)."""
    try:
        user = getpass.getuser()
    except Exception:
        user = ""
    digest = hashlib.sha256(f"{user}|{Path.home()}|{key}".encode("utf-8")).hexdigest()
    return f"ic2v-{digest[:24]}"


def encode_message(paths: list[str], show: bool) -> bytes:
    return json.dumps({"paths": paths, "show": show}).encode("utf-8") + b"\n"


def decode_message(data: bytes) -> tuple[list[str], bool] | None:
    """Parse a handoff message, or return None if it is malformed."""
    try:
        message = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(message, dict):
        return None
    paths = message.get("paths", [])
    if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
        return None
    return paths, bool(message.get("show", True))


class SingleInstance(QObject):
    """Either forward a launch to the running instance, or become that instance."""

    # Folder paths from another launch, and whether that launch should show the window.
    paths_received = Signal(list, bool)

    def __init__(self, key: str = "", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.name = server_name(key)
        self._server: QLocalServer | None = None
        self._buffers: dict[QLocalSocket, bytearray] = {}

    def send_to_running(self, paths: list[str], show: bool = True) -> bool:
        """Hand paths to an already-running instance. Returns False if none is running."""
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if not socket.waitForConnected(CONNECT_TIMEOUT_MS):
            return False
        # The launch was started by the user, so let the running window take focus.
        from .system import allow_foreground_handoff
        allow_foreground_handoff()
        absolute = [str(Path(path).absolute()) for path in paths]
        socket.write(encode_message(absolute, show))
        delivered = socket.waitForBytesWritten(CONNECT_TIMEOUT_MS * 4)
        socket.disconnectFromServer()
        if socket.state() != QLocalSocket.LocalSocketState.UnconnectedState:
            socket.waitForDisconnected(CONNECT_TIMEOUT_MS)
        return delivered

    def listen(self) -> bool:
        """Start accepting launches from later processes."""
        server = QLocalServer(self)
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not server.listen(self.name):
            # A socket file left by a crashed instance (Unix) blocks listening; nobody
            # answered on it above, so it is stale.
            QLocalServer.removeServer(self.name)
            if not server.listen(self.name):
                return False
        server.newConnection.connect(self._accept)
        self._server = server
        return True

    def close(self) -> None:
        for socket in list(self._buffers):
            self._release(socket)
            socket.abort()
        self._buffers.clear()
        if self._server is not None:
            self._server.newConnection.disconnect(self._accept)
            self._server.close()
            self._server.deleteLater()
            self._server = None

    def _accept(self) -> None:
        while self._server is not None and self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            self._buffers[socket] = bytearray()
            socket.readyRead.connect(self._on_ready_read)
            socket.disconnected.connect(self._on_disconnected)
            self._read(socket)

    def _on_ready_read(self) -> None:
        self._read(self.sender())

    def _on_disconnected(self) -> None:
        self._finish(self.sender())

    def _release(self, socket: QLocalSocket) -> None:
        """Stop listening to a client socket and let Qt delete it."""
        socket.readyRead.disconnect(self._on_ready_read)
        socket.disconnected.disconnect(self._on_disconnected)
        socket.deleteLater()

    def _read(self, socket: QLocalSocket) -> None:
        buffer = self._buffers.get(socket)
        if buffer is None:
            return
        buffer += bytes(socket.readAll())
        if b"\n" in buffer or len(buffer) > MAX_MESSAGE_BYTES:
            self._finish(socket)

    def _finish(self, socket: QLocalSocket) -> None:
        buffer = self._buffers.pop(socket, None)
        if buffer is None:
            return
        buffer += bytes(socket.readAll())
        self._release(socket)
        decoded = decode_message(bytes(buffer).split(b"\n", 1)[0])
        if decoded is not None:
            self.paths_received.emit(*decoded)
