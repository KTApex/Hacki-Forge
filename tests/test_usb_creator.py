"""Unit tests for USBCreator (macrecovery.py & safe removable-USB detection/guards)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from core.usb_creator import UnsafeDriveError, USBCreator


def test_list_usb_drives_excludes_internal_and_system_disks() -> None:
    """list_usb_drives parses PowerShell JSON and filters out NVMe/SATA/system/C: drives."""
    mock_disks = [
        {
            "Number": 0,
            "FriendlyName": "Samsung SSD 980 PRO 1TB",
            "Size": 1000204886016,
            "BusType": "NVMe",
            "IsSystem": True,
            "IsBoot": True,
            "DriveLetter": "C",
        },
        {
            "Number": 1,
            "FriendlyName": "WDC WD20EZBX SATA",
            "Size": 2000398934016,
            "BusType": "SATA",
            "IsSystem": False,
            "IsBoot": False,
            "DriveLetter": "D",
        },
        {
            "Number": 2,
            "FriendlyName": "SanDisk Ultra USB 3.0",
            "Size": 32 * (1024**3),
            "BusType": "USB",
            "IsSystem": False,
            "IsBoot": False,
            "DriveLetter": "E",
        },
    ]

    completed = subprocess.CompletedProcess(
        args=["powershell"],
        returncode=0,
        stdout=json.dumps(mock_disks),
        stderr="",
    )

    creator = USBCreator()
    with patch("core.usb_creator.subprocess.run", return_value=completed):
        drives = creator.list_usb_drives()

    assert len(drives) == 1
    assert drives[0].disk_number == 2
    assert drives[0].friendly_name == "SanDisk Ultra USB 3.0"
    assert drives[0].bus_type == "USB"
    assert drives[0].drive_letter == "E"
    assert drives[0].size_gb == 32.0


def test_format_and_flash_blocks_system_c_drive_and_non_usb(tmp_path: Path) -> None:
    """format_and_flash hard-blocks NVMe/system/C: disks with UnsafeDriveError."""
    efi_dir = tmp_path / "EFI"
    rec_dir = tmp_path / "com.apple.recovery.boot"
    efi_dir.mkdir()
    rec_dir.mkdir()

    system_disk_json = json.dumps(
        {
            "Number": 0,
            "FriendlyName": "Samsung NVMe System Disk",
            "Size": 512 * (1024**3),
            "BusType": "NVMe",
            "IsSystem": True,
            "IsBoot": True,
            "DriveLetter": "C",
        }
    )
    query_proc = subprocess.CompletedProcess(
        args=["powershell"],
        returncode=0,
        stdout=system_disk_json,
        stderr="",
    )

    creator = USBCreator()
    with (
        patch.object(USBCreator, "is_admin", return_value=True),
        patch("core.usb_creator.subprocess.run", return_value=query_proc) as mock_run,
    ):
        with pytest.raises(UnsafeDriveError, match="SAFETY BLOCK"):
            creator.format_and_flash(
                disk_number=0,
                efi_dir=efi_dir,
                recovery_dir=rec_dir,
                confirmed=True,
            )
        # Only the read-only Get-Disk verification should have been called, never Clear-Disk
        assert mock_run.call_count == 1
        assert "Clear-Disk" not in " ".join(mock_run.call_args.args[0])


def test_format_and_flash_requires_confirmation_and_admin(tmp_path: Path) -> None:
    """format_and_flash enforces explicit confirmation and Windows Admin elevation."""
    efi_dir = tmp_path / "EFI"
    rec_dir = tmp_path / "com.apple.recovery.boot"
    efi_dir.mkdir()
    rec_dir.mkdir()

    creator = USBCreator()
    with pytest.raises(ValueError, match="confirmation"):
        creator.format_and_flash(2, efi_dir, rec_dir, confirmed=False)

    with patch.object(USBCreator, "is_admin", return_value=False):
        with pytest.raises(PermissionError, match="Administrator"):
            creator.format_and_flash(2, efi_dir, rec_dir, confirmed=True)


def test_download_recovery_builds_exact_macrecovery_command(tmp_path: Path) -> None:
    """download_recovery invokes macrecovery.py with the exact Board-ID & MLB from macos_board_ids.json."""
    fake_script = tmp_path / "macrecovery.py"
    fake_script.write_text("# mock macrecovery", encoding="utf-8")

    logs: list[str] = []
    creator = USBCreator(macrecovery_path=fake_script, log_callback=logs.append)

    def _fake_macrecovery_run(cmd, **kwargs):
        out_idx = cmd.index("-o") + 1
        rec_dir = Path(cmd[out_idx])
        (rec_dir / "BaseSystem.dmg").write_bytes(b"DMG")
        (rec_dir / "BaseSystem.chunklist").write_bytes(b"CHUNK")
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout="Downloading BaseSystem.dmg...\nDone.\n",
            stderr="",
        )

    with patch("core.usb_creator.subprocess.run", side_effect=_fake_macrecovery_run) as mock_run:
        result_dir = creator.download_recovery(macos_version=14, output_dir=tmp_path / "out")

    assert result_dir.name == "com.apple.recovery.boot"
    assert (result_dir / "BaseSystem.dmg").exists()
    assert (result_dir / "BaseSystem.chunklist").exists()

    called_cmd = mock_run.call_args.args[0]
    assert str(fake_script) in called_cmd
    assert "-b" in called_cmd and "Mac-226CB3C6A851A671" in called_cmd
    assert "-m" in called_cmd and "00000000000000000" in called_cmd
    assert "-os" in called_cmd and "latest" in called_cmd
    assert called_cmd[-1] == "download"
    assert any("Downloading BaseSystem.dmg" in line for line in logs)
