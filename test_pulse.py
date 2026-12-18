import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from backend import config, source, service, integrations
from backend.app import app
from backend.db import db
from backend.models import Event


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.NamedTemporaryFile(dir=config.ROOT, delete=False)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        self.addCleanup(Path(tmp.name).with_suffix(".demo.db").unlink, missing_ok=True)
        self.enterContext(patch.multiple(config, DB=Path(tmp.name), BOT="", SOURCE=""))
        self.client = self.enterContext(TestClient(app))
        self.client.headers["Authorization"] = "Bearer " + config.ADMIN

    def test_keys(self):
        self.assertEqual(self.client.get("/dashboard", headers={"Authorization":"Bearer wrong"}).status_code,403)
        self.client.headers["Authorization"] = "Bearer " + config.INGEST
        self.assertEqual(self.client.get("/dashboard").status_code,403)
        event = dict(id="1", kind="connection.error", message="test")
        for expected in [1,0]:
            self.assertEqual(self.client.post("/events",json=event).json()["accepted"], expected)

    def test_demo(self):
        self.assertEqual(self.client.post("/demo").json(), {"accepted":5,"alerts":3})
        d = self.client.get("/dashboard").json()
        self.assertEqual(d["states"], [{"state":"demo","n":3}])
        self.assertIn("3 за 60", d["alerts"][0]["body"])

    def test_rules(self):
        rule = dict(name="test",kind="custom",chat="demo",count=2,seconds=10,level="info")
        rid = self.client.post("/rules",json=rule).json()["id"]
        with patch("backend.service.time.time", side_effect=[100, 115, 116, 117]):
            for n, expected in enumerate([0,0,1,0]):
                e = Event(id=str(n),kind="custom",message="test")
                self.assertEqual(service.record([e])["alerts"],expected)
        rule["enabled"] = False
        url = f"/rules/{rid}"
        self.assertEqual(self.client.put(url,json=rule).status_code,200)
        self.assertEqual(self.client.delete(url).status_code,200)

    def test_backend(self):
        async def run():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=source.app)) as client:
                self.assertEqual((await integrations.poll(client))["alerts"],2)
                self.assertEqual((await integrations.poll(client))["accepted"],0)
        with patch.multiple(config,SOURCE="http://127.0.0.1:8010/logs",TOKEN="sample-local"):
            asyncio.run(run())

    def test_telegram(self):
        import json
        replies = [429,200]
        def telegram(request):
            body = json.loads(request.content)
            self.assertEqual(body["chat_id"],"-100123")
            self.assertEqual(body["message_thread_id"],7)
            code = replies.pop(0)
            return httpx.Response(code,json={"ok":code==200,"parameters":{"retry_after":0}})
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(telegram)) as client:
                for state in ["pending","sent"]:
                    await integrations.deliver(client)
                    with db() as c:
                        self.assertEqual(c.execute("SELECT state FROM alerts").fetchone()[0],state)
        with patch.object(config,"BOT","fake"):
            self.client.post("/rules",json=dict(name="test",kind="test",chat="-100123",
                             count=1,seconds=10,topic=7,level="info"))
            service.record([Event(id="t",kind="test",message="Hi")])
            asyncio.run(run())


    def test_outage_and_recovery(self):
        def probe(k, ok, node="de27"):
            return dict(id=str(k)+node, node=node,country="Германия",code="DE",ok=ok,error="" if ok else "TLS")
        def batch(*items):
            return self.client.post("/checks",json=list(items)).json()
        self.assertEqual(batch(probe(1,False))["notifications"],0)
        self.assertEqual(batch(probe(1,False))["skipped"],1)
        self.assertEqual(batch(probe(2,True))["notifications"],0)
        for k, expected in [(3,0),(4,1),(5,0)]:
            self.assertEqual(batch(probe(k,False),probe(k,False,"de2"))["notifications"],expected)
        d=self.client.get("/dashboard").json()
        self.assertEqual(len(d["incidents"]),2)
        self.assertEqual(self.client.post("/incidents/1/ack",json={"note":"ok"}).status_code,200)
        self.assertEqual(batch(probe(6,True),probe(6,True,"de2"))["notifications"],1)
        d=self.client.get("/dashboard").json()
        self.assertTrue(all(i["end"] for i in d["incidents"]))
        self.assertEqual(d["alerts"][0]["body"].count("Снова работает"),2)

    def test_demo_isolation(self):
        demo={"X-Pulse-Mode":"demo"}
        self.assertEqual(len(self.client.get("/dashboard",headers=demo).json()["nodes"]),8)
        self.assertEqual(self.client.post("/scenario/reset").status_code,409)
        self.assertEqual(self.client.post("/summary",headers=demo).json()["chat"],"demo")
        self.assertFalse(self.client.get("/dashboard").json()["alerts"])
        self.assertFalse(self.client.get("/dashboard").json()["nodes"])

    def test_late_check(self):
        import time
        x=dict(id="a",node="a",country="Test",code="DE",ok=True,timestamp=int(time.time()))
        self.assertEqual(self.client.post("/checks",json=[x]).json()["checks"],1)
        x.update(id="b",timestamp=x["timestamp"]-300,ok=False)
        self.assertEqual(self.client.post("/checks",json=[x]).json()["skipped"],1)
        self.assertEqual(self.client.get("/dashboard").json()["nodes"][0]["state"],"up")
