# Reliable Maryam radar scheduling

Primary: Supabase pg_cron dispatches `job-alert.yml` at :00/:15/:30/:45. An independent cron entry dispatches `radar-health.yml` five minutes later. Existing GitHub concurrency prevents overlapping collectors; delivery claims preserve notification deduplication.

GitHub's scheduler is retained as a backup at :07/:22/:37/:52. A backup skips collection when an actual scan finished in the previous 12 minutes. Manual and Supabase dispatches always run. Gate API errors let the backup run, and permanent delivery claims still prevent repeated job messages.

The watchdog checks the successful `Run job alert` step, not merely a green workflow. Skipped backups do not count as scans. If no actual scan completed for over 45 minutes, it sends a message to Maryam's existing bot, at most once per UTC hour. A Telegram timeout keeps its durable claim and is not retried automatically. The watchdog needs GitHub's runner/API to work; it cannot deliver during a complete GitHub outage. Source HTTP errors remain separately visible in trial metrics.

## Activation

The repository was transferred from `maryamkargar67` to `kiarashjay`; its stable repository ID is `1336331805`. GitHub redirects the old address to this same repository. The existing Supabase database, Telegram bot, delivery claims, saved evidence and report reservations remain connected to this repository.

1. In `kiarashjay` use the existing fine-grained scheduler token with **Actions: read and write**, restricted to `arash-job-radar` and `munich-ai-job-alert`. Keep Arash's repository selected when adding Maryam's. Metadata read is automatic; code write permission is not required.
2. Store it directly in the existing scheduler project's Supabase Vault under **github_kiarashjay_radar_token**. Never paste the token into chat, code, logs or an issue. Project: `pqkautrdrsbnuggxwjqz`.
3. The installer in `scripts/install_scheduler.sql` prepares both cron entries paused. After merging the workflows, test `select radar_scheduler.dispatch_maryam('job-alert.yml');`, and inspect only the corresponding `net._http_response` status. HTTP 204 is expected. Test `radar-health.yml` similarly and confirm both workflow runs exist and complete.
4. Enable the two existing jobs with `cron.alter_job(jobid, active := true)`. Confirm the next scheduled run and a successful scan. Do not treat a queued pg_net request as proof of successful dispatch.

The function uses invoker security in a non-exposed schema; only the cron owner has access. GitHub credentials are read from Vault inside the database and are never returned.

## Rollback

Pause only `maryam-job-radar` and `maryam-job-radar-watchdog`, then revert the scheduling PR. Leave Arash's jobs and the shared Vault token intact. Never reset either radar's notification history or remove delivery claims. The pre-optimization baseline remains available.

## Twelve-hour Telegram text batches

`daily-job-export.yml` exports confirmed job alerts from consecutive Berlin windows ending at 11:30 and 23:30. The first automatic cutoff is 7 December 2026 at 23:30 Berlin. A late worker receives the original cutoff so a delay cannot change the selected window. Empty windows still produce a TXT file.

New alert candidates keep their source text in the private `maryam-job-reports` Storage bucket using the existing database secret. The original jobs table, source initialization and delivery claims remain unchanged. Export selection uses `alerted_at`; delivery reservations and watchdog messages are excluded. Both AI and side-job alerts are included. Descriptions unavailable before activation, missing publication dates and short source text are explicitly labelled. No new source or AI requests occur during export. Evidence failures warn without suppressing ordinary job alerts.

Report reservations use atomic create-only Storage objects per cutoff. A timeout retains the reservation and is never automatically retried. Reports and evidence are never uploaded as public GitHub artifacts. The private evidence and reservation objects must not be deleted to retry a delivery without first investigating Telegram.

The scheduler installer creates `maryam-daily-job-export` paused. After deploying, call `radar_scheduler.dispatch_maryam_daily_export(true, false)` for a preview, verify HTTP 204 and a successful workflow with private storage roundtrip checks, then enable that cron job. A preview sends no Telegram message and reserves no reporting period. Normal GitHub runner startup may delay actual arrival after the scheduled dispatch.

Rollback: pause only `maryam-daily-job-export` and revert this change. Preserve report reservations, saved evidence and the existing job notification history.

## Owner transfer cutover

For an existing installation, use `scripts/owner_transfer_schedule.sql` to change only Maryam's two dispatch functions after the new owner's token has successfully dispatched a preview (HTTP 204). The installer does not change cron states or reset data. Verify the scan, watchdog and export-preview workflows under `kiarashjay` before considering the migration complete. Preserve the old `github_maryam_radar_token` for rollback; it is no longer used for dispatch after cutover. A code revert alone does not undo a GitHub ownership transfer.
