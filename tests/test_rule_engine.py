"""Unit tests for HackiForge HardwareScanner, RuleEngine, and AssetManager."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.asset_manager import AssetManager, GitHubRateLimitError
from core.rule_engine import RuleEngine, SelectionMode
from core.scanner import HardwareScanner

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def scanner() -> HardwareScanner:
    return HardwareScanner()


@pytest.fixture
def engine() -> RuleEngine:
    return RuleEngine()


def test_intel_ax200_nvidia_fallback_all_working_native(
    scanner: HardwareScanner,
    engine: RuleEngine,
) -> None:
    """Comet Lake + UHD 630 + RTX 3070 + Intel AX200 + ALC1220 -> Sonoma 14 native + -wegnoegpu."""
    profile = scanner.parse_report(FIXTURES_DIR / "report_intel_ax200_nvidia.json")
    report = engine.evaluate(profile, mode=SelectionMode.ALL_WORKING_NATIVE)

    assert report.is_compatible is True
    assert report.selected_macos == 14
    assert report.selected_macos_name == "macOS 14 Sonoma"
    assert "Wi-Fi" in report.limiting_component
    assert "-wegnoegpu" in report.boot_args
    assert report.recommended_smbios == "iMac20,1"
    assert report.required_kexts[0] == "Lilu"
    assert report.required_kexts[1] == "VirtualSMC"
    assert "AirportItlwm" in report.required_kexts
    assert "AppleALC" in report.required_kexts
    assert "AppleIGC" in report.required_kexts


def test_intel_ax200_nvidia_latest_supported_mode(
    scanner: HardwareScanner,
    engine: RuleEngine,
) -> None:
    """Latest Supported Mode upgrades Comet Lake + AX200 + ALC1220 to Tahoe 26 with warnings."""
    profile = scanner.parse_report(FIXTURES_DIR / "report_intel_ax200_nvidia.json")
    report = engine.evaluate(profile, mode=SelectionMode.LATEST_SUPPORTED)

    assert report.is_compatible is True
    assert report.selected_macos == 26
    assert report.selected_macos_name == "macOS 26 Tahoe"
    assert "itlwm" in report.required_kexts
    assert "AirportItlwm" not in report.required_kexts
    assert "AppleALC" not in report.required_kexts
    assert any("Wi-Fi" in w for w in report.warnings)
    assert any("Audio" in w for w in report.warnings)


def test_amd_rx6600_broadcom_all_working_and_latest(
    scanner: HardwareScanner,
    engine: RuleEngine,
) -> None:
    """Ryzen 5600X + RX 6600 XT + Broadcom BCM4360 -> Ventura 13 native, Sequoia 15 latest."""
    profile = scanner.parse_report(FIXTURES_DIR / "report_amd_rx6600_broadcom.json")

    native_report = engine.evaluate(profile, mode=SelectionMode.ALL_WORKING_NATIVE)
    assert native_report.is_compatible is True
    assert native_report.selected_macos == 13
    assert native_report.selected_macos_name == "macOS 13 Ventura"
    assert native_report.recommended_smbios == "MacPro7,1"
    assert "agdpmod=pikera" in native_report.boot_args
    assert "AppleMCEReporterDisabler" in native_report.required_kexts
    assert "RestrictEvents" in native_report.required_kexts
    assert "LucyRTL8125Ethernet" in native_report.required_kexts

    latest_report = engine.evaluate(profile, mode=SelectionMode.LATEST_SUPPORTED)
    assert latest_report.is_compatible is True
    assert latest_report.selected_macos == 15
    assert latest_report.selected_macos_name == "macOS 15 Sequoia"
    assert any("OCLP" in w for w in latest_report.warnings)


def test_amd_rtx_only_is_blocked(
    scanner: HardwareScanner,
    engine: RuleEngine,
) -> None:
    """Ryzen 5800X + RTX 4070 with no iGPU must be blocked cleanly."""
    profile = scanner.parse_report(FIXTURES_DIR / "report_amd_rtx_blocked.json")
    report = engine.evaluate(profile, mode=SelectionMode.ALL_WORKING_NATIVE)

    assert report.is_compatible is False
    assert report.selected_macos is None
    assert report.selected_macos_name == "Unsupported"
    assert len(report.blocking_reasons) >= 1
    assert "No supported GPU" in report.blocking_reasons[0]


def test_asset_manager_rate_limit_and_cache_fallback(tmp_path: Path) -> None:
    """AssetManager raises GitHubRateLimitError on HTTP 403/0 remaining without cache,
    and falls back to cache when a cached copy exists."""

    class FakeResponse:
        status_code = 403
        headers = {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "9999999999"}
        text = "API rate limit exceeded"

    class FakeSession:
        headers: dict[str, str] = {}

        def get(self, *args, **kwargs):
            return FakeResponse()

    mgr = AssetManager(cache_dir=tmp_path, session=FakeSession())  # type: ignore[arg-type]

    with pytest.raises(GitHubRateLimitError):
        mgr.ensure_asset("Lilu")

    # Populate cache and verify fallback succeeds even under force_update=True
    cached_dir = tmp_path / "kext" / "Lilu" / "1.6.9"
    cached_dir.mkdir(parents=True)
    mgr.save_versions(
        {
            "Lilu": {
                "tag": "1.6.9",
                "repo": "acidanthera/Lilu",
                "filename": "Lilu-1.6.9-RELEASE.zip",
                "path": "kext/Lilu/1.6.9",
            }
        }
    )

    resolved = mgr.ensure_asset("Lilu", force_update=True)
    assert resolved == cached_dir


def test_asset_manager_matches_exe_and_latest_sonoma(tmp_path: Path) -> None:
    """Hardware-Sniffer-CLI matches direct .exe releases and AirportItlwm prefers Sonoma14.4."""
    from core.asset_manager import ASSET_REGISTRY

    mgr = AssetManager(cache_dir=tmp_path)
    sniffer_release = {
        "tag_name": "2.1.2",
        "assets": [
            {"name": "Hardware-Sniffer-CLI.exe", "browser_download_url": "https://example.invalid/cli.exe"},
            {"name": "Hardware-Sniffer.exe", "browser_download_url": "https://example.invalid/gui.exe"},
        ],
    }
    selected_sniffer = mgr._select_release_asset(
        sniffer_release, ASSET_REGISTRY["Hardware-Sniffer-CLI"].asset_pattern
    )
    assert selected_sniffer["name"] == "Hardware-Sniffer-CLI.exe"

    itlwm_release = {
        "tag_name": "v2.3.0",
        "assets": [
            {"name": "AirportItlwm_v2.3.0_stable_Sonoma14.0.kext.zip"},
            {"name": "AirportItlwm_v2.3.0_stable_Sonoma14.4.kext.zip"},
        ],
    }
    selected_itlwm = mgr._select_release_asset(
        itlwm_release, ASSET_REGISTRY["AirportItlwm"].asset_pattern
    )
    assert selected_itlwm["name"] == "AirportItlwm_v2.3.0_stable_Sonoma14.4.kext.zip"
