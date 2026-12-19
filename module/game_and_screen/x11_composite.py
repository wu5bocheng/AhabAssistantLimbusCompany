"""X11 window drawables backed by XComposite, independent of desktop stacking."""

from contextlib import contextmanager

from Xlib.error import CatchError
from Xlib.ext import composite


class X11CompositeCapture:
    """Keep a window redirected while capturing it; name its current pixmap per frame."""

    def __init__(self, display):
        self._display = display
        self._available = display.has_extension("Composite")
        if self._available:
            version = display.composite_query_version()
            self._available = (version.major_version, version.minor_version) >= (0, 2)
        self._window = None

    def release_other_than(self, window_id: int) -> None:
        if self._window is not None and self._window.id != window_id:
            self._window.composite_unredirect_window(composite.RedirectAutomatic, onerror=CatchError())
            self._window = None

    @contextmanager
    def drawable(self, window):
        if not self._available:
            raise RuntimeError("XComposite unavailable")
        self.release_other_than(window.id)
        if self._window is None:
            error = CatchError()
            # Automatic redirection preserves the game's appearance on the desktop.
            window.composite_redirect_window(composite.RedirectAutomatic, onerror=error)
            self._display.sync()
            if error.get_error() is not None:
                raise error.get_error()
            self._window = window
        # A resize or remap replaces the backing pixmap. Do not cache its XID.
        error = CatchError()
        pixmap = window.composite_name_window_pixmap(onerror=error)
        try:
            self._display.sync()
            if error.get_error() is not None:
                self.release_other_than(0)
                raise error.get_error()
            yield pixmap
        finally:
            pixmap.free(onerror=CatchError())
