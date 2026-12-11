"""Runtime Asset Manager for downloading and caching Hackintosh tools and kexts."""

from __future__ import annotations

import json
import os
import re
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests

DEFAULT_CACHE_DIR = Path("cache")
GITHUB_API_BASE = "https://api.github.com"


@dataclass(frozen=True)
class AssetSpec:
    """Definition of an external GitHub Releases asset."""

    name: str
    repo: str
    asset_pattern: str
    kind: str  # "tool" or "kext"
    extract: bool = True


ASSET_REGISTRY: dict[str, AssetSpec] = {
    "Hardware-Sniffer-CLI": AssetSpec(
        name="Hardware-Sniffer-CLI",
        repo="lzhoang2801/Hardware-Sniffer",
        asset_pattern=r"Hardware-Sniffer-CLI.*\.(exe|zip)$",
        kind="tool",
        extract=True,
    ),
    "OpenCorePkg": AssetSpec(
        name="OpenCorePkg",
        repo="acidanthera/OpenCorePkg",
        asset_pattern=r"OpenCore-.*-RELEASE\.zip$",
        kind="tool",
    ),
    "SSDTTime": AssetSpec(
        name="SSDTTime",
        repo="corpnewt/SSDTTime",
        asset_pattern=r".*\.zip$",
        kind="tool",
    ),
    "Lilu": AssetSpec(
        name="Lilu",
        repo="acidanthera/Lilu",
        asset_pattern=r"Lilu-.*-RELEASE\.zip$",
        kind="kext",
    ),
    "VirtualSMC": AssetSpec(
        name="VirtualSMC",
        repo="acidanthera/VirtualSMC",
        asset_pattern=r"VirtualSMC-.*-RELEASE\.zip$",
        kind="kext",
    ),
    "WhateverGreen": AssetSpec(
        name="WhateverGreen",
        repo="acidanthera/WhateverGreen",
        asset_pattern=r"WhateverGreen-.*-RELEASE\.zip$",
        kind="kext",
    ),
    "AppleALC": AssetSpec(
        name="AppleALC",
        repo="acidanthera/AppleALC",
        asset_pattern=r"AppleALC-.*-RELEASE\.zip$",
        kind="kext",
    ),
    "RestrictEvents": AssetSpec(
        name="RestrictEvents",
        repo="acidanthera/RestrictEvents",
        asset_pattern=r"RestrictEvents-.*-RELEASE\.zip$",
        kind="kext",
    ),
    "CpuTopologyRebuild": AssetSpec(
        name="CpuTopologyRebuild",
        repo="b00t0x/CpuTopologyRebuild",
        asset_pattern=r"CpuTopologyRebuild-.*-RELEASE\.zip$",
        kind="kext",
    ),
    "AirportItlwm": AssetSpec(
        name="AirportItlwm",
        repo="OpenIntelWireless/itlwm",
        asset_pattern=r"AirportItlwm_.*_stable_Sonoma.*\.zip$",
        kind="kext",
    ),
    "itlwm": AssetSpec(
        name="itlwm",
        repo="OpenIntelWireless/itlwm",
        asset_pattern=r"itlwm_.*_stable\.kext\.zip$",
        kind="kext",
    ),
    "IntelBluetoothFirmware": AssetSpec(
        name="IntelBluetoothFirmware",
        repo="OpenIntelWireless/IntelBluetoothFirmware",
        asset_pattern=r"IntelBluetoothFirmware-.*\.zip$",
        kind="kext",
    ),
    "AirportBrcmFixup": AssetSpec(
        name="AirportBrcmFixup",
        repo="acidanthera/AirportBrcmFixup",
        asset_pattern=r"AirportBrcmFixup-.*-RELEASE\.zip$",
        kind="kext",
    ),
    "IntelMausi": AssetSpec(
        name="IntelMausi",
        repo="acidanthera/IntelMausi",
        asset_pattern=r"IntelMausi-.*-RELEASE\.zip$",
        kind="kext",
    ),
    "AppleIGC": AssetSpec(
        name="AppleIGC",
        repo="SongXiaoXi/AppleIGC",
        asset_pattern=r"AppleIGC-.*-RELEASE\.zip$",
        kind="kext",
    ),
    "RealtekRTL8111": AssetSpec(
        name="RealtekRTL8111",
        repo="Mieze/RTL8111_driver_for_OS_X",
        asset_pattern=r"RealtekRTL8111-.*\.zip$",
        kind="kext",
    ),
    "LucyRTL8125Ethernet": AssetSpec(
        name="LucyRTL8125Ethernet",
        repo="Mieze/LucyRTL8125Ethernet",
        asset_pattern=r"LucyRTL8125Ethernet-.*\.zip$",
        kind="kext",
    ),
    "NootRX": AssetSpec(
        name="NootRX",
        repo="ChefKissInc/NootRX",
        asset_pattern=r"NootRX-.*-RELEASE\.zip$",
        kind="kext",
    ),
    "NootedRed": AssetSpec(
        name="NootedRed",
        repo="ChefKissInc/NootedRed",
        asset_pattern=r"NootedRed-.*-RELEASE\.zip$",
        kind="kext",
    ),
}


