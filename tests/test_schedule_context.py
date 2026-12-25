import datetime as dt
import unittest
from unittest.mock import patch

from destination_search import STATUS_TEXT
from runtime import ServiceError
from schedule_context import scheduled_time, TZ
from workflow_report import report, notify_failure

CONFIG = {'candidate_hours':[8,10,12,20], 'verification_hours':[10,20]}


class ScheduleTests(unittest.TestCase):
    def context(self, hour=2, created='2026-10-27T05:10:00Z'):
        return {'GITHUB_EVENT_NAME':'schedule', 'FLIGHT_SCHEDULE_CRON':f'17 {hour} * * *',
                'FLIGHT_RUN_CREATED_AT':created}

    # HAPPY PATH
    def test_all_four_slots_resolve_from_the_event(self):
        for utc in (0,2,4,12):
            with self.subTest(utc=utc):
                now=dt.datetime(2026,10,27,utc+8,18,tzinfo=TZ)
                due=scheduled_time(CONFIG,now=now,env=self.context(utc,now.isoformat()))
                self.assertEqual(due,now.replace(minute=17))

    # EDGE CASES
    def test_delayed_event_and_rerun_keep_original_slot(self):
        env=self.context(12,'2026-10-26T18:42:00Z')
        expected=dt.datetime(2026,10,26,20,17,tzinfo=TZ)
        for hour in (2,10,19):
            with self.subTest(hour=hour):
                self.assertEqual(scheduled_time(CONFIG,now=dt.datetime(2026,10,27,hour,50,tzinfo=TZ),env=env),expected)

    def test_non_schedule_does_not_interpret_stale_context(self):
        env={**self.context(),'GITHUB_EVENT_NAME':'workflow_dispatch'}
        self.assertIsNone(scheduled_time(CONFIG,env=env))

    # ERROR / EXCEPTION PATHS
    def test_expired_event_is_visible_error_not_another_day_of_search(self):
        with self.assertRaisesRegex(ServiceError,'24 小時'):
            scheduled_time(CONFIG,now=dt.datetime(2026,10,28,10,17,tzinfo=TZ),env=self.context())

    # INPUT VALIDATION
    def test_ambiguous_cron_bad_timestamp_or_mismatched_config_fails(self):
        cases=[{'FLIGHT_SCHEDULE_CRON':'17 0,2,4,12 * * *'}, {'FLIGHT_SCHEDULE_CRON':'17 24 * * *'},
               {'FLIGHT_SCHEDULE_CRON':'17 3 * * *'}, {'FLIGHT_RUN_CREATED_AT':''},
               {'FLIGHT_RUN_CREATED_AT':'2026-10-27T12:00:00'}]
        for change in cases:
            with self.subTest(change=change), self.assertRaises(ServiceError):
                scheduled_time(CONFIG,env={**self.context(),**change})


class WorkflowReportTests(unittest.TestCase):
    def test_summary_distinguishes_acknowledged_summary_from_ticket_count(self):
        env={'GITHUB_RUN_ID':'123','GITHUB_RUN_ATTEMPT':'1','SCAN_OUTCOME':'success'}
        info={'run_id':'123','run_attempt':'1','status':'sent','sent':0,'discord_acknowledged':True,
              'verification':{'queries':3,'attempted':1},'errors':[],
              'fetch':{'requests':346,'failed_queries':2,'skipped_queries':5}}
        text=report(info,env)
        self.assertIn('快取查詢：346 次請求；7 筆沒有結果（失敗 2、時間不足 5）',text)
        self.assertIn('Discord 送達確認：有',text)
        self.assertIn('已送票價卡片：0 筆',text)
        self.assertIn('即時查核：1 組；SerpAPI：3 次',text)

    def test_summary_says_how_each_check_ended(self):
        def summary(*statuses):
            checks=[{'origin':'TPE','city_name':'東京','flights':['CI 100'],'status':s,'status_text':STATUS_TEXT.get(s,s)} for s in statuses]
            return report({'run_id':'123','run_attempt':'1','verification':{'queries':2,'attempted':len(checks),'records':checks}},
                          {'GITHUB_RUN_ID':'123','GITHUB_RUN_ATTEMPT':'1'})
        self.assertIn('本輪查核：TPE→東京（CI 100）：找不到同航空的直飛回程，已提早停止',summary('no-same-airline-return'))
        self.assertIn('本輪查核：TPE→東京（CI 100）：這組日期未取得直飛回程',summary('no-return-results'))
        self.assertIn('本輪查核：TPE→東京（CI 100）：SerpAPI 查價失敗；TPE→東京（CI 100）：已核對含雙向托運',summary('SerpAPI 查價失敗','verified'))
        self.assertNotIn('本輪查核',summary())

    def test_old_state_or_attempt_cannot_claim_a_successful_run(self):
        env={'GITHUB_RUN_ID':'123','GITHUB_RUN_ATTEMPT':'2','SCAN_OUTCOME':'failure'}
        for info in ({}, {'run_id':'old','run_attempt':'2','status':'sent'},
                     {'run_id':'123','run_attempt':'1','status':'sent'}):
            with self.subTest(info=info):
                text=report(info,env)
                self.assertIn('本輪未產生新的查價結果紀錄',text)
                self.assertNotIn('結果：已送達摘要',text)

    def test_failure_notification_links_to_run_without_sending_logs_or_secrets(self):
        with patch('workflow_report.deliver') as send, patch('builtins.print'):
            notify_failure({'GITHUB_REPOSITORY':'haung17/flight-for-hct','GITHUB_RUN_ID':'123',
                            'SERPAPI_KEY':'test-secret-do-not-send'})
        self.assertIn('https://github.com/haung17/flight-for-hct/actions/runs/123',send.call_args.args[2])
        self.assertNotIn('test-secret',str(send.call_args))
