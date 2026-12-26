"""Bounded HLS metadata and protection evidence. Never requests keys or licenses."""
import re,math

MAX_MANIFEST_BYTES=2*1024*1024
SYSTEMS={
 'com.apple.streamingkeydelivery':'FairPlay',
 'urn:uuid:edef8ba9-79d6-4ace-a3c8-27dcd51d21ed':'Widevine',
 'com.widevine':'Widevine',
 'com.widevine.alpha':'Widevine',
 'com.microsoft.playready':'PlayReady',
 'urn:uuid:9a04f079-9840-4286-ab92-e65be0885f95':'PlayReady',
}
class ProtectedMediaError(ValueError):
 code='drm'
 def __init__(self,systems):super().__init__('DRM protected media: '+', '.join(sorted(systems)))
class UnsupportedEncryptionError(ValueError):
 code='encrypted_unsupported'
 def __init__(self):super().__init__('[encrypted_unsupported] Encrypted media scheme unsupported; DRM not established.')

def attributes(line):
 return {m[1]:m[2].strip('"') for m in re.finditer(r'([A-Z0-9-]+)=("[^"\r\n]*"|[^,\r\n]*)',line)}

def inspect_hls(body):
 if isinstance(body,bytes):
  if len(body)>MAX_MANIFEST_BYTES:raise ValueError('HLS manifest exceeds metadata limit')
  text=body.decode('utf-8-sig')
 elif isinstance(body,str):text=body
 else:raise ValueError('Invalid HLS manifest')
 if len(text)>MAX_MANIFEST_BYTES:raise ValueError('HLS manifest exceeds metadata limit')
 lines=text.lstrip('\ufeff').strip().splitlines()
 if not lines or lines[0].strip()!='#EXTM3U':raise ValueError('Invalid HLS manifest; source could not be validated')
 systems=set();methods=set();unknown=False;duration=0.;segments=0;ended=False;master=False;audio=0;subtitles=0
 for raw in lines:
  line=raw.strip()
  if line.startswith(('#EXT-X-KEY:','#EXT-X-SESSION-KEY:')):
   a=attributes(line.split(':',1)[1]);method=a.get('METHOD','').upper();keyformat=a.get('KEYFORMAT','identity').lower()
   if method=='NONE':continue
   methods.add(method)
   if keyformat in SYSTEMS:systems.add(SYSTEMS[keyformat])
   elif a.get('URI','').lower().startswith('skd:'):systems.add('FairPlay')
   elif keyformat!='identity' or method!='AES-128':unknown=True
  elif line.startswith('#EXTINF:'):
   try:value=float(line.split(':',1)[1].split(',')[0])
   except ValueError:raise ValueError('Invalid HLS segment duration')
   if not math.isfinite(value) or value<0:raise ValueError('Invalid HLS segment duration')
   duration+=value;segments+=1
  elif line=='#EXT-X-ENDLIST':ended=True
  elif line.startswith('#EXT-X-STREAM-INF:'):master=True
  elif line.startswith('#EXT-X-MEDIA:'):
   kind=attributes(line.split(':',1)[1]).get('TYPE');audio+=kind=='AUDIO';subtitles+=kind=='SUBTITLES'
 protection='drm' if systems else 'unknown' if unknown else 'aes128' if methods else 'clear'
 return {'protection':protection,'systems':sorted(systems),'duration':duration if ended and segments and not master else None,
         'is_live':not ended and segments>0 and not master,'master':master,'audio_tracks':audio,'subtitle_tracks':subtitles}

def audio_groups(body,base):
 from urllib.parse import urljoin
 groups={}
 for line in body.decode('utf-8-sig').splitlines():
  if not line.startswith('#EXT-X-MEDIA:'):continue
  entry=attributes(line.split(':',1)[1])
  if entry.get('TYPE')=='AUDIO' and entry.get('URI') and entry.get('GROUP-ID'):
   groups[urljoin(base,entry['URI'])]=entry['GROUP-ID']
 return groups


def read_bounded(response,limit):
 """A short read (e.g. from BudgetReader) is not EOF."""
 data=bytearray()
 while len(data)<limit:
  chunk=response.read(limit-len(data))
  if not chunk:break
  data.extend(chunk)
 return bytes(data)


