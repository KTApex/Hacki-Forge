"""Hardware Scanner wrapping Hardware-Sniffer-CLI and parsing Report.json."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable


PCI_HYPHEN_RE = re.compile(r"([0-9A-Fa-f]{4})[:\-_]([0-9A-Fa-f]{4})")
PCI_PNP_RE = re.compile(r"VEN_([0-9A-Fa-f]{4})&DEV_([0-9A-Fa-f]{4})", re.IGNORECASE)


def normalize_pci_id(raw: str | None, vendor: str | None = None, device: str | None = None) -> str:
    """Normalize PCI Vendor:Device IDs to uppercase 'VVVV:DDDD' format."""
    if vendor and device:
        v = vendor.lower().replace("0x", "").strip().zfill(4)
        d = device.lower().replace("0x", "").strip().zfill(4)
        return f"{v.upper()}:{d.upper()}"

    if not raw:
        return ""

    pnp_match = PCI_PNP_RE.search(raw)
    if pnp_match:
        return f"{pnp_match.group(1).upper()}:{pnp_match.group(2).upper()}"

    hyphen_match = PCI_HYPHEN_RE.search(raw)
    if hyphen_match:
        return f"{hyphen_match.group(1).upper()}:{hyphen_match.group(2).upper()}"

    return ""


@dataclass
class CpuInfo:
    name: str
    vendor: str  # "Intel" | "AMD" | "Unknown"
    codename: str = ""
    cores: int = 0
    threads: int = 0
    architecture: str = "x86_64"


@dataclass
class MotherboardInfo:
    name: str
    manufacturer: str = ""
    chipset: str = ""
    platform: str = "Desktop"  # "Desktop" | "Laptop"


@dataclass
class PciDevice:
    name: str
    pci_id: str
    category: str  # "gpu" | "wifi" | "ethernet" | "audio" | "storage"
    vendor: str = ""
    codec: str = ""
    pci_path: str = ""
    is_dgpu: bool | None = None


@dataclass
class HardwareProfile:
    """Normalized hardware inventory parsed from Hardware-Sniffer Report.json."""

    cpu: CpuInfo
    motherboard: MotherboardInfo
    gpus: list[PciDevice] = field(default_factory=list)
    wifi: list[PciDevice] = field(default_factory=list)
    ethernet: list[PciDevice] = field(default_factory=list)
    audio: list[PciDevice] = field(default_factory=list)
    storage: list[PciDevice] = field(default_factory=list)
    dsdt_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class HardwareScanError(RuntimeError):
    """Raised when Hardware-Sniffer-CLI fails or produces an invalid report."""


class HardwareScanner:
    """Executes Hardware-Sniffer-CLI and parses Report.json into a HardwareProfile."""

    def __init__(
        self,
        sniffer_executable: Path | str | None = None,
        log_callback: Callable[[str], None] | None = None,
    ) -> None:
        self.sniffer_executable = Path(sniffer_executable) if sniffer_executable else None
        self.log_callback = log_callback

    def _log(self, message: str) -> None:
        if self.log_callback:
            self.log_callback(message)

    def run_scan(
        self,
        output_dir: Path | str,
        dump_acpi: bool = True,
        timeout: int = 120,
    ) -> HardwareProfile:
        """Run Hardware-Sniffer-CLI silently and parse the resulting Report.json."""
        if not self.sniffer_executable or not self.sniffer_executable.exists():
            raise HardwareScanError(
                f"Hardware-Sniffer-CLI executable not found: {self.sniffer_executable}"
            )

        out_path = Path(output_dir)
        out_path.mkdir(parents=True, exist_ok=True)

        cmd = [str(self.sniffer_executable), "-e", "-o", str(out_path)]

        self._log(f"[scan] Running: {' '.join(cmd)}")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            completed = subprocess.run(
                cmd,
                cwd=str(out_path),
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=creationflags,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise HardwareScanError(f"Failed to execute Hardware-Sniffer-CLI: {exc}") from exc

        if completed.stdout:
            self._log(completed.stdout.strip())
        if completed.returncode != 0:
            raise HardwareScanError(
                f"Hardware-Sniffer-CLI exited with code {completed.returncode}: "
                f"{completed.stderr.strip()}"
            )

        report_path = self._find_report_json(out_path)
        if not report_path:
            raise HardwareScanError(f"Report.json not generated in {out_path}")

        profile = self.parse_report(report_path)
        dsdt = self._find_dsdt(out_path)
        if dsdt:
            profile.dsdt_path = str(dsdt)
        return profile

    @staticmethod
    def _find_report_json(search_dir: Path) -> Path | None:
        direct = search_dir / "Report.json"
        if direct.exists():
            return direct
        matches = list(search_dir.rglob("Report.json"))
        return matches[0] if matches else None

    @staticmethod
    def _find_dsdt(search_dir: Path) -> Path | None:
        matches = list(search_dir.rglob("DSDT.aml"))
        return matches[0] if matches else None

    def parse_report(self, report_path: Path | str) -> HardwareProfile:
        """Parse a Hardware-Sniffer Report.json file into a HardwareProfile."""
        path = Path(report_path)
        if not path.exists():
            raise HardwareScanError(f"Report file not found: {path}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise HardwareScanError(f"Invalid Report.json ({path}): {exc}") from exc
        return self.parse_report_dict(data, base_dir=path.parent)

    def parse_report_dict(
        self,
        data: dict[str, Any],
        base_dir: Path | None = None,
    ) -> HardwareProfile:
        """Parse an in-memory Hardware-Sniffer report dictionary."""
        cpu = self._parse_cpu(data.get("CPU", {}))
        motherboard = self._parse_motherboard(data.get("Motherboard", {}))
        gpus = self._parse_devices(data.get("GPU", {}), category="gpu")
        wifi, ethernet = self._parse_network(data.get("Network", {}))
        audio = self._parse_devices(
            data.get("Sound") or data.get("Audio") or {},
            category="audio",
        )
        storage = self._parse_devices(
            data.get("Storage Controllers") or data.get("Storage") or {},
            category="storage",
        )

        dsdt_path: str | None = None
        if base_dir:
            dsdt = self._find_dsdt(base_dir)
            if dsdt:
                dsdt_path = str(dsdt)

        return HardwareProfile(
            cpu=cpu,
            motherboard=motherboard,
            gpus=gpus,
            wifi=wifi,
            ethernet=ethernet,
            audio=audio,
            storage=storage,
            dsdt_path=dsdt_path,
        )

    @staticmethod
    def _detect_vendor(text: str) -> str:
        lower = text.lower()
        if "intel" in lower:
            return "Intel"
        if "amd" in lower or "ryzen" in lower or "radeon" in lower:
            return "AMD"
        if "nvidia" in lower or "geforce" in lower or "rtx" in lower or "gtx" in lower:
            return "NVIDIA"
        if "broadcom" in lower or "fenvi" in lower or "bcm" in lower:
            return "Broadcom"
        if "realtek" in lower or "alc" in lower:
            return "Realtek"
        return "Unknown"

    def _parse_cpu(self, cpu_raw: dict[str, Any]) -> CpuInfo:
        name = str(cpu_raw.get("Processor Name") or cpu_raw.get("Name") or "Unknown CPU")
        vendor = str(cpu_raw.get("Manufacturer") or self._detect_vendor(name))
        if vendor.lower().startswith("genuineintel") or "intel" in vendor.lower():
            vendor = "Intel"
        elif vendor.lower().startswith("authenticamd") or "amd" in vendor.lower():
            vendor = "AMD"

        codename = str(cpu_raw.get("Codename") or cpu_raw.get("Architecture") or "")
        cores_raw = cpu_raw.get("Core Count") or cpu_raw.get("Cores") or 0
        threads_raw = cpu_raw.get("Thread Count") or cpu_raw.get("Threads") or 0
        arch = str(cpu_raw.get("Instruction Sets") or cpu_raw.get("Architecture") or "x86_64")

        return CpuInfo(
            name=name,
            vendor=vendor,
            codename=codename,
            cores=self._to_int(cores_raw),
            threads=self._to_int(threads_raw),
            architecture=arch,
        )

    @staticmethod
    def _parse_motherboard(mb_raw: dict[str, Any]) -> MotherboardInfo:
        name = str(mb_raw.get("Name") or mb_raw.get("Model") or "Unknown Motherboard")
        manufacturer = str(mb_raw.get("Manufacturer") or "")
        if not manufacturer and " " in name:
            manufacturer = name.split()[0]
        chipset = str(mb_raw.get("Chipset") or "")
        platform = str(mb_raw.get("Platform") or "Desktop")
        if platform.lower() in ("laptop", "notebook", "mobile"):
            platform = "Laptop"
        else:
            platform = "Desktop"
        return MotherboardInfo(
            name=name,
            manufacturer=manufacturer,
            chipset=chipset,
            platform=platform,
        )

    def _parse_devices(self, section: Any, category: str) -> list[PciDevice]:
        devices: list[PciDevice] = []
        for name, info in self._iter_named_entries(section):
            pci_id = normalize_pci_id(
                raw=str(
                    info.get("Device ID")
                    or info.get("PCI ID")
                    or info.get("Hardware ID")
                    or ""
                ),
                vendor=info.get("Vendor ID"),
                device=info.get("Device"),
            )
            vendor = str(info.get("Manufacturer") or self._detect_vendor(name))
            codec = str(info.get("Codec") or info.get("Audio Codec") or "")
            if not codec and category == "audio":
                codec_match = re.search(r"(ALC\d{3,4}[A-Z]?)", name, re.IGNORECASE)
                if codec_match:
                    codec = codec_match.group(1).upper()

            dev_type = str(info.get("Device Type") or "").lower()
            is_dgpu: bool | None = None
            if category == "gpu":
                if "discrete" in dev_type or "dgpu" in dev_type:
                    is_dgpu = True
                elif "integrated" in dev_type or "igpu" in dev_type:
                    is_dgpu = False

            devices.append(
                PciDevice(
                    name=name,
                    pci_id=pci_id,
                    category=category,
                    vendor=vendor,
                    codec=codec,
                    pci_path=str(info.get("PCI Path") or ""),
                    is_dgpu=is_dgpu,
                )
            )
        return devices

    def _parse_network(self, section: Any) -> tuple[list[PciDevice], list[PciDevice]]:
        wifi: list[PciDevice] = []
        ethernet: list[PciDevice] = []
        for name, info in self._iter_named_entries(section):
            pci_id = normalize_pci_id(
                raw=str(
                    info.get("Device ID")
                    or info.get("PCI ID")
                    or info.get("Hardware ID")
                    or ""
                ),
                vendor=info.get("Vendor ID"),
                device=info.get("Device"),
            )
            net_type = str(info.get("Bus Type") or info.get("Type") or "").lower()
            lower_name = name.lower()
            is_wifi = (
                "wi-fi" in lower_name
                or "wifi" in lower_name
                or "wireless" in lower_name
                or "wlan" in lower_name
                or "ax2" in lower_name
                or "bcm43" in lower_name
                or "fenvi" in lower_name
                or "wireless" in net_type
                or "wifi" in net_type
            )
            category = "wifi" if is_wifi else "ethernet"
            device = PciDevice(
                name=name,
                pci_id=pci_id,
                category=category,
                vendor=str(info.get("Manufacturer") or self._detect_vendor(name)),
                pci_path=str(info.get("PCI Path") or ""),
            )
            if is_wifi:
                wifi.append(device)
            else:
                ethernet.append(device)
        return wifi, ethernet

    @staticmethod
    def _iter_named_entries(section: Any) -> list[tuple[str, dict[str, Any]]]:
        if isinstance(section, dict):
            result: list[tuple[str, dict[str, Any]]] = []
            for key, value in section.items():
                if isinstance(value, dict):
                    result.append((str(key), value))
            return result
        if isinstance(section, list):
            result = []
            for item in section:
                if isinstance(item, dict):
                    name = str(item.get("Name") or item.get("Model") or "Unknown Device")
                    result.append((name, item))
            return result
        return []

    @staticmethod
    def _to_int(value: Any) -> int:
        if isinstance(value, int):
            return value
        match = re.search(r"\d+", str(value))
        return int(match.group(0)) if match else 0
