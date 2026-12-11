"""OpenCore EFI directory and plistlib-based config.plist builder."""

from __future__ import annotations

import plistlib
import random
import re
import shutil
import string
import subprocess
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from core.rule_engine import CompatibilityReport
from core.scanner import HardwareProfile
from core.validator import ConfigValidator, ValidationResult

NVRAM_APPLE_BOOT_GUID = "7C436110-AB2A-4BBB-A880-FE41995C9F82"
DEFAULT_BOOT_ARGS = ["-v", "keepsyms=1", "debug=0x100"]

# Strict priority table for OpenCore Kernel -> Add load ordering
KEXT_PRIORITY: dict[str, int] = {
    "Lilu.kext": 0,
    "VirtualSMC.kext": 1,
    "SMCProcessor.kext": 2,
    "SMCSuperIO.kext": 3,
    "SMCBatteryManager.kext": 4,
    "WhateverGreen.kext": 10,
    "NootRX.kext": 10,
    "NootedRed.kext": 10,
    "AppleALC.kext": 20,
    "AirportItlwm.kext": 30,
    "itlwm.kext": 30,
    "IntelBluetoothFirmware.kext": 31,
    "BlueToolFixup.kext": 32,
    "AirportBrcmFixup.kext": 33,
    "IntelMausi.kext": 35,
    "AppleIGC.kext": 36,
    "RealtekRTL8111.kext": 37,
    "LucyRTL8125Ethernet.kext": 38,
    "CpuTopologyRebuild.kext": 40,
    "AppleMCEReporterDisabler.kext": 41,
    "RestrictEvents.kext": 42,
}

# Representative AMD Vanilla OpenCore kernel patches (Zen / Family 17h/19h/1Ah)
AMD_VANILLA_PATCHES: list[dict[str, Any]] = [
    {
        "Arch": "x86_64",
        "Base": "_cpu_topology_sort",
        "Comment": "algrey | _cpu_topology_sort | Force CPU topology sort (AMD Vanilla)",
        "Count": 1,
        "Enabled": True,
        "Find": b"\x48\x89\xe5",
        "Identifier": "kernel",
        "Limit": 0,
        "Mask": b"",
        "MaxKernel": "",
        "MinKernel": "21.0.0",
        "Replace": b"\x48\x89\xe5",
        "ReplaceMask": b"",
        "Skip": 0,
    },
    {
        "Arch": "x86_64",
        "Base": "_cpuid_set_info",
        "Comment": "algrey | _cpuid_set_info | Set AMD core count (AMD Vanilla)",
        "Count": 1,
        "Enabled": True,
        "Find": b"\xba\x00\x00\x00\x00",
        "Identifier": "kernel",
        "Limit": 0,
        "Mask": b"",
        "MaxKernel": "",
        "MinKernel": "21.0.0",
        "Replace": b"\xba\x06\x00\x00\x00",
        "ReplaceMask": b"",
        "Skip": 0,
    },
]


@dataclass
class SmbiosIdentity:
    """Generated SMBIOS hardware identity."""

    model: str
    serial: str
    mlb: str
    uuid: str
    source: str  # "macserial" | "fallback"


@dataclass
class BuildResult:
    """Summary of an OpenCore EFI build operation."""

    efi_root: Path
    config_plist_path: Path
    smbios: SmbiosIdentity
    injected_acpi: list[str] = field(default_factory=list)
    injected_drivers: list[str] = field(default_factory=list)
    injected_kexts: list[str] = field(default_factory=list)
    boot_args: str = ""
    validation: ValidationResult | None = None
    success: bool = True

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["efi_root"] = str(self.efi_root)
        data["config_plist_path"] = str(self.config_plist_path)
        return data


class EFIBuildError(RuntimeError):
    """Raised when an EFI cannot be assembled."""


