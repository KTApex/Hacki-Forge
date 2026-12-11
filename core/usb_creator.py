"""Bootable macOS Recovery USB Creator with strict removable-USB safety guards."""

from __future__ import annotations

import ctypes
import json
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

DEFAULT_BOARD_IDS_PATH = (
    Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    / "data"
    / "macos_board_ids.json"
)


class UnsafeDriveError(ValueError):
    """Raised when an operation attempts to target a non-USB, system, or boot disk."""


class USBCreationError(RuntimeError):
    """Raised when recovery download or USB flashing fails."""


@dataclass
class USBDrive:
    """Metadata for a detected Windows removable USB drive."""

    disk_number: int
    friendly_name: str
    size_gb: float
    bus_type: str
    drive_letter: str = ""
    is_system: bool = False
    is_boot: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class USBCreationResult:
    """Result of formatting and flashing a bootable Hackintosh USB."""

    success: bool
    drive_letter: str
    efi_copied: bool
    recovery_copied: bool
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class USBCreator:
    """Downloads macOS recovery images via macrecovery.py and safely creates GPT+FAT32 USBs."""

    def __init__(
        self,
        cache_dir: Path | str = Path("cache"),
        board_ids_path: Path | str = DEFAULT_BOARD_IDS_PATH,
        macrecovery_path: Path | str | None = None,
        log_callback: Callable[[str], None] | None = None,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.board_ids_path = Path(board_ids_path)
        self.macrecovery_path = Path(macrecovery_path) if macrecovery_path else None
        self.log_callback = log_callback
        self.board_ids: dict[str, Any] = json.loads(
            self.board_ids_path.read_text(encoding="utf-8")
        )["versions"]

    def _log(self, message: str) -> None:
        if self.log_callback:
            self.log_callback(message)

    def get_board_info(self, macos_version: int) -> dict[str, Any]:
        """Look up Apple Board-ID and MLB for the given macOS major version."""
        entry = self.board_ids.get(str(macos_version))
        if not entry:
            raise ValueError(
                f"Unsupported macOS version '{macos_version}' in {self.board_ids_path}"
            )
        return entry

    def resolve_macrecovery(self) -> Path | None:
        """Locate macrecovery.py from explicit path or local OpenCore cache."""
        if self.macrecovery_path and self.macrecovery_path.exists():
            return self.macrecovery_path

        candidates = [
            self.cache_dir / "OpenCore" / "Utilities" / "macrecovery" / "macrecovery.py",
            self.cache_dir / "tool" / "OpenCorePkg" / "Utilities" / "macrecovery" / "macrecovery.py",
        ]
        for candidate in candidates:
            if candidate.exists():
                return candidate

        if self.cache_dir.exists():
            matches = list(self.cache_dir.rglob("macrecovery.py"))
            if matches:
                return matches[0]
        return None

    def build_macrecovery_command(
        self,
        macos_version: int,
        recovery_dir: Path,
        macrecovery_script: Path,
    ) -> list[str]:
        """Build the exact macrecovery.py CLI command for a macOS version."""
        info = self.get_board_info(macos_version)
        cmd = [
            sys.executable,
            str(macrecovery_script),
            "-b",
            str(info["board_id"]),
            "-m",
            str(info["mlb"]),
        ]
        os_type = str(info.get("os_type", "default"))
        if os_type and os_type != "default":
            cmd.extend(["-os", os_type])
        cmd.extend(["-o", str(recovery_dir), "download"])
        return cmd

    def download_recovery(
        self,
        macos_version: int,
        output_dir: Path | str,
        timeout: int = 1800,
        force: bool = False,
    ) -> Path:
        """Run macrecovery.py to download BaseSystem/RecoveryImage + chunklist."""
        out_root = Path(output_dir)
        recovery_dir = (
            out_root
            if out_root.name == "com.apple.recovery.boot"
            else out_root / "com.apple.recovery.boot"
        )
        recovery_dir.mkdir(parents=True, exist_ok=True)

        has_cached_dmg = any(
            (recovery_dir / name).exists()
            for name in ("BaseSystem.dmg", "RecoveryImage.dmg")
        )
        has_cached_chunklist = any(recovery_dir.glob("*.chunklist"))
        if not force and has_cached_dmg and has_cached_chunklist:
            self._log(f"[recovery] Reusing cached recovery image in {recovery_dir}")
            return recovery_dir

        script = self.resolve_macrecovery()
        if not script:
            raise USBCreationError(
                "macrecovery.py not found. Download OpenCorePkg assets first."
            )

        cmd = self.build_macrecovery_command(macos_version, recovery_dir, script)
        self._log(f"[recovery] Running: {' '.join(cmd)}")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        try:
            completed = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=creationflags,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise USBCreationError(f"macrecovery.py execution failed: {exc}") from exc

        for stream in (completed.stdout, completed.stderr):
            if stream:
                for line in stream.splitlines():
                    if line.strip():
                        self._log(line.strip())

        if completed.returncode != 0:
            raise USBCreationError(
                f"macrecovery.py exited with code {completed.returncode}: "
                f"{completed.stderr.strip() or completed.stdout.strip()}"
            )

        has_dmg = any(
            (recovery_dir / name).exists()
            for name in ("BaseSystem.dmg", "RecoveryImage.dmg")
        )
        has_chunklist = any(recovery_dir.glob("*.chunklist"))
        if not (has_dmg and has_chunklist):
            raise USBCreationError(
                f"Recovery download incomplete in {recovery_dir}: missing .dmg or .chunklist."
            )

        self._log(f"[recovery] Downloaded macOS {macos_version} recovery to {recovery_dir}")
        return recovery_dir

    @staticmethod
    def is_admin() -> bool:
        """Return True if the current Windows process has Administrator privileges."""
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except (AttributeError, OSError):
            return False

    def list_usb_drives(self) -> list[USBDrive]:
        """List removable USB drives only via PowerShell Get-Disk, strictly excluding internal/system disks."""
        ps_script = (
            "Get-Disk | Where-Object { $_.BusType -eq 'USB' -and $_.IsSystem -eq $false -and $_.IsBoot -eq $false } "
            "| ForEach-Object { "
            "$dl = (Get-Partition -DiskNumber $_.Number -ErrorAction SilentlyContinue "
            "| Where-Object { $_.DriveLetter } | Select-Object -First 1 -ExpandProperty DriveLetter); "
            "[PSCustomObject]@{ "
            "Number=$_.Number; FriendlyName=$_.FriendlyName; Size=$_.Size; "
            "BusType=$_.BusType; IsSystem=$_.IsSystem; IsBoot=$_.IsBoot; DriveLetter=$dl "
            "} } | ConvertTo-Json -Compress"
        )
        completed = self._run_powershell(ps_script)
        if completed.returncode != 0:
            raise USBCreationError(
                f"Failed to enumerate USB drives: {completed.stderr.strip()}"
            )

        raw = (completed.stdout or "").strip()
        if not raw:
            return []

        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise USBCreationError(f"Invalid JSON from Get-Disk: {exc}") from exc

        items = parsed if isinstance(parsed, list) else [parsed]
        drives: list[USBDrive] = []
        for item in items:
            drive = self._parse_disk_record(item)
            if self._is_safe_usb_record(drive):
                drives.append(drive)
        return drives

    def _query_disk(self, disk_number: int) -> USBDrive:
        """Query a specific disk number via PowerShell for live safety re-verification."""
        ps_script = (
            f"$d = Get-Disk -Number {int(disk_number)}; "
            "$dl = (Get-Partition -DiskNumber $d.Number -ErrorAction SilentlyContinue "
            "| Where-Object { $_.DriveLetter } | Select-Object -First 1 -ExpandProperty DriveLetter); "
            "[PSCustomObject]@{ "
            "Number=$d.Number; FriendlyName=$d.FriendlyName; Size=$d.Size; "
            "BusType=$d.BusType; IsSystem=$d.IsSystem; IsBoot=$d.IsBoot; DriveLetter=$dl "
            "} | ConvertTo-Json -Compress"
        )
        completed = self._run_powershell(ps_script)
        if completed.returncode != 0 or not (completed.stdout or "").strip():
            raise UnsafeDriveError(
                f"Unable to verify target disk {disk_number}: {completed.stderr.strip()}"
            )

        try:
            record = json.loads(completed.stdout.strip())
        except json.JSONDecodeError as exc:
            raise UnsafeDriveError(f"Malformed disk metadata for disk {disk_number}: {exc}") from exc

        return self._parse_disk_record(record)

    @staticmethod
    def _parse_disk_record(item: dict[str, Any]) -> USBDrive:
        size_bytes = float(item.get("Size") or 0)
        size_gb = round(size_bytes / (1024**3), 2)
        dl_raw = item.get("DriveLetter")
        drive_letter = str(dl_raw).strip().upper().rstrip(":\\") if dl_raw else ""
        return USBDrive(
            disk_number=int(item.get("Number", -1)),
            friendly_name=str(item.get("FriendlyName") or "Unknown Disk"),
            size_gb=size_gb,
            bus_type=str(item.get("BusType") or ""),
            drive_letter=drive_letter,
            is_system=bool(item.get("IsSystem", True)),
            is_boot=bool(item.get("IsBoot", True)),
        )

    @staticmethod
    def _is_safe_usb_record(drive: USBDrive) -> bool:
        if drive.bus_type.upper() != "USB":
            return False
        if drive.is_system or drive.is_boot:
            return False
        if drive.drive_letter.upper().rstrip(":\\") == "C":
            return False
        return True

    def verify_safe_target(self, disk_number: int) -> USBDrive:
        """Hard safety guard: re-verify disk is removable USB, non-system, non-boot, and not C:\\."""
        drive = self._query_disk(disk_number)
        if not self._is_safe_usb_record(drive):
            raise UnsafeDriveError(
                f"SAFETY BLOCK: Disk {drive.disk_number} ({drive.friendly_name}, "
                f"BusType={drive.bus_type}, IsSystem={drive.is_system}, "
                f"IsBoot={drive.is_boot}, Drive={drive.drive_letter or 'N/A'}) "
                "is not a safe removable USB drive."
            )
        return drive

    def format_and_flash(
        self,
        disk_number: int,
        efi_dir: Path | str,
        recovery_dir: Path | str,
        confirmed: bool = False,
        volume_label: str = "HACKIFORGE",
    ) -> USBCreationResult:
        """Format a verified USB drive as GPT + FAT32 and copy EFI + com.apple.recovery.boot."""
        if not confirmed:
            raise ValueError(
                "Explicit user confirmation (confirmed=True) is required before formatting a USB drive."
            )

        if not self.is_admin():
            raise PermissionError(
                "Administrator privileges are required to format and partition a USB drive."
            )

        efi_src = Path(efi_dir)
        recovery_src = Path(recovery_dir)
        if not efi_src.exists():
            raise USBCreationError(f"EFI directory not found: {efi_src}")
        if not recovery_src.exists():
            raise USBCreationError(f"Recovery directory not found: {recovery_src}")

        # Hard safety guard before any destructive command
        drive = self.verify_safe_target(disk_number)
        self._log(
            f"[usb] Verified safe target: Disk {drive.disk_number} "
            f"({drive.friendly_name}, {drive.size_gb} GB, BusType={drive.bus_type})"
        )

        # Windows Format-Volume FAT32 has a 32GB partition size limit
        size_flag = "-Size 32GB" if drive.size_gb > 32.0 else "-UseMaximumSize"
        safe_label = "".join(ch for ch in volume_label.upper() if ch.isalnum())[:11] or "HACKIFORGE"

        format_script = (
            f"Clear-Disk -Number {drive.disk_number} -RemoveData -RemoveOEM -Confirm:$false; "
            f"Initialize-Disk -Number {drive.disk_number} -PartitionStyle GPT -Confirm:$false; "
            f"$part = New-Partition -DiskNumber {drive.disk_number} {size_flag} -AssignDriveLetter; "
            f"Format-Volume -Partition $part -FileSystem FAT32 -NewFileSystemLabel '{safe_label}' -Confirm:$false | Out-Null; "
            "$part.DriveLetter"
        )
        self._log(f"[usb] Formatting Disk {drive.disk_number} as GPT + FAT32...")
        completed = self._run_powershell(format_script, timeout=180)
        if completed.returncode != 0:
            raise USBCreationError(
                f"Failed to format Disk {drive.disk_number}: {completed.stderr.strip()}"
            )

        assigned_letter = (completed.stdout or "").strip().splitlines()[-1].strip().upper().rstrip(":\\")
        if not assigned_letter or assigned_letter == "C":
            raise UnsafeDriveError(
                f"Invalid or unsafe target drive letter returned after format: '{assigned_letter}'"
            )

        target_root = Path(f"{assigned_letter}:\\")
        target_efi = target_root / "EFI"
        target_recovery = target_root / "com.apple.recovery.boot"

        self._log(f"[usb] Copying EFI -> {target_efi}")
        if target_efi.exists():
            shutil.rmtree(target_efi)
        shutil.copytree(efi_src, target_efi)

        self._log(f"[usb] Copying com.apple.recovery.boot -> {target_recovery}")
        if target_recovery.exists():
            shutil.rmtree(target_recovery)
        shutil.copytree(recovery_src, target_recovery)

        efi_ok = target_efi.is_dir()
        recovery_ok = target_recovery.is_dir()
        if not (efi_ok and recovery_ok):
            raise USBCreationError(
                f"Verification failed on {target_root}: EFI={efi_ok}, Recovery={recovery_ok}"
            )

        self._log(f"[usb] Bootable USB ready on {assigned_letter}:\\")
        return USBCreationResult(
            success=True,
            drive_letter=assigned_letter,
            efi_copied=efi_ok,
            recovery_copied=recovery_ok,
            message=f"Bootable macOS Recovery USB created on {assigned_letter}:\\",
        )

    @staticmethod
    def _run_powershell(script: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=creationflags,
            check=False,
        )
