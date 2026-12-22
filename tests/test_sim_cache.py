# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The cache the simulator gives a game whose profile has a display server
(mdk/sim.py): `XDG_CACHE_HOME`, kept between the game's sessions when the
run names one (`mdk sim` names `build/sim-cache/<card id>`), and never part
of the card's saves. The game is a stand-in shell script, and so is the
display server: what is under test is the environment and the folders, not
drawing. The real engine's use of the cache is in test_godot.py
(GodotWayland)."""

import os
import unittest
from pathlib import Path
from unittest import mock

from support import PATIENCE, Scratch

from mdk import sim


class Cache(Scratch):
    """The cache of a game that draws through a display server: what a run
    names is kept between the game's sessions, as the profile's proposal keeps
    one, and is never part of the card's saves."""

    # Says the cache it was given and what an earlier session left in it, then leaves something of its own.
    PROBE = ('#!/bin/sh\nprintf "%s\\n" "${XDG_CACHE_HOME:-unset}" > "$TOLD"\n'
             '[ -z "$XDG_CACHE_HOME" ] || { cat "$XDG_CACHE_HOME/compiled" 2>/dev/null >> "$TOLD"; '
             'echo once >> "$XDG_CACHE_HOME/compiled"; }\n')

    class Server:
        def environment(self):
            return {}

        def alive(self):
            return True

        def stop(self):
            return True

    def session(self, profile="linux-arm64-wayland-v0", **launch):
        probe = self.scratch / "probe"
        probe.write_text(self.PROBE)
        told = self.scratch / "told"
        fresh = launch.pop("fresh", False)
        self.said = []
        with mock.patch.object(sim, "SOUND_CARDS", self.scratch / "none"), \
                mock.patch.object(sim.display_server, "start", return_value=self.Server()):
            record = sim.simulate(self.card(), sim.Launch(probe, profile, extra_env={"TOLD": str(told)},
                                                          root=self.scratch, **launch),
                                  sim.StopPolicy(timeout=PATIENCE), log=self.said.append, fresh=fresh)
        self.assertEqual(record["result"], "exited")
        return told.read_text().splitlines()

    def assert_one_of_its_own(self, told, named):
        """The session ran with a cache of its own, gone with it, and said why
        the named one was not used."""
        self.assertEqual(len(told), 1, told)                # nothing an earlier session left
        self.assertTrue(told[0].startswith(str(self.scratch / "mun-")), told)
        self.assertFalse(Path(told[0]).exists())
        said = [line for line in self.said if f"the cache {named} cannot be used" in line]
        self.assertEqual(len(said), 1, self.said)
        self.assertIn("one of its own instead", said[0])
        self.assertIn("left as it was", said[0])

    def test_the_cache_a_run_names_is_kept_between_sessions_and_through_a_fresh_start(self):
        kept = self.scratch / "sim-cache" / "mun.test"
        self.assertEqual(self.session(cache=kept), [str(kept)])
        self.assertEqual(stat_mode(kept), 0o700)
        card = self.card()
        card.directory.mkdir(parents=True)
        (card.directory / "save.json").write_text("{}")
        # --fresh gives up the card's saves; the cache, regenerable and no save, stays.
        self.assertEqual(self.session(cache=kept, fresh=True), [str(kept), "once"])
        self.assertFalse((card.directory / "save.json").exists())
        self.assertEqual((kept / "compiled").read_text(), "once\nonce\n")
        self.assertFalse(kept.is_relative_to(card.root))

    def test_without_one_named_each_session_has_one_of_its_own_gone_with_it(self):
        first = self.session()
        self.assertTrue(first[0].startswith(str(self.scratch / "mun-")), first)
        self.assertFalse(Path(first[0]).exists())
        second = self.session()
        self.assertEqual(len(second), 1)                    # nothing of the first session's
        self.assertNotEqual(second[0], first[0])

    def test_a_profile_with_no_display_server_is_given_none(self):
        # The MUN OS the devkit is pinned to gives a game of that profile no cache.
        kept = self.scratch / "sim-cache" / "mun.test"
        self.assertEqual(self.session("linux-arm64-gl-v0", cache=kept), ["unset"])
        self.assertFalse(kept.exists())

    def test_a_file_where_the_cache_should_be_is_left_and_the_session_has_one_of_its_own(self):
        named = self.scratch / "sim-cache" / "mun.test"
        named.parent.mkdir()
        named.write_text("not a cache")
        self.assert_one_of_its_own(self.session(cache=named), named)
        self.assertEqual(named.read_text(), "not a cache")

    def test_a_file_where_a_folder_above_it_should_be_is_left_too(self):
        above = self.scratch / "sim-cache"
        above.write_text("not a folder")
        named = above / "mun.test"
        self.assert_one_of_its_own(self.session(cache=named), named)
        self.assertEqual(above.read_text(), "not a folder")

    def test_a_folder_this_user_cannot_write_to_is_left_with_what_it_holds(self):
        named = self.scratch / "sim-cache" / "mun.test"
        named.mkdir(parents=True)
        (named / "compiled").write_text("earlier\n")
        real = os.access

        # Said by the system's answer, not by the folder's mode: a superuser may write to any folder.
        def access(path, mode, **options):
            return False if Path(path) == named else real(path, mode, **options)

        with mock.patch.object(sim.os, "access", side_effect=access):
            told = self.session(cache=named)
        self.assert_one_of_its_own(told, named)
        self.assertEqual((named / "compiled").read_text(), "earlier\n")


def stat_mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


if __name__ == "__main__":
    unittest.main()
