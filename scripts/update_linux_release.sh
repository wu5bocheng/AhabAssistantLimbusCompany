#!/usr/bin/env bash
# Run once per OS boot as the AALC user, before the app opens its socket.
set -euo pipefail

repo="${1:?AALC checkout path required}"
state="${2:-/etc/aalc-lab-release}"
remote=https://github.com/wu5bocheng/AhabAssistantLimbusCompany.git
tested=refs/aalc/tested-linux
export GIT_TERMINAL_PROMPT=0

say() { printf 'AALC release: %s\n' "$*"; }
g() { git -C "$repo" -c core.hooksPath=/dev/null -c submodule.recurse=false "$@"; }

boot_id=$(cat /proc/sys/kernel/random/boot_id)
if [[ -f "$state/skip-boot-id" && "$(cat "$state/skip-boot-id")" == "$boot_id" ]]; then
    say "waiting for the next OS boot"
    exit 0
fi
if [[ -n "$(ss -lntH 'sport = :62333')" ]]; then
    say "app already running; skip update"
    exit 0
fi
if [[ "$(g branch --show-current)" != linux || -n "$(g status --porcelain)" ]]; then
    say "checkout is edited or not on linux; skip update"
    exit 0
fi

head=$(g rev-parse HEAD)
target=$head

consider() {
    local candidate
    candidate=$(g rev-parse --verify --quiet "$1^{commit}") || return 0
    [[ "$candidate" != "$target" ]] || return 0
    if ! g merge-base --is-ancestor "$target" "$candidate"; then
        say "not fast-forwarding to $candidate"
        return 0
    fi
    # The live virtual environment is reused; dependency upgrades need their own rollout.
    if ! g diff --quiet "$head" "$candidate" -- .python-version pyproject.toml uv.lock requirements.txt; then
        say "dependencies changed at $candidate; keep the current environment"
        return 0
    fi
    target=$candidate
}

if [[ -f "$state/queued-sha" ]]; then
    queued=$(cat "$state/queued-sha")
    if [[ "$queued" =~ ^[a-f0-9]{40}$ ]]; then
        consider "$queued"
    fi
fi

if ! timeout 20s git -C "$repo" -c credential.helper= -c http.followRedirects=false \
        fetch --no-tags --no-recurse-submodules "$remote" "+refs/heads/deploy/linux:$tested"; then
    say "GitHub deployment branch unavailable; use the locally available revisions"
fi
consider "$tested"

if [[ "$target" != "$head" ]]; then
    g update-ref refs/aalc/previous-linux "$head"
    g merge --ff-only --no-edit "$target"
    say "activated $target (previous: $head)"
else
    say "keeping $head"
fi
