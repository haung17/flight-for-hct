import contextlib
import copy
import datetime as dt
import io
import json
import os
import re
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse

import discord_notify as discord
import flight_watch as f
import runtime
from test_verification import response
from verification import booking_quote

WEBHOOK = "https://discord.com/api/webhooks/123456/test-only-not-a-real-token"


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        config = copy.deepcopy(f.CONFIG)
        config["origins"] = ["TPE"]
        config["destinations"] = []
        updates = {"ROOT": root, "DATA_DIR": root / "data", "CONFIG": config,
                   "TODAY": dt.date(2026, 10, 23), "TODAY_S": "2026-10-23", "CATALOG": {}, "FETCH_STATS": {}}
        for name, filename in [("BASELINE_FILE", "baseline.json"), ("SEEN_FILE", "seen.json"),
                               ("STATE_FILE", "state.json"), ("LAST_RUN_FILE", "last_run.json")]:
            updates[name] = root / "data" / filename
        p = patch.multiple(f, **updates)
        p.start()
        self.addCleanup(p.stop)
        self.env = patch.dict(os.environ, {"TRAVELPAYOUTS_TOKEN": "test-only", "DISCORD_WEBHOOK_URL": WEBHOOK,
                                         "GITHUB_EVENT_NAME":"", "GITHUB_RUN_ID":"", "GITHUB_RUN_ATTEMPT":""})
        self.env.start()
        self.addCleanup(self.env.stop)
        def verified(fares, directory, config, lows=None, bag_lows=None):
            quotes = [booking_quote(response(fare), fare, {fare['dest_airport']})[0] for fare in fares]
            return quotes, {'candidate_count': len(fares), 'attempted': len(fares), 'verified': len(quotes), 'queries': 0}
        verifier = patch.object(f, 'verify_candidates', side_effect=verified)
        verifier.start()
        self.addCleanup(verifier.stop)
        attachment = patch.object(f,'deliver_dashboard',return_value={'message_id':'fixture','filename':'flight-prices.html'})
        attachment.start()
        self.addCleanup(attachment.stop)

    def row(self, **changes):
        row = {"origin": "TPE", "origin_airport": "TPE", "destination": "TYO", "destination_airport": "NRT",
               "price": 6200, "departure_at": "2026-11-20T10:00:00+08:00", "return_at": "2026-11-25T11:00:00+09:00",
               "transfers": 0, "return_transfers": 0, "airline": "IT", "flight_number": 200,
               "link": "/search/TPE2011TYO25111"}
        row.update(changes)
        return row

    def fare(self, **changes):
        fare = f.normalize_fare(self.row(**changes), "TPE", "twd")
        self.assertIsNotNone(fare)
        return fare

    def history(self, fare, price=10000):
        return {f.comparison_key(fare): [{"d": f"2026-10-{day}", "med": price, "n": 1, "min": price}
                                         for day in (20, 21, 22)]}

    def quiet(self):
        return contextlib.redirect_stdout(io.StringIO())

    def test_round_trip_requires_valid_return_and_both_stop_counts(self):
        for change in ({"return_at": None}, {"return_at": ""}, {"return_at": "2026-11-19"},
                       {"return_at": "not-a-date"}, {"transfers": None}, {"return_transfers": None},
                       {"transfers": "0"}, {"transfers": True}, {"return_transfers": 1}, {"one_way": True}):
            with self.subTest(change=change):
                self.assertIsNone(f.normalize_fare(self.row(**change), "TPE", "twd"))
        row = self.row()
        del row["return_transfers"]
        self.assertIsNone(f.normalize_fare(row, "TPE", "twd"))

    def test_invalid_prices_currency_and_cabin_are_rejected(self):
        for price in (0, -10, True, "6200", float("inf"), float("nan"), 0.1):
            with self.subTest(price=price):
                self.assertIsNone(f.normalize_fare(self.row(price=price), "TPE", "twd"))
        self.assertIsNone(f.normalize_fare(self.row(currency="usd"), "TPE", "twd"))
        self.assertIsNone(f.normalize_fare(self.row(), "TPE", "usd"))
        self.assertIsNone(f.normalize_fare(self.row(trip_class=1), "TPE", "twd"))

    def test_international_country_and_requested_origin_are_checked(self):
        for dest in ("TPE", "KHH", "XXX"):
            self.assertIsNone(f.normalize_fare(self.row(destination=dest), "TPE", "twd"))
        f.CATALOG["ABC"] = {"country_code": "TW", "name": "Domestic"}
        self.assertIsNone(f.normalize_fare(self.row(destination="ABC"), "TPE", "twd"))
        self.assertIsNone(f.normalize_fare(self.row(origin="KHH", origin_airport="KHH"), "TPE", "twd"))
        self.assertIsNone(f.normalize_fare(self.row(origin_airport="HKG"), "TPE", "twd"))

    def test_worldwide_destination_not_limited_to_original_allowlist(self):
        f.CATALOG["MAD"] = {"country_code": "ES", "name": "Madrid"}
        fare = self.fare(destination="MAD", destination_airport="MAD")
        self.assertEqual(fare["region"], "其他國際")
        f.CONFIG["destinations"] = ["TYO"]
        self.assertIsNone(f.normalize_fare(self.row(destination="MAD"), "TPE", "twd"))

    def test_trip_horizon_and_cross_year_dates(self):
        fare = self.fare(departure_at="2026-12-29", return_at="2027-01-03")
        self.assertEqual(fare["days"], 6)
        self.assertEqual(f.months_ahead(), ["2026-10", "2026-11", "2026-12", "2027-01", "2027-02", "2027-03", "2027-04"])
        self.assertIsNone(f.normalize_fare(self.row(departure_at="2026-10-24", return_at="2026-10-28"), "TPE"))
        self.assertIsNone(f.normalize_fare(self.row(departure_at="2027-05-01", return_at="2027-05-06"), "TPE"))
        self.assertIsNone(f.normalize_fare(self.row(return_at="2026-12-30"), "TPE"))

    def test_budget_and_excluded_dates(self):
        f.CONFIG["max_price"] = 6000
        self.assertIsNone(f.normalize_fare(self.row(), "TPE"))
        f.CONFIG["budgets"] = {"TYO": 7000}
        self.fare()
        f.CONFIG["excluded_return_dates"] = ["2026-11-25"]
        self.assertIsNone(f.normalize_fare(self.row(), "TPE"))

    def test_expiry_found_time_and_unknown_time(self):
        past = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=3)).isoformat()
        self.assertIsNone(f.normalize_fare(self.row(expires_at=past), "TPE"))
        self.assertIsNone(f.normalize_fare(self.row(found_at=past), "TPE"))
        self.assertIsNone(f.normalize_fare(self.row(expires_at="garbage"), "TPE"))
        self.assertIsNone(self.fare()["found_at"])

    def test_link_search_date_filters_old_cache_and_preserves_date_precision(self):
        self.assertIsNone(f.normalize_fare(self.row(link="/search/test?search_date=18102026"), "TPE"))
        self.assertIsNone(f.normalize_fare(self.row(link="/search/test?search_date=24102026"), "TPE"))
        fare = self.fare(link="/search/test?search_date=22102026")
        self.assertEqual(fare["source_search_date"], "2026-10-22")
        ranked = f.rank_deals([fare], {}, {})[0]
        self.assertIn("未通過托運驗證", "\n".join(f.deal_lines(1, ranked)))

    def test_two_pages_deduplicate_without_token_in_url(self):
        f.CONFIG["page_limit"] = 2
        first = self.row()
        second = self.row(price=6000)
        with patch.object(f, "months_ahead", return_value=["2026-11"]), patch.object(f, "request_json", side_effect=[
            {"success": True, "currency": "twd", "data": [first, second]},
            {"success": True, "currency": "twd", "data": [first]},
            {"success": True, "currency": "twd", "data": [second]}]) as get:
            fares, errors = f.fetch_direct_fares("private-test-value")
        self.assertEqual(len(fares), 2)
        self.assertFalse(errors)
        second_call = get.call_args_list[1]
        self.assertIn("page=2", second_call.args[0])
        self.assertNotIn("private-test-value", second_call.args[0])
        self.assertEqual(second_call.kwargs["headers"]["X-Access-Token"], "private-test-value")

    def test_full_page_cap_and_api_failure_are_visible(self):
        f.CONFIG.update(page_limit=1, max_pages=1)
        with patch.object(f, "months_ahead", return_value=["2026-11"]), patch.object(f, "request_json", return_value={"success": True, "data": [self.row()]}):
            fares, errors = f.fetch_direct_fares("test")
        self.assertEqual(len(fares), 1)
        self.assertIn("截斷", errors[0])
        # Both the month and the exact dates were cut off.
        self.assertEqual((len(errors), f.FETCH_STATS["truncated"]), (1, 2))
        for payload in ({"success": False, "error": "secret response"}, {"success": True, "currency": "usd", "data": []}):
            with patch.object(f, "months_ahead", return_value=["2026-11"]), patch.object(f, "request_json", return_value=payload):
                fares, errors = f.fetch_direct_fares("test")
                self.assertFalse(fares)
                self.assertTrue(errors)
                self.assertNotIn("secret response", errors[0])

    def test_successful_empty_cache_is_distinct_from_failure(self):
        with patch.object(f, "months_ahead", return_value=["2026-11"]), patch.object(f, "request_json", return_value={"success": True, "data": {}}):
            self.assertEqual(f.fetch_direct_fares("test"), ([], []))

    def test_catalog_failure_falls_back_with_warning(self):
        with patch.object(f, "request_json", side_effect=runtime.ServiceError("GET HTTP 503")):
            warnings = f.load_catalog(dry=True)
        self.assertEqual(len(warnings), 1)
        self.assertIn("既有", warnings[0])
        self.fare()

    def test_cold_start_is_an_observation_not_a_drop(self):
        fare = self.fare()
        ranked = f.rank_deals([fare], f.group_today([fare]), {})
        self.assertEqual(len(ranked), 1)
        self.assertFalse(ranked[0]["is_drop"])
        self.assertIsNone(ranked[0]["base"])
        self.assertIn("尚無降價證據", "\n".join(f.deal_lines(1, ranked[0])))

    def test_comparable_history_and_minimum_saving(self):
        fare = self.fare(price=8000)
        baseline = self.history(fare)
        ranked = f.rank_deals([fare], f.group_today([fare]), baseline)
        self.assertTrue(ranked[0]["is_drop"])
        self.assertAlmostEqual(ranked[0]["drop"], 0.2)
        other = self.fare(flight_number=201)
        self.assertFalse(f.rank_deals([other], {}, baseline)[0]["is_drop"])
        cheap = self.fare(price=800)
        self.assertFalse(f.rank_deals([cheap], {}, self.history(cheap, price=1000))[0]["is_drop"])

    def test_history_needs_distinct_dates_and_excludes_current_day(self):
        fare = self.fare()
        key = f.comparison_key(fare)
        baseline = {key: [{"d": "2026-10-22", "med": 10000}] * 10 + [{"d": f.TODAY_S, "med": 99999}]}
        self.assertEqual(f.baseline_price(key, {}, baseline), (None, 1, "歷史不足"))

    def test_history_cleanup_and_daily_replacement(self):
        fare = self.fare()
        key = f.comparison_key(fare)
        baseline = {key: [{"d": "2026-09-01", "med": 50000}, {"d": f.TODAY_S, "med": 9000}], "TPE-TYO|2026-11": []}
        updated = f.update_baseline(baseline, {key: [6200, 6400]})
        self.assertEqual(list(updated), [key])
        self.assertEqual(updated[key], [{"d": f.TODAY_S, "med": 6300, "min": 6200, "n": 2}])

    def test_dedupe_requires_further_material_drop(self):
        fare = self.fare(price=6200)
        key = "alert|" + f.comparison_key(fare)
        seen = {key: {"date": f.TODAY_S, "price": 6500}}
        self.assertFalse(f.fresh_deal(fare, seen, "alert"))
        seen[key]["price"] = 7000
        self.assertTrue(f.fresh_deal(fare, seen, "alert"))
        self.assertTrue(f.fresh_deal(fare, seen, "daily"))
        seen[key] = {"date": "2026-10-18", "price": 6200}
        self.assertTrue(f.fresh_deal(fare, seen, "alert"))

    def test_seller_baggage_and_return_flight_are_part_of_comparison(self):
        fare = self.fare()
        quote, _ = booking_quote(response(fare), fare, {fare['dest_airport']})
        key = f.comparison_key(quote)
        self.assertNotEqual(key, f.comparison_key(fare))
        for field, value in [('seller','Other seller'),('policy',['2 free checked bags'])]:
            other=copy.deepcopy(quote)
            other['verification'][field]=value
            self.assertNotEqual(key,f.comparison_key(other))
        other=copy.deepcopy(quote)
        other['flight']='CI 100 / CI 102'
        self.assertNotEqual(key,f.comparison_key(other))

    def test_country_quota_unifies_city_and_new_airport_codes(self):
        f.CATALOG["NRT"] = {"country_code": "JP", "name": "Narita"}
        self.assertEqual(f.nation_of("TYO"), f.nation_of("NRT"))
        rows = [{"dest": c} for c in ("TYO", "OSA", "NRT", "SEL")]
        self.assertEqual([r["dest"] for r in f.diversify(rows, 10)], ["TYO", "OSA", "SEL"])

    def test_unknown_flight_or_airport_cannot_claim_a_comparable_drop(self):
        fare = self.fare()
        history = self.history(fare)
        fare["airport_confirmed"] = False
        self.assertFalse(f.rank_deals([fare], {}, history)[0]["is_drop"])

    def test_structurally_bad_state_is_rejected_without_reset(self):
        for baseline, seen, state in [({"old-route-month-key": []}, {}, {}), ({}, {"ticket": "2026-10-22"}, {}),
                                      ({}, {"ticket": {"date": "2026-10-22", "price": 0}}, {}), ({}, {}, {"last_daily": "bad"})]:
            with self.subTest(baseline=baseline, seen=seen, state=state), self.assertRaises(runtime.ServiceError):
                f.validate_state(baseline, seen, state)

    def test_demo_never_reads_live_sources_writes_state_or_sends(self):
        with patch.object(f, "request_json", side_effect=AssertionError("network")), patch.object(f, "save_json", side_effect=AssertionError("write")), patch.object(f, "deliver", side_effect=AssertionError("send")), self.quiet():
            self.assertEqual(f.main(["--demo", "--mode", "daily"]), 0)

    def test_preview_does_not_send_or_write_notification_history(self):
        with patch.object(f, "load_catalog", return_value=[]), patch.object(f, "fetch_direct_fares", return_value=([self.fare()], [])), patch.object(f, "save_json", side_effect=AssertionError("write")), patch.object(f, "deliver", side_effect=AssertionError("send")), self.quiet():
            self.assertEqual(f.main(["--mode", "preview"]), 0)

    def test_alert_without_drop_is_silent_and_keeps_history(self):
        with patch.object(f, "load_catalog", return_value=[]), patch.object(f, "fetch_direct_fares", return_value=([self.fare()], [])), patch.object(f, "deliver", side_effect=AssertionError("send")), self.quiet():
            self.assertEqual(f.main(["--mode", "alert"]), 0)
        self.assertTrue(f.BASELINE_FILE.exists())
        self.assertFalse(f.SEEN_FILE.exists())
        self.assertEqual(runtime.load_json(f.LAST_RUN_FILE, {})["status"], "no-new-alerts")

    def test_alert_outside_window_reserves_quota_and_still_fetches_candidates(self):
        with patch.object(f,'current_hour',return_value=9), patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([self.fare()],[])) as fetch, patch.object(f,'verify_candidates',side_effect=AssertionError('spent reserved quota')), patch.object(f,'deliver',side_effect=AssertionError('send')), self.quiet():
            self.assertEqual(f.main(['--mode','alert']),0)
        fetch.assert_called_once()
        audit=runtime.load_json(f.LAST_RUN_FILE,{})['verification']
        self.assertEqual(audit['queries'],0)
        self.assertIn('保留免費額度',audit['skip_reason'])

    def test_daily_reserves_only_one_three_request_chain(self):
        with patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([],[])), patch.object(f,'verify_candidates',return_value=([],{'candidate_count':0,'attempted':0,'queries':0})) as verify, patch.object(f,'deliver'), self.quiet():
            self.assertEqual(f.main(['--mode','daily']),0)
        self.assertEqual(verify.call_args.args[2]['run_limit'],3)

    def test_raw_candidates_can_never_bypass_baggage_gate(self):
        received = []
        with patch.object(f, 'load_catalog', return_value=[]), patch.object(f, 'fetch_direct_fares', return_value=([self.fare()], [])), patch.object(f, 'verify_candidates', return_value=([self.fare()], {'candidate_count':1,'attempted':1,'queries':3})), patch.object(f, 'deliver', side_effect=lambda heading, entries, footer, on_sent: received.extend(entries)), self.quiet():
            self.assertEqual(f.main(['--mode','daily']), 0)
        self.assertEqual(len(received), 1)
        self.assertTrue(received[0][0].startswith('manual-review|'))
        self.assertIn('雙向托運未確認', received[0][1])
        self.assertEqual(runtime.load_json(f.LAST_RUN_FILE, {})['fares'], 0)

    def test_missing_verifier_credential_still_shows_reference_prices_not_verified_tickets(self):
        received = []
        with patch.object(f, 'load_catalog', return_value=[]), patch.object(f, 'fetch_direct_fares', return_value=([self.fare()], [])), patch.object(f, 'verify_candidates', side_effect=runtime.ServiceError('缺少 SERPAPI_KEY')), patch.object(f, 'deliver', side_effect=lambda heading, entries, footer, on_sent: received.extend(entries)), self.quiet():
            self.assertEqual(f.main(['--mode','daily']), 1)
        self.assertEqual(len(received), 1)
        self.assertTrue(received[0][0].startswith('manual-review|'))
        self.assertIn('雙向托運未確認', received[0][1])
        self.assertEqual(runtime.load_json(f.LAST_RUN_FILE, {})['fares'], 0)

    def test_daily_delivery_persists_ack_and_blocks_duplicate_day(self):
        def delivered(heading, entries, footer, on_sent):
            on_sent([key for key, _ in entries])
        with patch.object(f, "load_catalog", return_value=[]), patch.object(f, "fetch_direct_fares", return_value=([self.fare()], [])) as fetch, patch.object(f, "deliver", side_effect=delivered) as send, self.quiet():
            self.assertEqual(f.main(["--mode", "daily"]), 0)
            self.assertEqual(f.main(["--mode", "daily"]), 0)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(len(runtime.load_json(f.SEEN_FILE, {})), 1)
        self.assertEqual(runtime.load_json(f.STATE_FILE, {})["last_daily"], f.TODAY_S)

    def test_morning_and_evening_both_send_new_qualified_observations(self):
        received=[]
        first,second=self.fare(),self.fare(destination='PUS',destination_airport='PUS')
        def deliver(heading,entries,footer,on_sent):
            received.append(entries)
            on_sent([key for key,_ in entries])
        with patch.object(f,'current_hour',side_effect=[10,20]), patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',side_effect=[([first],[]),([second],[])]), patch.object(f,'deliver',side_effect=deliver), self.quiet():
            self.assertEqual(f.main(['--mode','auto']),0)
            self.assertEqual(f.main(['--mode','auto']),0)
        self.assertEqual(len(received),2)
        self.assertEqual([len(entries) for entries in received],[2,2])
        state=runtime.load_json(f.STATE_FILE,{})
        self.assertEqual(set(state['delivered_slots']),{'2026-10-23|10','2026-10-23|20'})
        self.assertEqual(len(runtime.load_json(f.SEEN_FILE,{})),2)

    def test_candidate_only_slots_save_all_country_coverage_without_live_queries(self):
        with patch.object(f,'current_hour',side_effect=[8,12]), patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([self.fare()],[])), patch.object(f,'verify_candidates',side_effect=AssertionError('SerpAPI quota')), patch.object(f,'deliver',side_effect=AssertionError('send')), self.quiet():
            self.assertEqual(f.main(['--mode','auto']),0)
            self.assertEqual(f.main(['--mode','auto']),0)
        data=runtime.load_json(f.DATA_DIR/'candidate_coverage.json',{})
        self.assertEqual(set(data['groups']),{'JP','KR','MY','TH','VN','OTHER'})
        self.assertIn('KUL',data['groups']['MY']['cities'])
        self.assertEqual(data['groups']['MY']['cache_candidates'],0)
        self.assertFalse(f.SEEN_FILE.exists())

    def test_share_site_only_sends_the_link(self):
        runtime.save_json(f.DATA_DIR/'manual_review.json',{'at':'x'})
        blocked = {n: patch.object(f,n,side_effect=AssertionError(n)) for n in ('load_catalog','fetch_direct_fares','verify_candidates','deliver','deliver_dashboard','save_json')}
        with contextlib.ExitStack() as stack, self.quiet():
            for item in blocked.values(): stack.enter_context(item)
            with patch.object(f,'deliver_site') as send:
                self.assertEqual(f.main(['--mode','share-site']),0)
        send.assert_called_once_with({'at':'x'})

    def test_auto_outside_configured_slots_does_not_call_any_source(self):
        with patch.object(f,'current_hour',return_value=16), patch.object(f,'fetch_direct_fares',side_effect=AssertionError('query')), patch.object(f,'load_catalog',side_effect=AssertionError('query')), self.quiet():
            self.assertEqual(f.main(['--mode','auto']),0)

    # EDGE CASES: real schedule resolution plus the normal notification pipeline.
    def test_delayed_morning_schedule_still_verifies_and_rerun_is_deduplicated(self):
        from schedule_context import scheduled_time
        env = {'GITHUB_EVENT_NAME':'schedule', 'FLIGHT_SCHEDULE_CRON':'17 2 * * *',
               'FLIGHT_RUN_CREATED_AT':'2026-10-23T05:10:00Z', 'GITHUB_RUN_ID':'123', 'GITHUB_RUN_ATTEMPT':'1'}
        now = dt.datetime(2026,10,23,13,10,tzinfo=f.TZ)
        received=[]
        def send(heading,entries,footer,on_sent):
            received.append(footer)
            on_sent([key for key,_ in entries])
        with patch.dict(os.environ,env), patch.object(f,'current_hour',return_value=13), patch.object(f,'scheduled_time',side_effect=lambda cfg:scheduled_time(cfg,now=now)), patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([self.fare()],[])) as fetch, patch.object(f,'deliver',side_effect=send), self.quiet():
            self.assertEqual(f.main(['--mode','auto']),0)
            first = runtime.load_json(f.LAST_RUN_FILE,{})
            self.assertTrue(first['discord_acknowledged'])
            self.assertEqual(first['scheduled_for'],'2026-10-23T10:17+08:00')
            self.assertEqual(first['fares'],1)
            os.environ['GITHUB_RUN_ATTEMPT']='2'
            self.assertEqual(f.main(['--mode','auto']),0)
        self.assertEqual(fetch.call_count,1)
        self.assertEqual(len(received),1)
        self.assertIn('2026-10-23T10:17+08:00',received[0])
        self.assertEqual(runtime.load_json(f.LAST_RUN_FILE,{})['status'],'already-delivered')

    def test_previous_evening_slot_survives_midnight_and_later_morning(self):
        from schedule_context import scheduled_time
        env = {'GITHUB_EVENT_NAME':'schedule', 'FLIGHT_SCHEDULE_CRON':'17 12 * * *',
               'FLIGHT_RUN_CREATED_AT':'2026-10-22T18:42:00Z'}
        now = dt.datetime(2026,10,23,2,42,tzinfo=f.TZ)
        def send(heading,entries,footer,on_sent):
            on_sent([key for key,_ in entries])
        with patch.dict(os.environ,env), patch.object(f,'scheduled_time',side_effect=lambda cfg:scheduled_time(cfg,now=now)), patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([self.fare()],[])), patch.object(f,'deliver',side_effect=send), self.quiet():
            self.assertEqual(f.main(['--mode','auto']),0)
        with patch.object(f,'current_hour',return_value=10), patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([self.fare()],[])), patch.object(f,'deliver',side_effect=send), self.quiet():
            self.assertEqual(f.main(['--mode','daily']),0)
        self.assertEqual(set(runtime.load_json(f.STATE_FILE,{})['delivered_slots']),{'2026-10-22|20','2026-10-23|10'})

    def test_delayed_candidate_slot_never_spends_verification_quota(self):
        from schedule_context import scheduled_time
        env = {'GITHUB_EVENT_NAME':'schedule', 'FLIGHT_SCHEDULE_CRON':'17 0 * * *',
               'FLIGHT_RUN_CREATED_AT':'2026-10-23T02:42:00Z'}
        now = dt.datetime(2026,10,23,10,42,tzinfo=f.TZ)
        with patch.dict(os.environ,env), patch.object(f,'current_hour',return_value=10), patch.object(f,'scheduled_time',side_effect=lambda cfg:scheduled_time(cfg,now=now)), patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([self.fare()],[])) as fetch, patch.object(f,'verify_candidates',side_effect=AssertionError('quota')), patch.object(f,'deliver',side_effect=AssertionError('send')), self.quiet():
            self.assertEqual(f.main(['--mode','auto']),0)
        fetch.assert_called_once()
        self.assertEqual(runtime.load_json(f.LAST_RUN_FILE,{})['verification']['queries'],0)

    def test_manual_actions_auto_runs_at_an_unscheduled_hour(self):
        with patch.dict(os.environ,{'GITHUB_EVENT_NAME':'workflow_dispatch'}), patch.object(f,'current_hour',return_value=15), patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([self.fare()],[])) as fetch, patch.object(f,'deliver') as send, self.quiet():
            self.assertEqual(f.main(['--mode','auto']),0)
        fetch.assert_called_once()
        send.assert_called_once()

    def test_no_verification_is_not_reported_as_no_qualified_quotes(self):
        audit={'candidate_count':1,'attempted':0,'queries':0,'skip_reason':'不足完整三次查核額度'}
        with patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([],[])), patch.object(f,'verify_candidates',return_value=([],audit)), patch.object(f,'deliver') as send, self.quiet():
            self.assertEqual(f.main(['--mode','daily']),0)
        self.assertIn('尚未即時核對新票價',send.call_args.args[2])
        self.assertNotIn('已查核，但未取得',send.call_args.args[2])

    def test_digest_names_the_flights_that_were_checked(self):
        record={'candidate':'TPE|NRT|2026-11-20|2026-11-25','origin':'TPE','city_name':'東京','status':'no-option-with-included-checked-bag','status_text':'未找到'}
        audit={'candidate_count':1,'attempted':1,'queries':3,'records':[{**record,'flights':['JX 800','JX 801']},{**record,'city_name':'曼谷','flights':[]}]}
        with patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([],[])), patch.object(f,'verify_candidates',return_value=([],audit)), patch.object(f,'deliver') as send, self.quiet():
            self.assertEqual(f.main(['--mode','daily']),0)
        self.assertIn('本輪查核：TPE→東京（JX 800 / JX 801）：未找到；TPE→曼谷：未找到',send.call_args.args[2])

    def test_delivery_failure_never_marks_daily_complete(self):
        with patch.object(f, "load_catalog", return_value=[]), patch.object(f, "fetch_direct_fares", return_value=([self.fare()], [])), patch.object(f, "deliver", side_effect=runtime.ServiceError("POST HTTP 404")), self.quiet(), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(f.main(["--mode", "daily"]), 1)
        self.assertFalse(f.SEEN_FILE.exists())
        self.assertFalse(f.STATE_FILE.exists())
        self.assertEqual(runtime.load_json(f.LAST_RUN_FILE, {})["status"], "delivery-failed")

    def test_a_failed_baggage_check_never_holds_back_the_snapshot(self):
        snapshot, lost = f.DATA_DIR/'manual_review.json', '沒有結果'
        failed_check = ([], {'candidate_count': 1, 'attempted': 1, 'queries': 1, 'failed': 1})
        for name, city_errors, fare_errors, check, kept in (
                ('city list lost', [lost], [], {}, True), ('fares lost', [], [lost], {}, True),
                ('one check failed', [], [], {'return_value': failed_check}, False),
                ('no check possible', [], [], {'side_effect': runtime.ServiceError('SerpAPI')}, False)):
            runtime.save_json(snapshot, {'at': 'earlier'})
            f.STATE_FILE.unlink(missing_ok=True)
            with self.subTest(name), patch.object(f, 'load_catalog', return_value=city_errors), patch.object(f, 'fetch_direct_fares', return_value=([self.fare()], fare_errors)), patch.object(f, 'deliver'), self.quiet():
                with patch.object(f, 'verify_candidates', **check) if check else contextlib.nullcontext():
                    self.assertEqual(f.main(['--mode', 'daily']), 1)
                self.assertEqual(runtime.load_json(snapshot, {})['at'] == 'earlier', kept)

    def test_manual_review_preserves_verified_slot_and_history_without_serpapi(self):
        fare = self.fare()
        state = {'last_daily':f.TODAY_S, 'delivered_slots':[f.TODAY_S+'|20'], 'problem':'partial-data'}
        runtime.save_json(f.STATE_FILE,state)
        prior_seen={'daily|'+f.comparison_key(fare):{'date':f.TODAY_S,'price':9999}}
        runtime.save_json(f.SEEN_FILE,prior_seen)
        prior_baseline={f.comparison_key(fare):[{'d':f.TODAY_S,'med':9999,'min':9999,'n':1}]}
        runtime.save_json(f.BASELINE_FILE,prior_baseline)
        received=[]
        def send(heading,entries,footer,on_sent):
            self.assertNotIn('資料來源已恢復',footer)
            received.extend(entries)
            on_sent([key for key,_ in entries])
        with patch.object(f,'current_hour',return_value=20), patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([fare],[])), patch.object(f,'verify_candidates',side_effect=AssertionError('SerpAPI forbidden')), patch.object(f,'deliver',side_effect=send), self.quiet():
            self.assertEqual(f.main(['--mode','manual-review']),0)
        self.assertEqual(len(received),1)
        self.assertEqual(runtime.load_json(f.STATE_FILE,{}),state)
        self.assertEqual(runtime.load_json(f.SEEN_FILE,{}),prior_seen)
        self.assertEqual(runtime.load_json(f.BASELINE_FILE,{}),prior_baseline)
        info=runtime.load_json(f.LAST_RUN_FILE,{})
        self.assertEqual((info['sent'],info['review_sent'],info['verification']['queries']),(0,1,0))
        self.assertTrue(info['discord_acknowledged'])
        report=runtime.load_json(f.DATA_DIR/'manual_review.json',{})
        self.assertEqual(report['cities'][0]['options'][0]['price'],6200)
        self.assertIn('2026-11-20 10:00', (f.DATA_DIR/'manual_review.md').read_text(encoding='utf-8'))

    def test_zero_quota_still_delivers_three_distinct_dates_per_city(self):
        fares=[self.fare(departure_at=f'2026-11-{d:02d}T10:00:00+08:00',return_at=f'2026-11-{d+4:02d}T11:00:00+09:00',price=p)
               for d,p in [(15,5000),(16,4000),(17,6000),(18,3000)]]
        audit={'candidate_count':4,'attempted':0,'queries':0,'skip_reason':'不足完整三次查核額度'}
        def send(heading,entries,footer,on_sent):
            on_sent([key for key,_ in entries])
        with patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=(fares,[])), patch.object(f,'verify_candidates',return_value=([],audit)), patch.object(f,'deliver',side_effect=send), self.quiet():
            self.assertEqual(f.main(['--mode','daily']),0)
        options=runtime.load_json(f.DATA_DIR/'manual_review.json',{})['cities'][0]['options']
        self.assertEqual([o['price'] for o in options],[3000,4000,5000])
        self.assertEqual(runtime.load_json(f.SEEN_FILE,{}),{})
        info=runtime.load_json(f.LAST_RUN_FILE,{})
        self.assertEqual((info['fares'],info['sent'],info['review_sent'],info['review_options']),(0,0,1,3))

    def test_partial_reference_delivery_does_not_claim_complete_or_pollute_history(self):
        fares=[self.fare(destination=code,destination_airport=code) for code in ('HKG','KUL','SIN','BKK','PUS','DAD')]
        def send(heading,entries,footer,on_sent):
            on_sent([entries[0][0]])
            raise runtime.ServiceError('POST HTTP 404')
        with patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=(fares,[])), patch.object(f,'verify_candidates',side_effect=AssertionError('quota')), patch.object(f,'deliver',side_effect=send), self.quiet(), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(f.main(['--mode','manual-review']),1)
        info=runtime.load_json(f.LAST_RUN_FILE,{})
        self.assertEqual((info['status'],info['review_sent'],info['review_selected']),('delivery-failed',1,6))
        self.assertEqual(runtime.load_json(f.SEEN_FILE,{}),{})
        self.assertFalse(f.STATE_FILE.exists())

    def test_manual_review_dry_run_does_not_write_send_or_use_verifier(self):
        with patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([self.fare()],[])), patch.object(f,'save_json',side_effect=AssertionError('write')), patch.object(f,'verify_candidates',side_effect=AssertionError('quota')), patch.object(f,'deliver',side_effect=AssertionError('send')), self.quiet():
            self.assertEqual(f.main(['--mode','manual-review','--dry-run']),0)

    def test_attachment_failure_keeps_price_observation_but_not_completed_slot(self):
        def send(heading,entries,footer,on_sent):
            on_sent([key for key,_ in entries])
        with patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([self.fare()],[])), patch.object(f,'deliver',side_effect=send), patch.object(f,'deliver_dashboard',side_effect=runtime.ServiceError('attachment failed')), self.quiet(), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(f.main(['--mode','daily']),1)
        self.assertFalse(f.STATE_FILE.exists())
        info=runtime.load_json(f.LAST_RUN_FILE,{})
        self.assertEqual(info['status'],'delivery-failed')
        self.assertFalse(info['dashboard_sent'])
        history=runtime.load_json(f.DATA_DIR/'destination_history.json',{})
        self.assertEqual(history['routes']['TPE|TYO']['best']['price'],6200)

    def test_later_cloud_run_compares_saved_destination_low_before_updating(self):
        def send(heading,entries,footer,on_sent):
            on_sent([key for key,_ in entries])
        with patch.dict(os.environ,{'GITHUB_RUN_ID':'first','GITHUB_RUN_ATTEMPT':'1'}), patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([self.fare(price=6000)],[])), patch.object(f,'deliver',side_effect=send), self.quiet():
            self.assertEqual(f.main(['--mode','manual-review']),0)
        with patch.dict(os.environ,{'GITHUB_RUN_ID':'second','GITHUB_RUN_ATTEMPT':'1'}), patch.object(f,'load_catalog',return_value=[]), patch.object(f,'fetch_direct_fares',return_value=([self.fare(price=5000)],[])), patch.object(f,'deliver',side_effect=send), self.quiet():
            self.assertEqual(f.main(['--mode','manual-review']),0)
        report=runtime.load_json(f.DATA_DIR/'manual_review.json',{})
        row=report['route_comparisons'][0]
        self.assertEqual((row['previous_low']['price'],row['current']['price'],row['delta']),(6000,5000,-1000))
        info=runtime.load_json(f.LAST_RUN_FILE,{})
        self.assertTrue(info['dashboard_sent'])
        self.assertEqual(info['history_new_lows'],1)
        self.assertIn('先前歷史最低',(f.DATA_DIR/'manual_review.md').read_text(encoding='utf-8'))

    def test_partial_delivery_saves_only_acknowledged_batch(self):
        fares = [self.fare(destination=dest, destination_airport=airport, flight_number=i,
                           return_at="2026-11-28T11:00:00+09:00")
                 for i, (dest, airport) in enumerate([("TYO", "NRT"), ("SEL", "ICN"), ("BKK", "BKK"),
                                                     ("SIN", "SIN"), ("KUL", "KUL"), ("MNL", "MNL"), ("LAX", "LAX")])]
        received = []
        def request(url, body):
            received.append(body)
            if len(received) == 2:
                raise runtime.ServiceError("POST HTTP 404")
            return {"id": "confirmed-first-batch"}
        def send(heading, entries, footer, on_sent):
            discord.deliver(heading, entries, footer, on_sent=on_sent, request=request)
        with patch.object(f, "load_catalog", return_value=[]), patch.object(f, "fetch_direct_fares", return_value=(fares, [])), patch.object(f, "deliver", side_effect=send), self.quiet(), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(f.main(["--mode", "daily"]), 1)
        self.assertEqual(len(received), 2)
        self.assertEqual(len(runtime.load_json(f.SEEN_FILE, {})), len(received[0]["embeds"]))
        self.assertFalse(f.STATE_FILE.exists())

    def test_bad_config_and_incompatible_flags_fail(self):
        f.CONFIG["one_way"] = True
        with self.assertRaises(runtime.ServiceError):
            f.validate_config()
        for flags in (["--demo", "--test-discord"], ["--dry-run", "--test-discord"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                f.parse_args(flags)

    def test_excluded_countries_must_be_two_letter_codes(self):
        f.validate_config()
        for bad in ("AU", ["au"], ["AUS"], [61]):
            with self.subTest(bad=bad), patch.dict(f.CONFIG, {"excluded_countries": bad}), self.assertRaises(runtime.ServiceError):
                f.validate_config()

    def test_bad_date_settings_and_unhashable_airport_data_are_rejected(self):
        for change in ({"destination": []}, {"origin": ["TPE"]}, {"origin_airport": ["TPE"]}):
            self.assertIsNone(f.normalize_fare(self.row(**change), "TPE"))
        f.CONFIG["departure_from"] = "2026-99-99"
        with self.assertRaises(runtime.ServiceError):
            f.validate_config()


class DiscordAndRuntimeTests(unittest.TestCase):
    def test_webhook_validation_and_wait_confirmation(self):
        target = discord.webhook_url(WEBHOOK + "?thread_id=456&wait=false")
        self.assertEqual(urllib.parse.parse_qs(urllib.parse.urlsplit(target).query), {"thread_id": ["456"], "wait": ["true"]})
        for target in ("http://discord.com/api/webhooks/1/a", "https://discord.com.evil.test/api/webhooks/1/a", "https://discord.com@evil.test/api/webhooks/1/a", WEBHOOK + "?x=1", ""):
            with self.assertRaises(runtime.ServiceError):
                discord.webhook_url(target)

    def test_batches_respect_embeds_size_and_disable_mentions(self):
        entries = [(str(i), "X" * 1300) for i in range(11)]
        batches = list(discord.batches("heading", entries, "footer"))
        self.assertEqual(len(batches), 3)
        self.assertEqual(sum(len(keys) for keys, _ in batches), 11)
        for _, payload in batches:
            self.assertLessEqual(len(payload["embeds"]), 5)
            self.assertLessEqual(sum(len(e["description"]) for e in payload["embeds"]), 6000)
            self.assertEqual(payload["allowed_mentions"], {"parse": []})

    def test_only_confirmed_response_can_acknowledge(self):
        ack = []
        with self.assertRaises(runtime.ServiceError):
            discord.deliver("header", [("ticket", "content")], url=WEBHOOK, request=lambda *a, **k: {}, on_sent=ack.extend)
        self.assertEqual(ack, [])
        discord.deliver("header", [("ticket", "content")], url=WEBHOOK, request=lambda *a, **k: {"id": "123"}, on_sent=ack.extend)
        self.assertEqual(ack, ["ticket"])

    def test_corrupt_state_is_preserved_and_type_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text("{broken", encoding="utf-8")
            with self.assertRaises(runtime.ServiceError):
                runtime.load_json(path, {})
            self.assertEqual(path.read_text(), "{broken")
            path.write_text("[]", encoding="utf-8")
            with self.assertRaises(runtime.ServiceError):
                runtime.load_json(path, {})
            runtime.save_json(path, {"ok": "測試"})
            self.assertEqual(runtime.load_json(path, {}), {"ok": "測試"})
            self.assertFalse(path.with_suffix(".json.tmp").exists())

    def test_lock_excludes_overlap_and_releases(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".run.lock"
            with runtime.run_lock(path):
                self.assertTrue(path.exists())
                with self.assertRaises(runtime.ServiceError):
                    with runtime.run_lock(path):
                        self.fail("overlapping lock")
            self.assertFalse(path.exists())

    def test_env_preserves_existing_values_and_handles_bom(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"TRAVELPAYOUTS_TOKEN": "existing"}):
            path = Path(tmp) / ".env"
            path.write_text('\ufeffTRAVELPAYOUTS_TOKEN="file-value"\nDISCORD_WEBHOOK_URL=\n', encoding="utf-8")
            runtime.load_env(path)
            self.assertEqual(os.environ["TRAVELPAYOUTS_TOKEN"], "existing")

    def test_a_filled_in_copy_of_the_example_env_file_loads(self):
        example = (Path(runtime.__file__).with_name('.env.example')).read_text(encoding='utf-8')
        names = re.findall(r'^(\w+)=$', example, re.M)
        self.assertIn('SEARCHAPI_KEY', names)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, clear=True):
            path = Path(tmp) / '.env'
            path.write_text(re.sub(r'=$', '=filled', example, flags=re.M), encoding='utf-8')
            runtime.load_env(path)
            self.assertEqual({name: os.environ.get(name) for name in names}, dict.fromkeys(names, 'filled'))
            path.write_text('UNKNOWN_KEY=x\n', encoding='utf-8')
            with self.assertRaises(runtime.ServiceError):
                runtime.load_env(path)

    def test_http_429_retries_using_retry_after_and_redacts_failures(self):
        error = urllib.error.HTTPError("https://secret.invalid/token", 429, "rate", {}, io.BytesIO(b'{"retry_after":0.25}'))
        response = unittest.mock.MagicMock()
        response.__enter__.return_value = response
        response.headers = {}
        response.read.return_value = b'{"id":"ok"}'
        with patch.object(runtime.urllib.request, "urlopen", side_effect=[error, response]) as open_url, patch.object(runtime.time, "sleep") as sleep:
            self.assertEqual(runtime.request_json(WEBHOOK, body={}), {"id": "ok"})
            self.assertEqual(open_url.call_count, 2)
            sleep.assert_called_once_with(0.25)
        error = urllib.error.HTTPError(WEBHOOK, 401, "secret-token", {}, io.BytesIO(b'secret-token'))
        with patch.object(runtime.urllib.request, "urlopen", side_effect=error), self.assertRaises(runtime.ServiceError) as caught:
            runtime.request_json(WEBHOOK, body={})
        self.assertEqual(str(caught.exception), "POST HTTP 401")

    def test_post_timeout_and_server_error_are_not_blindly_retried(self):
        for failure in (TimeoutError(), urllib.error.HTTPError(WEBHOOK, 503, "bad", {}, io.BytesIO())):
            with patch.object(runtime.urllib.request, "urlopen", side_effect=failure) as open_url, self.assertRaises(runtime.ServiceError):
                runtime.request_json(WEBHOOK, body={})
            self.assertEqual(open_url.call_count, 1)


if __name__ == "__main__":
    unittest.main()
