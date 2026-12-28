# Linux fork maintenance

This branch tracks `KIYI671/AhabAssistantLimbusCompany:main`. Preserve upstream history with real merge commits; never squash upstream synchronization.

- Keep upstream-owned game/UI code as close to upstream as practical. Add platform-specific implementations to existing Linux/X11/Wayland/Proton backends; keep only the dispatch or capability check in shared code. Do not copy entire upstream classes.
- Keep fork-specific workflow rules out of shared orchestration where practical: Luxcavation in `tasks/daily/lux_workflow.py`, Luxcavation roster verification in `tasks/teams/lux_roster.py`, weekly hard mirror in `tasks/mirror/weekly_policy.py`, Linux capture in `module/automation/linux_screenshot.py`, Proton lifecycle in `module/game_and_screen/proton_session.py`, Linux power and scheduling in `module/system/linux_power.py` and `module/system/linux_scheduler.py`. Extend these modules before adding code to their shared entry points.
- Keep AWS, Discord and EC2 lifecycle code in `deploy/limbus-remote/`. Game code must not depend on AWS or Discord.
- Prefer deleting duplicate code, reusing upstream fixes and small explicit dispatch over extra abstraction layers, compatibility wrappers, or monkey patches.
- Keep behavior changes, upstream synchronization, and structural refactors in separate commits. When upstream already implements a fork fix, remove the duplicate after verifying equivalent behavior.
- Preserve Linux-specific dependencies, failure screenshots, bounded retry/progress behavior, and existing deployment interfaces. Preserve Windows behavior; do not change it solely to simplify Linux.
- Before updating `linux`, review the diff against upstream main (especially modified upstream files, not just total lines), run the existing Linux checks, and ensure regressions for affected behavior are covered. Do not advance `deploy/linux` manually: the Linux CI promotion job owns that branch.
- If a shared edit can be useful upstream, prefer a small upstream-compatible patch that can be proposed separately; keep personal game policy and infrastructure in the fork.