class GitHubRateLimitError(RuntimeError):
    """Raised when GitHub API rate limits are exceeded and no cache is available."""

    def __init__(self, message: str, reset_timestamp: int | None = None) -> None:
        super().__init__(message)
        self.reset_timestamp = reset_timestamp


class AssetDownloadError(RuntimeError):
    """Raised when an asset cannot be located or downloaded."""


class AssetManager:
    """Downloads, verifies, and caches Hackintosh tools and kexts from GitHub Releases."""

    def __init__(
        self,
        cache_dir: Path | str = DEFAULT_CACHE_DIR,
        github_token: str | None = None,
        timeout: int = 30,
        session: requests.Session | None = None,
        log_callback: Callable[[str], None] | None = None,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.versions_file = self.cache_dir / "versions.json"
        self.timeout = timeout
        self.log_callback = log_callback
        self.session = session or requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/vnd.github+json",
                "User-Agent": "HackiForge/1.0",
            }
        )
        token = github_token or os.environ.get("GITHUB_TOKEN")
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"

    def _log(self, message: str) -> None:
        if self.log_callback:
            self.log_callback(message)

    def load_versions(self) -> dict[str, dict[str, str]]:
        """Read cached version metadata from versions.json."""
        if not self.versions_file.exists():
            return {}
        try:
            return json.loads(self.versions_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def save_versions(self, versions: dict[str, dict[str, str]]) -> None:
        """Persist version metadata to versions.json."""
        self.versions_file.write_text(
            json.dumps(versions, indent=2, sort_keys=True),
            encoding="utf-8",
        )

    def get_cached_path(self, asset_name: str) -> Path | None:
        """Return the local cached path for an asset if it exists."""
        versions = self.load_versions()
        entry = versions.get(asset_name)
        if not entry:
            return None
        path = Path(entry.get("path", ""))
        if not path.is_absolute():
            path = self.cache_dir / path
        return path if path.exists() else None

    def fetch_latest_release(self, repo: str) -> dict:
        """Query GitHub Releases API for the latest release with rate-limit handling."""
        url = f"{GITHUB_API_BASE}/repos/{repo}/releases/latest"
        response = self.session.get(url, timeout=self.timeout)

        if response.status_code in (403, 429):
            remaining = response.headers.get("X-RateLimit-Remaining")
            reset_raw = response.headers.get("X-RateLimit-Reset")
            retry_after = response.headers.get("Retry-After")
            reset_ts = int(reset_raw) if reset_raw and reset_raw.isdigit() else None
            if remaining == "0" or response.status_code == 429 or retry_after:
                wait_hint = ""
                if reset_ts:
                    seconds = max(0, reset_ts - int(time.time()))
                    wait_hint = f" Resets in {seconds}s."
                raise GitHubRateLimitError(
                    f"GitHub API rate limit exceeded for {repo}.{wait_hint} "
                    "Set GITHUB_TOKEN to increase limits.",
                    reset_timestamp=reset_ts,
                )

        if response.status_code != 200:
            raise AssetDownloadError(
                f"GitHub API error {response.status_code} for {repo}: {response.text[:200]}"
            )

        return response.json()

    def _select_release_asset(self, release_data: dict, pattern: str) -> dict:
        regex = re.compile(pattern, re.IGNORECASE)
        matches = [
            asset
            for asset in release_data.get("assets", [])
            if regex.search(asset.get("name", ""))
        ]
        if matches:
            matches.sort(key=lambda a: a.get("name", ""), reverse=True)
            return matches[0]
        raise AssetDownloadError(
            f"No release asset matching '{pattern}' found in tag '{release_data.get('tag_name')}'."
        )

    @staticmethod
    def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
        dest_resolved = dest_dir.resolve()
        dest_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                target = (dest_dir / member.filename).resolve()
                if not str(target).startswith(str(dest_resolved)):
                    raise AssetDownloadError(
                        f"Unsafe zip entry detected: {member.filename}"
                    )
            zf.extractall(dest_dir)

    def ensure_asset(
        self,
        asset_name: str,
        force_update: bool = False,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> Path:
        """Ensure an asset is downloaded and cached locally, returning its cache path."""
        spec = ASSET_REGISTRY.get(asset_name)
        if spec is None:
            raise KeyError(f"Unknown asset '{asset_name}'.")

        versions = self.load_versions()
        cached_entry = versions.get(asset_name)
        cached_path = self.get_cached_path(asset_name)

        if cached_path and not force_update:
            self._log(f"[cache] Using cached {asset_name} ({cached_entry.get('tag', 'unknown')})")
            return cached_path

        try:
            release = self.fetch_latest_release(spec.repo)
        except (GitHubRateLimitError, requests.RequestException) as exc:
            if cached_path:
                self._log(
                    f"[warn] Could not check updates for {asset_name} ({exc}); falling back to cache."
                )
                return cached_path
            raise

        tag = release.get("tag_name", "unknown")
        if cached_path and cached_entry and cached_entry.get("tag") == tag:
            self._log(f"[cache] {asset_name} is already up to date ({tag}).")
            return cached_path

        asset_info = self._select_release_asset(release, spec.asset_pattern)
        download_url = asset_info["browser_download_url"]
        filename = asset_info["name"]

        asset_root = self.cache_dir / spec.kind / asset_name
        asset_root.mkdir(parents=True, exist_ok=True)
        archive_path = asset_root / filename

        self._log(f"[download] Fetching {asset_name} {tag} ({filename})...")
        with self.session.get(download_url, stream=True, timeout=self.timeout) as resp:
            if resp.status_code != 200:
                raise AssetDownloadError(
                    f"Failed to download {download_url} (HTTP {resp.status_code})."
                )
            total = int(resp.headers.get("Content-Length", 0))
            downloaded = 0
            with archive_path.open("wb") as handle:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        handle.write(chunk)
                        downloaded += len(chunk)
                        if progress_callback:
                            progress_callback(downloaded, total)

        final_path = archive_path
        if spec.extract and archive_path.suffix.lower() == ".zip":
            extract_dir = asset_root / tag
            self._safe_extract_zip(archive_path, extract_dir)
            final_path = extract_dir

        versions[asset_name] = {
            "tag": tag,
            "repo": spec.repo,
            "filename": filename,
            "path": str(final_path.relative_to(self.cache_dir)),
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        self.save_versions(versions)
        self._log(f"[ready] Cached {asset_name} {tag} at {final_path}")
        return final_path

    def ensure_many(
        self,
        asset_names: list[str],
        force_update: bool = False,
    ) -> dict[str, Path]:
        """Download or verify multiple assets and return a mapping of name -> local path."""
        results: dict[str, Path] = {}
        for name in asset_names:
            results[name] = self.ensure_asset(name, force_update=force_update)
        return results