class EFIBuilder:
    """Builds a valid OpenCore EFI directory and config.plist using plistlib."""

    def __init__(
        self,
        cache_dir: Path | str = Path("cache"),
        macserial_path: Path | str | None = None,
        ocvalidate_path: Path | str | None = None,
        log_callback: Callable[[str], None] | None = None,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.macserial_path = Path(macserial_path) if macserial_path else None
        self.ocvalidate_path = Path(ocvalidate_path) if ocvalidate_path else None
        self.log_callback = log_callback

    def _log(self, message: str) -> None:
        if self.log_callback:
            self.log_callback(message)

    def create_efi_structure(self, output_dir: Path | str) -> Path:
        """Create standard OpenCore EFI/BOOT and EFI/OC subdirectories."""
        base = Path(output_dir)
        efi_root = base if base.name.upper() == "EFI" else base / "EFI"
        subdirs = [
            efi_root / "BOOT",
            efi_root / "OC" / "ACPI",
            efi_root / "OC" / "Drivers",
            efi_root / "OC" / "Kexts",
            efi_root / "OC" / "Resources",
            efi_root / "OC" / "Tools",
        ]
        for directory in subdirs:
            directory.mkdir(parents=True, exist_ok=True)
        return efi_root

    @classmethod
    def strip_warning_keys(cls, obj: Any) -> Any:
        """Recursively strip all OpenCore #WARNING keys from a plist dictionary."""
        if isinstance(obj, dict):
            return {
                key: cls.strip_warning_keys(value)
                for key, value in obj.items()
                if not str(key).startswith("#WARNING")
            }
        if isinstance(obj, list):
            return [cls.strip_warning_keys(item) for item in obj]
        return obj

    @staticmethod
    def _kext_sort_key(kext_path: Path) -> tuple[int, str]:
        name = kext_path.name
        priority = KEXT_PRIORITY.get(name, 100)
        return (priority, name.lower())

    @staticmethod
    def detect_kext_executable(kext_bundle: Path) -> str:
        """Auto-detect a kext's ExecutablePath inside Contents/MacOS/."""
        info_plist_path = kext_bundle / "Contents" / "Info.plist"
        if info_plist_path.exists():
            try:
                with info_plist_path.open("rb") as handle:
                    info = plistlib.load(handle)
                executable = info.get("CFBundleExecutable")
                if executable:
                    candidate = kext_bundle / "Contents" / "MacOS" / str(executable)
                    if candidate.exists():
                        return f"Contents/MacOS/{executable}"
            except (OSError, plistlib.InvalidFileException):
                pass

        macos_dir = kext_bundle / "Contents" / "MacOS"
        if macos_dir.is_dir():
            for child in sorted(macos_dir.iterdir()):
                if child.is_file():
                    return f"Contents/MacOS/{child.name}"
        return ""

    def resolve_macserial(self) -> Path | None:
        """Locate macserial.exe in explicit path or cache."""
        if self.macserial_path and self.macserial_path.exists():
            return self.macserial_path

        candidates = [
            self.cache_dir / "OpenCore" / "Utilities" / "macserial" / "macserial.exe",
            self.cache_dir / "tool" / "OpenCorePkg" / "Utilities" / "macserial" / "macserial.exe",
        ]
        for candidate in candidates:
            if candidate.exists():
                return candidate

        if self.cache_dir.exists():
            matches = list(self.cache_dir.rglob("macserial.exe"))
            if matches:
                return matches[0]
        return None

    def generate_smbios(self, model: str) -> SmbiosIdentity:
        """Generate SystemSerialNumber, MLB, and SystemUUID via macserial.exe with safe fallback."""
        system_uuid = str(uuid.uuid4()).upper()
        exe = self.resolve_macserial()

        if exe:
            cmd = [str(exe), "-m", model, "-n", "1"]
            self._log(f"[smbios] Running: {' '.join(cmd)}")
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                completed = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=15,
                    creationflags=creationflags,
                    check=False,
                )
                if completed.returncode == 0 and completed.stdout:
                    parsed = self._parse_macserial_output(completed.stdout)
                    if parsed:
                        serial, mlb = parsed
                        return SmbiosIdentity(
                            model=model,
                            serial=serial,
                            mlb=mlb,
                            uuid=system_uuid,
                            source="macserial",
                        )
            except (OSError, subprocess.TimeoutExpired) as exc:
                self._log(f"[smbios] macserial execution failed ({exc}); using safe fallback.")

        # Safe fallback when macserial.exe is not present (e.g. offline unit tests)
        alphabet = string.ascii_uppercase + string.digits
        serial = "C02" + "".join(random.choices(alphabet, k=9))
        mlb = "C02" + "".join(random.choices(alphabet, k=14))
        self._log(f"[smbios] Generated fallback SMBIOS identity for {model}.")
        return SmbiosIdentity(
            model=model,
            serial=serial,
            mlb=mlb,
            uuid=system_uuid,
            source="fallback",
        )

    @staticmethod
    def _parse_macserial_output(stdout: str) -> tuple[str, str] | None:
        """Parse 'SERIAL | MLB' output from macserial."""
        for line in stdout.splitlines():
            if "|" in line:
                parts = [part.strip() for part in line.split("|", 1)]
                if len(parts) == 2 and parts[0] and parts[1]:
                    return parts[0], parts[1]
        return None

    def build(
        self,
        profile: HardwareProfile,
        report: CompatibilityReport,
        output_dir: Path | str,
        sample_plist_path: Path | str,
        acpi_files: list[Path | str] | None = None,
        driver_files: list[Path | str] | None = None,
        kext_bundles: list[Path | str] | None = None,
        opencore_root: Path | str | None = None,
        validate: bool = False,
    ) -> BuildResult:
        """Assemble the complete OpenCore EFI folder and write EFI/OC/config.plist."""
        if not report.is_compatible:
            raise EFIBuildError(
                "Cannot build EFI for incompatible hardware: "
                + "; ".join(report.blocking_reasons)
            )

        sample_path = Path(sample_plist_path)
        if not sample_path.exists():
            raise EFIBuildError(f"Sample.plist not found: {sample_path}")

        efi_root = self.create_efi_structure(output_dir)
        oc_dir = efi_root / "OC"

        # Copy OpenCore base binaries when opencore_root is provided
        if opencore_root:
            self._copy_opencore_base(Path(opencore_root), efi_root)

        # Load Sample.plist via plistlib and strip #WARNING keys
        with sample_path.open("rb") as handle:
            config = plistlib.load(handle)
        config = self.strip_warning_keys(config)

        # 1. Inject ACPI .aml files
        injected_acpi = self._inject_acpi(
            config,
            oc_dir / "ACPI",
            [Path(p) for p in (acpi_files or [])],
        )

        # 2. Inject UEFI .efi drivers
        injected_drivers = self._inject_drivers(
            config,
            oc_dir / "Drivers",
            [Path(p) for p in (driver_files or [])],
        )

        # 3. Inject Kexts with strict Lilu (0) -> VirtualSMC (1) ordering
        injected_kexts = self._inject_kexts(
            config,
            oc_dir / "Kexts",
            [Path(p) for p in (kext_bundles or [])],
        )

        # 4. Apply CPU / Architecture Quirks & AMD Vanilla patches
        self._apply_architecture_quirks(config, profile)

        # 5. Configure boot-args
        boot_args_str = self._apply_boot_args(config, report)

        # 6. Generate and apply SMBIOS identity
        smbios = self.generate_smbios(report.recommended_smbios)
        self._apply_smbios(config, smbios)

        # Write config.plist using plistlib
        config_plist_path = oc_dir / "config.plist"
        with config_plist_path.open("wb") as handle:
            plistlib.dump(config, handle, fmt=plistlib.FMT_XML, sort_keys=False)

        self._log(f"[build] Wrote {config_plist_path}")

        validation_result: ValidationResult | None = None
        success = True
        if validate:
            validator = ConfigValidator(
                ocvalidate_path=self.ocvalidate_path,
                log_callback=self.log_callback,
            )
            validation_result = validator.validate(config_plist_path)
            success = validation_result.is_valid

        return BuildResult(
            efi_root=efi_root,
            config_plist_path=config_plist_path,
            smbios=smbios,
            injected_acpi=injected_acpi,
            injected_drivers=injected_drivers,
            injected_kexts=injected_kexts,
            boot_args=boot_args_str,
            validation=validation_result,
            success=success,
        )

    def _copy_opencore_base(self, opencore_root: Path, efi_root: Path) -> None:
        x64_efi = opencore_root / "X64" / "EFI"
        if not x64_efi.exists():
            return
        boot_src = x64_efi / "BOOT" / "BOOTx64.efi"
        if boot_src.exists():
            shutil.copy2(boot_src, efi_root / "BOOT" / "BOOTx64.efi")
        oc_efi_src = x64_efi / "OC" / "OpenCore.efi"
        if oc_efi_src.exists():
            shutil.copy2(oc_efi_src, efi_root / "OC" / "OpenCore.efi")

    def _inject_acpi(
        self,
        config: dict[str, Any],
        acpi_dest: Path,
        acpi_files: list[Path],
    ) -> list[str]:
        acpi_entries: list[dict[str, Any]] = []
        injected: list[str] = []
        seen: set[str] = set()

        for src in sorted(acpi_files, key=lambda p: p.name.lower()):
            if not src.exists() or src.suffix.lower() != ".aml":
                continue
            key = src.name.lower()
            if key in seen:
                continue
            seen.add(key)
            target = acpi_dest / src.name
            if src.resolve() != target.resolve():
                shutil.copy2(src, target)
            acpi_entries.append(
                {
                    "Comment": src.stem,
                    "Enabled": True,
                    "Path": src.name,
                }
            )
            injected.append(src.name)

        config.setdefault("ACPI", {})["Add"] = acpi_entries
        return injected

    def _inject_drivers(
        self,
        config: dict[str, Any],
        drivers_dest: Path,
        driver_files: list[Path],
    ) -> list[str]:
        driver_entries: list[dict[str, Any]] = []
        injected: list[str] = []
        seen: set[str] = set()

        for src in sorted(driver_files, key=lambda p: p.name.lower()):
            if not src.exists() or src.suffix.lower() != ".efi":
                continue
            key = src.name.lower()
            if key in seen:
                continue
            seen.add(key)
            target = drivers_dest / src.name
            if src.resolve() != target.resolve():
                shutil.copy2(src, target)
            driver_entries.append(
                {
                    "Arguments": "",
                    "Comment": src.stem,
                    "Enabled": True,
                    "HideVerbose": False,
                    "LoadEarly": False,
                    "Path": src.name,
                }
            )
            injected.append(src.name)

        config.setdefault("UEFI", {})["Drivers"] = driver_entries
        return injected

    def _inject_kexts(
        self,
        config: dict[str, Any],
        kexts_dest: Path,
        kext_bundles: list[Path],
    ) -> list[str]:
        seen: set[str] = set()
        valid_kexts: list[Path] = []
        for p in kext_bundles:
            if not p.exists() or not p.name.lower().endswith(".kext"):
                continue
            if "__MACOSX" in p.parts:
                continue
            key = p.name.lower()
            if key in seen:
                continue
            seen.add(key)
            valid_kexts.append(p)
        ordered_kexts = sorted(valid_kexts, key=self._kext_sort_key)

        kernel_add: list[dict[str, Any]] = []
        injected: list[str] = []

        for src in ordered_kexts:
            target = kexts_dest / src.name
            if src.resolve() != target.resolve():
                if target.exists():
                    shutil.rmtree(target)
                if src.is_dir():
                    shutil.copytree(src, target)
                else:
                    shutil.copy2(src, target)

            executable_path = self.detect_kext_executable(target)
            plist_path = (
                "Contents/Info.plist"
                if (target / "Contents" / "Info.plist").exists()
                else ""
            )

            kernel_add.append(
                {
                    "Arch": "Any",
                    "BundlePath": src.name,
                    "Comment": src.stem,
                    "Enabled": True,
                    "ExecutablePath": executable_path,
                    "MaxKernel": "",
                    "MinKernel": "",
                    "PlistPath": plist_path,
                }
            )
            injected.append(src.name)

        config.setdefault("Kernel", {})["Add"] = kernel_add
        return injected

    def _apply_architecture_quirks(
        self,
        config: dict[str, Any],
        profile: HardwareProfile,
    ) -> None:
        booter_quirks = config.setdefault("Booter", {}).setdefault("Quirks", {})
        kernel_quirks = config.setdefault("Kernel", {}).setdefault("Quirks", {})
        kernel_patches = config.setdefault("Kernel", {}).setdefault("Patch", [])

        vendor = profile.cpu.vendor.lower()
        codename = f"{profile.cpu.name} {profile.cpu.codename}".lower()

        if vendor == "amd":
            booter_quirks["DevirtualiseMmio"] = False
            booter_quirks["RebuildAppleMemoryMap"] = True
            booter_quirks["SetupVirtualMap"] = True
            booter_quirks["SyncRuntimePermissions"] = True

            kernel_quirks["AppleXcpmCfgLock"] = False
            kernel_quirks["DummyPowerManagement"] = True
            kernel_quirks["ProvideCurrentCpuInfo"] = True
            kernel_quirks["PanicNoKextDump"] = True
            kernel_quirks["PowerTimeoutKernelPanic"] = True

            # Inject AMD Vanilla patches with core count adjusted if available
            cores = profile.cpu.cores if 1 <= profile.cpu.cores <= 64 else 6
            patches: list[dict[str, Any]] = []
            for patch in AMD_VANILLA_PATCHES:
                cloned = dict(patch)
                if "_cpuid_set_info" in cloned["Base"]:
                    cloned["Replace"] = bytes([0xBA, cores, 0x00, 0x00, 0x00])
                patches.append(cloned)
            config["Kernel"]["Patch"] = list(kernel_patches) + patches
        else:
            # Intel defaults
            booter_quirks["AvoidRuntimeDefrag"] = True
            booter_quirks["DevirtualiseMmio"] = True
            booter_quirks["RebuildAppleMemoryMap"] = True
            booter_quirks["SyncRuntimePermissions"] = True

            kernel_quirks["AppleXcpmCfgLock"] = True
            kernel_quirks["DisableIoMapper"] = True
            kernel_quirks["PanicNoKextDump"] = True
            kernel_quirks["PowerTimeoutKernelPanic"] = True
            kernel_quirks["XhciPortLimit"] = False

            if any(gen in codename for gen in ("alder", "raptor", "12th", "13th", "14th")):
                kernel_quirks["ProvideCurrentCpuInfo"] = True

    @staticmethod
    def _apply_boot_args(
        config: dict[str, Any],
        report: CompatibilityReport,
    ) -> str:
        nvram_add = config.setdefault("NVRAM", {}).setdefault("Add", {})
        apple_vars = nvram_add.setdefault(NVRAM_APPLE_BOOT_GUID, {})
        existing = str(apple_vars.get("boot-args", "")).split()

        merged: list[str] = []
        for token in DEFAULT_BOOT_ARGS + existing + list(report.boot_args):
            if token and token not in merged:
                merged.append(token)

        boot_args_str = " ".join(merged)
        apple_vars["boot-args"] = boot_args_str
        return boot_args_str

    @staticmethod
    def _apply_smbios(config: dict[str, Any], smbios: SmbiosIdentity) -> None:
        generic = config.setdefault("PlatformInfo", {}).setdefault("Generic", {})
        generic["SystemProductName"] = smbios.model
        generic["SystemSerialNumber"] = smbios.serial
        generic["MLB"] = smbios.mlb
        generic["SystemUUID"] = smbios.uuid
        config.setdefault("PlatformInfo", {})["Automatic"] = True
