"""HackiForge application entry point."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from core.rule_engine import RuleEngine, SelectionMode
from core.scanner import HardwareScanner


def resource_path(relative_path: str) -> Path:
    """Resolve bundled asset paths for normal execution and PyInstaller _MEIPASS."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / relative_path


def run_cli(report_path: Path, mode: str) -> int:
    """Evaluate a Hardware-Sniffer Report.json from the command line."""
    scanner = HardwareScanner()
    profile = scanner.parse_report(report_path)
    engine = RuleEngine()
    selection_mode = (
        SelectionMode.LATEST_SUPPORTED
        if mode == "latest"
        else SelectionMode.ALL_WORKING_NATIVE
    )
    report = engine.evaluate(profile, mode=selection_mode)
    print(json.dumps(report.to_dict(), indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HackiForge — Automated OpenCore EFI Builder")
    parser.add_argument(
        "--report",
        type=Path,
        help="Evaluate an existing Hardware-Sniffer Report.json in CLI mode.",
    )
    parser.add_argument(
        "--mode",
        choices=("native", "latest"),
        default="native",
        help="macOS selection mode (default: native).",
    )
    args = parser.parse_args(argv)

    if args.report:
        return run_cli(args.report, args.mode)

    from ui.main_window import launch_gui

    return launch_gui(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
