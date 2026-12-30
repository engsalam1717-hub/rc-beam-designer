from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from rc_beam_designer.app.controller import AppController
from rc_beam_designer.ui.main_window import MainWindow
from rc_beam_designer.ui.theme import apply_theme
from rc_beam_designer.utils.logging_config import setup_logging
from rc_beam_designer.utils.paths import icon_path


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="RC Beam Designer for ETABS")
    p.add_argument("--offline", action="store_true", help="Run in offline sample-data mode")
    p.add_argument("--log-level", default="INFO", help="Logging level")
    p.add_argument("--self-test", metavar="DIR", help="Check this build, write the results to DIR and exit")
    return p.parse_args()


def run_self_test(out_dir: str) -> int:
    from rc_beam_designer.utils.self_test import run

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    try:
        run(out_dir)
        result = "OK"
    except Exception as exc:
        logging.exception("Self test failed")
        result = f"FAILED: {type(exc).__name__}: {exc}"
    (out / "self_test.txt").write_text(result, encoding="utf-8")
    return 0 if result == "OK" else 1


def main() -> int:
    # A windowed exe has no console streams; libraries such as tqdm still write to them.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    args = parse_args()
    setup_logging(args.log_level)

    app = QApplication(sys.argv)
    apply_theme(app)
    app.setWindowIcon(QIcon(str(icon_path())))
    if args.self_test:
        return run_self_test(args.self_test)
    controller = AppController(offline_mode=args.offline)
    window = MainWindow(controller)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
