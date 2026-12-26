"""Portable quality choices derived from the source, never arbitrary yt-dlp selectors."""
import math
import re
from services.media_quality import codec as codec_name


def parse_source_quality(value):
    match = re.fullmatch(r'source:(\d{1,5}):(\d{1,3}(?:\.\d{1,3})?)(?::[a-zA-Z0-9._-]{1,64}:[A-Z0-9+]{1,12})?', str(value))
    if not match:
        return None
    height, fps = int(match[1]), float(match[2])
    return (height, fps) if 1 <= height <= 16384 and 0 <= fps <= 240 else None


def stream_size(item, duration):
    for key in ('filesize','filesize_approx'):
        size = item.get(key)
        if type(size) in (float,int) and math.isfinite(size) and size > 0:
            return int(size), key != 'filesize'
    rate = item.get('tbr') or item.get('abr')
    if all(type(v) in (float,int) and 0 < v < 1e10 for v in (duration,rate)):
        return int(duration * rate * 125), True
    return None, True


def source_qualities(info):
    choices = {}
    formats = info.get('formats') or [info]
    audio = [f for f in formats if f.get('vcodec')=='none' and f.get('acodec') not in (None,'none') and not f.get('has_drm')]
    duration = None if info.get('is_live') else info.get('duration')
    by_language = {}
    if not info.get('is_live'):
        for track in audio:
            lang = track.get('language')
            if isinstance(lang, str) and re.fullmatch(r'[a-zA-Z-]{2,12}', lang):
                by_language.setdefault(lang, []).append(stream_size(track, duration))
    variants = {}
    for item in formats:
        key = (str(item.get('height')), str(item.get('fps') or 0))
        variants.setdefault(key,set()).add((str(item.get('vcodec')),str(item.get('dynamic_range'))))
    for item in formats:
        if item.get('has_drm') or item.get('vcodec') in ('none', 'images') or item.get('protocol') == 'mhtml' or not item.get('height'):
            continue
        height, fps = item.get('height'), item.get('fps') or 0
        if not isinstance(height, (int, float)) or not isinstance(fps, (int, float)):
            continue
        if not math.isfinite(height) or not math.isfinite(fps):
            continue
        value = f'source:{int(height)}:{round(fps, 3):g}'
        if not parse_source_quality(value):
            continue
        codec = str(item.get('vcodec') or '')
        color = str(item.get('dynamic_range') or '')
        if not re.fullmatch(r'[a-zA-Z0-9._-]{1,64}', codec):
            codec = ''
        if color not in ('SDR','HDR','HDR10','HDR10+','HLG','DV'):
            color = ''
        if len(variants[(str(height),str(fps))]) > 1 and codec:
            value += ':' + codec + ':' + (color or 'NA')
        size, approximate = stream_size(item,duration)
        sizes = {}
        sound = item
        if item.get('acodec') in (None,'none'):
            if size and len(audio)>1:
                for lang, tracks in by_language.items():
                    if len(tracks)==1 and tracks[0][0]:
                        sizes[lang] = {'total_bytes':size+tracks[0][0], 'estimated':approximate or tracks[0][1]}
            sound = audio[0] if len(audio)==1 else {}
            extra, estimated = stream_size(sound,duration)
            size = size + extra if size and extra else None
            approximate = approximate or estimated
        if info.get('is_live'):
            size = None
        label = [f'{int(height)}p']
        if fps:
            label.append(f'{fps:g} FPS')
        label.extend(filter(None, [(codec_name(codec) or codec).upper(), color]))
        if re.fullmatch(r'[a-zA-Z-]{2,12}', str(sound.get('language') or '')):
            label.append(sound['language'])
        if type(sound.get('audio_channels')) is int:
            label.append(f"{sound['audio_channels']} ch")
        if type(item.get('tbr')) in (float,int) and math.isfinite(item['tbr']):
            label.append(f"{item['tbr']:.0f} kbps")
        choices[value] = {'value':value, 'height':int(height), 'fps':round(fps,3),
                          'label':' · '.join(label), 'estimated':approximate, 'codec':codec_name(codec),
                          'dynamic_range':color,
                          'language_sizes':sizes,
                          'total_bytes':size, 'temporary_bytes':size*2 if size else None}
    ranked = sorted(choices.values(), key=lambda choice:(choice['height'],choice['fps']), reverse=True)
    compatible = next((c for c in ranked if c['codec']=='h264' and c['dynamic_range']=='SDR'),None)
    if compatible:
        compatible['compatible'] = True
    balanced = next((c for c in ranked if c['height']<=1080 and c['total_bytes']
                     and ranked[0]['total_bytes'] and c['total_bytes'] < ranked[0]['total_bytes']),None)
    if balanced:
        balanced['balanced'] = True
    return ranked
