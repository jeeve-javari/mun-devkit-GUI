# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""What a game loaded while it ran (mdk/loaded.py): reading the loader's
report, and placing each library among the packages a profile promises. The
package database is stood in for here; the whole of it, in the SDK
environment, is in the samples' tests."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import ROOT

from mdk import loaded

# Each line: a package, a tab, what it needs. libplain needs one of two
# alternatives, and this stand-in for the SDK environment has both installed.
DATABASE = (
    "libc6\tlibgcc-s1, \n"
    "libgcc-s1\tgcc-14-base (= 14.2.0-19), libc6 (>= 2.35), \n"
    "gcc-14-base\t, \n"
    "libsdl2-2.0-0\tlibc6 (>= 2.38), libfirst | libsecond, libwayland-client0:any, \n"
    "libfirst\tlibc6, \n"
    "libsecond\tlibc6, \n"
    "libwayland-client0\tlibc6, libffi8, \n"
    "libffi8\tlibc6, \n"
    "libgles2\tlibglvnd0, \n"
    "libglvnd0\tlibc6, \n"
)
LIB = "/usr/lib/aarch64-linux-gnu/"
OWNERS = {
    LIB + "libc.so.6": f"libc6:arm64: {LIB}libc.so.6\n",
    "/usr/lib/ld-linux-aarch64.so.1": "diversion by libc6 from: /lib/ld-linux-aarch64.so.1\n"
    "libc6:arm64: /usr/lib/ld-linux-aarch64.so.1\n",
    LIB + "libffi.so.8": f"libffi8:arm64: {LIB}libffi.so.8\n",
    LIB + "libGLESv2.so.2": f"libgles2:arm64: {LIB}libGLESv2.so.2\n",
    LIB + "libsecond.so.1": f"libsecond:arm64: {LIB}libsecond.so.1\n",
}
PROFILE = {"base_packages": ["libc6", "libgcc-s1"], "libraries": {"libSDL2-2.0.so.0": "libsdl2-2.0-0"}, "packages": []}


def database(*arguments):
    if arguments[0] == "dpkg-query":
        return DATABASE
    return OWNERS.get(arguments[2], "")


class Loaded(unittest.TestCase):
    def test_the_loader_s_report_is_read_from_every_process_once_each_in_order(self):
        with tempfile.TemporaryDirectory() as scratch:
            where = Path(scratch)
            self.assertEqual(loaded.environment(where), {"LD_DEBUG": "libs", "LD_DEBUG_OUTPUT": str(where / "loader")})
            (where / "loader.100").write_text(
                "       100:\tfind library=libc.so.6 [0]; searching\n"
                "       100:\tcalling init: /lib/aarch64-linux-gnu/libc.so.6\n"
                "       100:\tcalling init: /game/My Game/libextra.so\n"
                "       100:\tcalling fini:  [0]\n"
            )
            (where / "loader.101").write_bytes(
                b"       101:\tcalling init: /lib/aarch64-linux-gnu/libc.so.6\n\xff\n"
                b"       101:\tcalling init: /lib/ld-linux-aarch64.so.1\n"
            )
            self.assertEqual(
                loaded.read(where),
                ["/lib/aarch64-linux-gnu/libc.so.6", "/game/My Game/libextra.so", "/lib/ld-linux-aarch64.so.1"],
            )

    def test_a_relative_library_name_cannot_establish_package_ownership(self):
        # A suffix search could find the system library instead of a game's copy.
        relative = "aarch64-linux-gnu/libc.so.6"
        with mock.patch.object(loaded, "_query", side_effect=database) as query:
            self.assertIsNone(loaded.package_of(relative))
            query.assert_not_called()
            self.assertEqual(loaded.package_of(LIB + "libc.so.6"), "libc6")
            account = loaded.judge([relative], PROFILE)
        self.assertEqual(account["unplaced"], ["libc.so.6"])
        self.assertIn("W-LIB-UNPLACED", "\n".join(loaded.describe(account, "p")))

    def test_each_library_is_placed_among_what_the_profile_s_packages_bring(self):
        paths = [
            "/lib/aarch64-linux-gnu/libc.so.6",
            "/lib/ld-linux-aarch64.so.1",
            "/lib/aarch64-linux-gnu/libffi.so.8",  # of a package SDL needs
            "/lib/aarch64-linux-gnu/libGLESv2.so.2",  # installed, and needed by none of them
            "/lib/aarch64-linux-gnu/libsecond.so.1",  # the second alternative of a requirement
            "/game/My Game/libextra.so",  # of no package
        ]
        with mock.patch.object(loaded, "_query", database):
            account = loaded.judge(paths, PROFILE)
        self.assertTrue(account["judged"])
        self.assertEqual(account["loaded"], [Path(path).name for path in paths])
        self.assertEqual(
            account["outside_profile"],
            [
                {"library": "libGLESv2.so.2", "package": "libgles2"},
                {"library": "libsecond.so.1", "package": "libsecond"},
            ],
        )
        self.assertEqual(account["unplaced"], ["libextra.so"])
        said = "\n".join(loaded.describe(account, "p"))
        self.assertIn("W-LIB-LOADED libGLESv2.so.2 (package libgles2)", said)
        self.assertIn("W-LIB-UNPLACED libextra.so", said)
        self.assertNotIn("all of them", said)

    def test_of_two_alternatives_only_the_first_is_followed(self):
        # SDL's needs in DATABASE above: the first choice of each requirement, and theirs.
        with mock.patch.object(loaded, "_query", database):
            self.assertEqual(
                sorted(loaded.promised_packages(["libsdl2-2.0-0"])),
                ["gcc-14-base", "libc6", "libffi8", "libfirst", "libgcc-s1", "libsdl2-2.0-0", "libwayland-client0"],
            )

    def test_every_profile_record_can_be_judged_against(self):
        for path in sorted((ROOT / "contracts" / "profiles").glob("*.json")):
            with self.subTest(profile=path.stem), mock.patch.object(loaded, "_query", database):
                account = loaded.judge([LIB + "libc.so.6"], json.loads(path.read_text(encoding="utf-8")))
                self.assertEqual(
                    account, {"loaded": ["libc.so.6"], "judged": True, "outside_profile": [], "unplaced": []}
                )

    def test_a_session_whose_loader_said_nothing_is_not_called_covered(self):
        with mock.patch.object(loaded, "_query", database):
            account = loaded.judge([], PROFILE)
        self.assertEqual((account["loaded"], account["judged"]), ([], False))
        said = "\n".join(loaded.describe(account, "p"))
        self.assertIn("not judged: the loader reported no library", said)
        self.assertNotIn("all of them", said)

    def test_without_a_package_database_or_when_it_fails_the_list_is_given_and_not_judged(self):
        for answer in (None, ""):  # no such tool here; the tool ended with an error
            with (
                self.subTest(answer=answer),
                mock.patch.object(loaded, "_query", lambda *arguments, answer=answer: answer),
            ):
                account = loaded.judge(["/usr/lib/libSystem.dylib"], PROFILE)
                self.assertEqual((account["loaded"], account["judged"]), (["libSystem.dylib"], False))
                self.assertIn("not judged: no package database answered here", "\n".join(loaded.describe(account, "p")))


if __name__ == "__main__":
    unittest.main()
