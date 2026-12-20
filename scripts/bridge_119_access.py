"""Proposed SSH forced command for P3.1. No listener, shell or target arguments."""

from __future__ import annotations

import os
import pwd
import select
import signal
import socket
import stat
import sys
from pathlib import Path

COMMAND = "npcink-119-p31-preview"
ENTRY = Path("npcink/p31/src/.runtime/119-p31/entry")


def checked_socket() -> Path:
    account = pwd.getpwuid(os.getuid())
    if (
        account.pw_name != "dxy"
        or os.geteuid() != account.pw_uid
        or os.environ.get("SSH_ORIGINAL_COMMAND") != COMMAND
        or os.environ.get("SSH_TTY")
        or len(sys.argv) != 1
    ):
        raise PermissionError
    home = Path(account.pw_dir)
    entry = home / ENTRY
    directory = home
    for component in (".", *ENTRY.parts):
        directory = directory / component
        info = directory.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != account.pw_uid
            or info.st_mode & 0o022
            or (directory == entry and stat.S_IMODE(info.st_mode) != 0o700)
        ):
            raise PermissionError
    target = entry / "preview.sock"
    info = target.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != account.pw_uid:
        raise PermissionError
    return target


def relay(target: Path) -> None:
    """One stdio stream, one Unix socket; never reconnect or replay in flight."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as upstream:
        upstream.settimeout(3)
        upstream.connect(str(target))
        upstream.settimeout(20)
        sources = [0, upstream.fileno()]
        while True:
            ready, _, _ = select.select(sources, [], [], 20)
            if not ready:
                raise TimeoutError
            if upstream.fileno() in ready:
                data = memoryview(upstream.recv(16384))
                if not data:
                    return
                while data:
                    data = data[os.write(1, data) :]
            if 0 in ready:
                chunk = os.read(0, 16384)
                if not chunk:
                    sources.remove(0)
                    upstream.shutdown(socket.SHUT_WR)
                else:
                    upstream.sendall(chunk)


if __name__ == "__main__":
    signal.alarm(90)
    try:
        relay(checked_socket())
    except OSError:
        sys.exit(1)
