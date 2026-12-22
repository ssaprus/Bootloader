# Bootloader

**Bootloader** (`Whisper BL`) is a custom nRF52 bootloader for WhisperOS handheld radios. Download prebuilt files from **[Releases](https://github.com/ssaprus/Bootloader/releases)**.

![Whisper BL OLED screens](images/whisper-bl-screens.png)

## Why

Standard nRF52 bootloaders have no screen UI and are hard to recover away from a computer. Bootloader adds an OLED boot menu, reliable wireless BLE updates, and automatic crash recovery so you can update or rescue a handheld radio in the field.

## What It Can Do

- **OLED Boot Menu** — Hold **USER** during reset to choose **Boot App**, **BLE DFU** (`WHISPER_DFU`), **USB UF2** (`WHISPER_UF2`), **Factory Reset**, or **Device Info**. Tap to move, hold **1.5 s** to select. *(Without an OLED, it enters BLE DFU directly.)*
- **Faster, Safer BLE OTA** — Tuned for faster, more reliable wireless updates, shows live progress on screen, and automatically restarts BLE DFU if a connection drops mid-update.
- **Automatic Recovery** — Enters Recovery Mode after **3 consecutive** watchdog/lockup resets or when no valid app is installed.
- **On-Device Factory Reset** — Erases the app and internal data after a **5 s** hold confirmation, leaving the bootloader and SoftDevice intact.
- **USB UF2 & Serial DFU** — Double-reset for USB drag-and-drop (`.uf2`), plus `adafruit-nrfutil` serial DFU and SWD support.

## Supported Devices

| Device | Release File | SoftDevice | UF2 Board ID |
| --- | --- | --- | --- |
| **GAT562 30s Kit** | `gat562` | S140 6.1.1 | `0x239A0029` |
| **GAT562 Mesh Tracker 30X** | `gat562` | S140 6.1.1 | `0x239A0029` |
| **GAT562 Mesh Tracker Pro** | `gat562` | S140 6.1.1 | `0x239A0029` |
| **Wio Tracker L1 Pro (OLED)** *(not 1W / E-Ink)* | `wio_tracker_l1` | S140 7.3.0 | `0x28861667` |

## Download

Get the latest build in **[Releases](https://github.com/ssaprus/Bootloader/releases)**:

- **`.uf2`** — Update over USB (`WHISPER_UF2` drive). Check board ID and SoftDevice first; does not change the SoftDevice.
- **`.hex`** — First-time install via SWD (bootloader + SoftDevice).
- **`.zip`** — Serial DFU package for `adafruit-nrfutil` (bootloader + SoftDevice).
- **`SHA256SUMS`** — Checksums for all files.

> Back up your data before updating or running Factory Reset, and match your exact device and SoftDevice version.

## Links

- **Website:** [whisperos.dev](https://whisperos.dev)
- **WhisperOS:** [github.com/ssaprus/WhisperOS](https://github.com/ssaprus/WhisperOS)
- **Discord:** [discord.gg/73jThCU9cw](https://discord.gg/73jThCU9cw)
- **Telegram:** [t.me/whisper_dev](https://t.me/whisper_dev)
- **YouTube:** [@tsaokoming](https://www.youtube.com/@tsaokoming)
