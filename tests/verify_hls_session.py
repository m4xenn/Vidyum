"""Offline end-to-end check for one-use, clear VOD playlists."""
import functools, http.server, json, shutil, subprocess, sys, tempfile, threading
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from yt_dlp import YoutubeDL
from services.hls_metadata import extract_hls
from services.webview_frames import NativeFrames


def main():
    with tempfile.TemporaryDirectory(dir=ROOT/'build') as folder:
        base=Path(folder)
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=640x360:r=30',
            '-f','lavfi','-i','sine=frequency=440','-t','6','-c:v','libx264','-preset','ultrafast',
            '-g','30','-c:a','aac','-hls_time','1','-hls_playlist_type','vod',str(base/'index.m3u8')],check=True)
        requests=[]
        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                requests.append(self.path)
                super().do_GET()
        server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=folder))
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            url=f'http://127.0.0.1:{server.server_port}/once.txt'
            probe=NativeFrames(None)
            probe.observe_response({'type':'XHR','response':{'url':url,'status':200,'mimeType':'application/vnd.apple.mpegurl'}})
            probe.observe_response_body(url,json.dumps({'body':(base/'index.m3u8').read_text()}))
            output=base/'result.mp4'
            options=dict(quiet=True,noprogress=True,no_warnings=True,fragment_retries=0,skip_unavailable_fragments=False,outtmpl=str(output))
            with patch('services.media_discovery.public_url',return_value=True),YoutubeDL(options) as ydl:
                info=extract_hls(ydl,url,'test','Fixture',snapshot=probe.hls_snapshot(url))
                ydl.process_ie_result(info,download=True)
            assert '/once.txt' not in requests and len(set(requests))==6,requests
            subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(output),'-map','0:v:0','-map','0:a:0','-f','null','-'],check=True)
            print('PASS six segments, no repeat manifest, full audio and video decode')
            requests.clear()
            snapshot={url:b'''#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="English",LANGUAGE="en",URI="absent.txt"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="Turkish",LANGUAGE="tr",URI="audio.txt"
#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1280x720,AUDIO="a"
video.txt
'''}
            for kind in ('audio','video'):
                path=base/(kind+'.m3u8')
                subprocess.run(['ffmpeg','-v','error','-i',str(output),'-map','0:'+kind[0]+':0','-c','copy',
                                '-hls_time','1','-hls_playlist_type','vod',str(path)],check=True)
                snapshot[url.replace('once',kind)]=path.read_bytes()
            merged=base/'merged.mp4'
            options.update(outtmpl=str(merged),ffmpeg_location=str(Path(shutil.which('ffprobe')).parent),
                           format='bestvideo[height=360]+bestaudio',merge_output_format='mp4')
            with patch('services.media_discovery.public_url',return_value=True),YoutubeDL(options) as ydl:
                info=extract_hls(ydl,url,'separate','Separate tracks',snapshot=snapshot)
                assert len(info['formats'])==2
                assert any(f.get('height')==360 and f.get('acodec')=='none' for f in info['formats'])
                ydl.process_ie_result(info,download=True)
            assert [p for p in requests if p.endswith('.txt')]==['/absent.txt'],requests
            subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(merged),'-map','0:v:0','-map','0:a:0','-f','null','-'],check=True)
            print('PASS 404 alternate audio, corrected height, merged audio and video')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(3)


if __name__=='__main__':
    main()
