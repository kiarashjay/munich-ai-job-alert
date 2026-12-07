import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from scripts import daily_job_export as export
import report_storage as storage


class ExportTests(unittest.TestCase):
    def test_windows_and_dst_are_contiguous(self):
        for stamp, hour in [('2026-12-07T10:29:00Z',23),('2026-12-07T10:30:00Z',11),
                            ('2026-12-07T22:29:00Z',11),('2026-12-07T22:30:00Z',23)]:
            start,end=export.export_window(datetime.fromisoformat(stamp.replace('Z','+00:00')))
            self.assertEqual(end.hour,hour)
            self.assertEqual(export.export_window(start)[1], start)
        for stamp,hours in [('2026-03-29T10:00:00Z',11),('2026-10-25T11:00:00Z',13)]:
            start,end=export.export_window(datetime.fromisoformat(stamp.replace('Z','+00:00')))
            self.assertEqual((end.astimezone(timezone.utc)-start.astimezone(timezone.utc)).total_seconds()/3600,hours)

    def test_delayed_worker_keeps_scheduled_cutoff(self):
        now=datetime.fromisoformat('2026-12-08T01:00:00+00:00')
        start,end=export.export_window(now,'2026-12-07T22:30:00Z')
        self.assertEqual((end.day,end.hour,start.hour),(7,23,11))
        for cutoff in ('2026-12-09T22:30:00Z','2026-12-07T22:00:00Z','2026-12-07T23:30:00'):
            with self.assertRaises(ValueError): export.export_window(now,cutoff)

    def test_reads_confirmed_alerts_with_pagination_and_missing_evidence(self):
        alerts=[dict(job_id=str(i),title='AI job',company='Example',url='https://example.invalid/'+str(i),alerted_at='2026-12-07T13:00:00Z') for i in range(3)]
        responses=[Mock(json=Mock(return_value=alerts[:2])),Mock(json=Mock(return_value=alerts[2:]))]
        start,end=export.export_window(datetime.fromisoformat('2026-12-07T23:00:00+00:00'))
        with patch.object(export,'PAGE_SIZE',2),patch.object(export,'api',side_effect=responses) as api,patch.object(export,'load_evidence',side_effect=[{'description':'original full text','source':'BMW'},None,None]):
            jobs=export.read_jobs(start,end)
        self.assertEqual(len(jobs),3)
        filters=api.call_args_list[0].kwargs['params']['and']
        self.assertIn('alerted_at.gte.',filters)
        self.assertIn('alerted_at.lt.',filters)
        self.assertIn('radar-health:',filters)
        text=export.render_document(jobs,start,end)
        self.assertIn('original full text',text)
        self.assertIn('DESCRIPTION MISSING',text)
        self.assertIn('https://example.invalid/2',text)
        self.assertIn('MARYAM JOB RADAR',text)
        self.assertNotIn('ARASH',text)

    def test_preview_never_claims_or_sends(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(export,'ensure_bucket'),patch.object(export,'read_jobs',return_value=[]),patch.object(export,'claim_export') as claim,patch.object(export,'send_document') as send:
            result=export.export_batch(output_dir=folder)
            self.assertEqual(result['outcome'],'preview')
            self.assertEqual(len(list(Path(folder).glob('*.txt'))),1)
            claim.assert_not_called(); send.assert_not_called()

    def test_duplicate_and_uncertain_sends_are_never_retried(self):
        for claimed in (False,True):
            with tempfile.TemporaryDirectory() as folder,patch.object(export,'ensure_bucket'),patch.object(export,'read_jobs',return_value=[]),patch.object(export,'BOT_TOKEN','test'),patch.object(export,'CHAT_ID','test'),patch.object(export,'claim_export',return_value=claimed),patch.object(export,'send_document',return_value=False) as send,patch.object(export,'finish_export') as finish:
                if claimed:
                    with self.assertRaises(RuntimeError): export.export_batch(True,output_dir=folder)
                    send.assert_called_once(); self.assertFalse(finish.call_args.args[2])
                else:
                    self.assertEqual(export.export_batch(True,output_dir=folder)['outcome'],'already_reserved')
                    send.assert_not_called()

    def test_atomic_storage_claim_distinguishes_duplicate_from_failure(self):
        for status,error,expected in [(201,None,True),(409,'Duplicate',False),(400,'Duplicate',False)]:
            with patch.object(storage,'api',return_value=Mock(status_code=status,json=Mock(return_value={'error':error}))) as api:
                self.assertEqual(storage.claim_period('end','token',2),expected)
                self.assertEqual(api.call_args.kwargs['headers']['x-upsert'],'false')
        with patch.object(storage,'api',return_value=Mock(status_code=400,json=Mock(return_value={'error':'AccessDenied'}))):
            with self.assertRaises(RuntimeError): storage.claim_period('end','token',2)

    def test_missing_text_cannot_overwrite_saved_evidence(self):
        with patch.object(storage,'api') as api:
            self.assertFalse(storage.save_evidence({'id':'one','description':''}))
            api.assert_not_called()
        full='Full source text\n'*4000
        with patch.object(storage,'ensure_bucket'),patch.object(storage,'api',return_value=Mock(status_code=201)) as api:
            storage.save_evidence({'id':'one','description':full})
            self.assertEqual(api.call_args.kwargs['headers']['x-upsert'],'false')
            self.assertIn(full.encode().replace(b'\n',b'\\n'),api.call_args.kwargs['data'])

    def test_alert_continues_if_evidence_storage_fails(self):
        from delivery import deliver_batch
        backend=Mock(); backend.use_supabase.return_value=True; backend.source_is_initialized.return_value=True
        history=Mock(ids=set(),urls=set()); history.claim.return_value=True
        job=dict(id='one',title='AI',url='https://example.invalid/one',source='BMW',description='text')
        sender=Mock(return_value=True)
        with patch.object(storage,'save_evidence',side_effect=RuntimeError('storage outage')):
            self.assertEqual(deliver_batch([job],sender,{},backend,history),[job])
        sender.assert_called_once(); history.delivered.assert_called_once()

if __name__=='__main__': unittest.main()
