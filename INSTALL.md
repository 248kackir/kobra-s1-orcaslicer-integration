# Installation

**English** | [Polski](INSTALL.pl.md)

This guide rebuilds the whole setup: OrcaSlicer 2.5.5 on Windows, Anycubic Kobra S1 with Rinkhals `20261214_01_test`, ACE Pro, 0.4 nozzle.

Replace `PRINTER_IP` with your printer's address everywhere (shown on its screen, in the network settings).

## Quick installation (recommended)

**Before you start:** the printer runs [Rinkhals](https://github.com/rinkhals-community/Rinkhals) with **LAN Mode** enabled, and the **Anycubic Kobra S1** printer (0.4 nozzle) is added in OrcaSlicer. The presets are based on it.

1. Close OrcaSlicer.
2. On the repository page: **Code → Download ZIP**. Extract the whole file.
3. Double-click **`Install.cmd`** in the extracted folder and enter `PRINTER_IP`.
4. Start OrcaSlicer, allow the plugin to connect to the printer and select **Anycubic Kobra S1 0.4 FlowTech**.
5. Go through the [checklist](#6-checklist).

**Windows may show a warning**, because the file comes from the internet and is not signed. Choose **More info → Run anyway**. You can read the script first: `install.ps1` is plain text.

What the installer does:

- backs up your settings and presets to `%APPDATA%\OrcaSlicer-KobraS1-backup`,
- installs and enables the plugin; OrcaSlicer still asks you for its permissions,
- adds the presets and enters the printer's address; **existing presets with the same name are left unchanged**,
- copies the drying window file; Windows asks for administrator permission for this one step,
- at the end offers the optional printer fix. It checks the Rinkhals version and changes nothing if it does not match.

You can run it again at any time, for example to update the plugin. To install only the printer fix later, open PowerShell in the extracted folder:

```powershell
.\Install.cmd -PrinterFix
```

---

# Manual installation

You do not need this part if you used the installer.

**The order matters:** plugin first, presets second, because the printer preset refers to the agent provided by the plugin.

## 0. Before you start

1. Download the repository: green **Code → Download ZIP** button, then extract it.
2. Back up OrcaSlicer's settings folder, `%APPDATA%\OrcaSlicer`.
3. The printer must be running [Rinkhals](https://github.com/rinkhals-community/Rinkhals) with **LAN Mode** enabled.
4. Check the connection: `http://PRINTER_IP:7125/server/info` should show text with data, not an error.

## 1. Plugin

1. OrcaSlicer → **Plugins** window → **Install plugin** from a file → `kobra_s1_edition.py`. Keep this file name: OrcaSlicer ties the plugin settings to it.
2. Enable the plugin.
3. Close OrcaSlicer and start it again.

## 2. File for the drying window

Without it, the drying button in OrcaSlicer sends no command. Open PowerShell **as administrator** in the extracted folder:

```powershell
Copy-Item "orca-drying\Anycubic Kobra S1.json" "C:\Program Files\OrcaSlicer\resources\printers\"
```

An OrcaSlicer update may remove this file. If drying stops working, copy it again.

## 3. Presets

In OrcaSlicer: **File → Import → Import Configs**. You can select several files at once. Import in this order:

| Folder | Contents |
|---|---|
| `profiles/printer` | Kobra S1 with a FlowTech 0.4 nozzle, plugin agent, 300x300 preview |
| `profiles/filaments` | 29 `@Kobra S1 0.4 HS` presets plus Professional Lab PETG-CF and Rosa3D Starter |
| `profiles/process` | 9 process presets carried over from Anycubic Slicer Next |
| `profiles/drying` | 8 `ACE … suszenie` presets ("suszenie" is Polish for drying) |

- If OrcaSlicer asks to overwrite a preset with the same name, agree only if it holds no changes of your own.
- The `ACE … suszenie` presets only unlock the drying window and set the 55°C limit for ACE Pro. They are not for printing, so OrcaSlicer does not show them in the filament list.
- Using a nozzle other than the hardened steel FlowTech? Check its type and temperatures before printing.

## 4. Connecting to the printer

1. Select the **Anycubic Kobra S1 0.4 FlowTech** printer.
2. Enter `PRINTER_IP` in the connection settings (it is deliberately left out of this repository).
3. Printer settings → Basic information → Advanced → **Printer Agent** should show "Anycubic Kobra S1 (Rinkhals)". If not, select it.
4. Save the preset, restart OrcaSlicer and agree when the plugin asks to connect to the printer.

## 5. Rinkhals fix (optional)

Fixes error 10101 after stopping a print, enables the bed levelling switch from OrcaSlicer and shows the real light state.

> **Only for Rinkhals `20261214_01_test`.** Do not upload the ready-made `kobra.py` to any other version. The changes are listed in `rinkhals/kobra.py.diff` and have to be ported separately.

Do this while the printer is idle. SSH will ask for the printer's password (see the Rinkhals documentation).

**Check that you have the same version of the file:**

```powershell
ssh root@PRINTER_IP "md5sum /useremain/rinkhals/20261214_01_test/home/rinkhals/apps/40-moonraker/kobra.py"
```

The result must be `cbc0b9c021d046ba1c090acd868934cc` (original). `c77cf9e965303032680c6f5749e6e7a2` means the fix is already installed. Stop if you see anything else.

**Make a backup on the printer:**

```powershell
ssh root@PRINTER_IP "cp /useremain/rinkhals/20261214_01_test/home/rinkhals/apps/40-moonraker/kobra.py /useremain/rinkhals/20261214_01_test/home/rinkhals/apps/40-moonraker/kobra.py.oryginal && sync"
```

**Upload the corrected file** (from the extracted folder):

```powershell
scp -O rinkhals\kobra.py root@PRINTER_IP:/useremain/rinkhals/20261214_01_test/home/rinkhals/apps/40-moonraker/kobra.py
```

**Flush to disk and verify:**

```powershell
ssh root@PRINTER_IP "sync; md5sum /useremain/rinkhals/20261214_01_test/home/rinkhals/apps/40-moonraker/kobra.py"
```

The result should be `c77cf9e965303032680c6f5749e6e7a2`. Only then turn the printer off and on.

**Restoring the original:**

```powershell
ssh root@PRINTER_IP "cp /useremain/rinkhals/20261214_01_test/home/rinkhals/apps/40-moonraker/kobra.py.oryginal /useremain/rinkhals/20261214_01_test/home/rinkhals/apps/40-moonraker/kobra.py && sync"
```

Then turn the printer off and on. A Rinkhals update overwrites the fix.

## 6. Checklist

- [ ] the **Device** tab shows temperatures, 4 ACE slots and the camera image,
- [ ] the lamp button turns the light on and off,
- [ ] the filament sync button selects `… @Kobra S1 0.4 HS` presets,
- [ ] the **Start** button in the drying window is active,
- [ ] with the Rinkhals fix: a print stopped in OrcaSlicer and sent again right away starts without error 10101.

## 7. Custom RFID tags

The fields are described in the [README](README.md#custom-rfid-tags). Ready-made codes for the included presets:

| Preset | SKU | Type |
|---|---|---|
| Rosa3D Starter | `KS-ROSA3DSTARTER` | `PLA` |
| Professional Lab PETG-CF | `KS-PROFESSIONAL` | `PETG` |

## Troubleshooting

| Symptom | What to do |
|---|---|
| The installer says a file is missing | extract the whole ZIP file and run `Install.cmd` from the extracted folder |
| The installer did not change a preset | a preset with this name already existed; delete it in OrcaSlicer and run the installer again |
| The agent is not on the list | check that the plugin is enabled and restart OrcaSlicer |
| Empty Device tab | check `PRINTER_IP`, LAN Mode and the page from step 0 |
| Sync asks you to choose a preset | choose it once in the project, the plugin remembers it |
| Error 10101 after stopping a print | turn the printer off and on; step 5 is the permanent fix |
| **Start** is greyed out in the drying window | import `profiles/drying` |
| **Start** can be clicked, but the ACE does nothing | repeat step 2 |
| No model preview while printing | slice the model again with the preset from step 3 |

## Uninstalling

Disable and remove the plugin in the Plugins window, restore the previous agent in the printer preset, delete the file from step 2 and restore the original `kobra.py` from step 5.
