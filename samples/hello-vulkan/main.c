/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 *
 * MUN Hello (Vulkan): the smallest program that draws with Vulkan 1.3 in a
 * MUN session with a display server. No engine: SDL 2 for the window, and
 * Vulkan itself. It says which device it was given, fills the screen with
 * one colour, and leaves when it is asked to. It clears an image and shows
 * it: no shader, no geometry. It tries the device, the surface and the
 * showing of an image, and is not a model of how an engine draws.
 *
 * It asks for Vulkan 1.3 and uses one thing 1.3 made part of the core:
 * drawing straight into an image (dynamic rendering). A device that offers
 * less is refused with a sentence, not used with less.
 *
 * For automated checks, a variable a console never sets:
 *   MUN_HELLO_FRAMES=N   leave by itself after N images.
 * After it has asked for its third image to be shown it creates the file
 * named in MUN_SIM_READY_FILE, if the simulator set it: `mdk sim --stop-when
 * ready` and `--screenshot` act at that moment. Asking for an image to be
 * shown is not the image being on the screen: the display server shows it
 * when it will. By the third request, in the order this program waits, the
 * first is there; what is on the screen is for the display server to say.
 *
 * Exit codes: 0 after leaving as asked; 2 no window or no Vulkan at all;
 * 3 no device that offers Vulkan 1.3 and can present; 4 a Vulkan call failed.
 */
#define _POSIX_C_SOURCE 200809L

#include <SDL2/SDL.h>
#include <SDL2/SDL_vulkan.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <vulkan/vulkan.h>

#include "choice.h"

_Static_assert(HELLO_ALPHA_OPAQUE == VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR &&
                   HELLO_ALPHA_PRE_MULTIPLIED == VK_COMPOSITE_ALPHA_PRE_MULTIPLIED_BIT_KHR &&
                   HELLO_ALPHA_POST_MULTIPLIED == VK_COMPOSITE_ALPHA_POST_MULTIPLIED_BIT_KHR &&
                   HELLO_ALPHA_INHERIT == VK_COMPOSITE_ALPHA_INHERIT_BIT_KHR,
               "choice.h names Vulkan's bits by their values");

#define MOST 16 /* extensions, devices, queue families, images: more than any of them has here */

static volatile sig_atomic_t stop_asked;

static void on_stop(int number)
{
    (void)number;
    stop_asked = 1;
}

#define TRY(call)                                                                     \
    do {                                                                              \
        VkResult result_ = (call);                                                    \
        if (result_ != VK_SUCCESS && result_ != VK_SUBOPTIMAL_KHR) {                   \
            fprintf(stderr, "hello-vulkan: %s failed (%d)\n", #call, (int)result_);   \
            return 4;                                                                 \
        }                                                                             \
    } while (0)

static const char *kind_of(VkPhysicalDeviceType type)
{
    switch (type) {
    case VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU: return "integrated GPU";
    case VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU: return "discrete GPU";
    case VK_PHYSICAL_DEVICE_TYPE_VIRTUAL_GPU: return "virtual GPU";
    case VK_PHYSICAL_DEVICE_TYPE_CPU: return "CPU (software)";
    default: return "other";
    }
}

/* The image goes from one use to another: undefined to drawn-into, drawn-into to shown. */
static void move_image(VkCommandBuffer commands, VkImage image, VkImageLayout from, VkImageLayout to)
{
    VkImageMemoryBarrier barrier = {.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
                                    .oldLayout = from,
                                    .newLayout = to,
                                    .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
                                    .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
                                    .image = image,
                                    .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}};
    VkPipelineStageFlags before = VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, after = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT;
    if (to == VK_IMAGE_LAYOUT_PRESENT_SRC_KHR) {
        barrier.srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
        before = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT, after = VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT;
    } else {
        barrier.dstAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
    }
    vkCmdPipelineBarrier(commands, before, after, 0, 0, NULL, 0, NULL, 1, &barrier);
}

