"""Unit tests for EFIBuilder (plistlib config.plist builder) and ConfigValidator."""

from __future__ import annotations

import plistlib
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from core.efi_builder import EFIBuilder, EFIBuildError, NVRAM_APPLE_BOOT_GUID
from core.rule_engine import RuleEngine, SelectionMode
from core.scanner import HardwareScanner
from core.validator import ConfigValidator

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _create_mock_sample_plist(path: Path) -> Path:
    sample = {
        "#WARNING - 1": "This is just a sample. Do NOT try loading it.",
        "#WARNING - 2": "Ensure you understand EVERY field before booting.",
        "#WARNING - 3": "In most cases recommended to use Sample.plist",
        "#WARNING - 4": "Use SampleCustom.plist only for special cases.",
        "ACPI": {"Add": [], "Quirks": {}},
        "Booter": {"Quirks": {}},
        "DeviceProperties": {"Add": {}, "Delete": {}},
        "Kernel": {"Add": [], "Patch": [], "Quirks": {}},
        "Misc": {"Boot": {}, "Debug": {}, "Security": {}},
        "NVRAM": {
            "Add": {
                NVRAM_APPLE_BOOT_GUID: {
                    "boot-args": "",
                }
            }
        },
        "PlatformInfo": {
            "Automatic": True,
            "Generic": {
                "MLB": "M0000000000000001",
                "SystemProductName": "iMac19,1",
                "SystemSerialNumber": "W00000000001",
                "SystemUUID": "00000000-0000-0000-0000-000000000000",
            },
        },
        "UEFI": {"Drivers": [], "Quirks": {}},
    }
    with path.open("wb") as handle:
        plistlib.dump(sample, handle, fmt=plistlib.FMT_XML)
    return path


def _create_dummy_kext(
    parent: Path,
    name: str,
    executable: str | None = None,
) -> Path:
    bundle = parent / f"{name}.kext"
    contents = bundle / "Contents"
    contents.mkdir(parents=True, exist_ok=True)
    info: dict[str, str] = {"CFBundleIdentifier": f"org.test.{name}"}
    if executable:
        info["CFBundleExecutable"] = executable
        macos_dir = contents / "MacOS"
        macos_dir.mkdir(parents=True, exist_ok=True)
        (macos_dir / executable).write_bytes(b"\xcf\xfa\xed\xfe")
    with (contents / "Info.plist").open("wb") as handle:
        plistlib.dump(info, handle, fmt=plistlib.FMT_XML)
    return bundle


def _create_dummy_assets(tmp_path: Path) -> tuple[Path, list[Path], list[Path], list[Path]]:
    src_dir = tmp_path / "assets"
    src_dir.mkdir(parents=True, exist_ok=True)
    sample_plist = _create_mock_sample_plist(src_dir / "Sample.plist")

    acpi_files = [
        src_dir / "SSDT-PLUG.aml",
        src_dir / "SSDT-EC.aml",
    ]
    for aml in acpi_files:
        aml.write_bytes(b"SSDT")

    driver_files = [
        src_dir / "OpenRuntime.efi",
        src_dir / "HfsPlus.efi",
    ]
    for drv in driver_files:
        drv.write_bytes(b"MZ")

    # Intentionally scrambled order (Lilu and VirtualSMC NOT first)
    kexts = [
        _create_dummy_kext(src_dir, "AirportItlwm", "AirportItlwm"),
        _create_dummy_kext(src_dir, "AppleALC", "AppleALC"),
        _create_dummy_kext(src_dir, "WhateverGreen", "WhateverGreen"),
        _create_dummy_kext(src_dir, "VirtualSMC", "VirtualSMC"),
        _create_dummy_kext(src_dir, "AppleMCEReporterDisabler", executable=None),
        _create_dummy_kext(src_dir, "Lilu", "Lilu"),
    ]
    return sample_plist, acpi_files, driver_files, kexts


