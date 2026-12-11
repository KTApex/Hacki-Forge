# AGENTS.md — Engineering Rules for HackiForge

## 1. Architecture & Code Organization
Maintain strict separation between the UI and backend engine. Never put business logic or `subprocess` calls inside PySide6 widget classes.

```text
HackiForge/
├── main.py                     # App entry point
├── core/
│   ├── asset_manager.py        # GitHub API downloader & local cache
│   ├── scanner.py              # Hardware-Sniffer-CLI wrapper & Report.json parser
│   ├── rule_engine.py          # "All-Working" macOS selector & SMBIOS matcher
│   ├── efi_builder.py          # OpenCore, Kexts, ACPI & plistlib config.plist builder
│   ├── validator.py            # ocvalidate.exe runner & error parser
│   └── usb_creator.py          # macrecovery.py wrapper & safe USB formatting
├── data/
│   ├── compatibility_rules.json # PCI IDs, GPU/Wi-Fi/Audio native max versions
│   ├── macos_board_ids.json     # Board-IDs for macrecovery.py (Monterey to Tahoe)
│   └── bios_guides.json         # Brand-specific BIOS checklists
├── ui/
│   ├── main_window.py          # Main PySide6 window (Sidebar + Stacked Pages)
│   ├── pages/                  # ScanPage, ReportPage, BuildPage, UsbPage, BiosPage
│   └── styles.qss              # Clean macOS-inspired dark/light stylesheet
├── tests/                      # Pytest unit tests with mock Report.json fixtures
├── .github/workflows/build.yml # GitHub Actions PyInstaller Windows .exe release
├── requirements.txt
└── .gitignore                  # Must ignore cache/, dist/, build/, *.exe, EFI/