"""Scan Page: premium hero welcome, workflow steps, asset sync, and PC scan."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class ScanPage(QWidget):
    """Landing page for updating runtime assets and scanning PC hardware."""

    check_assets_requested = Signal()
    scan_pc_requested = Signal()
    import_report_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(18)

        # Hero Welcome Card
        hero = QFrame()
        hero.setProperty("class", "HeroCard")
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(24, 22, 24, 22)
        hero_layout.setSpacing(8)

        pill_row = QHBoxLayout()
        mode_pill = QLabel("ALL-WORKING NATIVE ENGINE")
        mode_pill.setProperty("class", "Badge")
        mode_pill.setProperty("status", "accent")
        pill_row.addWidget(mode_pill)
        pill_row.addStretch()
        hero_layout.addLayout(pill_row)

        title = QLabel("Build a Zero-Compromise OpenCore EFI")
        title.setProperty("class", "PageTitle")
        subtitle = QLabel(
            "HackiForge scans your PC, calculates the highest macOS release where GPU, Wi-Fi, Audio, "
            "and CPU work natively, builds a validated OpenCore EFI, and flashes a safe Recovery USB."
        )
        subtitle.setProperty("class", "PageSubtitle")
        subtitle.setWordWrap(True)
        hero_layout.addWidget(title)
        hero_layout.addWidget(subtitle)
        layout.addWidget(hero)

        # 3-Step Visual Workflow Strip
        steps_row = QHBoxLayout()
        steps_row.setSpacing(12)
        for num, heading, desc in (
            ("01", "Sync & Scan", "Fetch OpenCore + kexts & detect PCI hardware"),
            ("02", "Build & Validate", "Generate plistlib config & pass ocvalidate 0 errors"),
            ("03", "Flash & Boot", "Safe removable-USB recovery + BIOS checklist"),
        ):
            step_card = QFrame()
            step_card.setProperty("class", "StepPill")
            s_layout = QVBoxLayout(step_card)
            s_layout.setContentsMargins(16, 14, 16, 14)
            s_layout.setSpacing(4)
            s_head = QLabel(f"{num}  •  {heading}")
            s_head.setProperty("class", "SectionTitle")
            s_desc = QLabel(desc)
            s_desc.setProperty("class", "Muted")
            s_desc.setWordWrap(True)
            s_layout.addWidget(s_head)
            s_layout.addWidget(s_desc)
            steps_row.addWidget(step_card)
        layout.addLayout(steps_row)

        # Primary Action Card
        card = QFrame()
        card.setProperty("class", "Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(22, 20, 22, 20)
        card_layout.setSpacing(14)

        step_label = QLabel("Start Hardware Discovery")
        step_label.setProperty("class", "SectionTitle")
        card_layout.addWidget(step_label)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)

        self.scan_btn = QPushButton("⚡  Scan My PC")
        self.scan_btn.setProperty("class", "PrimaryButton")
        self.scan_btn.clicked.connect(self.scan_pc_requested.emit)

        self.update_assets_btn = QPushButton("↓  Check / Update Assets")
        self.update_assets_btn.setProperty("class", "SecondaryButton")
        self.update_assets_btn.clicked.connect(self.check_assets_requested.emit)

        self.import_btn = QPushButton("📂  Import Report.json…")
        self.import_btn.setProperty("class", "SecondaryButton")
        self.import_btn.clicked.connect(self._on_import_clicked)

        btn_row.addWidget(self.scan_btn)
        btn_row.addWidget(self.update_assets_btn)
        btn_row.addWidget(self.import_btn)
        btn_row.addStretch()
        card_layout.addLayout(btn_row)

        self.status_label = QLabel(
            "Ready. Click 'Check / Update Assets' on first launch, then 'Scan My PC'."
        )
        self.status_label.setProperty("class", "Muted")
        self.status_label.setWordWrap(True)
        card_layout.addWidget(self.status_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        card_layout.addWidget(self.progress_bar)

        layout.addWidget(card)
        layout.addStretch()

    def _on_import_clicked(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Hardware-Sniffer Report.json",
            str(Path.cwd()),
            "JSON Files (*.json);;All Files (*)",
        )
        if file_path:
            self.import_report_requested.emit(file_path)

    def set_busy(self, busy: bool, status_text: str | None = None) -> None:
        self.update_assets_btn.setEnabled(not busy)
        self.scan_btn.setEnabled(not busy)
        self.import_btn.setEnabled(not busy)
        if status_text is not None:
            self.status_label.setText(status_text)

    def set_progress(self, value: int) -> None:
        self.progress_bar.setValue(max(0, min(100, value)))