def test_efi_builder_strict_kext_order_and_valid_plist(tmp_path: Path) -> None:
    """Lilu.kext must be index 0, VirtualSMC.kext index 1, #WARNING stripped, SMBIOS populated."""
    scanner = HardwareScanner()
    engine = RuleEngine()
    profile = scanner.parse_report(FIXTURES_DIR / "report_intel_ax200_nvidia.json")
    report = engine.evaluate(profile, mode=SelectionMode.ALL_WORKING_NATIVE)

    sample_plist, acpi_files, driver_files, kexts = _create_dummy_assets(tmp_path)
    out_dir = tmp_path / "build_out"

    builder = EFIBuilder(cache_dir=tmp_path / "empty_cache")
    result = builder.build(
        profile=profile,
        report=report,
        output_dir=out_dir,
        sample_plist_path=sample_plist,
        acpi_files=acpi_files,
        driver_files=driver_files,
        kext_bundles=kexts,
        validate=False,
    )

    assert result.success is True
    assert result.config_plist_path.exists()
    assert (result.efi_root / "BOOT").is_dir()
    assert (result.efi_root / "OC" / "ACPI").is_dir()
    assert (result.efi_root / "OC" / "Drivers").is_dir()
    assert (result.efi_root / "OC" / "Kexts").is_dir()
    assert (result.efi_root / "OC" / "Resources").is_dir()
    assert (result.efi_root / "OC" / "Tools").is_dir()

    # Load generated config.plist as valid XML plist
    with result.config_plist_path.open("rb") as handle:
        cfg = plistlib.load(handle)

    # All #WARNING keys stripped
    assert not any(str(k).startswith("#WARNING") for k in cfg.keys())

    # Strict kext load order: Lilu (0), VirtualSMC (1)
    kernel_add = cfg["Kernel"]["Add"]
    assert kernel_add[0]["BundlePath"] == "Lilu.kext"
    assert kernel_add[0]["ExecutablePath"] == "Contents/MacOS/Lilu"
    assert kernel_add[1]["BundlePath"] == "VirtualSMC.kext"
    assert kernel_add[1]["ExecutablePath"] == "Contents/MacOS/VirtualSMC"

    # Codeless kext should have empty ExecutablePath
    mce_entry = next(k for k in kernel_add if k["BundlePath"] == "AppleMCEReporterDisabler.kext")
    assert mce_entry["ExecutablePath"] == ""

    # ACPI & Drivers injected
    assert [a["Path"] for a in cfg["ACPI"]["Add"]] == ["SSDT-EC.aml", "SSDT-PLUG.aml"]
    assert [d["Path"] for d in cfg["UEFI"]["Drivers"]] == ["HfsPlus.efi", "OpenRuntime.efi"]

    # Boot-args include defaults + -wegnoegpu for NVIDIA dGPU
    boot_args = cfg["NVRAM"]["Add"][NVRAM_APPLE_BOOT_GUID]["boot-args"]
    assert "-v" in boot_args
    assert "keepsyms=1" in boot_args
    assert "debug=0x100" in boot_args
    assert "-wegnoegpu" in boot_args

    # SMBIOS populated
    generic = cfg["PlatformInfo"]["Generic"]
    assert generic["SystemProductName"] == "iMac20,1"
    assert len(generic["SystemSerialNumber"]) == 12
    assert len(generic["MLB"]) == 17
    assert len(generic["SystemUUID"]) == 36


