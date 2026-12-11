"""BIOS Guide Page: brand-specific interactive BIOS settings checklist."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)


def _default_bios_guides_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
    return base / "data" / "bios_guides.json"


class BiosPage(QWidget):
    """Displays brand-specific BIOS checklists loaded from data/bios_guides.json."""

    def __init__(
        self,
        guides_path: Path | str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        path = Path(guides_path) if guides_path else _default_bios_guides_path()
        self.guides: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 20)
        layout.setSpacing(14)

        header = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Motherboard BIOS Checklist")
        title.setProperty("class", "PageTitle")
        subtitle = QLabel(
            "Verify these UEFI/BIOS settings before booting your OpenCore USB."
        )
        subtitle.setProperty("class", "PageSubtitle")
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header.addLayout(title_col)
        header.addStretch()

        self.brand_combo = QComboBox()
        self.brand_combo.setMinimumWidth(160)
        for brand in self.guides.get("brands", {}).keys():
            self.brand_combo.addItem(brand)
        self.brand_combo.currentTextChanged.connect(self._render_brand)
        brand_lbl = QLabel("Motherboard:")
        brand_lbl.setProperty("class", "Muted")
        header.addWidget(brand_lbl)
        header.addWidget(self.brand_combo)
        layout.addLayout(header)

        meta_row = QHBoxLayout()
        self.key_badge = QLabel("BIOS Key: Delete")
        self.key_badge.setProperty("class", "Badge")
        self.key_badge.setProperty("status", "accent")
        self.meta_label = QLabel("")
        self.meta_label.setProperty("class", "Muted")
        self.meta_label.setWordWrap(True)
        meta_row.addWidget(self.key_badge)
        meta_row.addWidget(self.meta_label, stretch=1)
        layout.addLayout(meta_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        self.checklist_host = QWidget()
        self.checklist_layout = QVBoxLayout(self.checklist_host)
        self.checklist_layout.setContentsMargins(0, 0, 6, 0)
        self.checklist_layout.setSpacing(12)
        scroll.setWidget(self.checklist_host)
        layout.addWidget(scroll, stretch=1)

        if self.brand_combo.count() > 0:
            self._render_brand(self.brand_combo.currentText())

    def select_brand_for_manufacturer(self, manufacturer: str) -> None:
        """Auto-select a matching brand if detected from Report.json."""
        lower = manufacturer.lower()
        for idx in range(self.brand_combo.count()):
            brand = self.brand_combo.itemText(idx)
            if brand.lower() in lower or any(part in lower for part in brand.lower().split("/")):
                self.brand_combo.setCurrentIndex(idx)
                return

    def _clear_checklist(self) -> None:
        while self.checklist_layout.count():
            item = self.checklist_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def _render_brand(self, brand_name: str) -> None:
        self._clear_checklist()
        brand_info = self.guides.get("brands", {}).get(brand_name, {})
        bios_key = brand_info.get("bios_key", "Delete / F2")
        notes = brand_info.get("notes", "")
        self.key_badge.setText(f"BIOS Key: {bios_key}")
        self.meta_label.setText(notes)

        brand_card = QFrame()
        brand_card.setProperty("class", "Card")
        b_layout = QVBoxLayout(brand_card)
        b_layout.setContentsMargins(18, 16, 18, 16)
        b_layout.setSpacing(8)
        b_title = QLabel(f"{brand_name} Recommended Settings")
        b_title.setProperty("class", "SectionTitle")
        b_layout.addWidget(b_title)

        for entry in brand_info.get("settings", []):
            cb = QCheckBox(f"{entry['path']}  →  {entry['value']}")
            b_layout.addWidget(cb)
        self.checklist_layout.addWidget(brand_card)

        common = self.guides.get("common", {})
        common_card = QFrame()
        common_card.setProperty("class", "Card")
        c_layout = QVBoxLayout(common_card)
        c_layout.setContentsMargins(18, 16, 18, 16)
        c_layout.setSpacing(6)

        c_title = QLabel("Universal Hackintosh BIOS Rules")
        c_title.setProperty("class", "SectionTitle")
        c_layout.addWidget(c_title)

        for item in common.get("disable", []):
            c_layout.addWidget(QCheckBox(f"[DISABLE]  {item}"))
        for item in common.get("enable", []):
            c_layout.addWidget(QCheckBox(f"[ENABLE]   {item}"))

        self.checklist_layout.addWidget(common_card)
        self.checklist_layout.addStretch()
