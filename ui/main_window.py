"""HackiForge MainWindow: Premium sidebar navigation, telemetry bar, stacked pages, and log drawer."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.asset_manager import AssetManager
from core.efi_builder import BuildResult
from core.rule_engine import CompatibilityReport, RuleEngine, SelectionMode
from core.scanner import HardwareProfile
from core.usb_creator import USBCreationResult, USBDrive
from ui.pages.bios_page import BiosPage
from ui.pages.build_page import BuildPage
from ui.pages.report_page import ReportPage
from ui.pages.scan_page import ScanPage
from ui.pages.usb_page import UsbPage
from ui.workers import (
    AssetDownloadWorker,
    EFIBuildWorker,
    HardwareScanWorker,
    USBFlashWorker,
    USBListWorker,
)


def resource_path(relative_path: str) -> Path:
    """Resolve resource paths for both normal Python runs and PyInstaller _MEIPASS bundles."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / relative_path


class MainWindow(QMainWindow):
    """Primary HackiForge desktop window."""

    NAV_ITEMS = [
        ("1.  Scan Hardware", 0),
        ("2.  Compatibility", 1),
        ("3.  Build EFI", 2),
        ("4.  Create USB", 3),
        ("5.  BIOS Guide", 4),
    ]

    def __init__(self, cache_dir: Path | str = Path("cache")) -> None:
        super().__init__()
        self.setWindowTitle("HackiForge — All-Working OpenCore EFI Builder")
        self.resize(1180, 760)
        self.setMinimumSize(980, 640)

        self.cache_dir = Path(cache_dir)
        self.asset_manager = AssetManager(cache_dir=self.cache_dir)
        self.profile: HardwareProfile | None = None
        self.report: CompatibilityReport | None = None
        self.build_result: BuildResult | None = None
        self._completed_steps: set[int] = set()
        self._active_workers: list[object] = []

        self._build_ui()
        self._connect_signals()
        self._navigate(0)

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Left Sidebar
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(244)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(16, 20, 16, 16)
        sb_layout.setSpacing(6)

        # Brand Header
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)

        brand_mark = QLabel("◈")
        brand_mark.setObjectName("BrandMark")
        brand_mark.setFixedSize(36, 36)
        brand_mark.setAlignment(Qt.AlignCenter)

        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        title_row = QHBoxLayout()
        title_row.setSpacing(6)
        app_title = QLabel("HackiForge")
        app_title.setObjectName("AppTitle")
        version_pill = QLabel("v1.0")
        version_pill.setObjectName("VersionPill")
        title_row.addWidget(app_title)
        title_row.addWidget(version_pill)
        title_row.addStretch()

        app_sub = QLabel("All-Working EFI Builder")
        app_sub.setObjectName("AppSubtitle")
        brand_text.addLayout(title_row)
        brand_text.addWidget(app_sub)

        brand_row.addWidget(brand_mark)
        brand_row.addLayout(brand_text)
        sb_layout.addLayout(brand_row)
        sb_layout.addSpacing(12)

        sec_label = QLabel("WORKFLOW")
        sec_label.setProperty("class", "SidebarSection")
        sb_layout.addWidget(sec_label)

        self.nav_buttons: list[QPushButton] = []
        for label, index in self.NAV_ITEMS:
            btn = QPushButton(label)
            btn.setProperty("class", "NavButton")
            btn.clicked.connect(lambda _checked=False, i=index: self._navigate(i))
            sb_layout.addWidget(btn)
            self.nav_buttons.append(btn)

        sb_layout.addStretch()

        about_btn = QPushButton("ⓘ  About HackiForge")
        about_btn.setProperty("class", "SecondaryButton")
        about_btn.clicked.connect(self._show_about_dialog)
        sb_layout.addWidget(about_btn)

        root_layout.addWidget(sidebar)

        # Right Column: Top Telemetry Bar + Stacked Pages + Collapsible Log Drawer
        right_container = QWidget()
        right_layout = QVBoxLayout(right_container)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        tb_layout = QHBoxLayout(top_bar)
        tb_layout.setContentsMargins(24, 10, 24, 10)
        tb_layout.setSpacing(10)

        self.chip_macos = QLabel("Target: Not scanned")
        self.chip_macos.setProperty("class", "TopChip")
        self.chip_smbios = QLabel("SMBIOS: —")
        self.chip_smbios.setProperty("class", "TopChip")
        self.chip_efi = QLabel("EFI: Pending")
        self.chip_efi.setProperty("class", "TopChip")

        tb_layout.addWidget(self.chip_macos)
        tb_layout.addWidget(self.chip_smbios)
        tb_layout.addWidget(self.chip_efi)
        tb_layout.addStretch()
        right_layout.addWidget(top_bar)

        self.stack = QStackedWidget()
        self.scan_page = ScanPage()
        self.report_page = ReportPage()
        self.build_page = BuildPage()
        self.usb_page = UsbPage()
        self.bios_page = BiosPage()

        self.stack.addWidget(self.scan_page)
        self.stack.addWidget(self.report_page)
        self.stack.addWidget(self.build_page)
        self.stack.addWidget(self.usb_page)
        self.stack.addWidget(self.bios_page)
        right_layout.addWidget(self.stack, stretch=1)

        # Collapsible Live Log Console Drawer
        self.log_drawer = QFrame()
        self.log_drawer.setObjectName("LogDrawer")
        drawer_layout = QVBoxLayout(self.log_drawer)
        drawer_layout.setContentsMargins(16, 8, 16, 10)
        drawer_layout.setSpacing(6)

        drawer_bar = QHBoxLayout()
        self.toggle_log_btn = QPushButton("▸  Live Log Console")
        self.toggle_log_btn.setProperty("class", "SecondaryButton")
        self.toggle_log_btn.clicked.connect(self._toggle_log_console)

        clear_log_btn = QPushButton("Clear")
        clear_log_btn.setProperty("class", "SecondaryButton")
        clear_log_btn.clicked.connect(lambda: self.log_console.clear())

        drawer_bar.addWidget(self.toggle_log_btn)
        drawer_bar.addStretch()
        drawer_bar.addWidget(clear_log_btn)
        drawer_layout.addLayout(drawer_bar)

        self.log_console = QPlainTextEdit()
        self.log_console.setObjectName("LogConsole")
        self.log_console.setReadOnly(True)
        self.log_console.setMaximumHeight(165)
        self.log_console.setVisible(False)
        drawer_layout.addWidget(self.log_console)

        right_layout.addWidget(self.log_drawer)
        root_layout.addWidget(right_container, stretch=1)

    def _connect_signals(self) -> None:
        self.scan_page.check_assets_requested.connect(self._start_asset_update)
        self.scan_page.scan_pc_requested.connect(self._start_hardware_scan)
        self.scan_page.import_report_requested.connect(self._start_import_report)

        self.report_page.mode_changed.connect(self._on_mode_changed)
        self.report_page.proceed_to_build.connect(lambda: self._navigate(2))

        self.build_page.build_efi_requested.connect(self._start_efi_build)
        self.build_page.export_efi_requested.connect(self._export_efi_folder)
        self.build_page.proceed_to_usb.connect(self._go_to_usb_page)

        self.usb_page.refresh_drives_requested.connect(self._refresh_usb_drives)
        self.usb_page.flash_usb_requested.connect(self._start_usb_flash)

    def _mark_step_done(self, index: int) -> None:
        self._completed_steps.add(index)
        base_label = self.NAV_ITEMS[index][0]
        self.nav_buttons[index].setText(f"✓  {base_label.split('.  ', 1)[-1]}")

    def _update_top_chips(self) -> None:
        if self.report:
            self.chip_macos.setText(f"Target: {self.report.selected_macos_name}")
            self.chip_smbios.setText(f"SMBIOS: {self.report.recommended_smbios}")
        if self.build_result:
            efi_state = "Validated (0 errors)" if self.build_result.success else "Validation failed"
            self.chip_efi.setText(f"EFI: {efi_state}")

    def _navigate(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self.nav_buttons):
            btn.setProperty("active", i == index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _toggle_log_console(self) -> None:
        visible = not self.log_console.isVisible()
        self.log_console.setVisible(visible)
        self.toggle_log_btn.setText("▾  Live Log Console" if visible else "▸  Live Log Console")

    def append_log(self, message: str) -> None:
        self.log_console.appendPlainText(message)

    def _track_worker(self, worker) -> None:
        self._active_workers.append(worker)
        worker.finished.connect(lambda *_: self._release_worker(worker))
        worker.error.connect(lambda *_: self._release_worker(worker))

    def _release_worker(self, worker) -> None:
        if worker in self._active_workers:
            self._active_workers.remove(worker)

    # --- Scan & Asset Actions ---

    def _start_asset_update(self) -> None:
        core_assets = [
            "Hardware-Sniffer-CLI",
            "OpenCorePkg",
            "Lilu",
            "VirtualSMC",
            "WhateverGreen",
            "AppleALC",
            "AirportItlwm",
            "RestrictEvents",
        ]
        self.scan_page.set_busy(True, "Downloading / verifying OpenCore and kext assets…")
        worker = AssetDownloadWorker(core_assets, cache_dir=self.cache_dir, force_update=True)
        worker.log.connect(self.append_log)
        worker.progress.connect(self.scan_page.set_progress)
        worker.finished.connect(self._on_assets_ready)
        worker.error.connect(lambda err: self._on_scan_error("Asset Update Failed", err))
        self._track_worker(worker)
        worker.start()

    def _on_assets_ready(self, _results: dict) -> None:
        self.scan_page.set_busy(False, "Assets are up to date in ./cache/. Ready to scan.")
        self.append_log("[assets] All core assets verified.")

    def _start_hardware_scan(self) -> None:
        sniffer_path = self.asset_manager.get_cached_path("Hardware-Sniffer-CLI")
        sniffer_exe = None
        if sniffer_path and sniffer_path.exists():
            if sniffer_path.is_file():
                sniffer_exe = sniffer_path
            else:
                matches = list(sniffer_path.rglob("*Hardware-Sniffer*.exe"))
                if matches:
                    sniffer_exe = matches[0]

        self.scan_page.set_busy(True, "Scanning PC hardware via Hardware-Sniffer-CLI…")
        worker = HardwareScanWorker(
            output_dir=self.cache_dir / "scan",
            sniffer_executable=sniffer_exe,
            mode=self.report_page.current_mode(),
        )
        worker.log.connect(self.append_log)
        worker.progress.connect(self.scan_page.set_progress)
        worker.finished.connect(self._on_scan_finished)
        worker.error.connect(lambda err: self._on_scan_error("Hardware Scan Failed", err))
        self._track_worker(worker)
        worker.start()

    def _start_import_report(self, report_path: str) -> None:
        self.scan_page.set_busy(True, f"Evaluating {Path(report_path).name}…")
        worker = HardwareScanWorker(
            report_json_path=report_path,
            mode=self.report_page.current_mode(),
        )
        worker.log.connect(self.append_log)
        worker.progress.connect(self.scan_page.set_progress)
        worker.finished.connect(self._on_scan_finished)
        worker.error.connect(lambda err: self._on_scan_error("Report Import Failed", err))
        self._track_worker(worker)
        worker.start()

    def _on_scan_finished(self, payload: tuple[HardwareProfile, CompatibilityReport]) -> None:
        profile, report = payload
        self.profile = profile
        self.report = report
        self.scan_page.set_busy(False, "Hardware scan complete.")
        self.report_page.update_report(profile, report)
        self.build_page.set_plan(report)
        self.bios_page.select_brand_for_manufacturer(profile.motherboard.manufacturer)
        self._mark_step_done(0)
        self._mark_step_done(1)
        self._update_top_chips()
        self._navigate(1)

    def _on_scan_error(self, title: str, err: str) -> None:
        self.scan_page.set_busy(False, f"Error: {err}")
        self.append_log(f"[error] {title}: {err}")
        QMessageBox.critical(self, title, err)

    def _on_mode_changed(self, mode: SelectionMode) -> None:
        if not self.profile:
            return
        engine = RuleEngine()
        self.report = engine.evaluate(self.profile, mode=mode)
        self.report_page.update_report(self.profile, self.report)
        self.build_page.set_plan(self.report)
        self._update_top_chips()
        self.append_log(
            f"[rules] Switched to {mode.value} -> {self.report.selected_macos_name} "
            f"({self.report.recommended_smbios})"
        )

    # --- EFI Build & Export Actions ---

    def _start_efi_build(self) -> None:
        if not self.profile or not self.report:
            return

        oc_root = self.asset_manager.get_cached_path("OpenCorePkg")
        sample_plist = None
        if oc_root and oc_root.exists():
            matches = list(oc_root.rglob("Sample.plist"))
            if matches:
                sample_plist = matches[0]

        if not sample_plist:
            QMessageBox.warning(
                self,
                "OpenCorePkg Not Cached",
                "Please click 'Check / Update Assets' on the Scan page first to download OpenCorePkg.",
            )
            return

        kext_bundles: list[Path] = []
        for kext_name in self.report.required_kexts:
            k_dir = self.asset_manager.get_cached_path(kext_name)
            if k_dir and k_dir.exists():
                for candidate in k_dir.rglob("*.kext"):
                    if (
                        candidate.is_dir()
                        and "__MACOSX" not in candidate.parts
                        and "PlugIns" not in candidate.parts
                    ):
                        kext_bundles.append(candidate)

        driver_files: list[Path] = []
        if oc_root:
            x64_drivers = oc_root / "X64" / "EFI" / "OC" / "Drivers"
            search_root = x64_drivers if x64_drivers.is_dir() else oc_root
            for drv_name in ("OpenRuntime.efi", "OpenHfsPlus.efi", "ResetNvramEntry.efi"):
                matches = list(search_root.rglob(drv_name))
                if matches:
                    driver_files.append(matches[0])

        self.build_page.set_busy(True)
        worker = EFIBuildWorker(
            profile=self.profile,
            report=self.report,
            output_dir=Path.cwd() / "EFI",
            sample_plist_path=sample_plist,
            driver_files=driver_files,
            kext_bundles=kext_bundles,
            opencore_root=oc_root,
            cache_dir=self.cache_dir,
            validate=True,
        )
        worker.log.connect(self.append_log)
        worker.progress.connect(self.build_page.set_progress)
        worker.finished.connect(self._on_efi_built)
        worker.error.connect(self._on_efi_error)
        self._track_worker(worker)
        worker.start()

    def _on_efi_built(self, result: BuildResult) -> None:
        self.build_result = result
        self.build_page.set_busy(False)
        self.build_page.show_build_result(result)
        if result.success:
            self._mark_step_done(2)
        self._update_top_chips()
        self.append_log(f"[build] EFI generation finished (valid={result.success}).")

    def _on_efi_error(self, err: str) -> None:
        self.build_page.set_busy(False)
        self.append_log(f"[error] EFI Build Failed: {err}")
        QMessageBox.critical(self, "EFI Build Failed", err)

    def _export_efi_folder(self, destination: str) -> None:
        if not self.build_result or not self.build_result.efi_root.exists():
            return
        target = Path(destination) / "EFI"
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(self.build_result.efi_root, target)
        self.append_log(f"[export] Copied EFI to {target}")
        QMessageBox.information(self, "EFI Exported", f"EFI folder exported to:\n{target}")

    # --- USB Actions ---

    def _go_to_usb_page(self) -> None:
        self._navigate(3)
        self._refresh_usb_drives()

    def _refresh_usb_drives(self) -> None:
        self.usb_page.set_busy(True, "Scanning removable USB drives…")
        worker = USBListWorker(cache_dir=self.cache_dir)
        worker.log.connect(self.append_log)
        worker.finished.connect(self._on_usb_drives_listed)
        worker.error.connect(lambda err: self._on_usb_error("USB Detection Failed", err))
        self._track_worker(worker)
        worker.start()

    def _on_usb_drives_listed(self, drives: list[USBDrive]) -> None:
        efi_ready = bool(self.build_result and self.build_result.success)
        self.usb_page.set_drives(drives, efi_ready=efi_ready)
        self.usb_page.set_busy(
            False,
            f"Found {len(drives)} removable USB drive(s)." if drives else "No removable USB drives found.",
        )

    def _start_usb_flash(self, disk_number: int) -> None:
        if not self.report or not self.report.selected_macos or not self.build_result:
            return

        from core.usb_creator import USBCreator

        if not USBCreator.is_admin():
            reply = QMessageBox.question(
                self,
                "Administrator Privileges Required",
                (
                    "Formatting a USB drive requires Windows Administrator privileges.\n\n"
                    "Would you like to relaunch HackiForge as Administrator now?\n"
                    "(Any downloaded recovery image in ./cache/ will be reused automatically.)"
                ),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if reply == QMessageBox.Yes:
                self._relaunch_as_admin()
            return

        self.usb_page.set_busy(True, f"Downloading recovery & flashing Disk {disk_number}…")
        worker = USBFlashWorker(
            disk_number=disk_number,
            macos_version=self.report.selected_macos,
            efi_dir=self.build_result.efi_root,
            cache_dir=self.cache_dir,
            confirmed=True,
        )
        worker.log.connect(self.append_log)
        worker.progress.connect(self.usb_page.set_progress)
        worker.finished.connect(self._on_usb_flashed)
        worker.error.connect(lambda err: self._on_usb_error("USB Creation Failed", err))
        self._track_worker(worker)
        worker.start()

    def _relaunch_as_admin(self) -> None:
        import ctypes

        if getattr(sys, "frozen", False):
            exe = sys.executable
            params = ""
        else:
            exe = sys.executable
            params = f'"{Path(sys.argv[0]).resolve()}"'

        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, str(Path.cwd()), 1)
        if rc > 32:
            QApplication.quit()
        else:
            QMessageBox.warning(
                self,
                "Elevation Cancelled",
                "Please right-click HackiForge.exe (or your terminal) and choose 'Run as administrator'.",
            )

    def _on_usb_flashed(self, result: USBCreationResult) -> None:
        self.usb_page.set_busy(False, result.message)
        if result.success:
            self._mark_step_done(3)
        self.append_log(f"[usb] {result.message}")
        QMessageBox.information(self, "Bootable USB Ready", result.message)

    def _on_usb_error(self, title: str, err: str) -> None:
        self.usb_page.set_busy(False, f"Error: {err}")
        self.append_log(f"[error] {title}: {err}")
        QMessageBox.critical(self, title, err)

    # --- About Dialog ---

    def _show_about_dialog(self) -> None:
        QMessageBox.about(
            self,
            "About HackiForge",
            (
                "<h3>HackiForge v1.0</h3>"
                "<p>Automated OpenCore EFI Builder with All-Working Native macOS Auto-Selection.</p>"
                "<p><b>Open-Source Credits &amp; Attribution:</b><br>"
                "• <b>Acidanthera</b> — OpenCorePkg, Lilu, VirtualSMC, WhateverGreen, AppleALC<br>"
                "• <b>lzhoang2801</b> — Hardware-Sniffer-CLI &amp; OpCore-Simplify methodology<br>"
                "• <b>CorpNewt</b> — SSDTTime &amp; Hackintosh automation tools<br>"
                "• <b>Dortania</b> — OpenCore Install Guide &amp; hardware compatibility standards<br>"
                "• <b>OpenIntelWireless</b> — AirportItlwm, itlwm, IntelBluetoothFirmware<br>"
                "• <b>ChefKissInc</b> — NootRX &amp; NootedRed</p>"
                "<p>Licensed under the MIT License.</p>"
            ),
        )


def launch_gui(argv: list[str] | None = None) -> int:
    """Create QApplication, load ui/styles.qss, and launch MainWindow."""
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("HackiForge")
    qss_path = resource_path("ui/styles.qss")
    if qss_path.exists():
        app.setStyleSheet(qss_path.read_text(encoding="utf-8"))
    window = MainWindow()
    window.show()
    return app.exec()
