import unittest
from unittest.mock import patch
from fastapi import HTTPException
from test_api import ApiTest
import main

class TouchpanelTest(unittest.TestCase):
    def setUp(self):
        self.fixture=ApiTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.client=self.fixture.client
        self.did=self.fixture.register("192.168.1.20","Kitchen","one")
        self.base="/api/touchpanels/kitchen"
        self.cfg={"name":"Kitchen","device_id":self.did,"logos":[{"station":"Radio","large":5,"small":8}]}
        self.assertEqual(self.client.put(self.base,json=self.cfg).status_code,200)
        main.cache_presets(self.did,{1:{"slot":1,"name":"Radio","url":"https://radio.example/live","logo":None,"source":None}})
    def test_state_and_control(self):
        data={"online":True,"status":"play","volume":24,"station":{"name":"Radio","url":"https://radio.example/live"},"source":{"label":"Internetradio"}}
        with patch("main.status",return_value=data):
            r=self.client.get(self.base+"/state")
            self.assertEqual(r.status_code,200,r.text)
            s=r.json()
            self.assertEqual(s["volume"],24)
            self.assertTrue(s["playing"])
            self.assertEqual(s["logo_picture"],5)
            self.assertEqual(len(s["presets"]),6)
            self.assertEqual(s["presets"][0]["logo_picture"],8)
            self.assertTrue(s["presets"][0]["active"])
            self.assertFalse(s["presets"][1]["available"])
            with patch("main.transport") as call:
                self.assertEqual(self.client.post(self.base+"/action",json={"action":"toggle"}).status_code,200)
                call.assert_called_once_with(self.did,"Pause")
        with patch("main.volume_step",return_value={"volume":26}) as step:
            self.assertEqual(self.client.post(self.base+"/action",json={"action":"volume_up"}).json(),{"ok":True,"volume":26})
            self.assertEqual(step.call_args.args[1].delta,2)
        with patch("main.preset") as preset:
            self.assertEqual(self.client.post(self.base+"/action",json={"action":"preset","slot":1}).status_code,200)
            preset.assert_called_once_with(self.did,1)
            self.assertEqual(self.client.post(self.base+"/action",json={"action":"preset","slot":2}).status_code,400)
    def test_stop_action(self):
        with patch("main.transport") as call:
            for action, expected in (("stop","Stop"),("play","Play"),("pause","Pause")):
                call.reset_mock()
                response=self.client.post(self.base+"/action",json={"action":action})
                self.assertEqual(response.status_code,200,response.text)
                call.assert_called_once_with(self.did,expected)
            self.assertEqual(self.client.post(self.base+"/action",json={"action":"invalid"}).status_code,422)

    def test_validation_offline_and_crud(self):
        self.assertEqual(self.client.get("/touchpanels").status_code,200)
        self.assertIn("/touchpanels",self.client.get("/").text)
        self.assertEqual(self.client.put("/api/touchpanels/Bad",json=self.cfg).status_code,400)
        self.assertEqual(self.client.put(self.base,json={**self.cfg,"device_id":"nonexistent"}).status_code,404)
        self.assertEqual(self.client.put(self.base,json={**self.cfg,"logos":[{"station":"Radio"},{"station":"radio"}]}).status_code,400)
        with patch("main.status",side_effect=HTTPException(502,"Offline")):
            s=self.client.get(self.base+"/state").json()
            self.assertFalse(s["online"])
            self.assertIsNone(s["volume"])
            self.assertEqual(s["presets"][0]["logo_picture"],8)
        self.assertEqual(self.client.get("/api/touchpanels").json()[0]["id"],"kitchen")
        self.assertEqual(self.client.request("DELETE",self.base,json={}).status_code,200)
        self.assertEqual(self.client.get(self.base+"/state").status_code,404)
