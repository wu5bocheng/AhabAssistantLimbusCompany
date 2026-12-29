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


def safe_resume_profile(cfg) -> bool:
    """A bounded resume suppresses module synthesis and reward/refresh work itself."""
    return (
        cfg.mirror is True and cfg.simulator is False
        and type(cfg.skip_enkephalin) is bool
        and cfg.daily_task is False and cfg.get_reward is False and cfg.buy_enkephalin is False
    )


def safe_mirror_profile(cfg) -> bool:
    """The stricter external speed preset still requires skipping synthesis."""
    return safe_resume_profile(cfg) and cfg.skip_enkephalin is True
