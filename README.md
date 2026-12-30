# Anycubic Kobra S1 & ACE Pro integration for OrcaSlicer

**English** | [Polski](README.pl.md)

**Kobra S1 ACE Pro Integration** is a plugin for **OrcaSlicer 2.5.5** that connects an **Anycubic Kobra S1 running Rinkhals, with ACE Pro**, to the buttons OrcaSlicer already has. It works over the local network: no cloud, no Spoolman, no extra pages.

This repository also contains the presets, the printer-side fix and the instructions needed to rebuild the whole setup.

> Unofficial project, not affiliated with Anycubic, OrcaSlicer or Rinkhals. Tested on a single printer. Use at your own risk.
>
> The plugin's messages follow OrcaSlicer's language: Polish, or English for every other language.

## Features

- **Filament sync:** OrcaSlicer's sync button reads the spools from the ACE and selects matching presets in the project. If nothing matches, it asks once and remembers your choice.
- **Custom RFID tags:** a code on the tag points to your own preset (see below).
- **Device tab:** camera, light, temperatures, fans, axis movement, filament load and unload, ACE drying, auto refill, model preview, K value on the slots.
- **Printing:** upload with ACE slot mapping, start, pause, stop, bed levelling and timelapse switches.
- **Notifications:** print and drying finished, drying error, filament running low, reason for a paused print. OrcaSlicer shows them on the Prepare and Preview tabs; they stay until you close them.

## What's new in 0.8.8 (since 0.8.4)

- Matte PLA and other variants get their own preset again after a sync in Mapping mode, even when the project's filaments are in a different order than the ACE slots.
- A slot that is feeding or retracting filament no longer disappears from OrcaSlicer.
- Notifications stay on screen until closed and show the real print time.
- Messages in English and Polish.
- An unchanged printer status is sent every 10 seconds instead of about every 2, so OrcaSlicer's log grows more slowly.

## Test status on the printer

| Tested | Not tested yet |
|---|---|
| syncing 4 slots, custom RFID tag | auto refill, speed modes |
| a full print to the end, multicolour print | timelapse |
| camera, light, temperatures, fans | end-of-print notification |
| filament load and unload, starting and stopping drying | the Windows installer on a clean system |
| upload, print start and stop, model preview, K on slots | calibration, axis movement, a full drying cycle |

## Requirements

- OrcaSlicer 2.5.5
- Anycubic Kobra S1 with Rinkhals (tested on `20261214_01_test`) and LAN Mode enabled
- ACE Pro

## Installation

1. Add the **Anycubic Kobra S1** printer in OrcaSlicer, then close OrcaSlicer.
2. **Code → Download ZIP**, extract the whole file.
3. Double-click **`Install.cmd`** and enter the printer's IP address.

Details, manual installation and troubleshooting: **[INSTALL.md](INSTALL.md)**.

| File or folder | Purpose |
|---|---|
| `Install.cmd`, `install.ps1` | the installer for Windows |
| `kobra_s1_edition.py` | the OrcaSlicer plugin |
| `profiles/` | printer, filament, process and drying presets |
| `orca-drying/` | file without which the drying window sends no command |
| `rinkhals/` | optional `kobra.py` fix: ready-made file and list of changes |

## Which presets the plugin sees

- presets whose name ends with `@Kobra S1 0.4 HS` (29 of them are in `profiles/filaments`),
- presets you saved for other brands, meaning a vendor other than Anycubic or Generic, that are compatible with the selected printer.

The plugin does not modify factory presets and never picks a Generic preset on its own, unless the code on your tag points to one.

## Custom RFID tags

You need a blank NTAG213 or NTAG215 sticker and an app that writes ACE tags, such as [ACE-RFID](https://github.com/DnG-Crafts/ACE-RFID).

| Field | Value |
|---|---|
| SKU | `KS-` plus the preset name without spaces, up to 20 characters in total, e.g. `KS-ROSA3DSTARTER` |
| Brand | brand name (information only) |
| Type | the material alone: `PLA`, `PETG`… |
| Colour | spool colour; for black use `010101` instead of `000000` |

Insert the spool and click sync. If the code matches several presets, none, or the material differs, the plugin asks instead of guessing.

## Rinkhals fix (optional)

A corrected `kobra.py` from Rinkhals `20261214_01_test` (changes: `rinkhals/kobra.py.diff`):

- after stopping a print, the next one is no longer rejected with code 10101,
- the bed levelling switch in the print window works,
- the light state is read from the printer, even when you change it on the printer's screen.

The plugin works without the fix, just without these three things. Back up the original file. A Rinkhals update overwrites the change. Do not apply it to another version without checking.

## Known limitations

- The filament list and humidity in the drying window come from OrcaSlicer and cannot be changed by the plugin.
- The K value on the slots is informational; printing uses the value from the filament preset.
- Skipping single objects is not available in OrcaSlicer's Device tab; Mainsail on the printer has it.
- Timelapse videos stay in the printer's memory; export them to a USB drive from its screen.

## Licences

Copyright (C) 2026 248kackir. The project is licensed under the [GNU Affero General Public License, version 3](LICENSE) (AGPL-3.0), without any warranty. The presets are based on OrcaSlicer and Anycubic Slicer Next presets.

Exception: `rinkhals/kobra.py` comes from Rinkhals and stays under the MIT licence (`rinkhals/LICENSE`).

## Credits

[Rinkhals](https://github.com/rinkhals-community/Rinkhals), [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer), [ACE-RFID](https://github.com/DnG-Crafts/ACE-RFID).
