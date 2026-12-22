# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The Vulkan sample (samples/hello-vulkan) in a session with a display
server: the beta profile's path, with no engine in it.

What this establishes, in the SDK environment: the sample builds with the
console's options; the simulator gives it a display server of the session's
own; it is given a device that offers Vulkan 1.3 or later and says which;
it shows an image, which the display server's own screenshot confirms pixel
for pixel; it ends cleanly when stopped; and it loads nothing the beta
profile's packages do not bring.

The device here is Mesa's software one. Nothing is said about a console's
GPU, its driver or its speed.

Skipped, with the reason, without the SDK environment."""

import json
import re
import shutil
import subprocess  # nosec B404: runs mdk as a developer would
import sys
import tempfile
import unittest
from pathlib import Path

from godot3 import environment
from pictures import pixel, read_png
from support import ROOT, isolate_git, needs

ACCENT = (227, 154, 99)  # the colour main.c clears to, #E39A63, as it writes it: 227/255, 154/255, 99/255


def mdk(*arguments, timeout=900):
    return subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
        [sys.executable, str(ROOT / "mdk"), *arguments], capture_output=True, text=True, timeout=timeout
    )


@needs(environment())
class VulkanSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A copy: the sample's own folder is its user's (its build, its screenshots).
        cls.project = Path(tempfile.mkdtemp(prefix="vulkan-", dir=str(ROOT / ".local"))) / "hello-vulkan"
        cls.addClassCleanup(shutil.rmtree, cls.project.parent, True)
        shutil.copytree(ROOT / "samples" / "hello-vulkan", cls.project, ignore=shutil.ignore_patterns("build"))
        done = mdk("build", "--project", str(cls.project))
        cls.built = done.stdout + done.stderr
        if done.returncode != 0:
            raise AssertionError(cls.built)

    def setUp(self):
        isolate_git(self)

    def session(self, *options):
        done = mdk("sim", "--project", str(self.project), "--container", "--json", "--timeout", "120", *options)
        try:
            return json.loads(done.stdout), done.stderr
        except ValueError:
            self.fail(f"standard output is not one JSON value:\n{done.stdout}\n{done.stderr}")

    def test_it_builds_with_the_console_s_options_against_the_beta_profile(self):
        self.assertIn("check: passed", self.built)
        self.assertIn("branch protection: yes", self.built)
        self.assertIn("W-PROFILE-BETA", self.built)
        self.assertIn("needs libSDL2-2.0.so.0, libvulkan.so.1, libc.so.6", self.built)

    def test_it_is_given_a_device_of_vulkan_1_3_or_later_and_shows_an_image(self):
        record, log = self.session("--stop-when", "ready", "--screenshot", "build/screen.png")
        said = re.search(r"hello-vulkan: device (.+), (.+), Vulkan (\d+)\.(\d+)\.\d+", log)
        self.assertIsNotNone(said, log)
        self.assertGreaterEqual((int(said.group(3)), int(said.group(4))), (1, 3))
        self.assertIn("hello-vulkan: first present requested", log)
        self.assertEqual(
            record["display"],
            {
                "server": "weston, headless",
                "mode": "1920x1080",
                "lost": False,
                "screenshot": {"file": "/work/build/screen.png", "taken": True},
            },
        )
        # The display server's own picture of the screen: the whole of it is the colour the sample draws.
        width, height, rows = read_png(self.project / "build" / "screen.png")
        self.assertEqual((width, height), (1920, 1080))
        seen = {pixel(rows, x, y) for y in range(0, height, 45) for x in range(0, width, 64)}
        self.assertEqual(seen, {ACCENT})
        # And it was stopped as a console stops a game, while it was drawing.
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertEqual(
            (record["stop"]["requested"], record["stop"]["reason"], record["stop"]["killed"]), (True, "stop", False)
        )
        self.assertIn("asked to stop", log)

    def test_it_leaves_by_itself_after_the_images_it_was_asked_for_at_another_size(self):
        record, log = self.session("--env", "MUN_HELLO_FRAMES=5", "--display", "1280x720")
        self.assertIn("hello-vulkan: 1280x720,", log)
        self.assertIn("hello-vulkan: exit 0 after 5 images", log)
        self.assertEqual((record["result"], record["stop"]["requested"]), ("exited", False))

    def test_stopped_again_and_again_while_drawing_it_ends_cleanly_each_time(self):
        for attempt in range(4):
            with self.subTest(attempt=attempt):
                record, _ = self.session("--stop-when", "ready")
                self.assertEqual(
                    (record["result"], record["exit_code"], record["stop"]["killed"]), ("exited", 0, False)
                )
                self.assertFalse(record["display"]["lost"])

    def test_it_loads_nothing_the_beta_profile_s_packages_do_not_bring(self):
        record, _ = self.session("--env", "MUN_HELLO_FRAMES=3", "--libraries")
        account = record["libraries"]
        self.assertTrue(account["judged"])
        self.assertIn("libvulkan.so.1", account["loaded"])
        self.assertEqual((account["outside_profile"], account["unplaced"]), ([], []))

    def test_a_folder_named_as_the_picture_is_refused_before_the_session(self):
        (self.project / "build" / "shots").mkdir(exist_ok=True)
        done = mdk(
            "sim",
            "--project",
            str(self.project),
            "--container",
            "--json",
            "--timeout",
            "120",
            "--stop-when",
            "ready",
            "--screenshot",
            "build/shots",
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn("E-SIM-SCREENSHOT", done.stderr)
        self.assertNotIn("hello-vulkan:", done.stderr)  # the game was never started
        self.assertEqual(list((self.project / "build" / "shots").iterdir()), [])

    def test_its_display_lost_while_it_draws_ends_the_session_and_is_not_a_success(self):
        done = mdk("sim", "--project", str(self.project), "--container", "--json", "--timeout", "120", "--lose-display")
        record = json.loads(done.stdout)
        self.assertTrue(record["display"]["lost"])
        self.assertIn(done.returncode, (3, 4))  # the game's own end without a display is its own; never 0
        self.assertEqual(done.returncode, 3 if record["result"] != "exited" or record["stop"].get("killed") else 4)

    def test_no_disk_is_made_for_it_yet(self):
        done = mdk("pack", "--project", str(self.project), timeout=300)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("E-PROFILE-BETA", done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
