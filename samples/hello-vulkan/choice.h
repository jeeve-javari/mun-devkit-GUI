/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 *
 * Choices the sample makes from what a surface says it can do, kept apart
 * from the calls so that they can be tried with every answer a surface may
 * give, on any computer, with no Vulkan at all (tests/test_vulkan_choice.py).
 */
#ifndef HELLO_VULKAN_CHOICE_H
#define HELLO_VULKAN_CHOICE_H

/* The bits of VkCompositeAlphaFlagBitsKHR, by their values in Vulkan's own
 * header; main.c checks at compile time that they are those. */
enum {
    HELLO_ALPHA_OPAQUE = 1,
    HELLO_ALPHA_PRE_MULTIPLIED = 2,
    HELLO_ALPHA_POST_MULTIPLIED = 4,
    HELLO_ALPHA_INHERIT = 8
};

/* How the image is laid over what is behind it: one of the ways the surface
 * offers (`offered`, its supportedCompositeAlpha), or 0 when it offers none
 * this program knows. A swapchain may only ask for a way that is offered.
 *
 * Opaque first: the sample fills the screen. Then whatever the system does
 * by itself, then the two that read the image's alpha, which the sample
 * always writes as 1 and so draws the same picture with. */
static inline unsigned hello_composite_alpha(unsigned offered)
{
    static const unsigned order[] = {HELLO_ALPHA_OPAQUE, HELLO_ALPHA_INHERIT, HELLO_ALPHA_PRE_MULTIPLIED,
                                     HELLO_ALPHA_POST_MULTIPLIED};
    for (unsigned i = 0; i < sizeof order / sizeof order[0]; i++)
        if (offered & order[i])
            return order[i];
    return 0;
}

#endif
