# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The choices the Vulkan sample makes from what a surface offers
(samples/hello-vulkan/choice.h), tried with every answer a surface can
give. The header needs no Vulkan, so this runs on any computer with a C
compiler: a small program prints the choice for each of the sixteen masks,
and the expectations are the rule a swapchain must obey (ask only for a way
that is offered) and the sample's stated order of preference."""

import shutil
import subprocess  # nosec B404: compiles and runs a few lines of C against the sample's header
import tempfile
import unittest
from pathlib import Path

from support import ROOT, needs

CC = shutil.which("cc")

OPAQUE, PRE_MULTIPLIED, POST_MULTIPLIED, INHERIT = 1, 2, 4, 8  # VkCompositeAlphaFlagBitsKHR, from Vulkan's header
PROGRAM = """#include <stdio.h>
#include "choice.h"
int main(void)
{
    for (unsigned offered = 0; offered < 16; offered++)
        printf("%u %u\\n", offered, hello_composite_alpha(offered));
    return 0;
}
"""


@needs("" if CC else "no C compiler on this computer")
class CompositeAlpha(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = Path(tempfile.mkdtemp(prefix="vulkan-choice-"))
        cls.addClassCleanup(shutil.rmtree, scratch, True)
        (scratch / "table.c").write_text(PROGRAM)
        subprocess.run(  # nosec B603: this computer's compiler by its full path, no shell, on a file written above
            [
                CC,
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                f"-I{ROOT / 'samples' / 'hello-vulkan'}",
                "-o",
                str(scratch / "table"),
                str(scratch / "table.c"),
            ],
            check=True,
            capture_output=True,
        )
        done = subprocess.run(  # nosec B603: the program compiled just above, no arguments
            [str(scratch / "table")], check=True, capture_output=True, text=True
        )
        cls.chosen = {
            int(offered): int(choice) for offered, choice in (line.split() for line in done.stdout.splitlines())
        }

    def test_what_is_chosen_is_always_one_way_the_surface_offers(self):
        self.assertEqual(sorted(self.chosen), list(range(16)))
        self.assertEqual(self.chosen[0], 0)  # nothing offered: nothing chosen
        for offered in range(1, 16):
            choice = self.chosen[offered]
            self.assertIn(choice, (OPAQUE, PRE_MULTIPLIED, POST_MULTIPLIED, INHERIT), offered)  # one bit
            self.assertEqual(choice & offered, choice, f"mask {offered}: chose {choice}, which is not offered")

    def test_each_way_alone_is_taken_when_it_is_the_only_one(self):
        for only in (OPAQUE, PRE_MULTIPLIED, POST_MULTIPLIED, INHERIT):
            self.assertEqual(self.chosen[only], only)

    def test_the_order_of_preference_is_opaque_inherit_pre_then_post(self):
        self.assertEqual(self.chosen[OPAQUE | PRE_MULTIPLIED | POST_MULTIPLIED | INHERIT], OPAQUE)
        self.assertEqual(self.chosen[PRE_MULTIPLIED | POST_MULTIPLIED | INHERIT], INHERIT)
        self.assertEqual(self.chosen[PRE_MULTIPLIED | POST_MULTIPLIED], PRE_MULTIPLIED)


if __name__ == "__main__":
    unittest.main()
