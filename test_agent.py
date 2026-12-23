import copy
import http.client
import json
import threading
import time
import unittest
from unittest.mock import patch, MagicMock
from contextlib import ExitStack

import agent
from agent import diagnose


HEALTHY = dict(http=200, latency_ms=100, ok=True, reason="ok")
UNHEALTHY = dict(http=503, latency_ms=100, ok=False, reason="HTTP error")


class Diagnostics(unittest.TestCase):
    def test_healthy(self):
        self.assertEqual(diagnose(dict(ok=True,latency_ms=120,http=200,reason="ok"),[100,110,125])["state"],"healthy")
    def test_slow(self):
        r=diagnose(dict(ok=True,latency_ms=5000,http=200,reason="ok"),[100,120,110,130])
        self.assertEqual(r["state"],"slow")
        self.assertEqual(r["baseline_ms"],115)
    def test_timeout(self):
        self.assertEqual(diagnose(dict(ok=False,latency_ms=65000,http=None,reason="timeout"),[])["state"],"unconfirmed")
    def test_cold_start(self):
        self.assertEqual(diagnose(dict(ok=True,latency_ms=9000,http=200,reason="ok"),[])["state"],"slow")
    def test_warmup(self):
        self.assertIsNone(diagnose(dict(ok=True,latency_ms=80,http=200,reason="ok"),[90])["baseline_ms"])

    def test_runbook_escalation(self):
        for state in ("unconfirmed", "slow"):
            self.assertEqual(agent.runbook({"state":state},1)["severity"],"warning")
            self.assertEqual(agent.runbook({"state":state},2)["severity"],"investigate")
        self.assertEqual(agent.runbook({"state":"healthy"},0)["consecutive_failures"],0)

    def test_probe_validates_status_and_body(self):
        opener=MagicMock()
        response=opener.open.return_value.__enter__.return_value
        with patch.object(agent,"build_opener",return_value=opener):
            for status,body,ok in (
                (200,b'{"status":"ok"}',True),
                (201,b'{"status":"ok"}',False),
                (200,b'[]',False),
                (200,b'invalid',False),
                (200,b'{"status":"ok"}'+b' '*4097,False),
            ):
                with self.subTest(status=status,ok=ok):
                    response.status=status
                    response.read.return_value=body
                    self.assertEqual(agent.probe("https://example.invalid")["ok"],ok)

    def test_probe_protocol_error_is_an_observation(self):
        opener=MagicMock()
        opener.open.side_effect=http.client.BadStatusLine("bad")
        with patch.object(agent,"build_opener",return_value=opener):
            result=agent.probe("https://example.invalid")
        self.assertFalse(result["ok"])
        self.assertIsNone(result["http"])


