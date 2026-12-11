# BC-250 unlocked BIOS, P3.00 v8

A BIOS image for the ASRock / AMD BC-250 board (Cyan Skillfish), based on ASRock
P3.00 and RescueMei's DXEv3 mod (SMU patch, November build), with four added
firmware drivers and reworked setup menus.

Release date: 2026-12-11.

**Read "Before you flash" first.** A bad flash of this board can only be repaired
with an external SPI programmer.

## What you get

| Area | Result |
|---|---|
| CPU | 8 cores / 16 threads (upstream core unlock) |
| CPU overclock | Maximum frequency raised from about 3500 to 3700 MHz at every boot (`BC250CpuBoost`) |
| GPU | All 40 compute units enabled by the firmware (`BC250CuUnlock`) |
| ACPI | No ACPI errors at boot: the broken "AMD CPU" table is removed and the missing `\APTS`, `\AWAK`, `\AFN7` methods are provided (`BC250AcpiFix`) |
| Idle states | C1 and C2 only; the duplicate C3 entry is dropped (`BC250CstFix`) |
| Menus | AMD CBS pages reachable, a Virtualization page (SVM Mode, IOMMU) and a "UMA Frame Buffer Configuration" entry for the video memory split |
| Splash | HYPR/D boot picture (4K) |

Not in the firmware: a GPU clock that follows load. Use a GPU governor in the
operating system for that (for example cyan-skillfish-governor-smu-plus).

## Before you flash

- **Tested on one board.** The code areas of `rom/BC250_P3.00_unlocked_v8.rom` are
  byte-identical to the image that was flashed and verified on that board. The
  settings storage at the start of the image is the one shipped in the upstream
  DXEv3 ROM, so this exact 16 MiB file as a whole was not flashed.
- **The CPU overclock is on by default.** At 3700 MHz the CPU rail measured 1.33 V
  and about 20 W more than stock under full load. It needs good cooling. See
  "CPU overclock" for how to lower it or turn it off.
- **The added drivers need the Linux companion.** Each driver has a safety switch
  that the operating system must confirm after a good boot (see "Safety switch").
  Without `bc250-fw-confirm` installed, every driver runs on the first boot only
  and then blocks itself, which leaves the board at upstream DXEv3 behaviour.
- **Keep a backup** of your current chip contents before writing anything.

## Flashing

The image is a full 16 MiB SPI image for the board's MX25L12835F chip.

- With an external programmer: write `rom/BC250_P3.00_unlocked_v8.rom` and verify.
- From Linux on the board, with flashrom:

  ```bash
  flashrom -p internal:laptop=this_is_not_a_laptop -c MX25L12835F/MX25L12873F -r backup.rom
  ```

  ```bash
  flashrom -p internal:laptop=this_is_not_a_laptop -c MX25L12835F/MX25L12873F -w rom/BC250_P3.00_unlocked_v8.rom
  ```

- A board that already runs an image of this family only needs the driver area
  (0xAE0000 to 0xDFFFFF). `tools/image/flash_region.sh` does that: it reads the
  chip, refuses unless the driver area equals the image you name as the last one
  flashed, writes that one area and verifies the whole chip.

Check the file first:

```bash
sha256sum -c SHA256SUMS
```

## After flashing

1. Install the Linux companion (as root):

   ```bash
   install -m 755 linux/bc250-fw-confirm linux/bc250-cpuboost /usr/local/sbin/
   ```

   ```bash
   install -m 644 linux/bc250-fw-confirm.service /etc/systemd/system/ && systemctl enable --now bc250-fw-confirm.service
   ```

2. Video memory. The default ("Auto") gives the GPU a fixed 8 GB and leaves the
   operating system about 7.6 GB. For shared memory, open the setup menu, go to
   AMD CBS, "UMA Frame Buffer Configuration", and set in this order:
   Integrated Graphics Controller `Forces`, UMA Mode `UMA_SPECIFIED`,
   UMA Frame buffer Size `512M`. Linux then sees about 14.8 GB and the GPU borrows
   memory on demand. The setting only takes effect when saved from the menu.
3. Check the result: `bc250-fw-confirm status` lists the four switches as armed,
   and `bc250-cpuboost` shows what this boot did.

After any visit to the setup menu, the next boot skips `BC250AcpiFix`,
`BC250CstFix` and `BC250CuUnlock` once (their switches see an unconfirmed boot).
Reboot one more time and they are back.

## Safety switch

Each added driver keeps a one-byte EFI variable `BC250<Name>State`
(GUID `5e0c7b1a-93d4-4c2e-a6f8-1d7b42c9e350`):

