"""Run on a disposable X11 display with AALC_TEST_X11_DISPLAY set to its name."""

import logging
import os
import sys

import pytest

if sys.platform != "linux" or not os.environ.get("AALC_TEST_X11_DISPLAY"):
    pytest.skip("Requires a disposable X11 display", allow_module_level=True)
if os.environ["AALC_TEST_X11_DISPLAY"] != os.environ.get("DISPLAY"):
    pytest.exit("The test display must match DISPLAY")


def test_capture_preserves_the_client_image_under_an_overlay(caplog):
    from PIL import ImageChops
    from Xlib import X, display

    from module.game_and_screen.x11_handle import X11Handle

    caplog.set_level(logging.DEBUG, logger="AALC")
    server = display.Display()
    if not server.has_extension("Composite"):
        server.close()
        pytest.skip("The X server does not support XComposite")

    root = server.screen().root
    window_args = (32, 32, 320, 180, 0, server.screen().root_depth)
    game = root.create_window(*window_args, background_pixel=0x246197)
    overlay = root.create_window(*window_args, background_pixel=0xBD2039)
    try:
        game.map()
        server.sync()
        handle = X11Handle()
        handle._hwnd = game.id
        first = handle.capture_window_image(offscreen=True)
        assert first is not None and first.getpixel((50, 50)) == (36, 97, 151)

        overlay.map()
        overlay.configure(stack_mode=X.Above)
        server.sync()
        covered = handle.capture_window_image(offscreen=True)
        assert covered is not None and ImageChops.difference(first, covered).getbbox() is None

        game.configure(width=256, height=144, border_width=2)
        server.sync()
        resized = handle.capture_window_image(offscreen=True)
        assert resized is not None and resized.size == (256, 144)
        assert resized.getpixel((50, 50)) == (36, 97, 151)
    finally:
        server.close()


def test_background_input_targets_only_the_game(monkeypatch):
    from Xlib import X, display

    from module.automation.input_handlers import x11_message_input
    from module.game_and_screen.x11_handle import X11Handle

    server = display.Display()
    root = server.screen().root
    mask = X.ButtonPressMask | X.ButtonReleaseMask | X.KeyPressMask | X.KeyReleaseMask
    args = (32, 48, 320, 180, 0, server.screen().root_depth)
    game = root.create_window(*args, event_mask=mask)
    overlay = root.create_window(*args, event_mask=mask)
    try:
        game.map()
        overlay.map()
        overlay.set_input_focus(X.RevertToParent, X.CurrentTime)
        server.sync()
        initial_pointer = root.query_pointer()
        handle = X11Handle()
        handle._hwnd = game.id
        monkeypatch.setattr(x11_message_input.screen, "handle", handle)
        backend = x11_message_input.X11MessageInput()
        assert backend.click(88, 100)
        assert backend.press("enter")
        assert backend.click(31, 100) is False  # Outside the game client.
        server.sync()
        events = [server.next_event() for _ in range(server.pending_events())]
        assert [e.type for e in events] == [X.ButtonPress, X.ButtonRelease, X.KeyPress, X.KeyRelease]
        assert all(e.window.id == game.id for e in events)
        assert (events[0].event_x, events[0].event_y) == (56, 52)
        assert server.get_input_focus().focus.id == overlay.id
        pointer = root.query_pointer()
        assert (pointer.root_x, pointer.root_y) == (initial_pointer.root_x, initial_pointer.root_y)
    finally:
        server.close()
