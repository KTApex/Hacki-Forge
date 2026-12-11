# HackiForge

**Automated Windows OpenCore EFI Builder & Bootable Recovery USB Creator powered by an "All-Working" Native macOS Auto-Selector.**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Platform: Windows 10/11](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-0078D6?logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![Latest Release](https://img.shields.io/github/v/release/KTApex/Hacki-Forge?label=Latest%20Release&color=0A84FF)](https://github.com/KTApex/Hacki-Forge/releases/latest)

---

## Why HackiForge?

Most automated Hackintosh tools blindly target the newest macOS release, which frequently breaks native Intel/Broadcom Wi-Fi or onboard Realtek `AppleALC` audio (for example, macOS 26 Tahoe dropped `AppleHDA`, and native Intel `AirportItlwm` tops out at macOS 14 Sonoma).

HackiForge defaults to **All-Working Native Mode**, automatically computing the highest macOS release (from **macOS 12 Monterey** through **macOS 26 Tahoe**) where every core subsystem works natively without unstable root patches:

```text
Selected_macOS = min(GPU_Native_Max, WiFi_Native_Max, Audio_Native_Max, CPU_Native_Max)
```

Need a newer release anyway? Toggle **Latest Supported Mode** on the Compatibility Report page to target the newest bootable macOS version with explicit workaround notices (such as switching `AirportItlwm` to `itlwm` + HeliPort, or flagging audio/OCLP requirements).

---

## Key Features

- **Runtime Asset Manager (`core/asset_manager.py`):** Fetches `Hardware-Sniffer-CLI`, `OpenCorePkg`, `SSDTTime`, and official kexts directly from GitHub Releases into `./cache/` with `versions.json` tracking, zip-slip protection, and automatic cache fallback on API rate limits.
- **Hardware Scanner (`core/scanner.py`):** Runs `Hardware-Sniffer-CLI` silently in the background (or imports an existing `Report.json`), normalizes PCI Vendor/Device IDs (`VVVV:DDDD`), extracts CPU, GPU, Wi-Fi, Ethernet, Audio, and NVMe controllers, and locates dumped `DSDT.aml`.
- **"All-Working" Compatibility & Rule Engine (`core/rule_engine.py`):** Evaluates hardware against `data/compatibility_rules.json`, assigns Green/Yellow/Red per-component badges, selects a version-compatible SMBIOS, auto-disables unsupported NVIDIA dGPUs via `-wegnoegpu` when a supported iGPU is present, and blocks builds with no supported GPU.
- **OpenCore EFI Builder & `ocvalidate` Verification (`core/efi_builder.py`, `core/validator.py`):** Builds `EFI/BOOT` and `EFI/OC/{ACPI,Drivers,Kexts,Resources,Tools}` using Python's `plistlib`, strips all `#WARNING` keys from `Sample.plist`, enforces strict **`Lilu.kext` (index `0`) -> `VirtualSMC.kext` (index `1`)** kext load order with `Contents/MacOS/` executable auto-detection, applies Intel/AMD quirks & AMD Vanilla patches, generates SMBIOS serials via `macserial.exe`, and verifies 0 errors with `ocvalidate.exe`.
- **Safe Bootable USB Creator (`core/usb_creator.py`):** Maps the selected macOS version to its Apple Board-ID & MLB (`data/macos_board_ids.json`), downloads Recovery via `macrecovery.py`, enumerates **removable USB drives only** (`BusType == USB`, `IsSystem == False`, `IsBoot == False`), formats as **GPT + FAT32** (capping partition size at 32 GB for >32 GB drives), and copies `EFI/` + `com.apple.recovery.boot/`.
- **Motherboard BIOS Checklist (`ui/pages/bios_page.py`):** Interactive brand-specific UEFI/BIOS checklists for **ASUS**, **MSI**, **Gigabyte**, **ASRock**, and **Dell/HP** loaded from `data/bios_guides.json`.
- **Modern PySide6 Dark-Mode UI (`ui/`):** macOS-inspired dark theme (`ui/styles.qss`), 5-step sidebar navigation, non-blocking `QThread` workers (`ui/workers.py`), and a collapsible bottom **Live Log Console**.

---

## Screenshots

| Hardware Scan & Assets | Compatibility Report |
| :---: | :---: |
| ![Scan Page](docs/screenshots/scan_page.png) | ![Compatibility Report Page](docs/screenshots/report_page.png) |
| **Build & Validate EFI** | **Bootable Recovery USB Creator** |
| ![Build EFI Page](docs/screenshots/build_page.png) | ![Create USB Page](docs/screenshots/usb_page.png) |

---

## Installation & Usage

### Option 1: Pre-Built Windows Executable (Recommended)

1. Download the latest `HackiForge.exe` from [GitHub Releases](https://github.com/KTApex/Hacki-Forge/releases/latest).
2. Run `HackiForge.exe` (run as **Administrator** if you plan to format a bootable USB drive).

### Option 2: Run from Source (Python 3.11+)

```powershell
git clone https://github.com/KTApex/Hacki-Forge.git
cd Hacki-Forge
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

You can also evaluate an existing `Report.json` from the command line without launching the GUI:

```powershell
python main.py --report tests/fixtures/report_intel_ax200_nvidia.json --mode native
```

### Step-by-Step Workflow

1. **Sync Assets:** On the **Scan** page, click **Check / Update Assets** to download `Hardware-Sniffer-CLI`, `OpenCorePkg`, and core kexts into `./cache/`.
2. **Scan Hardware:** Click **Scan My PC** (or **Import Report.json…**) to inspect your system.
3. **Review Compatibility Report:** Inspect Green/Yellow/Red badges, recommended SMBIOS, and the auto-selected macOS version. Switch between **All-Working Native Mode** and **Latest Supported Mode** if desired.
4. **Build & Validate EFI:** Click **Generate & Validate EFI** to assemble `EFI/OC/config.plist` and confirm `ocvalidate.exe` passes with **0 errors**, then click **Export EFI Folder…** or continue to USB creation.
5. **Create Bootable USB (Optional):** Refresh removable USB drives, confirm the target disk, and let HackiForge download the macOS recovery image and flash `EFI/` + `com.apple.recovery.boot/`.
6. **Configure BIOS:** Open the **BIOS Guide** page, select your motherboard brand, and verify every setting before booting from the OpenCore USB.

### Running the Test Suite

```powershell
pytest -v
```

---

## Project Architecture

```text
HackiForge/
├── main.py                     # App entry point (GUI + CLI --report mode)
├── core/
│   ├── asset_manager.py        # GitHub Releases API downloader & local cache
│   ├── scanner.py              # Hardware-Sniffer-CLI wrapper & Report.json parser
│   ├── rule_engine.py          # "All-Working" macOS selector & SMBIOS matcher
│   ├── efi_builder.py          # OpenCore, Kexts, ACPI & plistlib config.plist builder
│   ├── validator.py            # ocvalidate.exe runner & error parser
│   └── usb_creator.py          # macrecovery.py wrapper & safe USB formatting
├── data/
│   ├── compatibility_rules.json # PCI IDs, GPU/Wi-Fi/Audio/CPU native max versions
│   ├── macos_board_ids.json     # Apple Board-IDs for macrecovery.py (Monterey – Tahoe)
│   └── bios_guides.json         # Brand-specific BIOS checklists
├── ui/
│   ├── main_window.py          # Main PySide6 window (Sidebar + Stacked Pages + Log Drawer)
│   ├── workers.py              # Non-blocking QThread workers
│   ├── pages/                  # ScanPage, ReportPage, BuildPage, UsbPage, BiosPage
│   └── styles.qss              # macOS-inspired dark stylesheet
├── tests/                      # Pytest unit tests & mock Report.json fixtures
├── docs/screenshots/           # UI screenshots for documentation
└── .github/workflows/build.yml # GitHub Actions PyInstaller Windows .exe release
```

---

## Safety & Legal Disclaimer

- **USB Drive Safety Guard:** `core/usb_creator.py` filters exclusively for removable USB disks (`BusType == USB`, `IsSystem == False`, `IsBoot == False`), re-verifies disk metadata immediately before formatting, requires explicit user confirmation and Windows Administrator elevation, and hard-blocks internal NVMe/SATA drives and `C:\`. Always double-check the selected drive before confirming.
- **No Copyrighted Apple Files:** HackiForge does **not** bundle, host, or distribute macOS installers, recovery images, or proprietary Apple software. Recovery images are downloaded directly from Apple's servers at runtime using Acidanthera's `macrecovery.py`.

---

## Open-Source Credits

HackiForge orchestrates and builds upon the work of the Hackintosh open-source community. All third-party binaries and kexts are downloaded directly from their official GitHub releases at runtime:

- **[Acidanthera](https://github.com/acidanthera)** — OpenCorePkg (`ocvalidate`, `macrecovery`, `macserial`), Lilu, VirtualSMC, WhateverGreen, AppleALC, RestrictEvents, AirportBrcmFixup, and IntelMausi.
- **[lzhoang2801](https://github.com/lzhoang2801)** — Hardware-Sniffer (`Hardware-Sniffer-CLI`) and OpCore-Simplify methodology.
- **[CorpNewt](https://github.com/corpnewt)** — SSDTTime and foundational Hackintosh automation tooling.
- **[Dortania](https://dortania.github.io/)** — OpenCore Install Guide, hardware compatibility documentation, and ACPI/SMBIOS reference standards.
- **[OpenIntelWireless](https://github.com/OpenIntelWireless)** — `AirportItlwm`, `itlwm`, and `IntelBluetoothFirmware`.
- **[ChefKissInc](https://github.com/ChefKissInc)** — `NootRX` and `NootedRed` AMD graphics kexts.

---

## License

This project is licensed under the [MIT License](LICENSE).
