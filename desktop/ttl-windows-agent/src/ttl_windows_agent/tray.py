"""Windows system-tray companion for the TTL Agent dashboard."""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any, Callable


class TrayUnavailableError(RuntimeError):
    pass


class SystemTrayController:
    def __init__(
        self,
        *,
        request_scan: Callable[[], None],
        open_window: Callable[[], None],
        stop_agent: Callable[[], None],
        log_file: Path,
        logger: logging.Logger | None = None,
    ) -> None:
        self.request_scan = request_scan
        self.open_window = open_window
        self.stop_agent = stop_agent
        self.log_file = Path(log_file)
        self.logger = logger or logging.getLogger("ttl_windows_agent")
        self._icon: Any | None = None

    def start(self, *, open_window: Callable[[], None] | None = None) -> None:
        try:
            import pystray
            from PIL import Image, ImageDraw, ImageFont
        except ImportError as exc:
            raise TrayUnavailableError("System tray dependencies are not installed. Reinstall the Agent package.") from exc

        if open_window is not None:
            self.open_window = open_window
        image = Image.new("RGBA", (64, 64), (20, 36, 62, 255))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((3, 3, 61, 61), radius=13, fill=(22, 75, 125, 255))
        font = ImageFont.load_default()
        draw.text((13, 23), "TTL", fill=(255, 255, 255, 255), font=font)

        def open_logs(_icon: Any, _item: Any) -> None:
            try:
                if os.name == "nt":
                    os.startfile(str(self.log_file))  # type: ignore[attr-defined]
                else:
                    self.logger.info("Log file location: %s", self.log_file)
            except OSError:
                self.logger.exception("Could not open the Agent log file")

        def scan_now(_icon: Any, _item: Any) -> None:
            self.request_scan()

        def show_window(_icon: Any, _item: Any) -> None:
            self.open_window()

        def exit_agent(_icon: Any, _item: Any) -> None:
            self.stop_agent()

        menu = pystray.Menu(
            pystray.MenuItem("Open TTL Windows Agent", show_window, default=True),
            pystray.MenuItem("Run discovery now", scan_now),
            pystray.MenuItem("Open Agent log", open_logs),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Exit TTL Windows Agent", exit_agent),
        )
        self._icon = pystray.Icon("TTLWindowsAgent", image, "Trading Truth Layer Windows Agent", menu)
        try:
            self._icon.run_detached()
        except Exception as exc:
            self._icon = None
            raise TrayUnavailableError("The Windows system tray could not be started.") from exc

    def stop(self) -> None:
        icon = self._icon
        self._icon = None
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                self.logger.exception("Could not stop the Agent tray icon")
