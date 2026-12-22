import unittest
from agent import diagnose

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

if __name__=="__main__": unittest.main()
