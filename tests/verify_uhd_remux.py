"""Offline UHD acceptance with a real yt-dlp merger and per-packet comparisons."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from core.format_resolver import get_ydl_opts
from services.media_process import install_yt_dlp_guard
from services.media_quality import verify_quality
from services.output_validation import validate_output
from services.windows_sandbox import protect_workspace
from yt_dlp import YoutubeDL
from yt_dlp.postprocessor.ffmpeg import FFmpegMergerPP


def check(base, tools):
    protect_workspace(base)
    install_yt_dlp_guard()
    def generate(*args):
        subprocess.run([tools/'ffmpeg.exe','-v','error','-nostdin','-f','lavfi','-i',*args],
                       timeout=120,check=True)
    def packets(path,stream):
        result=subprocess.check_output([tools/'ffprobe.exe','-v','error','-select_streams',stream,
            '-show_packets','-show_data_hash','sha256','-show_entries','packet=data_hash',
            '-of','json',path],timeout=30)
        return [item['data_hash'] for item in json.loads(result)['packets']]
    audio=base/'tone.m4a'
    generate('sine=frequency=440:sample_rate=48000:duration=2','-c:a','aac',audio)
    sound=packets(audio,'a:0')
    assert len(sound)>90
    for codec,encoder,flags,hdr in [
        ('avc1','libx264',['-color_trc','bt709','-color_primaries','bt709','-colorspace','bt709'],False),
        ('hev1','libx265',['-pix_fmt','yuv420p10le','-color_trc','smpte2084','-colorspace','bt2020nc',
                           '-color_primaries','bt2020','-x265-params','pools=2:frame-threads=2:log-level=error:colorprim=9:transfer=16:colormatrix=9',
                           '-bsf:v','hevc_metadata=colour_primaries=9:transfer_characteristics=16:matrix_coefficients=9'],True)]:
        source=base/(codec+'.mp4')
        generate('testsrc2=size=3840x2160:rate=60:duration=2','-c:v',encoder,'-preset','ultrafast',
                 '-threads','2',*flags,source)
        frames=packets(source,'v:0')
        assert len(frames)==120
        video=dict(format_id='v',ext='mp4',vcodec=codec,acodec='none',width=3840,height=2160,
                   fps=60,dynamic_range='HDR10' if hdr else 'SDR',protocol='https')
        track=dict(format_id='a',ext='m4a',vcodec='none',acodec='aac',protocol='https')
        before=verify_quality(source,tools,video,dict(format='video',quality='max'))
        print('Source',codec,before['actual'],flush=True)
        for container in ('mp4','mkv'):
            target=base/(codec+'-joined.'+container)
            opts=get_ydl_opts('video','max',str(base),0,False,lambda _:None,str(tools),video_container=container)
            opts.update(quiet=True)
            with YoutubeDL(opts) as ydl:
                info=dict(filepath=str(target),ext=container,requested_formats=[video,track],
                          __files_to_merge=[str(source),str(audio)])
                FFmpegMergerPP(ydl).run(info)
            validate_output(target,tools,True,2,expect_audio=True)
            summary=verify_quality(target,tools,info,dict(format='video',quality='max',video_container=container))
            assert summary['actual']['fps']==60
            assert summary['actual']==before['actual']
            if hdr:
                assert summary['actual']['pix_fmt']=='yuv420p10le' and 'hdr' in summary['verified_fields']
            assert packets(target,'v:0')==frames
            assert packets(target,'a:0')==sound
            print('PASS',codec,container,'3840x2160/60',summary['actual']['pix_fmt'],
                  len(frames),'video and',len(sound),'audio packets identical',flush=True)


if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=ROOT/'build',prefix='uhd-') as tmp:
        check(Path(tmp),Path(sys.argv[1]).resolve())
