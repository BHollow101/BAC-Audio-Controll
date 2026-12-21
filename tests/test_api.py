import os
import json
from html.parser import HTMLParser
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from main import app
import main

class ApiTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.db=Path(self.temp.name)/"audio.sqlite3"
        self.patches=[patch.object(main,"DB",self.db),patch.dict(os.environ,{"ARYLIC_IP":""})]
        for p in self.patches:p.start()
        self.client=TestClient(app).__enter__()
        self.addCleanup(self.temp.cleanup)
        for p in self.patches:self.addCleanup(p.stop)
        self.addCleanup(self.client.__exit__,None,None,None)

    def register(self,ip,name,identity):
        with patch("main.probe",return_value={"ip":ip,"port":49152,"name":name,"model":"Mock","identity":identity}):
            r=self.client.post("/api/devices",json={"ip":ip})
        self.assertEqual(r.status_code,200,r.text)
        return r.json()["id"]

    def test_eq_framing_and_device_control(self):
        class FakeSocket:
            def __init__(self, packets):
                self.data=bytearray(b"".join(packets));self.sent=[]
            def settimeout(self,_):pass
            def recv(self,n):
                chunk=self.data[:min(n,7)];del self.data[:len(chunk)];return bytes(chunk)
            def sendall(self,payload):self.sent.append(payload)
            def __enter__(self):return self
            def __exit__(self,*args):pass
        flat=main.eq_packet("MCU+PAS+EQ:bass:05&MCU+PAS+EQ:treble:05&")
        bass=main.eq_packet("MCU+PAS+EQ:bass:07&MCU+PAS+EQ:treble:05&")
        sock=FakeSocket([flat,bass])
        d=self.register("192.168.1.20","Kitchen","one")
        with patch("main.socket.create_connection",return_value=sock) as connect,patch("main.time.sleep"):
            r=self.client.post(f"/api/devices/{d}/equalizer",json={"band":"bass","value":2})
        self.assertEqual(r.json(),{"bass":2,"treble":0})
        connect.assert_called_once_with(("192.168.1.20",8899),timeout=3)
        self.assertIn(b"MCU+PAS+EQSet:bass:07&",sock.sent[1])
        self.assertEqual(self.client.post(f"/api/devices/{d}/equalizer",json={"band":"mid","value":2}).status_code,422)
        self.assertEqual(self.client.post(f"/api/devices/{d}/equalizer",json={"band":"bass","value":6}).status_code,422)
        with patch("main.socket.create_connection",side_effect=OSError):
            self.assertEqual(self.client.get(f"/api/devices/{d}/equalizer").status_code,502)

    def test_radio_catalog(self):
        sid="9617a958-0601-11e8-ae97-52543be04c81"
        rows=[{"stationuuid":sid,"name":"Radio Test","url_resolved":"https://example.com/radio","country":"Germany","codec":"MP3","bitrate":128},
              {"stationuuid":sid,"name":"Local","url_resolved":"http://192.168.1.1/private"}]
        with patch("main.radio_json",return_value=rows) as call:
            r=self.client.get("/api/radio/search?name=Test&countrycode=DE&tag=rock")
            self.assertEqual(r.status_code,200)
            self.assertEqual(len(r.json()["stations"]),1)
            self.assertEqual(call.call_args.args[1]["countrycode"],"DE")
        with patch("main.radio_json",return_value={"ok":True}) as call:
            self.assertEqual(self.client.post(f"/api/radio/click/{sid}",json={}).json(),{"ok":True})
            call.assert_called_once_with("/json/url/"+sid)
        self.assertEqual(self.client.post("/api/radio/click/invalid",json={}).status_code,400)

    def test_device_isolation(self):
        a=self.register("192.168.1.20","Kitchen","one")
        b=self.register("192.168.1.21","Study","two")
        self.assertNotEqual(a,b)
        with patch("main.soap", return_value={}) as call:
            self.assertEqual(self.client.post(f"/api/devices/{a}/volume",json={"value":20}).status_code,200)
            self.assertEqual(call.call_args.args[0]["ip"],"192.168.1.20")
            self.assertEqual(self.client.post(f"/api/devices/{b}/volume",json={"value":30}).status_code,200)
            self.assertEqual(call.call_args.args[0]["ip"],"192.168.1.21")
        r=self.client.post(f"/api/devices/{a}/favorites",json={"name":"Test","url":"https://example.com/radio"})
        f=r.json()["id"]
        self.assertEqual(len(self.client.get(f"/api/devices/{a}/favorites").json()),1)
        self.assertEqual(self.client.get(f"/api/devices/{b}/favorites").json(),[])
        self.assertEqual(self.client.request("DELETE",f"/api/devices/{b}/favorites/{f}",json={}).status_code,404)
        self.assertEqual(self.client.put(f"/api/devices/{a}/favorites/{f}",json={"name":"Neu","url":"https://example.com/radio"}).status_code,200)
        self.assertEqual(self.client.get(f"/api/devices/{a}/favorites").json()[0]["name"],"Neu")
        self.assertEqual(self.client.request("DELETE",f"/api/devices/{a}/favorites/{f}",json={}).status_code,200)

    def test_volume_steps_clamp_and_target(self):
        a=self.register("192.168.1.20","Kitchen","one")
        b=self.register("192.168.1.21","Study","two")
        for player,current,delta,target,ip in [(a,24,2,26,"192.168.1.20"),(b,24,-2,22,"192.168.1.21"),(a,99,2,100,"192.168.1.20"),(b,1,-2,0,"192.168.1.21"),(a,100,2,100,"192.168.1.20"),(a,24,5,29,"192.168.1.20")]:
            with patch("main.status_data",return_value={"volume":current}) as status, patch("main.soap",return_value={}) as soap:
                r=self.client.post(f"/api/devices/{player}/volume-step",json={"delta":delta})
                self.assertEqual(r.status_code,200,r.text)
                self.assertEqual(r.json()["volume"],target)
                status.assert_called_once_with(ip)
                if target!=current:
                    self.assertEqual(soap.call_args.args[0]["ip"],ip)
                    self.assertEqual(soap.call_args.kwargs["DesiredVolume"],target)
                else:
                    soap.assert_not_called()
        self.assertEqual(self.client.post(f"/api/devices/{a}/volume-step",json={"delta":10}).status_code,422)

    def test_discovery_duplicates_and_security(self):
        with patch("main.discover_ips",return_value={"192.168.1.20":49152}),patch("main.probe",return_value={"ip":"192.168.1.20","port":49152,"name":"Kitchen","model":"Mock","identity":"one"}):
            self.assertEqual(len(self.client.post("/api/discover",json={}).json()),1)
        a=self.register("192.168.1.20","Kitchen","one")
        b=self.register("192.168.1.30","Kitchen","one")
        self.assertEqual(a,b)
        self.assertEqual(len(self.client.get("/api/devices").json()),1)
        self.assertEqual(self.client.post("/api/devices/test",json={"ip":"8.8.8.8"}).status_code,400)
        self.assertEqual(self.client.post("/api/devices/test",json={"ip":"127.0.0.1"}).status_code,400)
        self.assertEqual(self.client.post("/api/discover",json={},headers={"Origin":"http://evil.example"}).status_code,403)
        self.assertEqual(self.client.post(f"/api/devices/{a}/volume",json={"value":101}).status_code,422)

    def test_import_migration(self):
        with sqlite3.connect(self.db) as c:
            c.execute("CREATE TABLE stations(slot INTEGER PRIMARY KEY,name TEXT,url TEXT,logo TEXT,source TEXT)")
            c.execute("INSERT INTO stations VALUES(1,'Radio',NULL,NULL,NULL)")
        with patch.dict(os.environ,{"ARYLIC_IP":"192.168.1.44"}):
            main.init_db();main.init_db()
        devices=self.client.get("/api/devices").json()
        self.assertEqual(len(devices),1)
        did=devices[0]["id"]
        self.assertEqual(self.client.get(f"/api/devices/{did}/stations").json()[0]["name"],"Radio")
        with patch("main.soap",return_value={"QueueContext":"<KeyList><Key2><Name>Neu</Name><Url>http://example.org</Url></Key2></KeyList>"}):
            self.assertEqual(self.client.post(f"/api/devices/{did}/import",json={}).json()["count"],1)
        self.assertEqual(self.client.get(f"/api/devices/{did}/stations").json()[0]["slot"],2)

    def test_station_artwork_selection_and_source_switch(self):
        a=self.register("192.168.1.20","Kitchen","one")
        b=self.register("192.168.1.21","Study","two")
        url="https://example.com/stream"
        logo="https://example.com/logo.png"
        payload={"url":url,"name":"Station A","logo":logo}
        with patch("main.soap",return_value={}):
            r=self.client.post(f"/api/devices/{a}/stream",json=payload)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["station"],payload)
        data={"online":True,"mode":"2","status":"play","title":url,"artist":"Unknown","album":"Unknown","volume":20}
        with patch("main.status_data",return_value=data.copy()):
            station=self.client.get(f"/api/devices/{a}/status").json()["station"]
            self.assertEqual(station,payload)
        with patch("main.status_data",return_value=data.copy()):
            other=self.client.get(f"/api/devices/{b}/status").json()["station"]
        self.assertEqual(other["name"],"example.com")
        self.assertIsNone(other["logo"])
        # Once the command has settled, changing playback mode must drop radio art.
        with main.db() as c:c.execute("UPDATE now_playing SET selected_at=0 WHERE device_id=?",(a,))
        with patch("main.status_data",return_value={**data,"mode":"41","title":"Bluetooth track"}):
            self.assertIsNone(self.client.get(f"/api/devices/{a}/status").json()["station"])
        with main.db() as c:self.assertIsNone(c.execute("SELECT 1 FROM now_playing WHERE device_id=?",(a,)).fetchone())

    def test_status_matches_existing_favorite_by_stream_url(self):
        a=self.register("192.168.1.20","Kitchen","one")
        url="https://stream.example.com/live"
        logo="https://stream.example.com/icon.png"
        self.client.post(f"/api/devices/{a}/favorites",json={"name":"Named Radio","url":url,"logo":logo})
        with patch("main.status_data",return_value={"title":url,"mode":"2","status":"stop","volume":5}):
            r=self.client.get(f"/api/devices/{a}/status")
        self.assertEqual(r.json()["station"],{"name":"Named Radio","url":url,"logo":logo})
        with patch("main.status_data",return_value={"title":"https://other.example.com/live","mode":"2","status":"play","volume":5}):
            r=self.client.get(f"/api/devices/{a}/status")
        self.assertEqual(r.json()["station"]["name"],"other.example.com")
        self.assertIsNone(r.json()["station"]["logo"])

    def test_sources_detect_and_switch(self):
        a=self.register("192.168.1.20","Kitchen","one")
        b=self.register("192.168.1.21","Study","two")
        self.client.post(f"/api/devices/{a}/favorites",json={"url":"https://example.com/radio","name":"Radio"})
        main.remember_station(a,{"name":"Radio","url":"https://example.com/radio","logo":None})
        main.remember_station(b,{"name":"Radio B","url":"https://example.com/b","logo":None})
        def device_http(ip,command,timeout=4):
            if command=="getStatusEx":
                return json.dumps({"plm_support":"0x6" if ip.endswith(".20") else "0x8018","streams":"0x1" if ip.endswith(".20") else "0x0"})
            return "OK"
        with patch("main.http",side_effect=device_http) as call:
            options=self.client.get(f"/api/devices/{a}/sources").json()
            self.assertTrue(options["inputs_detected"])
            self.assertEqual({x["id"] for x in options["sources"]},{"radio","wifi","airplay","spotify","line-in","bluetooth"})
            other=self.client.get(f"/api/devices/{b}/sources").json()
            self.assertEqual({x["id"] for x in other["sources"]},{"radio","wifi","spotify","udisk","optical","PCUSB"})
            r=self.client.post(f"/api/devices/{a}/source",json={"source":"bluetooth"})
            self.assertEqual(r.json(),{"ok":True,"requested_source":"bluetooth"})
            call.assert_called_with("192.168.1.20","setPlayerCmd:switchmode:bluetooth")
            self.assertEqual(self.client.post(f"/api/devices/{b}/source",json={"source":"bluetooth"}).status_code,400)
            self.assertEqual(self.client.post(f"/api/devices/{a}/source",json={"source":"spotify"}).status_code,422)
            self.assertEqual(self.client.post(f"/api/devices/{a}/source",json={"source":"wifi:inject"}).status_code,422)
        with main.db() as c:
            self.assertEqual([r["device_id"] for r in c.execute("SELECT device_id FROM now_playing")],[b])
        with patch("main.http",return_value="FAIL"):
            self.assertEqual(self.client.post(f"/api/devices/{b}/source",json={"source":"wifi"}).status_code,502)
        with main.db() as c:self.assertIsNotNone(c.execute("SELECT 1 FROM now_playing WHERE device_id=?",(b,)).fetchone())

    def test_source_status_and_unreported_inputs(self):
        a=self.register("192.168.1.20","Kitchen","one")
        for mode,expected in [("1","airplay"),("31","spotify"),("41","bluetooth"),("043","optical"),("11","udisk"),(0,"wifi"),("999","unknown")]:
            with patch("main.status_data",return_value={"mode":mode,"status":"play","volume":20}):
                self.assertEqual(self.client.get(f"/api/devices/{a}/status").json()["source"]["id"],expected)
        for response in ["{}",'{"plm_support":"bad mask"}','{"plm_support":"0x0"}']:
            with patch("main.http",return_value=response):
                r=self.client.get(f"/api/devices/{a}/sources").json()
                self.assertEqual({x["id"] for x in r["sources"]},{"wifi","radio","airplay","spotify"})
                self.assertEqual(self.client.post(f"/api/devices/{a}/source",json={"source":"bluetooth"}).status_code,400)
        with patch("main.http",side_effect=OSError):
            self.assertFalse(self.client.get(f"/api/devices/{a}/sources").json()["inputs_detected"])

    def test_preset_write_verifies_device_and_preserves_other_slots(self):
        did=self.register("192.168.1.20","Kitchen","one")
        other=self.register("192.168.1.21","Study","two")
        url="https://radio.example/live"
        old={1:{"slot":1,"name":"Old","url":"https://old.example/live","logo":None,"source":"CustomStream"},
             2:{"slot":2,"name":"Spotify","url":None,"logo":None,"source":"Spotify"}}
        updated={**old,1:{**old[1],"name":"New","url":url}}
        main.cache_presets(did,old)
        main.cache_presets(other,old)
        with patch("main.read_presets",side_effect=[old,old,updated]),patch("main.http",return_value="OK") as h,patch("main.playing_requested_stream",return_value=True),patch("main.save_current_preset") as save,patch("main.time.sleep"):
            r=self.client.put(f"/api/devices/{did}/preset/1",json={"name":"New","url":url})
            self.assertEqual(r.status_code,200,r.text);self.assertTrue(r.json()["verified"])
            h.assert_called_once_with("192.168.1.20","setPlayerCmd:play:"+url)
            self.assertEqual(save.call_args.args[0]["ip"],"192.168.1.20");self.assertEqual(save.call_args.args[1],1)
        self.assertEqual(main.cached_presets(did),updated)
        self.assertEqual(main.cached_presets(other),old)

    def test_preset_write_rejects_stale_unverified_and_invalid_slot(self):
        did=self.register("192.168.1.20","Kitchen","one")
        url="https://radio.example/live"
        old={1:{"slot":1,"name":"Old","url":"https://old.example/live","logo":None,"source":None}}
        path=f"/api/devices/{did}/preset/1";payload={"name":"New","url":url}
        with patch("main.read_presets",return_value=old),patch("main.http") as h,patch("main.save_current_preset") as save:
            self.assertEqual(self.client.put(path,json=payload).status_code,409);h.assert_not_called();save.assert_not_called()
        with patch("main.read_presets",return_value=old),patch("main.http",return_value="OK"),patch("main.playing_requested_stream",return_value=False),patch("main.start_upnp_stream"),patch("main.save_current_preset") as save,patch("main.time.sleep"):
            self.assertEqual(self.client.put(path,json=payload).status_code,502);save.assert_not_called()
        with patch("main.read_presets",return_value=old),patch("main.http",return_value="OK"),patch("main.playing_requested_stream",return_value=True),patch("main.save_current_preset") as save,patch("main.time.sleep"):
            self.assertEqual(self.client.put(path,json=payload).status_code,502);save.assert_called_once()
        self.assertEqual(main.cached_presets(did),old)
        self.assertEqual(self.client.put(f"/api/devices/{did}/preset/11",json=payload).status_code,400)

    def test_preset_playback_verification_firmware_variants(self):
        d={"ip":"192.168.1.20","port":49152}
        url="https://radio.example/live"
        def av(action, **kwargs):
            return {"GetTransportInfo":{"CurrentTransportState":"PLAYING"},
                    "GetMediaInfo":{"CurrentURI":""},
                    "GetPositionInfo":{"TrackURI":url.encode().hex()}}[action]
        with patch("main.status_data",return_value={"status":"play","mode":"020","uri":"https://radio.example/cover.png"}),patch("main.soap",side_effect=lambda d,s,a,**kw:av(a,**kw)):
            self.assertTrue(main.playing_requested_stream(d,url))
            self.assertFalse(main.playing_requested_stream(d,"https://different.example/live"))
        with patch("main.status_data",return_value={"status":"playing","mode":"002","uri":url}),patch("main.soap") as soap:
            self.assertTrue(main.playing_requested_stream(d,url));soap.assert_not_called()
        with patch("main.status_data",return_value={"status":"play","mode":"40","uri":url}),patch("main.soap") as soap:
            self.assertFalse(main.playing_requested_stream(d,url));soap.assert_not_called()
        with patch("main.status_data",return_value={"status":"stop","mode":"20","uri":url}),patch("main.soap",return_value={"CurrentTransportState":"STOPPED"}):
            self.assertFalse(main.playing_requested_stream(d,url))

    def test_preset_falls_back_to_normal_upnp_and_waits_for_readback(self):
        did=self.register("192.168.1.20","Kitchen","one")
        url="https://radio.example/live"
        old={7:{"slot":7,"name":"Old","url":"https://old.example/live","logo":None,"source":None},
             8:{"slot":8,"name":"Other","url":None,"logo":None,"source":"Spotify"}}
        updated={**old,7:{**old[7],"name":"New","url":url}}
        main.cache_presets(did,old)
        with patch("main.read_presets",side_effect=[old,old,old,OSError("busy"),updated]),patch("main.http",return_value="OK"),patch("main.playing_requested_stream",side_effect=[False]*8+[True]),patch("main.soap",return_value={}) as soap,patch("main.save_current_preset") as save,patch("main.time.sleep"):
            r=self.client.put(f"/api/devices/{did}/preset/7",json={"name":"New","url":url})
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual([x.args[2] for x in soap.call_args_list],["SetAVTransportURI","Play"])
            self.assertEqual(soap.call_args_list[0].kwargs["CurrentURI"],url)
            self.assertEqual(save.call_args.args[1],7)
        self.assertEqual(main.cached_presets(did),updated)

    def test_preset_empty_slot_is_written_and_verified(self):
        did=self.register("192.168.1.20","Kitchen","one")
        url="https://radio.example/live"
        updated={7:{"slot":7,"name":"New","url":url,"logo":None,"source":None}}
        with patch("main.read_presets",side_effect=[{},{},updated]),patch("main.http",return_value="OK"),patch("main.playing_requested_stream",return_value=True),patch("main.save_current_preset") as save,patch("main.time.sleep"):
            r=self.client.put(f"/api/devices/{did}/preset/7",json={"name":"New","url":url})
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(save.call_args.args[1],7)

    def test_preset_readback_accepts_namespaced_uppercase_and_hex_url(self):
        url="https://radio.example/live"
        xml=f'<KeyList xmlns="urn:test"><Key7><Name>Radio</Name><URL>{url.encode().hex()}</URL><PicUrl>https://radio.example/logo.png</PicUrl><Source>CustomStream</Source></Key7></KeyList>'
        with patch("main.soap",return_value={"QueueContext":xml}):
            self.assertEqual(main.read_presets({"ip":"192.168.1.20"})[7]["url"],url)

    def test_arylic_power_removed(self):
        did=self.register("192.168.1.20","Kitchen","one")
        with patch("main.socket.create_connection") as connect:
            self.assertEqual(self.client.post(f"/api/devices/{did}/power",json={"action":"off"}).status_code,404)
            connect.assert_not_called()
        html=self.client.get("/").text
        self.assertNotIn('id="playerOn"',html)
        self.assertNotIn('id="playerOff"',html)
        self.assertIn('id="pioneerPower"',html)

    def test_preset_failed_write_reports_native_reply_and_unchanged_slot(self):
        did=self.register("192.168.1.20","Kitchen","one")
        old={7:{"slot":7,"name":"Old","url":"https://old.example/live","logo":None,"source":None}}
        main.cache_presets(did,old)
        with patch("main.read_presets",return_value=old),patch("main.start_preset_stream"),patch("main.save_current_preset",return_value="AXX+PRE+FF7"),patch("main.time.sleep"):
            r=self.client.put(f"/api/devices/{did}/preset/7",json={"name":"New","url":"https://radio.example/live"})
        self.assertEqual(r.status_code,502)
        self.assertIn("AXX+PRE+FF7",r.json()["detail"])
        self.assertIn("Speicherplatz unverändert",r.json()["detail"])
        self.assertEqual(main.cached_presets(did),old)

    def test_pioneer_config_and_confirmed_power(self):
        self.assertEqual(self.client.get("/api/pioneer/status").json(),{"configured":False,"power":"unknown"})
        self.assertEqual(self.client.put("/api/pioneer/config",json={"ip":"8.8.8.8"}).status_code,400)
        r=self.client.put("/api/pioneer/config",json={"ip":"192.168.1.30"})
        self.assertEqual(r.json(),{"ip":"192.168.1.30","port":8102})
        with patch("main.pioneer_exchange",side_effect=[None,"on"]) as exchange,patch("main.time.sleep"):
            r=self.client.post("/api/pioneer/power",json={"action":"on"})
            self.assertEqual(r.json(),{"verified":True,"power":"on"})
            self.assertEqual([x.args[1] for x in exchange.call_args_list],["PO","?P"])
        with patch("main.pioneer_exchange",return_value="on"),patch("main.time.sleep"):
            self.assertEqual(self.client.post("/api/pioneer/power",json={"action":"off"}).status_code,502)
        with patch("main.pioneer_exchange",side_effect=OSError):
            self.assertEqual(self.client.get("/api/pioneer/status").json()["power"],"unknown")

    def test_pioneer_configuration_migration_name_and_removal(self):
        # Pre-beta.11 configuration has only an IP and port.
        with main.db() as c:
            c.execute("INSERT INTO settings(key,value) VALUES (?,?)", ("pioneer_receiver", json.dumps({"ip":"192.168.1.30","port":8102})))
        self.assertEqual(self.client.get("/api/pioneer/config").json(), {"ip":"192.168.1.30","port":8102})
        body={"ip":"192.168.1.30","port":8102,"name":"Wohnzimmer"}
        self.assertEqual(self.client.put("/api/pioneer/config",json=body).json(),body)
        self.assertEqual(self.client.put("/api/pioneer/config",json={"ip":"192.168.1.31"}).json()["name"],"Wohnzimmer")
        self.assertEqual(self.client.request("DELETE","/api/pioneer/config",json={}).json(),{"ok":True})
        self.assertIsNone(self.client.get("/api/pioneer/config").json())
        self.assertEqual(self.client.get("/api/pioneer/status").json(),{"configured":False,"power":"unknown"})

    def test_pioneer_distinguishes_unreachable_from_unconfirmed(self):
        self.client.put("/api/pioneer/config",json={"ip":"192.168.1.30"})
        with patch("main.socket.create_connection",side_effect=OSError(113,"No route to host")),patch("main.time.sleep"):
            r=self.client.get("/api/pioneer/status").json()
            self.assertEqual(r,{"configured":True,"power":"unknown","connection":"unreachable"})
            r=self.client.post("/api/pioneer/power",json={"action":"on"})
            self.assertEqual(r.status_code,502)
            self.assertIn("per TCP nicht erreichbar",r.json()["detail"])
        with patch("main.pioneer_exchange",return_value=None):
            r=self.client.get("/api/pioneer/status").json()
            self.assertEqual(r["connection"],"no_response")
            self.assertEqual(r["power"],"unknown")

    def test_pioneer_status_and_controls(self):
        self.client.put("/api/pioneer/config",json={"ip":"192.168.1.30"})
        replies={"?P":"0","?V":"091","?M":"1","?F":"25","?S":"0006","?TO":"1","?BA":"04","?TR":"09"}
        def response(d,cmd,pattern,timeout=3):
            return replies.get(cmd)
        with patch("main.pioneer_value",side_effect=response):
            r=self.client.get("/api/pioneer/status").json()
            self.assertEqual((r["power"],r["volume"],r["muted"],r["input"],r["mode"],r["tone"],r["bass"],r["treble"]),("on",91,False,"25","0006",True,2,-3))
        cases=[("volume",90,"090VL","?V","090"),("muted",True,"MO","?M","0"),
               ("input","19","19FN","?F","19"),("mode","0007","0007SR","?S","0007"),
               ("tone",False,"0TO","?TO","0"),("bass",3,"03BA","?BA","03"),
               ("treble",-2,"08TR","?TR","08")]
        for field,value,command,query,raw in cases:
            with self.subTest(field=field):
                values={"?P":"0","?TO":"1",query:raw}
                with patch("main.pioneer_value",side_effect=lambda d,c,p,timeout=3:values.get(c)) as wire:
                    r=self.client.post("/api/pioneer/control",json={"action":field,"value":value})
                    self.assertEqual(r.json(),{"verified":True,field:value},r.text)
                    self.assertEqual([x.args[1] for x in wire.call_args_list][-2:],[command,query])
        with patch("main.pioneer_value",return_value="1") as wire:
            r=self.client.get("/api/pioneer/status")
            self.assertEqual(r.json(),{"configured":True,"power":"off","connection":"reachable"})
            self.assertEqual(wire.call_count,1)
            r=self.client.post("/api/pioneer/control",json={"action":"volume","value":90})
            self.assertEqual(r.status_code,409)
            self.assertEqual([x.args[1] for x in wire.call_args_list],["?P","?P"])
        with patch("main.pioneer_value",side_effect=lambda d,c,p,timeout=3:{"?P":"0","?V":"170"}.get(c)) as wire:
            self.assertEqual(self.client.post("/api/pioneer/control",json={"action":"volume","value":171}).status_code,400)
            self.assertNotIn("171VL",[x.args[1] for x in wire.call_args_list])
            self.assertEqual(self.client.post("/api/pioneer/control",json={"action":"volume","value":90}).status_code,502)
        with patch("main.pioneer_value") as wire:
            for field,value in (("volume",186),("input","19FN"),("mode","9999"),("bass",7),("muted",1)):
                self.assertEqual(self.client.post("/api/pioneer/control",json={"action":field,"value":value}).status_code,400)
            wire.assert_not_called()

    def test_pioneer_optional_properties_and_reply_parsing(self):
        self.client.put("/api/pioneer/config",json={"ip":"192.168.1.30"})
        with patch("main.pioneer_value",side_effect=lambda d,c,p,timeout=3:{"?P":"0","?V":"085"}.get(c)):
            r=self.client.get("/api/pioneer/status").json()
            self.assertEqual(r["volume"],85)
            self.assertIsNone(r["tone"])
        class Sock:
            def __init__(self):self.parts=iter([b"PWR0\r\nVO",b"L085\r\n"])
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def close(self):pass
            def sendall(self,payload):self.payload=payload
            def settimeout(self,t):pass
            def recv(self,n):return next(self.parts,b"")
        sock=Sock()
        with patch("main.socket.create_connection",return_value=sock):
            self.assertEqual(main.pioneer_read({"ip":"192.168.1.30","port":8102},"volume"),85)
            self.assertEqual(sock.payload,b"?V\r")

    def test_pioneer_status_reuses_one_connection_and_ignores_noise(self):
        self.client.put("/api/pioneer/config",json={"ip":"192.168.1.30"})
        class Sock:
            def __init__(self):self.sent=[];self.parts=[];self.closed=False
            def close(self):self.closed=True
            def settimeout(self,t):pass
            def sendall(self,payload):
                self.sent.append(payload)
                replies={b"?P":b"PWR0",b"?V":b"VOL082",b"?M":b"MUT1",
                         b"?F":b"FN05",b"?S":b"SR0006",b"?TO":b"TO1",b"?BA":b"BA06",b"?TR":b"TR06"}
                raw=replies[payload.strip()]
                self.parts=[b"E02\r\n"+raw[:2],raw[2:]+b"\r\n"]
            def recv(self,n):return self.parts.pop(0) if self.parts else b""
        sock=Sock()
        with patch("main.socket.create_connection",return_value=sock) as connect,patch("main.time.sleep"):
            r=self.client.get("/api/pioneer/status")
        self.assertEqual(r.json()["volume"],82)
        self.assertEqual(r.json()["input"],"05")
        self.assertEqual(r.json()["bass"],0)
        self.assertEqual(sock.sent,[b"?P\r",b"?V\r",b"?M\r",b"?F\r",b"?S\r",b"?TO\r",b"?BA\r",b"?TR\r"])
        connect.assert_called_once()
        self.assertTrue(sock.closed)

    def test_pioneer_retries_explicit_power_on_after_unanswered_standby(self):
        self.client.put("/api/pioneer/config",json={"ip":"192.168.1.30"})
        with patch("main.pioneer_exchange",side_effect=[OSError(),None,None,"on"]) as exchange,patch("main.time.sleep"):
            r=self.client.post("/api/pioneer/power",json={"action":"on"})
        self.assertEqual(r.json(),{"verified":True,"power":"on"})
        self.assertEqual([x.args[1] for x in exchange.call_args_list],["PO","?P","?P","PO"])

    def test_pioneer_wire_command_and_fragmented_confirmation(self):
        class Socket:
            parts=iter([b"R\r\nP",b"WR0\r\n"])
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def close(self):pass
            def sendall(self,payload):self.payload=payload
            def settimeout(self,t):pass
            def recv(self,n):return next(self.parts,b"")
        sock=Socket()
        with patch("main.socket.create_connection",return_value=sock) as connect:
            self.assertEqual(main.pioneer_exchange({"ip":"192.168.1.30","port":8102},"PO"),"on")
            self.assertEqual(sock.payload,b"PO\r")
            connect.assert_called_once_with(("192.168.1.30",8102),timeout=5)

    def test_preset_command_framing(self):
        class Sock:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def sendall(self,payload):self.payload=payload
            def settimeout(self,t):pass
            def recv(self,n):return b""
        sock=Sock()
        with patch("main.socket.create_connection",return_value=sock) as connect:
            main.save_current_preset({"ip":"192.168.1.20"},10)
        connect.assert_called_once_with(("192.168.1.20",8899),timeout=3)
        self.assertEqual(sock.payload,main.eq_packet("MCU+PRE+010"))

    def test_preset_native_reply_fragmented(self):
        class Sock:
            chunks=iter([b"noiseAXX+PRE+",b"FF7",b""])
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def sendall(self,payload):pass
            def settimeout(self,t):pass
            def recv(self,n):return next(self.chunks)
        with patch("main.socket.create_connection",return_value=Sock()):
            self.assertEqual(main.save_current_preset({"ip":"192.168.1.20"},7),"AXX+PRE+FF7")

    def test_dashboard_dialog_placement(self):
        class LayoutParser(HTMLParser):
            void={"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}
            def __init__(self):
                super().__init__();self.stack=[];self.ids={}
            def handle_starttag(self,tag,attributes):
                attrs=dict(attributes)
                if attrs.get("id"):
                    self.ids.setdefault(attrs["id"],[]).append((tag,attrs,tuple(self.stack)))
                if tag not in self.void:self.stack.append((tag,attrs))
            def handle_endtag(self,tag):
                for i in range(len(self.stack)-1,-1,-1):
                    if self.stack[i][0]==tag:
                        del self.stack[i:];break
        html=self.client.get("/").text
        layout=LayoutParser();layout.feed(html)
        self.assertTrue(all(len(v)==1 for v in layout.ids.values()))
        def inside(element,ancestor):
            return any(attrs.get("id")==ancestor for _,attrs in layout.ids[element][0][2])
        self.assertIn("nowArt",layout.ids)
        self.assertIn("playbackWave",layout.ids)
        self.assertTrue(inside("bass","eqDialog"))
        self.assertTrue(inside("treble","eqDialog"))
        self.assertTrue(inside("radioSearch","radioDialog"))
        self.assertTrue(inside("radioResults","radioDialog"))
        for element,dialog in (("openEq","eqDialog"),("openRadio","radioDialog"),("openSources","sourcesDialog")):
            self.assertEqual(layout.ids[element][0][1].get("aria-controls"),dialog)
            self.assertFalse(inside(element,dialog))
        self.assertTrue(inside("sourceOptions","sourcesDialog"))
        self.assertTrue(inside("presetSave","presetDialog"))
        self.assertTrue(inside("presetFavorite","presetDialog"))
        self.assertTrue(inside("favoriteMenuEdit","favoriteMenu"))
        self.assertTrue(inside("favoriteMenuDelete","favoriteMenu"))
        self.assertIn("secondary-column",[attrs.get("class") for _,attrs in layout.ids["favorites"][0][2]])
        self.assertTrue(inside("stream","radioDialog"))
        self.assertTrue(inside("url","radioDialog"))
        for field in ("infoName","infoModel","infoIp","infoPort","infoStatus"):
            self.assertTrue(inside(field,"devicesDialog"))
        self.assertNotIn("manage2",layout.ids)
        self.assertNotIn("playerPage",layout.ids)
        self.assertNotIn("pioneerPage",layout.ids)
        self.assertNotIn("Audio Dashboard",html)
        self.assertTrue(inside("pioneerForm","devicesDialog"))
        self.assertTrue(inside("pioneerName","devicesDialog"))
        self.assertTrue(inside("stations","devicePresets"))
        self.assertTrue(inside("import","devicePresets"))
        self.assertNotIn("open",layout.ids["devicePresets"][0][1])
        self.assertEqual(layout.ids["volumeDown"][0][1]["data-volume-step"],"-2")
        self.assertEqual(layout.ids["volumeUp"][0][1]["data-volume-step"],"2")
        self.assertIn("primary-column",[attrs.get("class") for _,attrs in layout.ids["volume"][0][2]])

    def test_health_assets(self):
        self.assertEqual(self.client.get("/health").json()["version"],main.VERSION)
        for path in ("/","/static/bac-logo.webp","/static/bac-icon.png","/static/dashboard.js","/static/style.css"):
            self.assertEqual(self.client.get(path).status_code,200)

    def test_brand_assets(self):
        webp = self.client.get("/static/bac-logo.webp")
        png = self.client.get("/static/bac-icon.png")
        self.assertEqual(webp.headers["content-type"], "image/webp")
        self.assertEqual(webp.content[8:12], b"WEBP")
        self.assertEqual(png.headers["content-type"], "image/png")
        self.assertEqual(png.content[:8], b"\x89PNG\r\n\x1a\n")
        with patch.dict(os.environ, {"BAC_ENV": "prod"}):
            page = self.client.get("/").text
        self.assertEqual(page.count(f"/static/bac-logo.webp?v={main.VERSION}"), 4)
        self.assertIn(f"/static/bac-icon.png?v={main.VERSION}", page)
        self.assertIn("const defaultArtwork=$('nowArt').getAttribute('src');", self.client.get("/static/dashboard.js").text)

    def test_sandbox_theme_and_assets(self):
        for mode in ("dev", "prod", "", "unexpected"):
            with self.subTest(mode=mode), patch.dict(os.environ, {"BAC_ENV": mode}):
                response = self.client.get("/")
                self.assertEqual(response.status_code, 200)
                page = response.text
                self.assertEqual(response.headers["cache-control"], "no-store")
                if mode == "dev":
                    self.assertIn('data-environment="dev"', page)
                    self.assertIn('<span class="sandbox-label">SANDBOX</span>', page)
                    self.assertIn('<title>BAC Audio Control – SANDBOX</title>', page)
                    self.assertEqual(page.count(f"/static/bac-logo-dev.webp?v={main.VERSION}"), 4)
                    self.assertIn(f"/static/bac-icon-dev.png?v={main.VERSION}", page)
                    self.assertNotIn("/static/bac-logo.webp", page)
                else:
                    self.assertIn('data-environment="prod"', page)
                    self.assertNotIn('class="sandbox-label"', page)
                    self.assertEqual(page.count(f"/static/bac-logo.webp?v={main.VERSION}"), 4)
                    self.assertNotIn("/static/bac-logo-dev.webp", page)
        for path, mime, signature in (("bac-logo-dev.webp", "image/webp", b"RIFF"),
                                      ("bac-icon-dev.png", "image/png", b"\x89PNG")):
            asset = self.client.get("/static/" + path)
            self.assertEqual(asset.status_code, 200)
            self.assertEqual(asset.headers["content-type"], mime)
            self.assertTrue(asset.content.startswith(signature))
        css = self.client.get("/static/style.css").text
        self.assertIn(':root[data-environment="dev"]', css)
        self.assertIn("--accent:#ff9a42", css)

if __name__=="__main__":unittest.main()
