"""Reserve an output stem across formats, including yt-dlp intermediate files."""
import os
from pathlib import Path
import threading
import re

_lock = threading.RLock()
_active = set()


def safe_component(value):
    if not isinstance(value, str):
        return ''
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', value).strip(' .')
    name = name.encode('utf-16-le', 'ignore')[:144].decode('utf-16-le', 'ignore').rstrip(' .')
    if re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])', name.split('.')[0].rstrip(), re.I):
        name = '_' + name
    return name


def output_name(value):
    if not isinstance(value,str):
        raise ValueError('Geçersiz dosya adı.')
    value = re.sub(r'\.(mp3|wav|m4a|opus|mp4|mkv|webm)$','',value.strip(),flags=re.I)
    name = safe_component(value)
    if not name:
        raise ValueError('Geçersiz dosya adı.')
    return name


def organized_folder(root, layout, info):
    parts = []
    if layout == 'film' and info.get('movie') and re.fullmatch(r'(?:19|20)\d\d',str(info.get('release_year'))):
        parts = [f"{info['movie']} ({info['release_year']})"]
    elif layout == 'series' and info.get('series'):
        season, episode = info.get('season_number'), info.get('episode_number')
        if all(type(n) is int and 0 <= n <= 9999 for n in (season,episode)):
            parts = [info['series'], f'S{season:02}', f'E{episode:02}']
    elif layout == 'channel':
        parts = [info.get('extractor_key'), info.get('channel')]
    elif layout == 'music':
        parts = [info.get('artist')]
    if not parts:
        return root
    path = Path(root)
    for value in parts:
        component = safe_component(value)
        if not component:
            return root
        path /= component
        if path.is_symlink() or path.is_junction():
            raise ValueError('Invalid recovery folder.')
    if len(str(path).encode('utf-16-le')) > 380:
        return root
    return str(path)


class OutputReservation:
    def __init__(self, base, key):
        self.base, self.key = base, key

    def release(self):
        with _lock:
            _active.discard(self.key)


def reserve_output(base, resume=False):
    """A new audio conversion must never reuse an existing video's stem.

    yt-dlp downloads an intermediate MP4/WebM before converting to audio and
    may delete that intermediate. Reserving only the final extension is unsafe.
    The in-process lease also prevents two workers selecting the same free stem.
    """
    path = Path(base)
    with _lock:
        names = [os.path.normcase(p.name) for p in path.parent.iterdir()] if path.parent.exists() else []
        index = 0
        while True:
            candidate = str(path) if index == 0 else str(path) + f' ({index})'
            key = os.path.normcase(os.path.abspath(candidate))
            stem = os.path.normcase(Path(candidate).name)
            active = key in _active
            if resume:
                if active:
                    raise ValueError('This output is already being used by another download.')
                break
            if not active and not any(name == stem or name.startswith(stem + '.') for name in names):
                break
            index += 1
        _active.add(key)
        return OutputReservation(candidate, key)
