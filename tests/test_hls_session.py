"""No network access. Only verified session-local VOD playlists may be reused."""
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from yt_dlp import YoutubeDL
from yt_dlp.networking import Response
from yt_dlp.networking.exceptions import HTTPError
from services.hls_metadata import extract_hls,ProtectedMediaError
from services.webview_frames import NativeFrames
from services.site_browser import SiteBrowser

BASE='https://cdn.example/'
MASTER=BASE+'index.txt'
AUDIO=BASE+'tr.txt'
VIDEO=BASE+'v.txt'
VOD=b'#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXTINF:6,\nx.ts\n#EXT-X-ENDLIST\n'
BODY=b"""#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="English",LANGUAGE="en",URI="en.txt"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="Turkish",LANGUAGE="tr",URI="tr.txt"
#EXT-X-STREAM-INF:BANDWIDTH=4000000,RESOLUTION=1920x1080,AUDIO="a"
v.txt
"""

class SessionTests(unittest.TestCase):
    def setUp(self):
        self.probe=NativeFrames(None)
        self.addCleanup(self.probe.close)
        self.guard=patch('services.media_discovery.public_url',return_value=True)
        self.guard.start()
        self.addCleanup(self.guard.stop)

    def add(self,url,body,doc='player',status=200):
        self.probe.request_documents[('',url)]=doc
        self.probe.observe_response({'requestId':url,'type':'XHR','response':
            {'url':url,'status':status,'mimeType':'application/vnd.apple.mpegurl'}})
        self.probe.observe_response_body(url,json.dumps({'body':body.decode()}))

    def test_only_linked_same_document_and_exact_url(self):
        self.add(MASTER,BODY)
        self.add(AUDIO,VOD)
        self.add(VIDEO,VOD,'other')
        self.add(BASE+'other.txt',VOD)
        self.assertEqual(self.probe.hls_snapshot(MASTER),{MASTER:BODY,AUDIO:VOD})
        self.assertFalse(self.probe.hls_snapshot(MASTER+'?new'))
        self.assertNotIn('EXTM3U',str(self.probe.network_candidates()))
        self.probe.close()
        self.assertFalse(self.probe.hls_snapshot(MASTER))

    def test_refuse_live_encrypted_and_invalid(self):
        for body in (VOD.split(b'#EXT-X-ENDLIST')[0],VOD.replace(b'#EXTINF',b'#EXT-X-KEY:METHOD=AES-128\n#EXTINF'),
                     VOD.replace(b'#EXTINF',b'#EXT-X-KEY:METHOD=SAMPLE-AES\n#EXTINF'),b'<html>'):
            self.add(VIDEO,body)
            self.assertFalse(self.probe.hls_snapshot(VIDEO))
        self.add(VIDEO,VOD,status=206)
        self.assertFalse(self.probe.hls_snapshot(VIDEO))

    def test_no_stale_playlist_after_error_or_live_rendition(self):
        self.add(MASTER,BODY)
        self.add(VIDEO,VOD.split(b'#EXT-X-ENDLIST')[0])
        self.assertFalse(self.probe.hls_snapshot(MASTER))
        self.add(VIDEO,VOD)
        self.assertIn(VIDEO,self.probe.hls_snapshot(MASTER))
        self.probe.observe_response({'type':'XHR','response':{'url':VIDEO,'status':404}})
        self.assertFalse(self.probe.hls_snapshot(MASTER))

    def test_handoff_bound_to_operation(self):
        self.add(VIDEO,VOD)
        browser=SiteBrowser()
        owner=object()
        browser.handoffs['one']=dict(operation=owner,closed=False,frame_probe=self.probe)
        with patch('services.source_operation.current_operation',return_value=object()):
            self.assertFalse(browser.hls_snapshot('one',VIDEO))
        with patch('services.source_operation.current_operation',return_value=owner):
            self.assertEqual(browser.hls_snapshot('one',VIDEO),{VIDEO:VOD})
            self.assertFalse(browser.hls_snapshot('two',VIDEO))

    def test_optional_audio_404_only_with_valid_sibling(self):
        for status,body,ok in [(404,BODY,True),(403,BODY,False),(404,BODY.replace(b'ID="a"',b'ID="b"',1),False)]:
            with YoutubeDL({'quiet':True}) as ydl:
                error=HTTPError(Response(io.BytesIO(),BASE+'en.txt',{},status=status))
                with patch.object(ydl,'urlopen',side_effect=error) as request:
                    snapshot={MASTER:body,VIDEO:VOD,AUDIO:VOD}
                    if ok:
                        info=extract_hls(ydl,MASTER,'id','Test',snapshot=snapshot)
                        self.assertEqual(info['duration'],6)
                        self.assertEqual({f['url'] for f in info['formats']},{VIDEO,AUDIO})
                        self.assertTrue(all(f['hls_media_playlist_data']==VOD.decode() for f in info['formats']))
                    else:
                        with self.assertRaises(HTTPError):extract_hls(ydl,MASTER,'id','Test',snapshot=snapshot)
                    self.assertEqual(request.call_count,1)
                    self.assertEqual(request.call_args.args[0].url,BASE+'en.txt')

    def test_queue_reads_vod_and_late_protection_past_first_budget_chunk(self):
        from core.bandwidth import attach_budget,BandwidthBudget
        master=b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000000\nv.txt\n'
        prefix=b'#EXTM3U\n#EXT-X-TARGETDURATION:5\n'+b'#EXTINF:5,\nsegment.ts\n'*5000
        for extra in (b'',b'#EXT-X-KEY:METHOD=SAMPLE-AES,URI="skd://protected"\n'):
            child=prefix+extra+b'#EXT-X-ENDLIST\n'
            def respond(req):
                self.assertIn(req.url,(MASTER,VIDEO))
                return Response(io.BytesIO(master if req.url==MASTER else child),req.url,{})
            counts=[]
            with YoutubeDL({'quiet':True}) as ydl, patch.object(ydl,'urlopen',side_effect=respond):
                attach_budget(ydl,BandwidthBudget(),lambda:False,counts.append)
                if extra:
                    with self.assertRaises(ProtectedMediaError):
                        extract_hls(ydl,MASTER,'id','Test')
                else:
                    info=extract_hls(ydl,MASTER,'id','Test')
                    self.assertFalse(info['is_live'])
                    self.assertEqual(info['duration'],25000)
                self.assertEqual(sum(counts),len(master)+len(child))

    def test_snapshot_still_runs_protection_checks(self):
        protected=b'#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI="skd://protected"'
        with YoutubeDL({'quiet':True}) as ydl, patch.object(ydl,'urlopen') as request:
            with self.assertRaises(ProtectedMediaError):
                extract_hls(ydl,MASTER,'id','Test',snapshot={MASTER:protected})
            request.assert_not_called()
