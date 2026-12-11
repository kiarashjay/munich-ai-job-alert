-- Check local time before dispatch; pg_cron itself runs in UTC.
CREATE OR REPLACE FUNCTION radar_scheduler.dispatch_maryam_daily_export(manual boolean DEFAULT false, send_file boolean DEFAULT true)
RETURNS bigint LANGUAGE plpgsql SECURITY INVOKER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE github_token text; request_id bigint;
BEGIN
  IF NOT manual AND now() < '2026-12-07 22:30:00+00'::timestamptz THEN RETURN NULL; END IF;
  IF NOT manual AND to_char(now() AT TIME ZONE 'Europe/Berlin','HH24:MI') NOT IN ('11:30','23:30') THEN
    RETURN NULL;
  END IF;
  SELECT decrypted_secret INTO github_token FROM vault.decrypted_secrets
    WHERE name='github_kiarashjay_radar_token' LIMIT 1;
  IF github_token IS NULL THEN RAISE EXCEPTION 'Maryam scheduler credential missing'; END IF;
  SELECT net.http_post(
    url := 'https://api.github.com/repos/kiarashjay/munich-ai-job-alert/actions/workflows/daily-job-export.yml/dispatches',
    headers := jsonb_build_object('Authorization','Bearer ' || github_token,
      'Accept','application/vnd.github+json','Content-Type','application/json'),
    body := jsonb_build_object('ref','main','inputs',
      jsonb_build_object('post', CASE WHEN send_file THEN 'true' ELSE 'false' END,
        'window_end', CASE WHEN manual THEN '' ELSE
          (date_trunc('minute', now() AT TIME ZONE 'Europe/Berlin') AT TIME ZONE 'Europe/Berlin')::text END))
  ) INTO request_id;
  RETURN request_id;
END $$;
REVOKE ALL ON FUNCTION radar_scheduler.dispatch_maryam_daily_export(boolean,boolean)
  FROM PUBLIC, anon, authenticated, service_role;
SELECT cron.schedule('maryam-daily-job-export', '30 * * * *',
  $$SELECT radar_scheduler.dispatch_maryam_daily_export();$$);
SELECT cron.alter_job((SELECT jobid FROM cron.job WHERE jobname='maryam-daily-job-export'), active := false);
