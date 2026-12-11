"""Non-blocking QThread workers bridging PySide6 UI and core backend modules."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from PySide6.QtCore import QThread, Signal

from core.asset_manager import AssetManager
from core.efi_builder import EFIBuilder
from core.rule_engine import CompatibilityReport, RuleEngine, SelectionMode
from core.scanner import HardwareProfile, HardwareScanner
from core.usb_creator import USBCreator


class AssetDownloadWorker(QThread):
    """Downloads or updates required Hackintosh assets via AssetManager."""

    progress = Signal(int)
    log = Signal(str)
    finished = Signal(object)
    error = Signal(str)

    def __init__(
        self,
        asset_names: Iterable[str],
        cache_dir: Path | str = Path("cache"),
        force_update: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.asset_names = list(asset_names)
        self.cache_dir = Path(cache_dir)
        self.force_update = force_update

    def run(self) -> None:
        try:
            manager = AssetManager(
                cache_dir=self.cache_dir,
                log_callback=self.log.emit,
            )
            results: dict[str, Path] = {}
            total = max(1, len(self.asset_names))
            for idx, name in enumerate(self.asset_names, start=1):
                self.log.emit(f"[assets] Checking {name} ({idx}/{total})...")
                results[name] = manager.ensure_asset(
                    name,
                    force_update=self.force_update,
                )
                self.progress.emit(int((idx / total) * 100))
            self.finished.emit(results)
        except Exception as exc:  # noqa: BLE001
            self.error.emit(str(exc))


class HardwareScanWorker(QThread):
    """Runs Hardware-Sniffer-CLI (or parses an existing Report.json) and evaluates rules."""

    progress = Signal(int)
    log = Signal(str)
    finished = Signal(object)
    error = Signal(str)

    def __init__(
        self,
        output_dir: Path | str = Path("cache") / "scan",
        sniffer_executable: Path | str | None = None,
        report_json_path: Path | str | None = None,
        mode: SelectionMode = SelectionMode.ALL_WORKING_NATIVE,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.output_dir = Path(output_dir)
        self.sniffer_executable = Path(sniffer_executable) if sniffer_executable else None
        self.report_json_path = Path(report_json_path) if report_json_path else None
        self.mode = mode

    def run(self) -> None:
        try:
            scanner = HardwareScanner(
                sniffer_executable=self.sniffer_executable,
                log_callback=self.log.emit,
            )
            self.progress.emit(20)
            if self.report_json_path:
                self.log.emit(f"[scan] Loading existing report: {self.report_json_path}")
                profile = scanner.parse_report(self.report_json_path)
            else:
                self.log.emit("[scan] Executing Hardware-Sniffer-CLI...")
                profile = scanner.run_scan(self.output_dir, dump_acpi=True)

            self.progress.emit(75)
            engine = RuleEngine()
            report = engine.evaluate(profile, mode=self.mode)
            self.progress.emit(100)
            self.log.emit(
                f"[rules] Selected {report.selected_macos_name} | SMBIOS: {report.recommended_smbios}"
            )
            self.finished.emit((profile, report))
        except Exception as exc:  # noqa: BLE001
            self.error.emit(str(exc))


class EFIBuildWorker(QThread):
    """Builds the OpenCore EFI directory and runs ocvalidate.exe."""

    progress = Signal(int)
    log = Signal(str)
    finished = Signal(object)
    error = Signal(str)

    def __init__(
        self,
        profile: HardwareProfile,
        report: CompatibilityReport,
        output_dir: Path | str,
        sample_plist_path: Path | str,
        acpi_files: list[Path] | None = None,
        driver_files: list[Path] | None = None,
        kext_bundles: list[Path] | None = None,
        opencore_root: Path | str | None = None,
        cache_dir: Path | str = Path("cache"),
        validate: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.profile = profile
        self.report = report
        self.output_dir = Path(output_dir)
        self.sample_plist_path = Path(sample_plist_path)
        self.acpi_files = acpi_files or []
        self.driver_files = driver_files or []
        self.kext_bundles = kext_bundles or []
        self.opencore_root = Path(opencore_root) if opencore_root else None
        self.cache_dir = Path(cache_dir)
        self.validate = validate

    def run(self) -> None:
        try:
            self.progress.emit(15)
            builder = EFIBuilder(
                cache_dir=self.cache_dir,
                log_callback=self.log.emit,
            )
            self.log.emit("[build] Assembling OpenCore EFI structure & config.plist...")
            result = builder.build(
                profile=self.profile,
                report=self.report,
                output_dir=self.output_dir,
                sample_plist_path=self.sample_plist_path,
                acpi_files=self.acpi_files,
                driver_files=self.driver_files,
                kext_bundles=self.kext_bundles,
                opencore_root=self.opencore_root,
                validate=self.validate,
            )
            self.progress.emit(100)
            self.finished.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.error.emit(str(exc))


class USBListWorker(QThread):
    """Enumerates removable USB drives without blocking the UI."""

    progress = Signal(int)
    log = Signal(str)
    finished = Signal(object)
    error = Signal(str)

    def __init__(self, cache_dir: Path | str = Path("cache"), parent=None) -> None:
        super().__init__(parent)
        self.cache_dir = Path(cache_dir)

    def run(self) -> None:
        try:
            creator = USBCreator(cache_dir=self.cache_dir, log_callback=self.log.emit)
            drives = creator.list_usb_drives()
            self.progress.emit(100)
            self.finished.emit(drives)
        except Exception as exc:  # noqa: BLE001
            self.error.emit(str(exc))


class USBFlashWorker(QThread):
    """Downloads macOS recovery image and flashes the confirmed removable USB drive."""

    progress = Signal(int)
    log = Signal(str)
    finished = Signal(object)
    error = Signal(str)

    def __init__(
        self,
        disk_number: int,
        macos_version: int,
        efi_dir: Path | str,
        recovery_work_dir: Path | str = Path("cache") / "recovery",
        cache_dir: Path | str = Path("cache"),
        confirmed: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.disk_number = disk_number
        self.macos_version = macos_version
        self.efi_dir = Path(efi_dir)
        self.recovery_work_dir = Path(recovery_work_dir)
        self.cache_dir = Path(cache_dir)
        self.confirmed = confirmed

    def run(self) -> None:
        try:
            creator = USBCreator(cache_dir=self.cache_dir, log_callback=self.log.emit)
            self.progress.emit(10)
            self.log.emit(f"[usb] Downloading macOS {self.macos_version} recovery image...")
            recovery_dir = creator.download_recovery(
                macos_version=self.macos_version,
                output_dir=self.recovery_work_dir,
            )
            self.progress.emit(60)
            self.log.emit(f"[usb] Formatting Disk {self.disk_number} and copying boot files...")
            result = creator.format_and_flash(
                disk_number=self.disk_number,
                efi_dir=self.efi_dir,
                recovery_dir=recovery_dir,
                confirmed=self.confirmed,
            )
            self.progress.emit(100)
            self.finished.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.error.emit(str(exc))
