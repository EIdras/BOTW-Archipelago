"""An Archipelago server already on this computer (tools/local_server.py)."""
from __future__ import annotations

import socket
import unittest

from tools import local_server


class LocalServerTests(unittest.TestCase):
    def test_a_server_on_every_interface_answers_here(self):
        # Archipelago's Host listens on 0.0.0.0: Windows would still let ours bind
        # 127.0.0.1 on its port (SO_EXCLUSIVEADDRUSE on ours does not stop it either).
        other = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        other.bind(("0.0.0.0", 0))
        port = other.getsockname()[1]
        try:
            self.assertFalse(local_server.answering(port))      # bound, not listening yet
            other.listen()
            self.assertTrue(local_server.answering(port))
        finally:
            other.close()
        self.assertFalse(local_server.answering(port))

    def test_the_refusal_says_where_to_go(self):
        self.assertIn('"Join a room" with localhost:38281', local_server.already_hosted())


if __name__ == "__main__":
    unittest.main()