def measure_variant(ydl,fmt,playlist,headers):
 """Check a bounded MPEG-TS sample when a master omits the codecs."""
 import json
 from pathlib import Path
 from urllib.parse import urljoin
 from services import media_process
 from services.media_discovery import public_url
 from yt_dlp.networking import Request
 location=ydl.params.get('ffmpeg_location')
 if not location or '#EXT-X-MAP:' in playlist or '#EXT-X-BYTERANGE:' in playlist:return
 folder=Path(location)
 if folder.is_file():folder=folder.parent
 probe=folder/'ffprobe.exe'
 if not probe.is_file():return
 first=next((line.strip() for line in playlist.splitlines() if line.strip() and not line.strip().startswith('#')),None)
 if not first:return
 url=urljoin(fmt['url'],first)
 if not public_url(url,resolve=True):raise ValueError('Non-public HLS segment')
 with ydl.urlopen(Request(url,headers=headers)) as response:
  if not public_url(response.url,resolve=True):raise ValueError('Non-public HLS segment redirect')
  sample=read_bounded(response,256*1024)
 if sample[0:565:188]!=b'GGGG':return
 result=media_process.run([str(probe.absolute()),'-v','error','-protocol_whitelist','pipe','-f','mpegts',
   '-show_entries','stream=codec_type,codec_name,width,height','-of','json','pipe:0'],
   input=sample,capture_output=True,timeout=8,check=True)
 streams=json.loads(result.stdout).get('streams') or []
 video=[s for s in streams if s.get('codec_type')=='video']
 if len(video)!=1:return
 v=video[0]
 if v.get('height') and v.get('width') and v.get('codec_name'):
  fmt.update(height=v['height'],width=v['width'],vcodec=v['codec_name'])
  if not any(s.get('codec_type')=='audio' for s in streams):fmt['acodec']='none'


def extract_hls(ydl,url,identity,title,*,snapshot=None):
 from yt_dlp.networking import Request
 from yt_dlp.extractor.generic import GenericIE
 from yt_dlp.networking.exceptions import HTTPError
 from services.media_discovery import public_url
 if not public_url(url,resolve=True):raise ValueError('Non-public HLS source')
 headers=dict(ydl.params.get('http_headers') or {})
 snapshot=snapshot or {}
 def read(target):
  if target in snapshot:return snapshot[target],target
  with ydl.urlopen(Request(target,headers=headers)) as response:
   if not public_url(response.url,resolve=True):raise ValueError('Non-public HLS redirect')
   return read_bounded(response,MAX_MANIFEST_BYTES+1),response.url
 body,final=read(url)
 evidence=inspect_hls(body)
 if evidence['protection']=='drm':raise ProtectedMediaError(evidence['systems'])
 if evidence['protection']=='unknown':raise UnsupportedEncryptionError()
 formats,subtitles=GenericIE(ydl)._parse_m3u8_formats_and_subtitles(body.decode('utf-8-sig'),final,video_id=identity,ext='mp4',m3u8_id='hls',headers=headers)
 groups=audio_groups(body,final) if snapshot and evidence['master'] else {}
 children=[];seen={final};missing_audio=set()
 playlists={}
 if url in snapshot and evidence['duration'] and evidence['protection']=='clear':
  playlists[url]=body.decode('utf-8-sig')
 for fmt in formats[-8:]:
  child=fmt.get('url')
  if not child or child in seen:continue
  seen.add(child)
  if not public_url(child,resolve=True):raise ValueError('Non-public HLS rendition')
  try:
   child_body,_=read(child)
  except HTTPError as exc:
   # An unavailable alternate soundtrack must not discard a verified sibling.
   if (getattr(exc,'status',None)!=404 or fmt.get('vcodec')!='none' or child not in groups
       or not any(other.get('vcodec')=='none' and other.get('url') in snapshot
                  and other.get('url')!=child and groups.get(other.get('url'))==groups[child] for other in formats)):
    raise
   missing_audio.add(child)
   continue
  child_evidence=inspect_hls(child_body)
  if child in snapshot and child_evidence['duration'] and child_evidence['protection']=='clear':
   playlists[child]=child_body.decode('utf-8-sig')
  if child_evidence['protection']=='drm':raise ProtectedMediaError(child_evidence['systems'])
  if child_evidence['protection']=='unknown':raise UnsupportedEncryptionError()
  children.append(child_evidence)
 if missing_audio:
  formats=[fmt for fmt in formats if fmt.get('url') not in missing_audio]
 if children:
  evidence['is_live']=any(c['is_live'] for c in children)
  durations=[c['duration'] for c in children if c['duration'] is not None]
  if durations and not evidence['is_live']:evidence['duration']=max(durations)
  if any(c['protection']=='aes128' for c in children):evidence['protection']='aes128'
  evidence['renditions_checked']=len(children)
 if not evidence['is_live'] and evidence['protection']=='clear':
  for fmt in formats:
   if fmt.get('url') in playlists:
    fmt['hls_media_playlist_data']=playlists[fmt['url']]
    if groups and fmt.get('vcodec')!='none' and not fmt.get('acodec') and any(f.get('url') in groups for f in formats):
     measure_variant(ydl,fmt,playlists[fmt['url']],headers)
 return {'id':identity,'title':title,'formats':formats,'subtitles':subtitles,'duration':evidence['duration'],
         'is_live':evidence['is_live'],'_hls_evidence':evidence}