int main(void)
{
    const char *frames_text = getenv("MUN_HELLO_FRAMES");
    unsigned long frames_wanted = frames_text ? strtoul(frames_text, NULL, 10) : 0, frames = 0;
    struct sigaction action = {.sa_handler = on_stop};
    sigaction(SIGTERM, &action, NULL);
    sigaction(SIGINT, &action, NULL);

    if (SDL_Init(SDL_INIT_VIDEO | SDL_INIT_EVENTS) != 0) {
        fprintf(stderr, "hello-vulkan: no display: %s\n", SDL_GetError());
        return 2;
    }
    SDL_Window *window = SDL_CreateWindow("MUN Hello (Vulkan)", SDL_WINDOWPOS_UNDEFINED, SDL_WINDOWPOS_UNDEFINED, 1280, 720,
                                          SDL_WINDOW_VULKAN | SDL_WINDOW_FULLSCREEN_DESKTOP);
    if (window == NULL) {
        fprintf(stderr, "hello-vulkan: no window for Vulkan: %s\n", SDL_GetError());
        return 2;
    }

    /* The instance, with what SDL says a surface on this display needs. */
    const char *extensions[MOST];
    unsigned extension_count = MOST;
    if (!SDL_Vulkan_GetInstanceExtensions(window, &extension_count, extensions)) {
        fprintf(stderr, "hello-vulkan: SDL cannot say what Vulkan needs here: %s\n", SDL_GetError());
        return 2;
    }
    VkApplicationInfo application = {.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
                                     .pApplicationName = "hello-vulkan",
                                     .apiVersion = VK_API_VERSION_1_3};
    VkInstanceCreateInfo instance_info = {.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
                                          .pApplicationInfo = &application,
                                          .enabledExtensionCount = extension_count,
                                          .ppEnabledExtensionNames = extensions};
    VkInstance instance;
    if (vkCreateInstance(&instance_info, NULL, &instance) != VK_SUCCESS) {
        fprintf(stderr, "hello-vulkan: no Vulkan here: the instance could not be made\n");
        return 2;
    }
    VkSurfaceKHR surface;
    if (!SDL_Vulkan_CreateSurface(window, instance, &surface)) {
        fprintf(stderr, "hello-vulkan: no surface: %s\n", SDL_GetError());
        return 2;
    }

    /* The first device that offers Vulkan 1.3 and has a queue that both draws and shows. */
    VkPhysicalDevice devices[MOST], physical = VK_NULL_HANDLE;
    uint32_t device_count = MOST, family = 0;
    VkResult listed = vkEnumeratePhysicalDevices(instance, &device_count, devices);
    if (listed != VK_SUCCESS && listed != VK_INCOMPLETE)
        device_count = 0;
    VkPhysicalDeviceProperties properties;
    for (uint32_t d = 0; d < device_count && physical == VK_NULL_HANDLE; d++) {
        vkGetPhysicalDeviceProperties(devices[d], &properties);
        if (properties.apiVersion < VK_API_VERSION_1_3) {
            fprintf(stderr, "hello-vulkan: %s offers Vulkan %u.%u, not 1.3: passed over\n", properties.deviceName,
                    VK_API_VERSION_MAJOR(properties.apiVersion), VK_API_VERSION_MINOR(properties.apiVersion));
            continue;
        }
        VkQueueFamilyProperties families[MOST];
        uint32_t family_count = MOST;
        vkGetPhysicalDeviceQueueFamilyProperties(devices[d], &family_count, families);
        for (uint32_t f = 0; f < family_count; f++) {
            VkBool32 shows = VK_FALSE;
            vkGetPhysicalDeviceSurfaceSupportKHR(devices[d], f, surface, &shows);
            if ((families[f].queueFlags & VK_QUEUE_GRAPHICS_BIT) && shows) {
                physical = devices[d], family = f;
                break;
            }
        }
    }
    if (physical == VK_NULL_HANDLE) {
        fprintf(stderr, "hello-vulkan: no device here offers Vulkan 1.3 and can show an image (%u looked at)\n",
                (unsigned)device_count);
        return 3;
    }
    printf("hello-vulkan: device %s, %s, Vulkan %u.%u.%u, driver %u\n", properties.deviceName,
           kind_of(properties.deviceType), VK_API_VERSION_MAJOR(properties.apiVersion),
           VK_API_VERSION_MINOR(properties.apiVersion), VK_API_VERSION_PATCH(properties.apiVersion),
           (unsigned)properties.driverVersion);
    fflush(stdout);

    float priority = 1.0f;
    VkDeviceQueueCreateInfo queue_info = {.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
                                          .queueFamilyIndex = family,
                                          .queueCount = 1,
                                          .pQueuePriorities = &priority};
    VkPhysicalDeviceVulkan13Features core13 = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES,
                                               .dynamicRendering = VK_TRUE};
    const char *swapchain_extension = VK_KHR_SWAPCHAIN_EXTENSION_NAME;
    VkDeviceCreateInfo device_info = {.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
                                      .pNext = &core13,
                                      .queueCreateInfoCount = 1,
                                      .pQueueCreateInfos = &queue_info,
                                      .enabledExtensionCount = 1,
                                      .ppEnabledExtensionNames = &swapchain_extension};
    VkDevice device;
    TRY(vkCreateDevice(physical, &device_info, NULL, &device));
    VkQueue queue;
    vkGetDeviceQueue(device, family, 0, &queue);

    /* The images that are shown, as the surface says they can be. */
    VkSurfaceCapabilitiesKHR can;
    TRY(vkGetPhysicalDeviceSurfaceCapabilitiesKHR(physical, surface, &can));
    VkSurfaceFormatKHR formats[MOST];
    uint32_t format_count = MOST;
    VkResult formats_listed = vkGetPhysicalDeviceSurfaceFormatsKHR(physical, surface, &format_count, formats);
    if ((formats_listed != VK_SUCCESS && formats_listed != VK_INCOMPLETE) || format_count == 0) {
        fprintf(stderr, "hello-vulkan: the surface names no image format\n");
        return 4;
    }
    /* A format that keeps numbers as they are written, where there is one: the colour shown is then the one asked for. */
    VkSurfaceFormatKHR format = formats[0];
    for (uint32_t f = 0; f < format_count; f++)
        if (formats[f].format == VK_FORMAT_B8G8R8A8_UNORM || formats[f].format == VK_FORMAT_R8G8B8A8_UNORM) {
            format = formats[f];
            break;
        }
    VkExtent2D extent = can.currentExtent;
    if (extent.width == UINT32_MAX) { /* the surface takes the size of what is shown on it */
        int width, height;
        SDL_Vulkan_GetDrawableSize(window, &width, &height);
        extent.width = (uint32_t)width, extent.height = (uint32_t)height;
    }
    uint32_t wanted = can.minImageCount + 1;
    if (can.maxImageCount > 0 && wanted > can.maxImageCount)
        wanted = can.maxImageCount;
    VkCompositeAlphaFlagBitsKHR alpha = (VkCompositeAlphaFlagBitsKHR)hello_composite_alpha(can.supportedCompositeAlpha);
    if (alpha == 0) {
        fprintf(stderr, "hello-vulkan: the surface offers no way to lay an image over it that this program knows (0x%x)\n",
                (unsigned)can.supportedCompositeAlpha);
        return 3;
    }
    VkSwapchainCreateInfoKHR swapchain_info = {.sType = VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR,
                                               .surface = surface,
                                               .minImageCount = wanted,
                                               .imageFormat = format.format,
                                               .imageColorSpace = format.colorSpace,
                                               .imageExtent = extent,
                                               .imageArrayLayers = 1,
                                               .imageUsage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT,
                                               .imageSharingMode = VK_SHARING_MODE_EXCLUSIVE,
                                               .preTransform = can.currentTransform,
                                               .compositeAlpha = alpha,
                                               .presentMode = VK_PRESENT_MODE_FIFO_KHR,
                                               .clipped = VK_TRUE};
    VkSwapchainKHR swapchain;
    TRY(vkCreateSwapchainKHR(device, &swapchain_info, NULL, &swapchain));
    VkImage images[MOST];
    VkImageView views[MOST];
    uint32_t image_count = MOST;
    VkResult images_listed = vkGetSwapchainImagesKHR(device, swapchain, &image_count, images);
    if (images_listed != VK_SUCCESS) {
        fprintf(stderr, "hello-vulkan: more images than this program holds (%u)\n", (unsigned)image_count);
        return 4;
    }
    for (uint32_t i = 0; i < image_count; i++) {
        VkImageViewCreateInfo view_info = {.sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,
                                           .image = images[i],
                                           .viewType = VK_IMAGE_VIEW_TYPE_2D,
                                           .format = format.format,
                                           .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}};
        TRY(vkCreateImageView(device, &view_info, NULL, &views[i]));
    }
    printf("hello-vulkan: %ux%u, %u images\n", (unsigned)extent.width, (unsigned)extent.height, (unsigned)image_count);

    VkCommandPoolCreateInfo pool_info = {.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
                                         .flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,
                                         .queueFamilyIndex = family};
    VkCommandPool pool;
    TRY(vkCreateCommandPool(device, &pool_info, NULL, &pool));
    VkCommandBufferAllocateInfo commands_info = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
                                                 .commandPool = pool,
                                                 .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
                                                 .commandBufferCount = 1};
    VkCommandBuffer commands;
    TRY(vkAllocateCommandBuffers(device, &commands_info, &commands));
    VkSemaphoreCreateInfo semaphore_info = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
    VkSemaphore image_ready, image_drawn;
    TRY(vkCreateSemaphore(device, &semaphore_info, NULL, &image_ready));
    TRY(vkCreateSemaphore(device, &semaphore_info, NULL, &image_drawn));

    int leaving = 0;
    while (!leaving && !stop_asked) {
        SDL_Event event;
        while (SDL_PollEvent(&event))
            if (event.type == SDL_QUIT || (event.type == SDL_KEYDOWN && event.key.keysym.sym == SDLK_ESCAPE))
                leaving = 1;

        uint32_t index;
        TRY(vkAcquireNextImageKHR(device, swapchain, UINT64_MAX, image_ready, VK_NULL_HANDLE, &index));
        VkCommandBufferBeginInfo begin = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        TRY(vkBeginCommandBuffer(commands, &begin));
        move_image(commands, images[index], VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL);
        /* MUN's accent colour (#E39A63): the whole image, drawn by clearing it. */
        VkRenderingAttachmentInfo colour = {.sType = VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO,
                                            .imageView = views[index],
                                            .imageLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,
                                            .loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR,
                                            .storeOp = VK_ATTACHMENT_STORE_OP_STORE,
                                            .clearValue = {.color = {.float32 = {227.0f / 255.0f, 154.0f / 255.0f,
                                                                                 99.0f / 255.0f, 1.0f}}}};
        VkRenderingInfo rendering = {.sType = VK_STRUCTURE_TYPE_RENDERING_INFO,
                                     .renderArea = {{0, 0}, extent},
                                     .layerCount = 1,
                                     .colorAttachmentCount = 1,
                                     .pColorAttachments = &colour};
        vkCmdBeginRendering(commands, &rendering);
        vkCmdEndRendering(commands);
        move_image(commands, images[index], VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL, VK_IMAGE_LAYOUT_PRESENT_SRC_KHR);
        TRY(vkEndCommandBuffer(commands));

        VkPipelineStageFlags wait_at = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT;
        VkSubmitInfo submit = {.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
                               .waitSemaphoreCount = 1,
                               .pWaitSemaphores = &image_ready,
                               .pWaitDstStageMask = &wait_at,
                               .commandBufferCount = 1,
                               .pCommandBuffers = &commands,
                               .signalSemaphoreCount = 1,
                               .pSignalSemaphores = &image_drawn};
        TRY(vkQueueSubmit(queue, 1, &submit, VK_NULL_HANDLE));
        VkPresentInfoKHR present = {.sType = VK_STRUCTURE_TYPE_PRESENT_INFO_KHR,
                                    .waitSemaphoreCount = 1,
                                    .pWaitSemaphores = &image_drawn,
                                    .swapchainCount = 1,
                                    .pSwapchains = &swapchain,
                                    .pImageIndices = &index};
        TRY(vkQueuePresentKHR(queue, &present));
        TRY(vkQueueWaitIdle(queue));
        if (++frames == 1) {
            printf("hello-vulkan: first present requested\n");
            fflush(stdout);
        }
        if (frames == 3) {
            const char *ready = getenv("MUN_SIM_READY_FILE");
            if (ready != NULL && ready[0] != '\0') {
                FILE *mark = fopen(ready, "w");
                if (mark != NULL)
                    fclose(mark);
            }
        }
        if (frames_wanted && frames >= frames_wanted)
            leaving = 1;
    }

    vkDeviceWaitIdle(device);
    vkDestroySemaphore(device, image_drawn, NULL);
    vkDestroySemaphore(device, image_ready, NULL);
    vkDestroyCommandPool(device, pool, NULL);
    for (uint32_t i = 0; i < image_count; i++)
        vkDestroyImageView(device, views[i], NULL);
    vkDestroySwapchainKHR(device, swapchain, NULL);
    vkDestroyDevice(device, NULL);
    vkDestroySurfaceKHR(instance, surface, NULL);
    vkDestroyInstance(instance, NULL);
    SDL_DestroyWindow(window);
    SDL_Quit();
    printf("hello-vulkan: exit 0 after %lu images%s\n", frames, stop_asked ? ", asked to stop" : "");
    return 0;
}
