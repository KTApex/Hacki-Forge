"""Build EFI Page: visual kext load chain, ocvalidate status, and EFI export."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.efi_builder import BuildResult
from core.rule_engine import CompatibilityReport


class BuildPage(QWidget):
    """Controls OpenCore EFI generation, ocvalidate.exe feedback, and EFI export."""

    build_efi_requested = Signal()
    export_efi_requested = Signal(str)
    proceed_to_usb = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 20)
        layout.setSpacing(16)

        header = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Build & Validate OpenCore EFI")
        title.setProperty("class", "PageTitle")
        subtitle = QLabel(
            "Assembles EFI/OC/config.plist with strict Lilu -> VirtualSMC load order "
            "and validates 0 errors via ocvalidate.exe."
        )
        subtitle.setProperty("class", "PageSubtitle")
        subtitle.setWordWrap(True)
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header.addLayout(title_col)
        header.addStretch()

        self.validate_badge = QLabel("NOT BUILT")
        self.validate_badge.setProperty("class", "Badge")
        self.validate_badge.setProperty("status", "neutral")
        self.validate_badge.setAlignment(Qt.AlignCenter)
        header.addWidget(self.validate_badge)
        layout.addLayout(header)

        # Plan & Action Card
        card = QFrame()
        card.setProperty("class", "Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 18, 20, 18)
        card_layout.setSpacing(12)

        self.plan_label = QLabel("Run a hardware scan first to prepare an EFI build plan.")
        self.plan_label.setWordWrap(True)
        card_layout.addWidget(self.plan_label)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)

        self.generate_btn = QPushButton("⚙  Generate && Validate EFI")
        self.generate_btn.setProperty("class", "PrimaryButton")
        self.generate_btn.setEnabled(False)
        self.generate_btn.clicked.connect(self.build_efi_requested.emit)

        self.export_btn = QPushButton("💾  Export EFI Folder…")
        self.export_btn.setProperty("class", "SecondaryButton")
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self._on_export_clicked)

        self.usb_next_btn = QPushButton("Continue to Create USB  →")
        self.usb_next_btn.setProperty("class", "SecondaryButton")
        self.usb_next_btn.setEnabled(False)
        self.usb_next_btn.clicked.connect(self.proceed_to_usb.emit)

        btn_row.addWidget(self.generate_btn)
        btn_row.addWidget(self.export_btn)
        btn_row.addWidget(self.usb_next_btn)
        btn_row.addStretch()
        card_layout.addLayout(btn_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        card_layout.addWidget(self.progress_bar)

        layout.addWidget(card)

        val_title = QLabel("ocvalidate.exe Report & Build Details")
        val_title.setProperty("class", "SectionTitle")
        layout.addWidget(val_title)

        self.details_box = QPlainTextEdit()
        self.details_box.setObjectName("LogConsole")
        self.details_box.setReadOnly(True)
        self.details_box.setPlaceholderText("ocvalidate.exe output will appear here after building EFI…")
        layout.addWidget(self.details_box, stretch=1)

    def _on_export_clicked(self) -> None:
        dest = QFileDialog.getExistingDirectory(
            self,
            "Select Destination Folder for EFI",
            str(Path.home() / "Desktop"),
        )
        if dest:
            self.export_efi_requested.emit(dest)

    def set_plan(self, report: CompatibilityReport) -> None:
        kext_chain = "  →  ".join(report.required_kexts)
        args = " ".join(report.boot_args) if report.boot_args else "-v keepsyms=1 debug=0x100"
        self.plan_label.setText(
            f"Target:  {report.selected_macos_name}   •   SMBIOS:  {report.recommended_smbios}\n"
            f"Kext Load Order:  {kext_chain}\n"
            f"Boot-Args:  {args}"
        )
        self.generate_btn.setEnabled(report.is_compatible)

    def set_busy(self, busy: bool) -> None:
        self.generate_btn.setEnabled(not busy)
        if busy:
            self.export_btn.setEnabled(False)
            self.usb_next_btn.setEnabled(False)

    def set_progress(self, value: int) -> None:
        self.progress_bar.setValue(max(0, min(100, value)))

    def show_build_result(self, result: BuildResult) -> None:
        if result.validation is None:
            status, badge_text = "yellow", "BUILT (UNVALIDATED)"
            details = f"EFI built at: {result.efi_root}\nSMBIOS: {result.smbios.model} ({result.smbios.serial})"
        elif result.validation.is_valid:
            status, badge_text = "green", "✓  OCVALIDATE: 0 ERRORS"
            details = (
                f"EFI Path:   {result.efi_root}\n"
                f"SMBIOS:     {result.smbios.model}  |  Serial: {result.smbios.serial}\n"
                f"Boot-Args:  {result.boot_args}\n\n"
                f"{result.validation.raw_output or 'No issues found.'}"
            )
        else:
            status, badge_text = "red", f"✕  OCVALIDATE: {len(result.validation.errors)} ERROR(S)"
            details = "\n".join(result.validation.errors + result.validation.warnings)
            if result.validation.raw_output:
                details = f"{details}\n\n{result.validation.raw_output}"

        self.validate_badge.setText(badge_text)
        self.validate_badge.setProperty("status", status)
        self.validate_badge.style().unpolish(self.validate_badge)
        self.validate_badge.style().polish(self.validate_badge)

        self.details_box.setPlainText(details)
        can_proceed = result.success
        self.export_btn.setEnabled(can_proceed)
        self.usb_next_btn.setEnabled(can_proceed)
