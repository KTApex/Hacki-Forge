"""Compatibility Report Page with styled hero summary, pill badges, and mode toggle."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.rule_engine import CompatibilityReport, SelectionMode
from core.scanner import HardwareProfile


class ReportPage(QWidget):
    """Displays hardware compatibility badges, selected macOS version, and mode toggle."""

    mode_changed = Signal(object)
    proceed_to_build = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 20)
        layout.setSpacing(14)

        header_row = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Compatibility Report")
        title.setProperty("class", "PageTitle")
        subtitle = QLabel(
            "Per-component native macOS assessment, SMBIOS match, and mode selector."
        )
        subtitle.setProperty("class", "PageSubtitle")
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header_row.addLayout(title_col)
        header_row.addStretch()

        # Mode Toggle Card
        mode_card = QFrame()
        mode_card.setProperty("class", "Card")
        mode_layout = QHBoxLayout(mode_card)
        mode_layout.setContentsMargins(14, 8, 14, 8)
        mode_layout.setSpacing(14)

        self.native_radio = QRadioButton("All-Working Native")
        self.native_radio.setChecked(True)
        self.latest_radio = QRadioButton("Latest Supported")
        self.native_radio.toggled.connect(self._on_mode_toggled)
        mode_layout.addWidget(self.native_radio)
        mode_layout.addWidget(self.latest_radio)
        header_row.addWidget(mode_card)
        layout.addLayout(header_row)

        # Summary Hero Card
        summary_card = QFrame()
        summary_card.setProperty("class", "HeroCard")
        summary_layout = QHBoxLayout(summary_card)
        summary_layout.setContentsMargins(22, 18, 22, 18)
        summary_layout.setSpacing(28)

        self.macos_value = self._make_stat(summary_layout, "TARGET MACOS", "—", hero=True)
        self.smbios_value = self._make_stat(summary_layout, "RECOMMENDED SMBIOS", "—")
        self.limiter_value = self._make_stat(summary_layout, "LIMITING COMPONENT", "—")

        summary_layout.addStretch()
        self.overall_badge = QLabel("NO SCAN")
        self.overall_badge.setProperty("class", "Badge")
        self.overall_badge.setProperty("status", "neutral")
        self.overall_badge.setAlignment(Qt.AlignCenter)
        summary_layout.addWidget(self.overall_badge)
        layout.addWidget(summary_card)

        # Component Table with Pill Badges
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Subsystem", "Hardware", "PCI ID", "Native Max", "Status", "Notes"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.NoSelection)
        layout.addWidget(self.table, stretch=1)

        # Warnings Card
        self.warnings_card = QFrame()
        self.warnings_card.setProperty("class", "WarningCard")
        w_layout = QVBoxLayout(self.warnings_card)
        w_layout.setContentsMargins(16, 10, 16, 10)
        self.warnings_label = QLabel("")
        self.warnings_label.setProperty("class", "Muted")
        self.warnings_label.setWordWrap(True)
        w_layout.addWidget(self.warnings_label)
        self.warnings_card.setVisible(False)
        layout.addWidget(self.warnings_card)

        footer = QHBoxLayout()
        footer.addStretch()
        self.build_next_btn = QPushButton("Continue to Build EFI  →")
        self.build_next_btn.setProperty("class", "PrimaryButton")
        self.build_next_btn.setEnabled(False)
        self.build_next_btn.clicked.connect(self.proceed_to_build.emit)
        footer.addWidget(self.build_next_btn)
        layout.addLayout(footer)

    @staticmethod
    def _make_stat(
        parent_layout: QHBoxLayout,
        label_text: str,
        value_text: str,
        hero: bool = False,
    ) -> QLabel:
        col = QVBoxLayout()
        col.setSpacing(3)
        lbl = QLabel(label_text)
        lbl.setProperty("class", "Muted")
        val = QLabel(value_text)
        val.setProperty("class", "HeroValue" if hero else "SectionTitle")
        col.addWidget(lbl)
        col.addWidget(val)
        parent_layout.addLayout(col)
        return val

    @staticmethod
    def _make_badge_cell(status: str, text: str) -> QWidget:
        wrapper = QWidget()
        wrapper.setStyleSheet("background: transparent;")
        h = QHBoxLayout(wrapper)
        h.setContentsMargins(6, 4, 6, 4)
        h.setAlignment(Qt.AlignCenter)
        badge = QLabel(text)
        badge.setProperty("class", "Badge")
        badge.setProperty("status", status)
        h.addWidget(badge)
        return wrapper

    def _on_mode_toggled(self, checked: bool) -> None:
        mode = SelectionMode.ALL_WORKING_NATIVE if checked else SelectionMode.LATEST_SUPPORTED
        self.mode_changed.emit(mode)

    def current_mode(self) -> SelectionMode:
        return (
            SelectionMode.ALL_WORKING_NATIVE
            if self.native_radio.isChecked()
            else SelectionMode.LATEST_SUPPORTED
        )

    def update_report(self, profile: HardwareProfile, report: CompatibilityReport) -> None:
        self.macos_value.setText(report.selected_macos_name)
        self.smbios_value.setText(report.recommended_smbios)
        self.limiter_value.setText(report.limiting_component)

        if report.is_compatible:
            status = "yellow" if report.warnings else "green"
            text = "COMPATIBLE (NOTES)" if report.warnings else "ALL-WORKING READY"
        else:
            status = "red"
            text = "INCOMPATIBLE"

        self.overall_badge.setText(text)
        self.overall_badge.setProperty("status", status)
        self.overall_badge.style().unpolish(self.overall_badge)
        self.overall_badge.style().polish(self.overall_badge)

        rows = list(report.components)
        storage_rows = profile.storage
        self.table.setRowCount(len(rows) + len(storage_rows))

        label_map = {"green": "NATIVE", "yellow": "WORKAROUND", "red": "UNSUPPORTED"}
        for row_idx, comp in enumerate(rows):
            self.table.setItem(row_idx, 0, QTableWidgetItem(comp.category))
            self.table.setItem(row_idx, 1, QTableWidgetItem(comp.name))
            self.table.setItem(row_idx, 2, QTableWidgetItem(comp.pci_id or "—"))
            native_str = f"macOS {comp.native_max}" if comp.native_max else "N/A"
            self.table.setItem(row_idx, 3, QTableWidgetItem(native_str))
            self.table.setCellWidget(
                row_idx,
                4,
                self._make_badge_cell(comp.status, label_map.get(comp.status, comp.status.upper())),
            )
            self.table.setItem(row_idx, 5, QTableWidgetItem(comp.notes or "Full native support"))

        offset = len(rows)
        for s_idx, dev in enumerate(storage_rows):
            self.table.setItem(offset + s_idx, 0, QTableWidgetItem("Storage"))
            self.table.setItem(offset + s_idx, 1, QTableWidgetItem(dev.name))
            self.table.setItem(offset + s_idx, 2, QTableWidgetItem(dev.pci_id or "—"))
            self.table.setItem(offset + s_idx, 3, QTableWidgetItem("macOS 26"))
            self.table.setCellWidget(offset + s_idx, 4, self._make_badge_cell("green", "NATIVE"))
            self.table.setItem(offset + s_idx, 5, QTableWidgetItem("NVMe / Storage controller"))

        messages = list(report.blocking_reasons) + list(report.warnings)
        self.warnings_label.setText("\n".join(f"• {m}" for m in messages) if messages else "")
        self.warnings_card.setVisible(bool(messages))
        self.build_next_btn.setEnabled(report.is_compatible)
