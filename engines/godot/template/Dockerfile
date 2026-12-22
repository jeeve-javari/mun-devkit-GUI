# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
# What building Godot 4 needs on top of the MUN Devkit build environment: a
# C++ compiler, the engine's build tool, and the headers of the window and
# sound systems the engine is built to open at run time. BASE is that
# environment's image, so the packages come from the same dated Debian
# snapshot.
ARG BASE
FROM ${BASE}
RUN apt-get -o Acquire::Retries=5 update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      g++ scons pkg-config patch xz-utils \
      libx11-dev libxcursor-dev libxinerama-dev libxi-dev libxrandr-dev libgl1-mesa-dev libglu1-mesa-dev \
      libasound2-dev libpulse-dev libudev-dev libwayland-dev libwayland-bin \
 && rm -rf /var/lib/apt/lists/* \
 && { echo "g++=$(g++ -dumpfullversion)"; echo "scons=$(dpkg-query -W -f='${Version}' scons)"; } >> /etc/mun-devkit-env
