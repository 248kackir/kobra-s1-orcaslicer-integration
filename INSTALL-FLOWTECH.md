# My setup: Micro Swiss FlowTech and Funssor bed kit

**English** | [Polski](INSTALL-FLOWTECH.pl.md)

The setup of my own printer. If yours has a 0.4 hardened steel nozzle and the stock bed, use the [standard setup](INSTALL.md).

## The printer

| Part | What I use |
|---|---|
| Printer | Anycubic Kobra S1 with ACE Pro |
| Hotend | Micro Swiss FlowTech, 0.4 nozzle |
| Bed | Funssor bed kit |
| Firmware | Rinkhals `20261214_01_test`, LAN Mode enabled |
| Slicer | OrcaSlicer 2.5.5 on Windows |

The installer only sets up OrcaSlicer. It does not change any printer settings for the hotend or the bed: fit both parts according to their makers' instructions first.

## How it differs from the standard setup

- printer preset **Anycubic Kobra S1 0.4 FlowTech**,
- filament presets tuned on this printer, in `profiles-flowtech/filaments`:

| Preset | Nozzle | Flow | Pressure Advance (K) |
|---|---|---|---|
| Anycubic PLA @Kobra S1 0.4 HS | 210°C | 0.94 | from the factory preset |
| Anycubic PLA Matte @Kobra S1 0.4 HS | 215°C | 0.94 | 0.045 |
| Rosa3D Starter | 215°C | 0.94 | 0.045 |
| Professional Lab PETG-CF | 245°C | 0.98 | 0.05 |

The first two replace the standard presets of the same name; the plugin finds presets by the `@Kobra S1 0.4 HS` ending, so the names stay. All other filament, process and drying presets are the same as in the standard setup.

Treat the values as a starting point. Flow and K depend on the particular nozzle and spool.

## Installation

1. Add the **Anycubic Kobra S1** printer (0.4 nozzle) in OrcaSlicer, then close OrcaSlicer.
2. On the repository page: **Code → Download ZIP**. Extract the whole file.
3. Double-click **`Install-FlowTech.cmd`** and enter the printer's IP address.
4. Start OrcaSlicer, allow the plugin to connect to the printer and select **Anycubic Kobra S1 0.4 FlowTech**.
5. Go through the [checklist](INSTALL.md#6-checklist).

**Already have the standard setup?** The installer never overwrites presets, so the two PLA presets from the table would keep their standard values. Delete them in OrcaSlicer first, then run `Install-FlowTech.cmd`. The installer also lists the presets it skipped.

### Manual installation

Follow the [standard guide](INSTALL.md#manual-installation) with two changes:

- in step 3, import `profiles/filaments`, `profiles/process` and `profiles/drying`, then `profiles-flowtech/printer` and `profiles-flowtech/filaments`, and agree to replace presets with the same name; skip `profiles/printer`,
- in step 4, select **Anycubic Kobra S1 0.4 FlowTech**.

## After changing the hotend or the bed

Calibrate in this order:

1. **Vibration compensation** on the printer, because the moving mass has changed.
2. **Bed levelling** on a bed that has been at printing temperature for a while. I heat it for 20 minutes at 55°C.
3. **Flow** and **Pressure Advance** in OrcaSlicer's Calibration menu, separately for each filament.

## Custom RFID tags

Codes for the presets of this setup (the fields are described in the [README](README.md#custom-rfid-tags)):

| Preset | SKU | Type |
|---|---|---|
| Rosa3D Starter | `KS-ROSA3DSTARTER` | `PLA` |
| Professional Lab PETG-CF | `KS-PROFESSIONAL` | `PETG` |

The optional Rinkhals fix, troubleshooting and uninstalling are the same as in the [standard guide](INSTALL.md#5-rinkhals-fix-optional).