| Value | Meaning |
|---|---|
| 0 | off, the driver does nothing |
| 1 | armed (also when the variable is missing) |
| 2 | tripped: this boot started the work and the OS has not confirmed it |
| 3 | blocked: a boot found the switch still tripped, so the work was skipped |

A driver writes 2 before it changes anything. `bc250-fw-confirm` writes 1 back
once the system is up. A boot that hangs with a driver active is therefore
followed by a boot without it. A blocked switch is armed again once
automatically; if that try is not confirmed either, it stays blocked until
`bc250-fw-confirm rearm`. `bc250-fw-confirm off` switches every driver off.

Each driver also leaves a volatile `BC250<Name>Result` variable with a stage
number; 100 means the work was done. The source headers list the other stages.

## CPU overclock

`BC250CpuBoost` sends the processor's own "set maximum boost frequency" message
once, just before the operating system starts. Nothing is stored in the
processor: a boot without the driver is stock again.

```bash
bc250-cpuboost          # show the stored value and what this boot did
```

```bash
bc250-cpuboost 3600     # store a frequency, 3500 to 3800 MHz, for the next boots
```

```bash
bc250-cpuboost off      # the next boots stay stock
```

```bash
bc250-cpuboost default  # back to the built-in 3700 MHz
```

Measured on the test board with all 16 threads loaded and results verified:

| Limit | CPU rail | Current | Note |
|---|---|---|---|
| stock, about 3500 MHz | 1.21 V | 28 A | |
| 3600 MHz | 1.27 V | 32 A | 2 minutes clean |
| 3700 MHz | 1.33 V | 36 A | 10 minutes clean, 82 to 83 °C with the test board's cooler |
| 3800 MHz | 1.42 V | 42 A | 30 seconds clean, limited by heat |

## GPU compute units

`BC250CuUnlock` is a flash-safe variant of RescueMei's CU-Unlock driver (branch
TheBigOne, commit 8a89404). It follows upstream's own setting, the variable
`MeiMeiDXEv3CuVar`; when that variable is missing or says "factory", the driver
leaves the processor untouched. Upstream's learning step never runs in this
variant, because it froze the test board. `src/CuUnlock/make_cu_safe.py` lists
every change.

The variable (GUID `49cc168d-e8b0-4613-a807-16969986726f`) is 24 bytes: a version
byte (1), a mode byte (0 factory, 1 all units, 2 custom) and 22 more bytes that
are zero for mode 1. The test board holds mode 1. If the variable does not exist
on your board, this creates the same content from Linux (as root, then reboot):

```bash
printf '\x07\0\0\0\x01\x01\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0' > /sys/firmware/efi/efivars/MeiMeiDXEv3CuVar-49cc168d-e8b0-4613-a807-16969986726f
```

## Known limits

- Performance profile 1 of the processor (a low-power mode some governors use)
  froze the test board when left at idle. The test board runs profile 3 only.
- SVM Mode and IOMMU are present in the menu and off by default. They were not
  tested enabled.
- This firmware has no TPM option.
- GPU clocks above 1850 MHz were only tested for short runs and are not part of
  this release.

## Contents

| Path | What |
|---|---|
| `rom/` | The full image |
| `drivers/` | The four drivers as firmware files (`.ffs`), to add to another image |
| `src/BC250TestPkg/` | Source of `BC250AcpiFix`, `BC250CstFix`, `BC250CpuBoost` (EDK II package) |
| `src/CuUnlock/` | Converter that turns upstream CU-Unlock into `BC250CuUnlock` |
| `src/build.sh` | Build script (EDK II container) |
| `linux/` | `bc250-fw-confirm` with its service, and `bc250-cpuboost` |
| `tools/image/` | Wrap a driver, add it to an image, check the image, flash the driver area |
| `tools/menu/` | Scripts used to rework the setup menus |
| `logo/` | Splash picture and the script that sized it |

The build and image scripts were written for the test board and use its paths
(`/root/bios`, `/root/uefitool-a77`). Adjust them before use elsewhere.

## Building the drivers

`src/build.sh` builds `src/BC250TestPkg` with EDK II (CLANGDWARF, X64, RELEASE)
in the tianocore `fedora-41-dev` container. `tools/image/make_ffs.sh` wraps a
built driver into a firmware file, and `tools/image/add_driver_image.sh` adds it
to the inner driver volume of an image and checks the result offline.

## Credits

- RescueMei, BC250-DXEv3-BIOSMOD (MIT, see `LICENSE.RescueMei`): core unlock, SMU
  patch, ACPI tables, menu driver, and the CU-Unlock driver that `BC250CuUnlock`
  is derived from.
- The base firmware is ASRock P3.00 for the BC-250 and remains the property of
  its owners (ASRock, AMI, AMD).