class AITests(unittest.TestCase):
    def test_ai_rate_limit(self):
        with patch.object(agent,"AI_ATTEMPTS",agent.deque()):
            self.assertTrue(agent.reserve_ai_attempt(100))
            self.assertFalse(agent.reserve_ai_attempt(101))
            for t in (3800,7500,11200):
                self.assertTrue(agent.reserve_ai_attempt(t))
            self.assertFalse(agent.reserve_ai_attempt(15000))
            self.assertTrue(agent.reserve_ai_attempt(86600))

    def test_ai_response_and_secret_not_in_payload(self):
        obs={"name":"Monitor","http":503,"latency_ms":500,"state":"unconfirmed","reason":"HTTP error","baseline_ms":100,"threshold_ms":2000,"scheduled_consecutive_anomalies":2,"private":"not for provider"}
        opener=MagicMock()
        response=opener.open.return_value.__enter__.return_value
        response.read.return_value=json.dumps({"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":"Check deployment."}]}]}).encode()
        with patch.object(agent,"AI_KEY","test-secret"),patch.object(agent,"build_opener",return_value=opener):
            self.assertEqual(agent.generate_analysis([obs]),"Check deployment.")
            req=opener.open.call_args.args[0]
            self.assertNotIn(b"test-secret",req.data)
            self.assertNotIn(b"not for provider",req.data)
            self.assertFalse(json.loads(req.data)["store"])

    def test_ai_fallback(self):
        with patch.object(agent,"AI_KEY",""):
            self.assertIsNone(agent.generate_analysis([]))

    def test_ai_incomplete_malformed_oversized_and_protocol_failures(self):
        opener=MagicMock()
        response=opener.open.return_value.__enter__.return_value
        with patch.object(agent,"AI_KEY","test-secret"),patch.object(agent,"build_opener",return_value=opener):
            for raw in (b'{"status":"incomplete","output":[]}', b"not json", b" "*100001, b'{"status":"completed","output":null}'):
                with self.subTest(raw_length=len(raw)),self.assertLogs(level="WARNING"):
                    response.read.return_value=raw
                    self.assertIsNone(agent.generate_analysis([]))
            with self.assertLogs(level="WARNING"):
                opener.open.side_effect=http.client.IncompleteRead(b"partial")
                self.assertIsNone(agent.generate_analysis([]))


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        for key,value in (
            ("STATE",copy.deepcopy(agent.STATE)),
            ("SAMPLES",{k:agent.deque(maxlen=20) for k in agent.TARGETS}),
            ("FAILURES",{k:0 for k in agent.TARGETS}),
            ("SCHEDULED_FAILURES",{k:0 for k in agent.TARGETS}),
            ("AI_ATTEMPTS",agent.deque()),("AI_KEY","test"),("INTERVAL",300),("STARTED",None)
        ):
            self.stack.enter_context(patch.object(agent,key,value))
        self.ai=self.stack.enter_context(patch.object(agent,"generate_analysis",return_value="Check deployment."))
        self.probe=self.stack.enter_context(patch.object(agent,"probe",return_value=UNHEALTHY))

    def observe(self, trigger, result=UNHEALTHY):
        agent.STATE.update(trigger=trigger,running=True)
        self.probe.return_value=result
        agent.scan()
        self.assertFalse(agent.STATE["running"])

    def test_manual_scans_cannot_trigger_or_reset_scheduled_anomaly(self):
        self.observe("manual")
        self.observe("manual")
        self.ai.assert_not_called()
        self.observe("scheduled")
        self.ai.assert_not_called()
        self.observe("manual",HEALTHY)
        self.assertEqual(set(agent.SCHEDULED_FAILURES.values()),{1})
        self.observe("scheduled")
        self.ai.assert_called_once()
        self.assertEqual(set(agent.SCHEDULED_FAILURES.values()),{2})
        self.assertEqual(agent.STATE["ai_analysis"],"Check deployment.")
        self.observe("manual",HEALTHY)
        self.observe("scheduled")  # rate limited
        self.ai.assert_called_once()
        self.assertEqual(agent.STATE["ai_analysis"],"Check deployment.")
        self.assertEqual(agent.STATE["history"][0]["trigger"],"scheduled")
        self.observe("scheduled",HEALTHY)
        self.assertEqual(set(agent.SCHEDULED_FAILURES.values()),{0})
        self.assertIn("Awaiting",agent.STATE["ai_status"])

    def test_public_scans_cannot_train_scheduled_baseline(self):
        self.observe("manual",HEALTHY)
        self.assertTrue(all(not samples for samples in agent.SAMPLES.values()))
        self.observe("scheduled",HEALTHY)
        self.assertTrue(all(list(samples)==[100] for samples in agent.SAMPLES.values()))

    def test_on_demand_baseline_still_learns_when_schedule_disabled(self):
        with patch.object(agent,"INTERVAL",0):
            self.observe("manual",HEALTHY)
            self.assertTrue(all(list(samples)==[100] for samples in agent.SAMPLES.values()))

    def test_unexpected_scan_failure_visible_and_not_stuck(self):
        self.probe.side_effect=RuntimeError("test")
        with self.assertLogs(level="WARNING"):
            agent.scan()
        self.assertFalse(agent.STATE["running"])
        self.assertIn("stale",agent.STATE["scan_error"])

    def test_thread_start_failure_releases_busy_state(self):
        with patch.object(agent.threading,"Thread") as thread, self.assertLogs(level="WARNING"):
            thread.return_value.start.side_effect=RuntimeError("test")
            self.assertFalse(agent.start_scan())
        self.assertFalse(agent.STATE["running"])
        self.assertIsNone(agent.STARTED)

    def test_schedule_waits_for_manual_scan_and_bypasses_cooldown(self):
        entered=threading.Event()
        real_wait=agent.SCAN_IDLE.wait_for

        def wait_for(predicate):
            entered.set()
            return real_wait(predicate,timeout=3)

        agent.STATE.update(running=True,trigger="manual")
        agent.STARTED=time.monotonic()
        # Patch scan target, rather than threading.Thread, to use real worker threads.
        with patch.object(agent.SCAN_IDLE,"wait_for",side_effect=wait_for),patch.object(agent,"scan"):
            scheduled=threading.Thread(target=agent.start_scan,args=("scheduled",))
            scheduled.start()
            try:
                self.assertTrue(entered.wait(2))
                self.assertTrue(agent.STATE["scheduled_pending"])
                self.assertFalse(agent.start_scan())
            finally:
                with agent.SCAN_IDLE:
                    agent.STATE["running"]=False
                    agent.SCAN_IDLE.notify_all()
                scheduled.join(timeout=4)
            self.assertFalse(scheduled.is_alive())
            self.assertEqual(agent.STATE["trigger"],"scheduled")
            self.assertFalse(agent.STATE["scheduled_pending"])
            self.assertFalse(agent.start_scan())


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.server=agent.AgentServer(("127.0.0.1",0),agent.Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join,3)
        self.addCleanup(self.server.shutdown)

    def request(self,method,path,headers=None):
        conn=http.client.HTTPConnection("127.0.0.1",self.server.server_port,timeout=3)
        try:
            conn.putrequest(method,path)
            for name,value in headers or []:
                conn.putheader(name,value)
            conn.endheaders()
            resp=conn.getresponse()
            return resp.status,resp.read(),resp.getheaders()
        finally:
            conn.close()

    def test_health_state_and_dashboard(self):
        status,body,headers=self.request("GET","/health")
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body),{"status":"ok"})
        self.assertIn(("Cache-Control","no-store"),headers)
        status,body,_=self.request("GET","/api/state")
        self.assertEqual(status,200)
        self.assertIn("scheduled_pending",json.loads(body))
        self.assertEqual(json.loads(body)["cooldown_remaining_seconds"],0)
        self.assertEqual(self.request("GET","/")[0],200)
        self.assertEqual(self.request("GET","/missing")[0],404)

    def test_scan_rejects_ambiguous_framing_and_cross_site(self):
        valid=[("X-Portfolio-Scan","1")]
        with patch.object(agent,"start_scan") as start:
            for extra,expected in (
                ([("Transfer-Encoding","chunked")],400),
                ([("Content-Length","0"),("Content-Length","42")],400),
                ([("Content-Length","1")],400),
                ([("Sec-Fetch-Site","cross-site")],403),
            ):
                with self.subTest(extra=extra):
                    self.assertEqual(self.request("POST","/api/scan",valid+extra)[0],expected)
            self.assertEqual(self.request("POST","/api/scan")[0],403)
            start.assert_not_called()

    def test_cooldown_uses_server_monotonic_clock(self):
        with patch.object(agent,"STARTED",100),patch.object(agent.time,"monotonic",return_value=110):
            status,body,_=self.request("GET","/api/state")
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body)["cooldown_remaining_seconds"],50)

    def test_scan_success_and_cooldown_status(self):
        with patch.object(agent,"start_scan",side_effect=[True,False]):
            valid=[("X-Portfolio-Scan","1"),("Content-Length","0")]
            self.assertEqual(self.request("POST","/api/scan",valid)[0],202)
            self.assertEqual(self.request("POST","/api/scan",valid)[0],429)


if __name__=="__main__": unittest.main()
