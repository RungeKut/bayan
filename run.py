"""Точка входа: python run.py [--silent]."""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk
import traceback


def _enable_dpi() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass


def main() -> int:
    _enable_dpi()

    from bayan.app import BayanUI
    from bayan.backend import AudioBackend, SilentBackend
    from bayan.config import load_settings
    from bayan.engine import SynthEngine
    from bayan.rawinput import RawKeyboardHub
    from bayan.router import Router

    settings = load_settings()
    engine = SynthEngine()
    engine.set_volume(settings["volume"])
    engine.set_reverb(settings["reverb"])
    engine.set_register(settings["register"])
    engine.set_accent(False)

    silent = "--silent" in sys.argv
    backend = SilentBackend(engine) if silent else AudioBackend(engine)
    backend.start()
    if not backend.ok and not silent:
        backend = SilentBackend(engine)
        backend.start()

    hub = RawKeyboardHub()
    hub.start()

    router = Router(engine)
    router.octave = settings["octave"]
    router.register = settings["register"]
    router.background = bool(settings["background"])

    root = tk.Tk()
    ui = BayanUI(root, engine, backend, hub, router, settings)
    if not backend.ok:
        ui._toast("Звуковое устройство недоступно — тихий режим")
    try:
        root.mainloop()
    finally:
        try:
            backend.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            hub.stop()
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        import os
        from pathlib import Path

        trace = traceback.format_exc()
        try:
            sys.stderr.write(trace)
        except Exception:  # noqa: BLE001
            pass
        try:
            log = Path(os.environ.get("TEMP", ".")) / "Bayan-error.log"
            log.write_text(trace, encoding="utf-8")
        except OSError:
            pass
        try:
            ctypes.windll.user32.MessageBoxW(
                None, trace[-1800:], "БАЯН — ошибка запуска", 0x10
            )
        except Exception:  # noqa: BLE001
            print(trace)
        raise SystemExit(1)
