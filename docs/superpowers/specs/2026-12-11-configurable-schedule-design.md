# Configurable scan schedule

## Intent

The weekly scan runs on Friday at 17:00 because the user's launchd job says so. akapen itself does not know when it runs, so the time can only be changed by editing the job file, and the job cannot be turned off from akapen.

This work moves the schedule into akapen's own configuration. The user can enable or disable the scan and set when it runs with a cron expression. akapen installs one fixed job on macOS (launchd) and Linux (systemd user timer). The job starts akapen every 15 minutes, and akapen decides from the configuration whether a scan is due.

## Decisions

| Topic | Decision |
|---|---|
| Mechanism | A fixed job starts `akapen run --if-due` every 15 minutes. When no scheduled time has passed, akapen exits without reading transcripts or calling the judge. |
| Configuration | `[schedule]` in `config.toml` under the akapen config directory (`AKAPEN_CONFIG_DIR`, default `~/.config/akapen`). Keys: `enabled` (bool) and `cron` (string). |
| Defaults | A missing file, a missing `[schedule]` table or a missing key means `enabled = true` and `cron = "0 17 * * 5"`. |
| Cron dialect | Five fields: minute, hour, day of month, month, day of week (0-7, 0 and 7 are Sunday). Each field accepts numbers, `*`, lists (`,`), ranges (`-`) and steps (`/`). Names, `L`, `W`, `#`, `?` and `@` macros are rejected. |
| Day matching | When both day of month and day of week are restricted, a day matches if either matches. Otherwise the restricted one decides. |
| Time zone | Local time of the machine. |
| Due condition | Due when the latest scheduled time at or before now is later than the newer of `last_run` and `last_attempt` in `state.json`. Missing both means due. Several passed scheduled times collapse into one run. |
| Failure | Every `run`, manual or scheduled, writes `last_attempt` before it scans. A failed run does not retry until the next scheduled time. |
| Manual run | `akapen run` without `--if-due` runs regardless of `enabled` and the schedule. |
| Invalid configuration | `run --if-due` exits with status 1, writes the error to a log in the reports directory and points `last_error.json` at it, so the session-start notice reports it. |
| Commands | `akapen schedule install`, `akapen schedule uninstall` and `akapen schedule status`. `install` and `uninstall` take `--dry-run`. |
| Job, macOS | `~/Library/LaunchAgents/com.github.kuragarikurage.akapen.plist`, `StartInterval` 900, `RunAtLoad` true, log `~/Library/Logs/akapen.log`. |
| Job, Linux | `akapen.service` (oneshot) and `akapen.timer` (`OnCalendar=*:0/15`) under the systemd user directory. The service uses `EnvironmentFile=` to read the optional `schedule.env` in the akapen config directory. Without systemd, `install` exits with an error and prints a crontab line. |
| Failure notice | The session-start failure notice also tells the agent that running `akapen run` by hand (手動で) retries the scan. |

## Approaches

1. A fixed job that starts akapen every 15 minutes, with the schedule decided inside akapen. **Chosen.** Editing `config.toml` takes effect at the next start without touching the job, and a machine that slept through a scheduled time catches up at the next start. The scan starts up to 15 minutes late.
2. Translate the cron expression into `StartCalendarInterval` or `OnCalendar` and re-register the job with an `apply` command. Exact to the minute, but every configuration change needs `apply`, and a forgotten `apply` leaves the job and the configuration out of sync. Rejected.

The 15-minute start costs one short Python process. It reads two small files and exits; it does not call the judge, so it uses no tokens.

## Non-goals

- A configurable start interval.
- Retrying a failed scan before the next scheduled time.
- Removing hand-written jobs.
- Windows.
- Exact behavior inside daylight-saving transitions.

A configurable interval would require reinstalling the job, which approach 1 avoids. `schedule install` manages only its own job name, and the documentation describes how to remove a hand-written job. Daylight-saving transitions must not crash the due check.

## Constraints

- No new runtime dependency. The cron parser is written in the package; `tomllib` reads the configuration.
- The due check happens before transcripts are read and before `stats.json` is updated.
- The due check and the `last_attempt` write happen under the existing reports lock, so a start that waits for a running scan sees its `last_attempt` and exits.
- Messages printed to the user are Japanese, like the other commands.
