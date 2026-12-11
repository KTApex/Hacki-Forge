"""Bootable USB Page: safety shield banner, removable USB picker, and flash trigger."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.usb_creator import USBDrive


class UsbPage(QWidget):
    """Safe removable-USB selector and bootable recovery creator page."""

    refresh_drives_requested = Signal()
    flash_usb_requested = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._drives: list[USBDrive] = []
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 20)
        layout.setSpacing(16)

        title = QLabel("Create Bootable macOS Recovery USB")
        title.setProperty("class", "PageTitle")
        subtitle = QLabel(
            "Downloads the auto-selected macOS Recovery image directly from Apple via macrecovery.py, "
            "formats a removable USB drive as GPT + FAT32, and copies your validated EFI."
        )
        subtitle.setProperty("class", "PageSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # Safety Shield Card
        shield = QFrame()
        shield.setProperty("class", "SafetyCard")
        s_layout = QVBoxLayout(shield)
        s_layout.setContentsMargins(18, 12, 18, 12)
        s_title = QLabel("🛡  Hard Safety Guard Active")
        s_title.setProperty("class", "SectionTitle")
        s_body = QLabel(
            "Only removable USB drives (BusType == USB, IsSystem == False, IsBoot == False) are listed. "
            "Internal NVMe/SATA disks and C:\\ are strictly blocked at the backend."
        )
        s_body.setProperty("class", "Muted")
        s_body.setWordWrap(True)
        s_layout.addWidget(s_title)
        s_layout.addWidget(s_body)
        layout.addWidget(shield)

        # USB Picker & Flash Card
        card = QFrame()
        card.setProperty("class", "Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 18, 20, 18)
        card_layout.setSpacing(14)

        picker_label = QLabel("Target Removable USB Drive")
        picker_label.setProperty("class", "SectionTitle")
        card_layout.addWidget(picker_label)

        picker_row = QHBoxLayout()
        picker_row.setSpacing(10)

        self.drive_combo = QComboBox()
        self.drive_combo.setMinimumWidth(360)

        self.refresh_btn = QPushButton("↻  Refresh USB Drives")
        self.refresh_btn.setProperty("class", "SecondaryButton")
        self.refresh_btn.clicked.connect(self.refresh_drives_requested.emit)

        picker_row.addWidget(self.drive_combo, stretch=1)
        picker_row.addWidget(self.refresh_btn)
        card_layout.addLayout(picker_row)

        action_row = QHBoxLayout()
        self.flash_btn = QPushButton("⚡  Download Recovery && Format USB")
        self.flash_btn.setProperty("class", "DangerButton")
        self.flash_btn.setEnabled(False)
        self.flash_btn.clicked.connect(self._confirm_and_flash)
        action_row.addWidget(self.flash_btn)
        action_row.addStretch()
        card_layout.addLayout(action_row)

        self.status_label = QLabel(
            "Build a valid EFI first, then refresh and choose a removable USB drive."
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

    def set_drives(self, drives: list[USBDrive], efi_ready: bool) -> None:
        self._drives = list(drives)
        self.drive_combo.clear()
        if not self._drives:
            self.drive_combo.addItem("No removable USB drives detected")
            self.flash_btn.setEnabled(False)
            return

        for drive in self._drives:
            letter = f"{drive.drive_letter}:\\" if drive.drive_letter else "Unmounted"
            label = f"Disk {drive.disk_number} — {drive.friendly_name} ({drive.size_gb:.1f} GB, {letter})"
            self.drive_combo.addItem(label, userData=drive.disk_number)

        self.flash_btn.setEnabled(efi_ready)

    def _confirm_and_flash(self) -> None:
        idx = self.drive_combo.currentIndex()
        if idx < 0 or idx >= len(self._drives):
            return
        drive = self._drives[idx]
        reply = QMessageBox.warning(
            self,
            "Confirm USB Format",
            (
                f"ALL DATA on Disk {drive.disk_number} ({drive.friendly_name}, "
                f"{drive.size_gb:.1f} GB) will be permanently erased and formatted as GPT + FAT32.\n\n"
                "Are you sure you want to continue?"
            ),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.flash_usb_requested.emit(drive.disk_number)

    def set_busy(self, busy: bool, status_text: str | None = None) -> None:
        self.refresh_btn.setEnabled(not busy)
        self.drive_combo.setEnabled(not busy)
        self.flash_btn.setEnabled(not busy and bool(self._drives))
        if status_text is not None:
            self.status_label.setText(status_text)

    def set_progress(self, value: int) -> None:
        self.progress_bar.setValue(max(0, min(100, value)))
