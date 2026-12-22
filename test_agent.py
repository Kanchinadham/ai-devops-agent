import unittest
from agent import diagnose
import agent
from unittest.mock import patch, MagicMock
import json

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

class UpgradeTests(unittest.TestCase):
    def test_runbook_escalation(self):
        self.assertEqual(agent.runbook({"state":"unconfirmed"},2)["severity"],"investigate")
        self.assertEqual(agent.runbook({"state":"healthy"},0)["consecutive_failures"],0)
    def test_ai_rate_limit(self):
        with patch.object(agent,"AI_ATTEMPTS",agent.deque()):
            self.assertTrue(agent.reserve_ai_attempt(100))
            self.assertFalse(agent.reserve_ai_attempt(101))
            for t in (3800,7500,11200):
                self.assertTrue(agent.reserve_ai_attempt(t))
            self.assertFalse(agent.reserve_ai_attempt(15000))
            self.assertTrue(agent.reserve_ai_attempt(86600))
    def test_ai_response_and_secret_not_in_payload(self):
        obs={"name":"Monitor","http":503,"latency_ms":500,"state":"unconfirmed","reason":"HTTP error","baseline_ms":100,"threshold_ms":2000,"consecutive_failures":2}
        opener=MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value=json.dumps({"output":[{"type":"message","content":[{"type":"output_text","text":"Check deployment."}]}]}).encode()
        with patch.object(agent,"AI_KEY","test-secret"),patch.object(agent,"build_opener",return_value=opener):
            self.assertEqual(agent.generate_analysis([obs]),"Check deployment.")
            req=opener.open.call_args.args[0]
            self.assertNotIn(b"test-secret",req.data)
            self.assertFalse(json.loads(req.data)["store"])
    def test_ai_fallback(self):
        with patch.object(agent,"AI_KEY",""):
            self.assertIsNone(agent.generate_analysis([]))
    def test_manual_scan_never_spends_ai(self):
        with patch.object(agent,"AI_KEY","test"),patch.object(agent,"generate_analysis") as ai,patch.object(agent,"probe",return_value={"http":503,"latency_ms":100,"ok":False,"reason":"HTTP error"}),patch.object(agent,"FAILURES",{k:1 for k in agent.TARGETS}):
            agent.STATE["trigger"]="manual"
            agent.scan()
            ai.assert_not_called()
            self.assertFalse(agent.STATE["running"])

if __name__=="__main__": unittest.main()
