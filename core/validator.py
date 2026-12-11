"""OpenCore config.plist validator wrapping ocvalidate.exe."""

from __future__ import annotations

import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable


ISSUE_SUMMARY_RE = re.compile(r"found\s+(\d+)\s+issue", re.IGNORECASE)


@dataclass
class ValidationResult:
    """Structured result from running ocvalidate.exe on config.plist."""

    is_valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    raw_output: str = ""
    exit_code: int = -1

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ConfigValidator:
    """Runs ocvalidate.exe and parses warnings/errors into a ValidationResult."""

    def __init__(
        self,
        ocvalidate_path: Path | str | None = None,
        log_callback: Callable[[str], None] | None = None,
    ) -> None:
        self.ocvalidate_path = Path(ocvalidate_path) if ocvalidate_path else None
        self.log_callback = log_callback

    def _log(self, message: str) -> None:
        if self.log_callback:
            self.log_callback(message)

    def resolve_executable(self, cache_dir: Path | str = Path("cache")) -> Path | None:
        """Locate ocvalidate.exe from explicit path or local cache."""
        if self.ocvalidate_path and self.ocvalidate_path.exists():
            return self.ocvalidate_path

        root = Path(cache_dir)
        candidates = [
            root / "OpenCore" / "Utilities" / "ocvalidate" / "ocvalidate.exe",
            root / "tool" / "OpenCorePkg" / "Utilities" / "ocvalidate" / "ocvalidate.exe",
        ]
        for candidate in candidates:
            if candidate.exists():
                return candidate

        if root.exists():
            matches = list(root.rglob("ocvalidate.exe"))
            if matches:
                return matches[0]
        return None

    def validate(
        self,
        config_plist_path: Path | str,
        timeout: int = 30,
    ) -> ValidationResult:
        """Execute ocvalidate.exe against config.plist and parse the output."""
        plist_path = Path(config_plist_path)
        if not plist_path.exists():
            return ValidationResult(
                is_valid=False,
                errors=[f"config.plist not found: {plist_path}"],
                raw_output="",
                exit_code=-1,
            )

        exe = self.resolve_executable()
        if not exe:
            return ValidationResult(
                is_valid=False,
                errors=["ocvalidate.exe not found. Download OpenCorePkg assets first."],
                raw_output="",
                exit_code=-1,
            )

        cmd = [str(exe), str(plist_path)]
        self._log(f"[validate] Running: {' '.join(cmd)}")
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
            return ValidationResult(
                is_valid=False,
                errors=[f"Failed to execute ocvalidate.exe: {exc}"],
                raw_output="",
                exit_code=-1,
            )

        raw_output = "\n".join(
            part.strip() for part in (completed.stdout, completed.stderr) if part and part.strip()
        )
        if raw_output:
            self._log(raw_output)

        return self.parse_output(raw_output, completed.returncode)

    @staticmethod
    def parse_output(raw_output: str, exit_code: int) -> ValidationResult:
        """Parse ocvalidate stdout/stderr into errors and warnings."""
        errors: list[str] = []
        warnings: list[str] = []

        lines = [line.strip() for line in raw_output.splitlines() if line.strip()]
        no_issues_banner = any("no issues found" in line.lower() for line in lines)

        for line in lines:
            lower = line.lower()
            if "no issues found" in lower:
                continue
            if lower.startswith("note:") or lower.startswith("done checking"):
                continue
            if "warning" in lower:
                warnings.append(line)
                continue
            if (
                lower.startswith("ocs:")
                or "error" in lower
                or "missing" in lower
                or "invalid" in lower
                or "cannot" in lower
                or "corrupt" in lower
                or "duplicate" in lower
                or ISSUE_SUMMARY_RE.search(line)
            ):
                # Avoid duplicating the summary footer if concrete errors were already captured
                if ISSUE_SUMMARY_RE.search(line) and errors:
                    continue
                errors.append(line)

        if exit_code != 0 and not errors:
            errors.append(
                f"ocvalidate exited with non-zero status ({exit_code}): {raw_output or 'unknown error'}"
            )

        is_valid = exit_code == 0 and len(errors) == 0 and (no_issues_banner or not lines or len(errors) == 0)
        return ValidationResult(
            is_valid=is_valid,
            errors=errors,
            warnings=warnings,
            raw_output=raw_output,
            exit_code=exit_code,
        )
