"""Test destination loss using a disposable directory or an opt-in drive alias."""
import ctypes
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
from core.output_paths import organized_folder
from core.queue_manager import DownloadManager, Job
from services.download_store import DownloadStore
from services.job_lifecycle import file_signature
from services.media_gate import staging_directory, publish
from services.media_quality import verify_quality
from services.output_validation import validate_output
from services.publication_recovery import recover_saved_file

class TemporaryDestination:
    def __init__(self, folder):
        self.offline = folder
        self.root = folder.with_name('online')
        self.mapped = False

    def attach(self):
        self.offline.rename(self.root)
        self.mapped = True

    def detach(self):
        if self.mapped:
            self.root.rename(self.offline)
            self.mapped = False


class TemporaryDrive:
    """Map only an unused letter and only remove the exact mapping we created."""
    def __init__(self, folder):
        self.kernel = ctypes.WinDLL('kernel32',use_last_error=True)
        self.target = '\\??\\' + str(folder.resolve())
        self.name = next(chr(i)+':' for i in range(90,68,-1) if not self.query(chr(i)+':'))
        self.root = Path(self.name+'\\')
        self.mapped = False

    def query(self, name):
        buf = ctypes.create_unicode_buffer(32768)
        if self.kernel.QueryDosDeviceW(name,buf,len(buf)):
            return buf.value
        if ctypes.get_last_error()!=2:
            raise ctypes.WinError(ctypes.get_last_error())
        return None

    def attach(self):
        if self.query(self.name):
            raise RuntimeError('Drive letter in use')
        if not self.kernel.DefineDosDeviceW(1|8,self.name,self.target):
            raise ctypes.WinError(ctypes.get_last_error())
        self.mapped = True
        if self.query(self.name)!=self.target:
            raise RuntimeError('Unexpected drive mapping')

    def detach(self):
        if self.mapped:
            if not self.kernel.DefineDosDeviceW(1|2|4|8,self.name,self.target):
                raise ctypes.WinError(ctypes.get_last_error())
            self.mapped = False
            assert not self.query(self.name)


def exercise(base, drive, tools):
    drive.attach()
    store = DownloadStore(base/'queue.sqlite3')
    destination = Path(organized_folder(str(drive.root),'series',
                        dict(series='İstanbul Öyküleri',season_number=2,episode_number=3)))
    destination.mkdir(parents=True)
    options = dict(format='video',quality='max',embed_subs=True,audio_language='tr',subtitle_language='en')
    job = Job('https://media.example/fixture',options,str(destination),str(tools),
              status='converting',id=uuid.uuid4().hex)
    stage = staging_directory(destination,job.id)
    job.work_path = str(stage)
    old = destination/'Bölüm.en.srt'
    old.write_bytes(b'existing subtitle')
    sub = stage/'Bölüm.en.srt'
    sub.write_text('1\n00:00:00,000 --> 00:00:01,500\nFixture caption\n', encoding='utf-8')
    video = stage/'Bölüm.mp4'
    subprocess.run([tools/'ffmpeg.exe','-v','error','-nostdin','-f','lavfi','-i',
                    'testsrc2=s=640x360:r=30:duration=2','-f','lavfi','-i','sine=duration=2',
                    '-i',sub,'-map','0:v','-map','1:a','-map','2:s','-c:v','libx264',
                    '-preset','ultrafast','-c:a','aac','-c:s','mov_text',
                    '-metadata:s:a:0','language=tur','-metadata:s:s:0','language=eng',video],
                   check=True,timeout=30)
    original = video.read_bytes()
    job.source_signature = dict(width=640,height=360,fps=30,vcodec='avc1',acodec='aac',duration=2)
    job.total_bytes=len(original)
    validate_output(video,tools,True,2,expect_audio=True)
    verify_quality(video,tools,job.source_signature,options)
    partial = stage/'Bölüm.webm.part'
    partial.write_bytes(original[:4096])
    def checkpoint(source,target):
        job.publication_intent = dict(schema=1,source=source,target=target,source_signature=file_signature(source))
        store.commit_queue([vars(job)])
    def interrupt(source,target):
        checkpoint(source,target)
        drive.detach()
    try:
        publish(video,destination,stage,interrupt)
    except OSError:
        assert not drive.mapped
    else:
        raise AssertionError('Moved onto an absent volume')
    assert store.history()['total']==0 and not destination.exists()
    drive.attach()
    assert video.read_bytes()==original and partial.read_bytes()==original[:4096]
    assert not recover_saved_file(job,lambda:False)
    print('PASS unavailable folder before rename, intact source and partial, no false completion',flush=True)

    class Interrupted(Exception):
        pass
    def after_create(source,target):
        drive.detach()
        raise Interrupted
    try:
        publish(video,destination,stage,checkpoint,after_create)
    except Interrupted:
        pass
    assert store.history()['total']==0 and not drive.mapped
    drive.attach()
    manager = DownloadManager(store=store)
    try:
        with patch('core.queue_manager.show_notification'), \
             patch('core.queue_manager._download_single',side_effect=AssertionError('Network retry')) as network:
            manager.restore()
            restored, = manager.jobs
            assert restored.status=='paused' and restored.recovery_reason=='publication'
            manager.recover(job.url)
            manager.wait(30)
            assert restored.status=='finished', (restored.status,restored.error_code)
            network.assert_not_called()
            assert store.history()['total']==1
            target = Path(restored.output_path)
            assert target.name=='Bölüm (1).mp4' and target.read_bytes()==original
            assert old.read_bytes()==b'existing subtitle' and partial.read_bytes()==original[:4096]
            assert sub.is_file() and len(list(destination.glob('*.mp4')))==1
            caption = subprocess.check_output([tools/'ffmpeg.exe','-v','error','-nostdin','-i',target,
                                              '-map','0:s:0','-f','srt','-'],timeout=15)
            assert b'Fixture caption' in caption
            print('PASS unavailable folder after rename, restored SQLite queue, one history entry, no download')
            print('PASS original Turkish path, embedded caption and audio, unrelated subtitle intact')
    finally:
        manager.close()


if __name__=='__main__':
    tools=Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(dir=ROOT/'build',prefix='volume-') as folder:
        base=Path(folder)
        volume=base/'volume'
        volume.mkdir()
        drive=TemporaryDrive(volume) if sys.argv[2:]==['--temporary-drive'] else TemporaryDestination(volume)
        print(type(drive).__name__,flush=True)
        try:
            exercise(base,drive,tools)
        finally:
            drive.detach()
            print('Temporary destination detached')
