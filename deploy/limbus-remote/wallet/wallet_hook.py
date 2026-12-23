"""Optional AALC adapter for its native Lunacy-to-Enkephalin task."""
import json
import sys
import time
from functools import wraps
from importlib.machinery import PathFinder
from pathlib import Path

TARGET = "tasks.base.script_task_scheme"


def _observer():
    # Use the app's existing model and X11 capture. Do not change the app's screenshot or input state.
    from module.config import cfg
    from module.game_and_screen import screen
    from module.ocr import ocr
    from wallet import HudReader, agreed_samples
    from wallet_report import BALANCES

    reader = HudReader(ocr.engine)

    def sample():
        old = {}
        best = {}
        for _ in range(4):
            if cfg.win_input_type == "x11_background":
                image = screen.handle.capture_window_image(offscreen=True)
            else:
                image = screen.handle.capture_window_image()
            result = reader.read(image) if image is not None else {}
            match = agreed_samples(old, result)
            if len(match) == len(BALANCES):
                return match
            if len(match) >= len(best):
                best = match
            old = result
            time.sleep(.20)
        return best

    return sample


def _record(path, before, after):
    from module.logger import log
    from wallet_report import PREFIX, build_report

    payload = json.dumps(build_report(before, after), separators=(",", ":"))
    log.info(PREFIX + payload)
    target = Path(path)
    tmp = target.with_suffix(".next")
    with tmp.open("w", encoding="utf8") as stream:
        stream.write(payload)
    tmp.replace(target)


def wrap(fn, report_path, create_reader=_observer, record=_record):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        sample = None
        before = {}
        try:
            sample = create_reader()
            before = sample()
        except Exception:
            pass
        try:
            return fn(*args, **kwargs)
        finally:
            try:
                after = sample() if sample is not None else {}
                record(report_path, before, after)
            except Exception:
                # Readout errors must never replace a real task outcome.
                pass

    return wrapped


class WalletLoader:
    def __init__(self, upstream, report_path):
        self.upstream = upstream
        self.report_path = report_path

    def create_module(self, spec):
        return self.upstream.create_module(spec)

    def exec_module(self, module):
        self.upstream.exec_module(module)
        fn = getattr(module, "lunacy_to_enkephalin", None)
        if callable(fn):
            module.lunacy_to_enkephalin = wrap(fn, self.report_path)


class WalletFinder:
    def __init__(self, report_path):
        self.report_path = report_path

    def find_spec(self, fullname, path, target=None):
        if fullname != TARGET:
            return None
        spec = PathFinder.find_spec(fullname, path, target)
        if spec is not None and spec.loader is not None and hasattr(spec.loader, "exec_module"):
            spec.loader = WalletLoader(spec.loader, self.report_path)
        return spec


def install(report_path):
    sys.meta_path.insert(0, WalletFinder(report_path))
