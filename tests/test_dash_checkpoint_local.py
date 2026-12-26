"""Exercise real DASH partials and identity checks against an offline fixture."""
from copy import deepcopy
import io
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from services.source_recovery import source_checkpoint, can_resume_embedded
from core.fragment_policy import attach_fragment_cleanup
from services.media_quality import verify_quality
from services.output_validation import validate_output
from yt_dlp import YoutubeDL
from yt_dlp.downloader.dash import DashSegmentsFD
from yt_dlp.utils import DownloadError


class DashCheckpointTests(unittest.TestCase):
    def test_cleanup_only_for_opted_in_file_transfers(self):
        from types import SimpleNamespace
        from yt_dlp.downloader.fragment import FragmentFD
        client=SimpleNamespace()
        attach_fragment_cleanup(client)
        method=FragmentFD.download_and_append_fragments
        attach_fragment_cleanup(client)
        self.assertIs(method,FragmentFD.download_and_append_fragments)
        class Interrupted:
            def __iter__(self):
                raise InterruptedError('interrupted')
        for enabled, live, name, closed in [(True,False,'a.part',True),
                                             (False,False,'a.part',False),
                                             (True,True,'a.part',False),
                                             (True,False,'-',False)]:
            fd=SimpleNamespace(ydl=client if enabled else SimpleNamespace(),
                               params={},decrypter=lambda _:None)
            with io.BytesIO() as stream:
                ctx=dict(live=live,tmpfilename=name,dest_stream=stream)
                with self.assertRaises(InterruptedError):
                    method(fd,ctx,Interrupted(),{})
                self.assertEqual(stream.closed,closed)

    def test_renewal_after_missing_segment_preserves_completed_bytes(self):
        tools = Path(os.environ['APPDATA'])/'YoutubePro/bin'
        if not (tools/'ffmpeg.exe').is_file():
            self.skipTest('Requires isolated FFmpeg pair')
        with tempfile.TemporaryDirectory(dir=ROOT/'build') as folder:
            base = Path(folder)
            subprocess.run([tools/'ffmpeg.exe','-v','error','-nostdin','-f','lavfi','-i',
                            'testsrc2=size=320x180:rate=30:duration=4','-an','-c:v','libx264',
                            '-preset','ultrafast','-g','30','-sc_threshold','0','-f','dash',
                            '-seg_duration','1','media.mpd'],cwd=base,check=True,timeout=30)
            files = sorted(base.glob('init*.m4s')) + sorted(base.glob('chunk*.m4s'))
            self.assertEqual(len(files),5)
            bodies = {'/'+f.name:f.read_bytes() for f in files}
            paths = list(bodies)
            received = []
            unavailable = threading.Event()
            unavailable.set()

            class Handler(http.server.BaseHTTPRequestHandler):
                def log_message(self,*args):
                    pass

                def do_GET(self):
                    received.append(self.path)
                    if unavailable.is_set() and self.path==paths[2]:
                        self.send_error(503)
                        return
                    body = bodies[self.path]
                    self.send_response(200)
                    self.send_header('Content-Length',str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
            worker=threading.Thread(target=server.serve_forever,daemon=True)
            worker.start()
            self.addCleanup(worker.join,5)
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            origin=f'http://127.0.0.1:{server.server_port}'
            manifest=origin+'/media.mpd?episode=1&sig='
            fragments=[dict(url=origin+paths[0])]+[dict(url=origin+p,duration=1) for p in paths[1:]]
            info=dict(id='demo',duration=4,extractor_key='EmbeddedMedia',url=manifest+'old',
                      ext='mp4',protocol='http_dash_segments',http_headers={},vcodec='avc1',
                      acodec='none',height=180,width=320,fps=30,fragments=fragments)
            checkpoint=json.loads(json.dumps(source_checkpoint(info)))
            self.assertNotIn('sig=',json.dumps(checkpoint))
            target=base/'result.mp4'
            partial=base/'result.mp4.part'
            params=dict(quiet=True,noprogress=True,concurrent_fragment_downloads=1,
                        skip_unavailable_fragments=False,fragment_retries=5,retries=3,logger=Mock(),
                        retry_sleep_functions={'fragment':lambda _:0})
            with YoutubeDL(params) as ydl, self.assertRaises(DownloadError):
                attach_fragment_cleanup(ydl)
                DashSegmentsFD(ydl,params).download(str(target),deepcopy(info))
            self.assertFalse(target.exists())
            prefix=b''.join(bodies[k] for k in paths[:2])
            self.assertEqual(partial.read_bytes(),prefix)
            self.assertEqual(received,paths[:2]+[paths[2]]*4)
            renewed=dict(info,url=manifest+'new')
            for index,change in [(0,dict(url=origin+'/other-init')),(1,dict(duration=2)),
                                 (2,dict(url=origin+'/different'))]:
                altered=deepcopy(renewed)
                altered['fragments'][index].update(change)
                self.assertFalse(can_resume_embedded(checkpoint,altered))
            self.assertFalse(can_resume_embedded(checkpoint,dict(renewed,fragments=[])))
            self.assertFalse(can_resume_embedded(checkpoint,dict(renewed,language='en')))
            self.assertEqual(partial.read_bytes(),prefix)
            self.assertTrue(can_resume_embedded(checkpoint,renewed))
            unavailable.clear()
            received.clear()
            with YoutubeDL(params) as ydl:
                attach_fragment_cleanup(ydl)
                self.assertTrue(DashSegmentsFD(ydl,params).download(str(target),renewed)[0])
            self.assertEqual(received,paths[2:])
            self.assertEqual(target.read_bytes(),b''.join(bodies.values()))
            validate_output(target,tools,True,4,expect_audio=False)
            quality=verify_quality(target,tools,info,dict(format='video',quality='max'))
            self.assertEqual(quality['actual']['height'],180)
            print('DASH resumed',len(prefix),'of',target.stat().st_size,'bytes, 3 remaining segments')
