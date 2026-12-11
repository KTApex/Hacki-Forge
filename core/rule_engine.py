"""All-Working Native macOS Auto-Selector and SMBIOS Compatibility Rule Engine."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from core.scanner import HardwareProfile, PciDevice

DEFAULT_RULES_PATH = (
    Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    / "data"
    / "compatibility_rules.json"
)


class SelectionMode(str, Enum):
    """macOS version selection strategy."""

    ALL_WORKING_NATIVE = "all_working_native"
    LATEST_SUPPORTED = "latest_supported"


@dataclass
class ComponentEvaluation:
    """Compatibility assessment for a single hardware subsystem."""

    category: str  # "CPU" | "GPU" | "Wi-Fi" | "Ethernet" | "Audio"
    name: str
    status: str  # "green" | "yellow" | "red"
    supported: bool
    native_max: int | None
    latest_supported_max: int | None
    pci_id: str = ""
    kexts: list[str] = field(default_factory=list)
    boot_args: list[str] = field(default_factory=list)
    notes: str = ""


@dataclass
class CompatibilityReport:
    """Complete compatibility report produced by RuleEngine.evaluate()."""

    mode: str
    is_compatible: bool
    selected_macos: int | None
    selected_macos_name: str
    limiting_component: str
    recommended_smbios: str
    components: list[ComponentEvaluation] = field(default_factory=list)
    required_kexts: list[str] = field(default_factory=list)
    boot_args: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    blocking_reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RuleEngine:
    """Evaluates a HardwareProfile against compatibility_rules.json."""

    def __init__(self, rules_path: Path | str = DEFAULT_RULES_PATH) -> None:
        self.rules_path = Path(rules_path)
        self.rules: dict[str, Any] = json.loads(self.rules_path.read_text(encoding="utf-8"))
        self.macos_names: dict[int, str] = {
            int(item["version"]): str(item["name"])
            for item in self.rules["macos_versions"]
        }

    def macos_name(self, version: int | None) -> str:
        if version is None:
            return "Unsupported"
        return self.macos_names.get(version, f"macOS {version}")

    def evaluate(
        self,
        profile: HardwareProfile,
        mode: SelectionMode = SelectionMode.ALL_WORKING_NATIVE,
    ) -> CompatibilityReport:
        """Evaluate hardware and compute optimal macOS version, SMBIOS, and kexts."""
        components: list[ComponentEvaluation] = []
        warnings: list[str] = []
        blocking_reasons: list[str] = []
        boot_args: list[str] = []

        # 1. CPU
        cpu_eval = self._evaluate_cpu(profile)
        components.append(cpu_eval)
        if not cpu_eval.supported:
            blocking_reasons.append(f"Unsupported CPU: {cpu_eval.name}")

        # 2. GPUs (handle NVIDIA dGPU auto-disable & iGPU fallback)
        gpu_evals, active_gpu, gpu_boot_args, gpu_warnings, gpu_block = self._evaluate_gpus(
            profile.gpus
        )
        components.extend(gpu_evals)
        boot_args.extend(gpu_boot_args)
        warnings.extend(gpu_warnings)
        if gpu_block:
            blocking_reasons.append(gpu_block)

        # 3. Wi-Fi
        wifi_evals = self._evaluate_wifi(profile.wifi, mode)
        components.extend(wifi_evals)

        # 4. Ethernet
        eth_evals = self._evaluate_ethernet(profile.ethernet)
        components.extend(eth_evals)

        # 5. Audio
        audio_evals = self._evaluate_audio(profile.audio)
        components.extend(audio_evals)

        # Compute target macOS version
        selected_macos: int | None = None
        limiting_component = "None"
        is_compatible = len(blocking_reasons) == 0

        if is_compatible:
            candidates: list[tuple[str, int]] = []

            def _add_candidate(label: str, evaluation: ComponentEvaluation) -> None:
                cap = (
                    evaluation.native_max
                    if mode == SelectionMode.ALL_WORKING_NATIVE
                    else evaluation.latest_supported_max
                )
                if cap is not None:
                    candidates.append((label, cap))

            _add_candidate(f"CPU ({cpu_eval.name})", cpu_eval)
            if active_gpu is not None:
                _add_candidate(f"GPU ({active_gpu.name})", active_gpu)

            for w_eval in wifi_evals:
                if w_eval.supported:
                    _add_candidate(f"Wi-Fi ({w_eval.name})", w_eval)
                else:
                    warnings.append(f"Wi-Fi '{w_eval.name}' is unsupported natively in macOS.")

            for a_eval in audio_evals:
                if a_eval.supported:
                    _add_candidate(f"Audio ({a_eval.name})", a_eval)

            if candidates:
                limiting_component, selected_macos = min(candidates, key=lambda item: item[1])
            else:
                selected_macos = 15  # Safe fallback if no constraining caps found

        # Add Latest Supported Mode workaround warnings when selected_macos > component.native_max
        if selected_macos is not None:
            for comp in components:
                if (
                    comp.supported
                    and comp.native_max is not None
                    and selected_macos > comp.native_max
                ):
                    comp.status = "yellow"
                    if comp.notes:
                        warnings.append(f"[{comp.category}] {comp.notes}")
                    else:
                        warnings.append(
                            f"[{comp.category}] {comp.name} exceeds native max "
                            f"({self.macos_name(comp.native_max)}); workaround required."
                        )

        # Select SMBIOS
        has_supported_dgpu = bool(
            active_gpu is not None
            and any(
                g.pci_id == active_gpu.pci_id and self._is_dgpu(g)
                for g in profile.gpus
            )
        )
        smbios, smbios_extra_kexts = self._select_smbios(
            platform=profile.motherboard.platform.lower(),
            cpu_vendor=profile.cpu.vendor.lower(),
            has_dgpu=has_supported_dgpu,
            macos_version=selected_macos or 14,
        )

        # Assemble ordered kexts (Lilu -> VirtualSMC -> rest)
        required_kexts = self._collect_kexts(
            components=components,
            smbios_extra_kexts=smbios_extra_kexts,
            selected_macos=selected_macos,
            mode=mode,
        )

        # Deduplicate boot args preserving order
        for comp in components:
            for arg in comp.boot_args:
                if arg not in boot_args:
                    boot_args.append(arg)

        return CompatibilityReport(
            mode=mode.value,
            is_compatible=is_compatible,
            selected_macos=selected_macos,
            selected_macos_name=self.macos_name(selected_macos),
            limiting_component=limiting_component,
            recommended_smbios=smbios,
            components=components,
            required_kexts=required_kexts,
            boot_args=boot_args,
            warnings=warnings,
            blocking_reasons=blocking_reasons,
        )

    def _evaluate_cpu(self, profile: HardwareProfile) -> ComponentEvaluation:
        vendor_key = profile.cpu.vendor.lower()
        search_blob = f"{profile.cpu.name} {profile.cpu.codename}".lower()

        vendor_rules = self.rules["cpus"].get(vendor_key, [])
        for rule in vendor_rules:
            if any(alias in search_blob for alias in rule.get("aliases", [])):
                status = "green"
                if rule.get("requires_cpuid_spoof") or rule.get("requires_amd_vanilla_patches"):
                    status = "yellow" if rule.get("requires_cpuid_spoof") else "green"
                return ComponentEvaluation(
                    category="CPU",
                    name=f"{profile.cpu.name} ({rule['codename']})",
                    status=status,
                    supported=True,
                    native_max=rule["native_max"],
                    latest_supported_max=rule["latest_supported_max"],
                    kexts=list(rule.get("kexts", [])),
                    notes=rule.get("workaround_note", ""),
                )

        return ComponentEvaluation(
            category="CPU",
            name=profile.cpu.name,
            status="yellow",
            supported=True,
            native_max=15,
            latest_supported_max=26,
            notes="CPU codename not explicitly listed; defaulting to generic x86_64 profile.",
        )

    def _is_dgpu(self, device: PciDevice) -> bool:
        if device.is_dgpu is not None:
            return device.is_dgpu
        rule = self.rules["gpus"].get(device.pci_id)
        if rule is not None:
            return bool(rule.get("is_dgpu", False))
        vendor_prefix = device.pci_id.split(":")[0] if ":" in device.pci_id else ""
        if vendor_prefix == "10DE":
            return True
        if vendor_prefix == "8086":
            return False
        return True

    def _evaluate_gpus(
        self,
        gpus: list[PciDevice],
    ) -> tuple[list[ComponentEvaluation], ComponentEvaluation | None, list[str], list[str], str | None]:
        evals: list[ComponentEvaluation] = []
        supported_evals: list[tuple[ComponentEvaluation, bool]] = []
        boot_args: list[str] = []
        warnings: list[str] = []
        has_nvidia_dgpu = False

        for gpu in gpus:
            rule = self.rules["gpus"].get(gpu.pci_id)
            if rule is None:
                vendor_id = gpu.pci_id.split(":")[0] if ":" in gpu.pci_id else ""
                fallback = self.rules.get("gpu_vendor_fallbacks", {}).get(vendor_id)
                if fallback:
                    rule = fallback

            if rule is None:
                ev = ComponentEvaluation(
                    category="GPU",
                    name=gpu.name,
                    pci_id=gpu.pci_id,
                    status="red",
                    supported=False,
                    native_max=None,
                    latest_supported_max=None,
                    notes=f"Unknown or unsupported GPU ({gpu.pci_id or 'no PCI ID'}).",
                )
                evals.append(ev)
                continue

            if rule.get("supported"):
                ev = ComponentEvaluation(
                    category="GPU",
                    name=gpu.name or rule["name"],
                    pci_id=gpu.pci_id,
                    status="green",
                    supported=True,
                    native_max=rule["native_max"],
                    latest_supported_max=rule["latest_supported_max"],
                    kexts=list(rule.get("kexts", [])),
                    boot_args=list(rule.get("boot_args", [])),
                    notes=rule.get("workaround_note", ""),
                )
                evals.append(ev)
                supported_evals.append((ev, bool(rule.get("is_dgpu", False))))
            else:
                if rule.get("disable_boot_arg"):
                    has_nvidia_dgpu = True
                ev = ComponentEvaluation(
                    category="GPU",
                    name=gpu.name or rule["name"],
                    pci_id=gpu.pci_id,
                    status="red",
                    supported=False,
                    native_max=None,
                    latest_supported_max=None,
                    notes=rule.get("workaround_note", "Unsupported GPU."),
                )
                evals.append(ev)

        if not supported_evals:
            block_msg = (
                "No supported GPU found. NVIDIA discrete GPUs are unsupported natively and "
                "no supported iGPU/AMD dGPU is available."
                if has_nvidia_dgpu
                else "No supported GPU found for macOS graphics acceleration."
            )
            return evals, None, boot_args, warnings, block_msg

        # Prefer supported dGPU over iGPU if both are present
        supported_evals.sort(key=lambda item: (1 if item[1] else 0), reverse=True)
        active_gpu = supported_evals[0][0]

        if has_nvidia_dgpu:
            boot_args.append("-wegnoegpu")
            warnings.append(
                f"NVIDIA dGPU detected; auto-disabling via -wegnoegpu and falling back to {active_gpu.name}."
            )
            for ev in evals:
                if not ev.supported and "NVIDIA" in (ev.notes + ev.name):
                    ev.status = "yellow"

        return evals, active_gpu, boot_args, warnings, None

    def _evaluate_wifi(
        self,
        wifi_devices: list[PciDevice],
        mode: SelectionMode,
    ) -> list[ComponentEvaluation]:
        evals: list[ComponentEvaluation] = []
        for dev in wifi_devices:
            rule = self.rules["wifi"].get(dev.pci_id)
            if rule and rule.get("supported"):
                kexts = (
                    list(rule.get("native_kexts", []))
                    if mode == SelectionMode.ALL_WORKING_NATIVE
                    else list(rule.get("latest_kexts", []))
                )
                evals.append(
                    ComponentEvaluation(
                        category="Wi-Fi",
                        name=dev.name or rule["name"],
                        pci_id=dev.pci_id,
                        status="green",
                        supported=True,
                        native_max=rule["native_max"],
                        latest_supported_max=rule["latest_supported_max"],
                        kexts=kexts,
                        notes=rule.get("workaround_note", ""),
                    )
                )
            else:
                evals.append(
                    ComponentEvaluation(
                        category="Wi-Fi",
                        name=dev.name,
                        pci_id=dev.pci_id,
                        status="red",
                        supported=False,
                        native_max=None,
                        latest_supported_max=None,
                        notes="Unsupported Wi-Fi adapter; use Ethernet or a supported Intel/Broadcom card.",
                    )
                )
        return evals

    def _evaluate_ethernet(self, eth_devices: list[PciDevice]) -> list[ComponentEvaluation]:
        evals: list[ComponentEvaluation] = []
        for dev in eth_devices:
            rule = self.rules["ethernet"].get(dev.pci_id)
            if rule:
                evals.append(
                    ComponentEvaluation(
                        category="Ethernet",
                        name=dev.name or rule["name"],
                        pci_id=dev.pci_id,
                        status="green",
                        supported=True,
                        native_max=26,
                        latest_supported_max=26,
                        kexts=[rule["kext"]],
                    )
                )
            else:
                evals.append(
                    ComponentEvaluation(
                        category="Ethernet",
                        name=dev.name,
                        pci_id=dev.pci_id,
                        status="yellow",
                        supported=True,
                        native_max=None,
                        latest_supported_max=None,
                        notes="Unrecognized Ethernet controller; manual kext selection may be needed.",
                    )
                )
        return evals

    def _evaluate_audio(self, audio_devices: list[PciDevice]) -> list[ComponentEvaluation]:
        evals: list[ComponentEvaluation] = []
        audio_rules = self.rules["audio"]

        for dev in audio_devices:
            codec_upper = (dev.codec or dev.name).upper()
            usb_prefixes = audio_rules["usb_audio"]["codec_prefixes"]
            if any(prefix in codec_upper for prefix in usb_prefixes):
                rule = audio_rules["usb_audio"]
                evals.append(
                    ComponentEvaluation(
                        category="Audio",
                        name=dev.name,
                        pci_id=dev.pci_id,
                        status="green",
                        supported=True,
                        native_max=rule["native_max"],
                        latest_supported_max=rule["latest_supported_max"],
                        kexts=[rule["kext"]] if rule.get("kext") else [],
                        notes=rule.get("workaround_note", ""),
                    )
                )
                continue

            vendor_id = dev.pci_id.split(":")[0] if ":" in dev.pci_id else ""
            realtek_rule = audio_rules["realtek_hda"]
            is_realtek = (
                vendor_id in realtek_rule["vendor_ids"]
                or "REALTEK" in dev.name.upper()
                or any(prefix in codec_upper for prefix in realtek_rule["codec_prefixes"])
            )
            rule = realtek_rule if is_realtek else audio_rules["generic_hda"]
            evals.append(
                ComponentEvaluation(
                    category="Audio",
                    name=dev.name,
                    pci_id=dev.pci_id,
                    status="green",
                    supported=True,
                    native_max=rule["native_max"],
                    latest_supported_max=rule["latest_supported_max"],
                    kexts=[rule["kext"]] if rule.get("kext") else [],
                    notes=rule.get("workaround_note", ""),
                )
            )
        return evals

    def _select_smbios(
        self,
        platform: str,
        cpu_vendor: str,
        has_dgpu: bool,
        macos_version: int,
    ) -> tuple[str, list[str]]:
        profiles = self.rules.get("smbios_profiles", [])
        matching = [
            p
            for p in profiles
            if p["platform"] == platform
            and cpu_vendor in p["cpu_vendors"]
            and p["min_macos"] <= macos_version <= p["max_macos"]
        ]

        # Prefer exact dGPU match first
        exact_dgpu = [p for p in matching if p["requires_dgpu"] == has_dgpu]
        chosen = (exact_dgpu or matching or profiles)[0]
        return str(chosen["model"]), list(chosen.get("extra_kexts", []))

    @staticmethod
    def _collect_kexts(
        components: list[ComponentEvaluation],
        smbios_extra_kexts: list[str],
        selected_macos: int | None,
        mode: SelectionMode,
    ) -> list[str]:
        ordered: list[str] = ["Lilu", "VirtualSMC"]
        has_noot_gpu = False

        for comp in components:
            if not comp.supported:
                continue
            for kext in comp.kexts:
                if kext in ("NootRX", "NootedRed"):
                    has_noot_gpu = True
                # Skip AppleALC on macOS 26 Tahoe (AppleHDA removed)
                if kext == "AppleALC" and selected_macos is not None and selected_macos >= 26:
                    continue
                if kext not in ordered:
                    ordered.append(kext)

        for kext in smbios_extra_kexts:
            if kext not in ordered:
                ordered.append(kext)

        # NootRX / NootedRed conflict with WhateverGreen
        if has_noot_gpu and "WhateverGreen" in ordered:
            ordered.remove("WhateverGreen")

        # On Latest Supported Mode targeting >=15, swap AirportItlwm -> itlwm if present
        if (
            mode == SelectionMode.LATEST_SUPPORTED
            and selected_macos is not None
            and selected_macos >= 15
            and "AirportItlwm" in ordered
        ):
            idx = ordered.index("AirportItlwm")
            ordered[idx] = "itlwm"

        return ordered
