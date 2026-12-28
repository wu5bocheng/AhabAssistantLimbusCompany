"""Record why Mirror Dungeon recovery was entered, before the UI changes."""

from datetime import datetime
from pathlib import Path
from uuid import uuid4

from module.logger import log

MAX_FAILURE_SCREENSHOTS = 40


def record_mirror_failure(reason, floor, frame, detail=""):
    """Save the already matched frame; diagnostics must never change game flow."""
    context = f"镜牢退出原因={reason} 楼层={floor or '未知'} {detail}".strip()
    log.warning(context)
    try:
        if frame is None:
            return
        directory = Path("logs/mirror-failures")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = directory / f"{datetime.now():%Y%m%d-%H%M%S-%f}-{reason}-{uuid4().hex[:8]}.png"
        frame.save(path, format="PNG")
        log.warning(f"镜牢失败截图已保存：{path.resolve()}")
        saved = sorted(directory.glob("*.png"))
        for old in saved[:-MAX_FAILURE_SCREENSHOTS]:
            old.unlink(missing_ok=True)
    except (OSError, ValueError, TypeError):
        log.warning("无法保存镜牢失败截图", exc_info=True)
