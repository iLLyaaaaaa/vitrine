"""Single instance: a named mutex plus a QLocalServer.

The first Vitrine owns both. A second start connects to the server, passes
its command ("settings" opens the settings window, "quit" ends the first
one) and exits. The mutex covers the moment before the server listens.

VITRINE_INSTANCE renames both, so tests can run beside a real Vitrine.
"""
from __future__ import annotations

import getpass
import logging
import os
import re

import win32api
import win32event
import winerror
from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

log = logging.getLogger(__name__)

COMMANDS = ("settings", "quit")


def instance_name() -> str:
    name = os.environ.get("VITRINE_INSTANCE") or "Vitrine"
    user = re.sub(r"[^A-Za-z0-9_.-]", "_", getpass.getuser())
    return f"{name}-{user}"


def send(command: str, name: str | None = None, timeout_ms: int = 800) -> bool:
    """Hand `command` to a running instance. False if none answers."""
    sock = QLocalSocket()
    sock.connectToServer(name or instance_name())
    if not sock.waitForConnected(timeout_ms):
        return False
    sock.write(command.encode("ascii") + b"\n")
    sock.flush()
    sock.waitForBytesWritten(timeout_ms)
    sock.disconnectFromServer()
    return True


class SingleInstance(QObject):
    command = Signal(str)

    def __init__(self, name: str | None = None) -> None:
        super().__init__()
        self.name = name or instance_name()
        self._mutex = None
        self.server: QLocalServer | None = None

    def acquire(self) -> bool:
        """True if we are the first instance (and now listen for commands)."""
        handle = win32event.CreateMutex(None, False, "Local\\" + self.name)
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            win32api.CloseHandle(handle)
            return False
        self._mutex = handle
        QLocalServer.removeServer(self.name)    # a stale pipe from a crashed run
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not self.server.listen(self.name):
            log.warning("single-instance server failed: %s", self.server.errorString())
        self.server.newConnection.connect(self._accept)
        return True

    def _accept(self) -> None:
        while self.server is not None and self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            sock.readyRead.connect(lambda s=sock: self._read(s))
            sock.disconnected.connect(sock.deleteLater)
            if sock.bytesAvailable():
                self._read(sock)

    def _read(self, sock: QLocalSocket) -> None:
        while sock.canReadLine():
            cmd = bytes(sock.readLine()).decode("ascii", "replace").strip()
            if cmd in COMMANDS:
                log.info("command from a second start: %s", cmd)
                self.command.emit(cmd)

    def release(self) -> None:
        if self.server is not None:
            self.server.close()
            self.server = None
        if self._mutex is not None:
            win32api.CloseHandle(self._mutex)
            self._mutex = None
