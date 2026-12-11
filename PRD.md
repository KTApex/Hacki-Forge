# Product Requirements Document (PRD): HackiForge

## 1. Overview
**HackiForge** is an open-source, automated Windows desktop application that scans a PC's hardware, selects the optimal **"All-Working" macOS version** (where GPU, Wi-Fi, Audio, and CPU work 100% natively without unstable patches), generates a validated **OpenCore EFI** folder, and optionally creates a bootable macOS Recovery USB.

## 2. Core Value Proposition
Unlike standard EFI builders that target the absolute latest macOS version (often breaking Wi-Fi or onboard audio), HackiForge defaults to an **"All-Working Native Mode"** using the formula:
`Selected_macOS = min(GPU_Native_Max, WiFi_Native_Max, Audio_Native_Max, CPU_Native_Max)`
An optional toggle allows advanced users to switch to **"Latest Supported Mode"** (with workaround warnings).

## 3. Target Platform & Tech Stack
- **OS:** Windows 10 / 11 (64-bit)
- **Language:** Python 3.11+
- **GUI Framework:** PySide6 (Qt6) with a clean, modern macOS-inspired dark/light interface
- **Packaging:** PyInstaller (single `.exe` via GitHub Actions)
- **External Tools (Auto-Downloaded at Runtime, NOT committed to repo):**
  - `Hardware-Sniffer-CLI` (Hardware scan & ACPI dump)
  - `OpenCorePkg` (`Sample.plist`, `ocvalidate.exe`, `macrecovery.py`, `macserial.exe`)
  - `SSDTTime` (ACPI `.aml` patch generation)
  - Official Kexts via GitHub Releases API (`Lilu`, `VirtualSMC`, `WhateverGreen`, `AppleALC`, `AirportItlwm`/`itlwm`, `IntelBluetoothFirmware`, `NootRX`, `NootedRed`, `RestrictEvents`, `CpuTopologyRebuild`, etc.)

## 4. Functional Requirements (6 Core Modules)

### Module 1: Runtime Asset Manager
- On first launch (or via "Check Updates"), fetches latest releases of `Hardware-Sniffer-CLI`, `OpenCorePkg`, and required kexts from GitHub Releases API.
- Caches assets in `./cache/` with version tracking (`versions.json`).

### Module 2: Hardware Scanner
- Executes `Hardware-Sniffer-CLI` silently in the background.
- Parses `Report.json` to extract: CPU (Codename, Cores, Architecture), GPUs (PCI Vendor/Device IDs), Motherboard/Chipset, Audio Codecs, Network (Wi-Fi/Ethernet PCI IDs), and Storage (NVMe controllers).
- Captures ACPI dump (`DSDT.aml`) for SSDT generation.

### Module 3: "All-Working" Compatibility & Rule Engine
- Evaluates parsed hardware against `data/compatibility_rules.json`:
  - **Intel Wi-Fi (AX200/AC series):** Native `AirportItlwm` max = macOS 14 Sonoma.
  - **Broadcom Wi-Fi (BCM94360/Fenvi):** Native AirDrop/Continuity max = macOS 13 Ventura.
  - **Onboard Realtek Audio (`AppleALC`):** Native max = macOS 15 Sequoia (macOS 26 Tahoe dropped `AppleHDA`).
  - **GPUs:** AMD RX 500/5000/6000 (up to Tahoe 26), Intel UHD 630 (up to Tahoe 26), Intel HD 520/530 (Monterey 12), NVIDIA RTX (Auto-disable dGPU via `-wegnoegpu`, fallback to iGPU or block if no iGPU).
- Outputs a clear Compatibility Report (Green/Yellow/Red per component), recommended **SMBIOS**, and the auto-selected **All-Working macOS version**.

### Module 4: EFI & `config.plist` Builder
- Generates required SSDTs (`SSDT-EC`, `SSDT-PLUG`, `SSDT-AWAC`, `SSDT-USBX`, `SSDT-PMC`) based on CPU/Chipset.
- Copies OpenCore base structure (`BOOT`, `OC/ACPI`, `OC/Drivers`, `OC/Kexts`, `OC/Tools`).
- Uses Python `plistlib` to build `config.plist` from `Sample.plist`, injecting ACPI, Kexts (strictly ordered with `Lilu.kext` first), Drivers, CPU/AMD Vanilla patches, and Quirks.
- Runs `macserial.exe` to generate unique `SystemSerialNumber`, `MLB`, and `SystemUUID`.
- Runs `ocvalidate.exe` against the generated `config.plist`. Build MUST pass with 0 errors before completion.

### Module 5: Bootable USB Creator (Optional Step)
- Maps the selected macOS version to its Apple Board-ID and runs `macrecovery.py` to download `BaseSystem.dmg` / `RecoveryImage.dmg`.
- Lists removable USB drives only (strictly excludes system/fixed drives to prevent data loss).
- Formats selected USB as GPT + FAT32 (requires explicit user confirmation + Admin elevation) and copies `EFI` + `com.apple.recovery.boot`.

### Module 6: BIOS Checklist & Export
- Displays a motherboard-brand-specific BIOS settings checklist (ASUS, MSI, Gigabyte, ASRock, Dell/HP) after EFI generation.
- Allows exporting the `EFI` folder to Desktop or any custom directory.

## 5. Non-Functional Requirements
- **Safety:** Never format a non-removable drive. Always require explicit confirmation before USB operations.
- **Transparency:** Real-time log console drawer in the UI showing exact commands and `ocvalidate` output.
- **Open-Source Compliance:** Include proper attribution to Acidanthera, CorpNewt, Dortania, and lzhoang2801 in `README.md` and the app's "About" dialog.