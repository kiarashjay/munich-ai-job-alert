-- Existing installation cutover. No secret values belong in this file.
-- Run only after verifying new-token dispatch access to kiarashjay/munich-ai-job-alert.
-- Preserves cron states, function ACLs, data, Telegram delivery claims and report reservations.
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM vault.secrets WHERE name='github_kiarashjay_radar_token') THEN
  RAISE EXCEPTION 'github_kiarashjay_radar_token is missing in Vault';
 END IF;
END $$;

CREATE OR REPLACE FUNCTION radar_scheduler.dispatch_maryam(workflow_file text DEFAULT 'job-alert.yml'::text)
 RETURNS bigint
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog'
AS $function$
declare
    github_token text;
    request_id bigint;
begin
    if workflow_file not in ('job-alert.yml', 'radar-health.yml') or workflow_file is null then
        raise exception 'Unsupported Maryam workflow';
    end if;
    select decrypted_secret into github_token
    from vault.decrypted_secrets
    where name = 'github_kiarashjay_radar_token'
    limit 1;
    if github_token is null or length(trim(github_token)) = 0 then
        raise exception 'github_kiarashjay_radar_token is missing in Vault';
    end if;
    select net.http_post(
        url := 'https://api.github.com/repos/kiarashjay/munich-ai-job-alert/actions/workflows/' || workflow_file || '/dispatches',
        headers := jsonb_build_object(
            'Accept', 'application/vnd.github+json',
            'Authorization', 'Bearer ' || github_token,
            'Content-Type', 'application/json',
            'User-Agent', 'Maryam-Supabase-Radar-Scheduler',
            'X-GitHub-Api-Version', '2022-11-28'),
        body := '{"ref":"main"}'::jsonb,
        timeout_milliseconds := 10000
    ) into request_id;
    return request_id;
end;
$function$;

CREATE OR REPLACE FUNCTION radar_scheduler.dispatch_maryam_daily_export(manual boolean DEFAULT false, send_file boolean DEFAULT true)
 RETURNS bigint
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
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
END $function$;
