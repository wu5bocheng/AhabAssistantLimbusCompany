# Limbus Remote (Linux)
Canonical source snapshot of the Discord-controlled Linux EC2 automation stack.
The game automation itself remains in the repository's Linux branch; the
provisioning and transport code below is kept separate from game code.

## Architecture

- `lambda/limbus-discord-bot`: signed Discord interactions, persistent dashboard,
  start/stop and private desktop controls, dashboard cleanup, and channel-verified
  lifecycle notices. Interaction follow-up webhooks are Discord's reply mechanism;
  they are not the deprecated incoming notification webhook.
- `lambda/limbus-discord-log-router`: host progress and alerts through the bot
  token in SSM. Verifies the source host, guild, parent category, distinct
  channels, matching channel permission overwrites and delivery acknowledgement.
- `lambda/limbus-linux-automation-controller`: leased EC2 lifecycle and guest
  commands. Kept separate to preserve least-privilege boundaries.
- `host/`: actual guest runner, progress reporter, private Tailscale desktop
  control, watchdog and farm support scripts.
- `wallet/`: single canonical wallet observer and report formatter. Adaptive
  Otsu-derived thresholds plus two-threshold votes and consecutive-frame
  agreement handle dim module/box glyphs without inventing a zero.
- `ssm/`, `stepfunctions/`: guest command and workflow source templates.
  Generated archives are not checked in.

## Deployment and configuration

Build locally with Python 3.10+:

```sh
python build.py --output dist
```

The builder also emits `automation-guest.compact.json` for the CloudFormation
`Guest.Properties.Content` resource. Its decoded shell script is identical to
the regular document (with mode/lifecycle passed as fixed positional
arguments). Use the CI-promoted revision and update the stack in place rather
than maintaining a separate hand-edited SSM launch script.

Pass `--controller-arn` to additionally render the Step Functions definition.
The Lambda ZIPs use the Lambda-provided AWS SDK and contain the actual handler
source. Deploy with narrowly scoped IAM roles and separate per-environment
settings. No live Lambda environment, credentials, Discord IDs, EC2 identity,
or Tailscale address are checked in.

Copy `host/config.example.json` to `/etc/limbus-remote/config.json`, fill in the
non-secret values, and make it root-owned, not group/world-writable (0644).
All host settings can also be supplied by environment. For restored legacy hosts,
pass `--host-config /path/to/non-secret-config.json` to the builder. The managed
guest installs the canonical settings helper and fills missing settings atomically
without overwriting existing values; conflicting host identities fail closed.
The optional settings file is deployment input, not checked into the repository. The same config is readable by the systemd
reporter and SSM guest command. The reporter fails closed on wrong host identity
or invalid/overlapping channel destinations. Keep the bot token in SecureString;
do not put tokens or webhook URLs in the config.

Install `wallet/wallet_report.py` alongside the canonical reporter; the SSM
document regenerates the remaining wallet files from source. Configure
`LIMBUS_DESKTOP_URL` on the Bot Lambda to the same Tailscale-only URL returned by
host_control (HTTP(S), port 6082, /vnc.html and standard auto-connect query).
Keep the existing Lambda env variable names and configure the Router's
`GUILD`, `BOT`, `DASHBOARD`, `LOG_CHANNEL`, `ALERT_CHANNEL`, `CATEGORY`,
`TOKEN_PARAMETER`, and `HOST_INSTANCE`. The Bot's channel IDs are stored in its
existing state table. The Router should only be invokable by authorized host
and service roles.

## Deprecated / removed from canonical source

- Direct legacy StatusUpdate/incoming webhook notifications and unused host
  webhook constants/payload helper. Bot verification now checks both split
  channels; interactive reply webhooks remain.
- Per-machine constants in source. Use the explicit non-secret config and
  scoped secrets instead; the repository stays public-safe.
- Historical reporter copies, pre-migration backups and the private
  incremental `discord-wallet.patch`. The reporter now already contains the
  canonical wallet formatter integration; the generated guest document refuses
  to blindly patch older reporters.
- Generated gzip payloads in committed SSM documents. The builder creates them
  from the tracked sources, eliminating divergent copies.

Ubuntu security updates remain enabled. The managed guest installs a scoped
`needrestart` override for AALC, its reporter/watchdog, Steam and the virtual
display: install updates normally, defer automatic restart of these game-only
services to the next normal boot. Manual restarts and ordinary service restart
policies are unchanged. This prevents unattended library updates from
interrupting a long Mirror Dungeon run.
The root watchdog retains `CAP_SETUID` solely to execute profile, screenshot and
game-stop helpers as the less-privileged desktop user; existing systemd
sandbox settings remain intact.

