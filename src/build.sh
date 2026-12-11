#!/bin/bash
# Build UEFI Shell + BC250TestPkg in the tianocore container using the cached edk2.
set -euo pipefail
podman-ca run --rm -v /root/bios/smu-patch/.cache:/cache:z -v /root/bios/efitest:/ws:z -w /cache/edk2 \
  ghcr.io/tianocore/containers/fedora-41-dev:latest bash -lc "
  set -e
  export WORKSPACE=/ws PACKAGES_PATH=/cache/edk2:/ws EDK_TOOLS_PATH=/cache/edk2/BaseTools
  source edksetup.sh >/dev/null
  ${SHELL_BUILD:-true} && build -q -a X64 -b RELEASE -t CLANGDWARF -p ShellPkg/ShellPkg.dsc -m ShellPkg/Application/Shell/Shell.inf
  build -a X64 -b RELEASE -t CLANGDWARF -p BC250TestPkg/BC250TestPkg.dsc
"
find /root/bios/efitest/Build -name "*.efi" -path "*RELEASE*" -newer /root/bios/efitest/build.sh -printf "%p %s\n" | grep -vE "/(OUTPUT|DEBUG)/" | head
