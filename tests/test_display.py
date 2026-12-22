# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The session's display server as the simulator starts and stops it
(mdk/display.py), with a small program standing in for the compositor: one
that makes its socket and waits, and one that says why it cannot and ends.
The real compositor, with a game drawing on it, is in the engines' and the
Vulkan sample's tests."""

import os
import sys
import unittest
from unittest import mock

from support import Scratch

from mdk import display
from mdk.errors import MdkError

SERVES = """#!{python}
import os, signal, socket, sys
open(os.path.join(os.environ["XDG_RUNTIME_DIR"], "arguments"), "w").write(" ".join(sys.argv[1:]))
listening = socket.socket(socket.AF_UNIX)
listening.bind(os.path.join(os.environ["XDG_RUNTIME_DIR"], "{socket}"))
listening.listen(1)
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
while True:
    signal.pause()
"""
FAILS = """#!{python}
import sys
print("fatal: no backend for this stand-in")
sys.exit(1)
"""


class Display(Scratch):
    def standing_in(self, program: str):
        path = self.scratch / "weston"
        path.write_text(program.format(python=sys.executable, socket=display.SOCKET))
        path.chmod(0o755)
        return mock.patch.object(display.shutil, "which", lambda name: str(path))

    def test_it_is_started_on_a_socket_of_the_session_s_own_and_stopped(self):
        with self.standing_in(SERVES):
            server = display.start(self.scratch / "runtime", "1280x720")
        self.addCleanup(server.stop)
        self.assertTrue(server.alive())
        self.assertEqual(
            server.environment(), {"XDG_RUNTIME_DIR": str(self.scratch / "runtime"), "WAYLAND_DISPLAY": display.SOCKET}
        )
        self.assertEqual(os.stat(self.scratch / "runtime").st_mode & 0o777, 0o700)  # the session's alone
        self.assertTrue((self.scratch / "runtime" / display.SOCKET).is_socket())
        asked = (self.scratch / "runtime" / "arguments").read_text().split()
        self.assertIn("--width=1280", asked)
        self.assertIn("--height=720", asked)
        self.assertIn("--backend=headless", asked)
        server.stop()
        self.assertFalse(server.alive())
        server.stop()  # twice is harmless

    def test_one_that_does_not_come_up_is_said_with_its_own_words_and_no_game_starts(self):
        with self.standing_in(FAILS), self.assertRaises(MdkError) as failed:
            display.start(self.scratch / "runtime", "1920x1080")
        self.assertEqual(failed.exception.code, "E-SIM-DISPLAY")
        self.assertIn("no backend for this stand-in", failed.exception.detail)

    def test_where_there_is_none_the_remedy_is_the_environment(self):
        with mock.patch.object(display.shutil, "which", lambda name: None), self.assertRaises(MdkError) as failed:
            display.start(self.scratch / "runtime", "1920x1080")
        self.assertEqual(failed.exception.code, "E-SIM-DISPLAY")
        self.assertIn("--container", failed.exception.remedy)
        self.assertFalse((self.scratch / "runtime").exists())

    def test_a_mode_that_is_not_a_size_is_refused_before_anything_starts(self):
        with self.standing_in(SERVES), self.assertRaises(MdkError) as failed:
            display.start(self.scratch / "runtime", "big")
        self.assertEqual(failed.exception.code, "E-ARGUMENT")
        self.assertFalse((self.scratch / "runtime").exists())


if __name__ == "__main__":
    unittest.main()