The guest does not patch the AALC Git checkout. Weekly hard-mode/reward and
mirror-lobby behavior belongs in the tested Linux release. The farm mode
requires the integrated weekly policy and sets the existing Team 1 preset.
The boot-local dispatch guard prevents repeated farm/daily starts. The
restored-image migration of installed host refill defaults is isolated from
the app checkout; the canonical defaults and watchdog now use three refills.

The published source is a migration target, not an automatic deployment:
install the non-secret config and canonical host reporter first; validate the
router, dashboard, private desktop, and workflow in a test environment before
replacing the live Lambdas or SSM default. Do not delete old runtime resources
or the deprecated webhook parameter until no active environment uses them.

Run local regression tests with `python -m unittest discover -s tests -v` and
`node tests/test_dashboard.cjs`. The Dashboard test uses in-memory synthetic
Discord IDs and mocked AWS services; it does not contact live services.

## Unified host lifecycle (opt-in)

The command-status poll is 60 seconds; SSM readiness remains 10 seconds. Install the updated `host/farm_watchdog.py` and `host/report_progress.py` together in their existing locations, verify the watchdog, then set the automation controller environment `HOST_DAILY_LIFECYCLE=enabled` with the updated SSM document and workflow. The default is disabled. A root-owned transient `aalc-managed-daily.service` runs the same daily guest script; the watchdog detects completion and shared stall signals, retries at most once only with the verified reward/refresh-only daily profile (no EXP/thread or Mirror Dungeon), and stops the host after success or unrecoverable failure. The cloud independently enforces the one-hour daily deadline. Farm recovery remains bounded by the existing remaining-round policy. No live account identifiers or credentials are needed in source.

### One Discord message per EC2 session

The reporter and watchdog route normal results and exceptions to the same private logs channel. The log router groups events by EC2 instance ID and LaunchTime, stores unique events and the Discord message ID in a pay-per-request DynamoDB table (partition key pk, sort key sk, TTL expires), and edits that card. Configure SESSION_TABLE and AWS permissions (DescribeInstances, DynamoDB Get/Put/Update/Query as applicable) on the router and LOG_ROUTER_FUNCTION plus scoped Lambda invoke permission on the gateway. No alert channel is required. Normal daily completion does not produce an alert. Overflow is exposed as a complete text attachment on the same message.

### Daily Luxcavation budget

The Linux daily preset requests one EXP and three thread battles per Korean server day (06:00 KST reset). AALC stores confirmed and reserved attempts in `daily_lux.sqlite3` next to config.yaml. The file must remain on persistent storage and is intentionally excluded from Git. Each battle reserves a slot before entering and confirms on a normal settlement for its known reserved stage or a recognized matching reward. Confirmed quota indicates settlement, not a guarantee of every reward item. Interrupted/unknown attempts remain reserved that day; never delete the ledger to retry automatically. Daily runs execute single battles, not continuous batches. Manually completed battles outside AALC cannot be inferred retroactively. The ledger is per config directory; use a separate profile directory for each game account. The AWS guest refuses to enable the preset on an older app without the budget implementation.

### Farm interruption and image resources

The managed launch/prepare installs the fixed canonical host runtime
(reporter, status helper, manual farm helper and watchdog) atomically from the
SSM artifact, restarting only changed monitoring services at boot. Probe is
read-only. A same-boot AALC reinitialization during a non-paused farm retains
the last valid remaining-round checkpoint. The bounded recovery command permits
either value of the synthesis toggle, but does not synthesize modules, spend
Lunacy on refreshes, claim daily rewards, or run daily tasks. The external
speed preset still requires synthesis disabled. An explicit user stop or
completion cancels recovery. A temporarily unavailable reporter is retried
within the existing recovery timeout. An open, idle AALC is not a running task.

Before a watchdog recovery/stop, the host captures a bounded incident report
in its existing CloudWatch-monitored service log and keeps up to six private
game-window screenshots and JSON reports under
`/var/lib/aalc-farm-watchdog/diagnostics`. Persistent systemd logs are limited
to 64 MiB / three days. The independent cloud workflow preserves the one-hour
daily deadline and has a 12-hour farm ceiling, stopping only the specific boot
owned by that workflow. Power-only/manual desktop launches are exempt.

Keep recognition images in the tested Git checkout. Merge upstream changes
with the Linux branch instead of applying an older release manifest that
deletes unmatched local templates. The existing resource sync development
version guard is intentional.
