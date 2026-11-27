"""An Archipelago server already on this computer, before hosting a seed here.

Windows lets a server bind 127.0.0.1:38281 beside one on 0.0.0.0:38281 (the
Host of Archipelago's launcher): the client then plays in our room, the
tracker and the other players in the other one. A server that answers on
this computer's own addresses is asked about first.
"""
from __future__ import annotations

import socket

PORT = 38281
ADDRESS = f"localhost:{PORT}"


def answering(port: int = PORT, timeout: float = 0.1) -> bool:
    """Whether a server answers on this computer at `port` (IPv4 or IPv6). A
    server here accepts at once; Windows retries a refused connection for a
    second or more, hence the short timeout."""
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def already_hosted(port: int = PORT) -> str:
    return (f"An Archipelago server already runs on this computer (port {port}): the seed's room is "
            f"probably there. Choose \"Join a room\" with {ADDRESS}, or close that server first.")
