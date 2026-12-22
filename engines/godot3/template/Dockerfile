# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
# What building the engine needs on top of the MUN Devkit build environment:
# a C++ compiler and the engine's build tool. BASE is that environment's
# image, so the packages come from the same dated Debian snapshot and the
# engine links against the library versions a console has.
ARG BASE
FROM ${BASE}
RUN apt-get -o Acquire::Retries=5 update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      g++ scons pkg-config patch \
 && rm -rf /var/lib/apt/lists/* \
 && { echo "g++=$(g++ -dumpfullversion)"; echo "scons=$(dpkg-query -W -f='${Version}' scons)"; } >> /etc/mun-devkit-env
