"""Run with a directory containing the audited FFmpeg pair. Uses only synthetic media."""
import sys,subprocess,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from services.media_quality import verify_quality, QualityMismatch
from services.source_quality import source_qualities
tools=Path(sys.argv[1]).resolve() if __name__=='__main__' and len(sys.argv)==2 else None
def run(*args):
    subprocess.run([tools/'ffmpeg.exe','-v','error','-nostdin',*args],check=True,timeout=30)
if __name__=='__main__':
    if not tools: raise SystemExit('Specify an isolated FFmpeg directory.')
    with tempfile.TemporaryDirectory() as d:
        d=Path(d)
        audio=d/'audio.m4a'
        run('-f','lavfi','-i','sine=frequency=440:duration=2','-c:a','aac','-metadata:s:a:0','language=tur',audio)
        for codec,encoder,color,fps,flags in [
            ('avc1','libx264','SDR',30,['-preset','ultrafast','-color_trc','bt709','-bsf:v','h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1']),
            ('av01','libaom-av1','HDR10',24,['-cpu-used','8','-pix_fmt','yuv420p10le','-color_trc','smpte2084','-color_primaries','bt2020','-colorspace','bt2020nc','-bsf:v','av1_metadata=color_primaries=9:transfer_characteristics=16:matrix_coefficients=9'])]:
            source=d/(codec+'.mp4')
            output=d/(codec+'-joined.mp4')
            run('-f','lavfi','-i',f'testsrc2=size=256x144:rate={fps}:duration=2','-c:v',encoder,'-threads','2',*flags,source)
            run('-i',source,'-i',audio,'-map','0:v','-map','1:a','-c','copy',output)
            video=dict(width=256,height=144,fps=fps,vcodec=codec,dynamic_range=color,acodec='none',filesize=source.stat().st_size)
            info=dict(formats=[video,dict(vcodec='none',acodec='aac',language='tr',filesize=audio.stat().st_size)])
            choice=source_qualities(info)[0]
            opts=dict(format='video',quality=choice['value'],audio_language='tr')
            subprocess.run([tools/'ffprobe.exe','-v','error','-show_entries','stream=codec_name,color_transfer,pix_fmt','-of','compact',output],check=True)
            actual=verify_quality(output,tools,video,opts)
            assert actual['actual']['color_transfer']==('bt709' if color=='SDR' else 'smpte2084')
            try: verify_quality(output,tools,video,dict(opts,audio_language='en'))
            except QualityMismatch: pass
            else: raise AssertionError('wrong language')
            def stream_hash(path):
                return subprocess.check_output([tools/'ffmpeg.exe','-v','error','-i',path,'-map','0:v','-c:v','copy','-f','hash','-'],timeout=20)
            assert stream_hash(output)==stream_hash(source)
            for key in ['width','height','fps','codec']+(['hdr'] if color=='HDR10' else []):
                assert key in actual['verified_fields']
            for wrong in [dict(video,height=720),dict(video,fps=60),dict(video,vcodec='vp9')]:
                try: verify_quality(output,tools,wrong,opts)
                except QualityMismatch: pass
                else: raise AssertionError(wrong)
            print('PASS',codec,fps,color,choice['total_bytes'],output.stat().st_size,round((output.stat().st_size/choice['total_bytes']-1)*100,3),'%')

    with tempfile.TemporaryDirectory() as d:
        for quality,w,h in [('1080p',1920,1080),('4k',3840,2160),('8k',7680,4320)]:
            source=Path(d)/f'{h}.mp4'
            output=Path(d)/f'{h}-copy.mp4'
            run('-f','lavfi','-i',f'color=c=blue:s={w}x{h}:r=24','-frames:v','3','-c:v','libx264','-threads','2','-preset','ultrafast',source)
            run('-i',source,'-c','copy',output)
            info=dict(width=w,height=h,fps=24,vcodec='avc1',acodec='none')
            result=verify_quality(output,tools,info,dict(format='video',quality=quality))
            assert stream_hash(output)==stream_hash(source)
            assert result['actual']['height']==h and result['actual']['width']==w
            print('PASS same stream',quality,result['actual'])