def test_efi_builder_amd_quirks_and_macserial_integration(tmp_path: Path) -> None:
    """AMD builds inject AMD Vanilla patches, DummyPowerManagement, and parse macserial output."""
    scanner = HardwareScanner()
    engine = RuleEngine()
    profile = scanner.parse_report(FIXTURES_DIR / "report_amd_rx6600_broadcom.json")
    report = engine.evaluate(profile, mode=SelectionMode.ALL_WORKING_NATIVE)

    sample_plist, acpi_files, driver_files, kexts = _create_dummy_assets(tmp_path)
    fake_macserial = tmp_path / "macserial.exe"
    fake_macserial.write_bytes(b"MZ")

    completed = subprocess.CompletedProcess(
        args=[str(fake_macserial), "-m", "MacPro7,1", "-n", "1"],
        returncode=0,
        stdout="F5K912345678 | F5K91234567890123\n",
        stderr="",
    )

    builder = EFIBuilder(cache_dir=tmp_path, macserial_path=fake_macserial)
    with patch("core.efi_builder.subprocess.run", return_value=completed):
        result = builder.build(
            profile=profile,
            report=report,
            output_dir=tmp_path / "amd_out",
            sample_plist_path=sample_plist,
            acpi_files=acpi_files,
            driver_files=driver_files,
            kext_bundles=kexts,
        )

    assert result.smbios.source == "macserial"
    assert result.smbios.serial == "F5K912345678"
    assert result.smbios.mlb == "F5K91234567890123"

    with result.config_plist_path.open("rb") as handle:
        cfg = plistlib.load(handle)

    assert cfg["Kernel"]["Quirks"]["DummyPowerManagement"] is True
    assert cfg["Kernel"]["Quirks"]["ProvideCurrentCpuInfo"] is True
    assert len(cfg["Kernel"]["Patch"]) >= 2
    assert "agdpmod=pikera" in cfg["NVRAM"]["Add"][NVRAM_APPLE_BOOT_GUID]["boot-args"]


def test_efi_builder_blocks_incompatible_report(tmp_path: Path) -> None:
    """EFIBuilder refuses to build an EFI when report.is_compatible is False."""
    scanner = HardwareScanner()
    engine = RuleEngine()
    profile = scanner.parse_report(FIXTURES_DIR / "report_amd_rtx_blocked.json")
    report = engine.evaluate(profile, mode=SelectionMode.ALL_WORKING_NATIVE)

    sample_plist = _create_mock_sample_plist(tmp_path / "Sample.plist")
    builder = EFIBuilder(cache_dir=tmp_path)

    with pytest.raises(EFIBuildError):
        builder.build(
            profile=profile,
            report=report,
            output_dir=tmp_path / "blocked_out",
            sample_plist_path=sample_plist,
        )


def test_config_validator_clean_and_error_outputs(tmp_path: Path) -> None:
    """ConfigValidator parses both clean ('No issues found') and error outputs."""
    fake_ocvalidate = tmp_path / "ocvalidate.exe"
    fake_ocvalidate.write_bytes(b"MZ")
    plist_file = _create_mock_sample_plist(tmp_path / "config.plist")

    validator = ConfigValidator(ocvalidate_path=fake_ocvalidate)

    # Clean run (exit 0, No issues found)
    clean_proc = subprocess.CompletedProcess(
        args=[str(fake_ocvalidate), str(plist_file)],
        returncode=0,
        stdout="Done checking config.plist\nNo issues found.\n",
        stderr="",
    )
    with patch("core.validator.subprocess.run", return_value=clean_proc):
        clean_res = validator.validate(plist_file)

    assert clean_res.is_valid is True
    assert clean_res.errors == []
    assert clean_res.exit_code == 0

    # Error run (exit 1, OCS error + warning)
    err_proc = subprocess.CompletedProcess(
        args=[str(fake_ocvalidate), str(plist_file)],
        returncode=1,
        stdout=(
            "OCS: Missing key ResizeAppleGpuBars, context <Quirks>!\n"
            "WARNING: Misc->Security->SecureBootModel is Disabled.\n"
            "Serialisation returns 1 error!\n"
            "Check returns 1 issue!\n"
        ),
        stderr="",
    )
    with patch("core.validator.subprocess.run", return_value=err_proc):
        err_res = validator.validate(plist_file)

    assert err_res.is_valid is False
    assert err_res.exit_code == 1
    assert any("OCS: Missing key ResizeAppleGpuBars" in e for e in err_res.errors)
    assert any("SecureBootModel" in w for w in err_res.warnings)
