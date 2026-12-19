"""A one-run Mirror Dungeon budget for a local recovery supervisor."""

MAX_MIRROR_ROUNDS = 9999


def parse_mirror_resume(args: list[str]) -> int:
    """Parse the arguments after the program name; recovery never queues a normal start."""
    if len(args) != 2 or args[0] != "resume-mirror":
        raise ValueError("expected resume-mirror and one positive integer")
    raw = args[1]
    if not raw or len(raw) > 4 or not raw.isascii() or not raw.isdecimal():
        raise ValueError("invalid Mirror Dungeon budget")
    count = int(raw)
    if not 1 <= count <= MAX_MIRROR_ROUNDS:
        raise ValueError("Mirror Dungeon budget out of range")
    return count


def safe_mirror_profile(cfg) -> bool:
    return (
        cfg.mirror is True and cfg.simulator is False and cfg.skip_enkephalin is True
        and cfg.daily_task is False and cfg.get_reward is False and cfg.buy_enkephalin is False
    )
