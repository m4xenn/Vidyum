"""Refresh at most once, before any partial media can be appended."""
from pathlib import Path
import re
import json
import math
import hashlib
from urllib.parse import urlsplit

EMBEDDED={'EmbeddedMedia','FullHDFilmizlesene'}


def forbidden(error):
    from services.diagnostics import error_code
    return error_code(error) == 'access_denied' and (
        getattr(error, 'code', None) == 403 or getattr(error, 'status', None) == 403
        or getattr(getattr(error, 'response', None), 'status_code', None) == 403
        or bool(re.search(r'\b403\b', re.sub(r'https?://\S+', '', str(error)))))


def fragment_signature(part):
    fragments = part.get('fragments')
    if not isinstance(fragments, list) or not fragments or len(fragments) > 100000:
        return None
    digest = hashlib.sha256()
    digest.update(json.dumps([part.get(k) for k in ('fragment_base_url','format_id',
        'extra_param_to_segment_url','manifest_stream_number','initialization_url')],default=str).encode())
    for fragment in fragments:
        if not isinstance(fragment, dict) or not (fragment.get('url') or fragment.get('path')):
            return None
        fields = [fragment.get(k) for k in ('url','path','duration','range','byte_range','index',
                  'fragment_index','start_time','discontinuity','decrypt_info')]
        digest.update(json.dumps(fields, sort_keys=True, default=str).encode())
    return digest.hexdigest()


def manifest_identity(part):
    # Only a changed manifest signature is acceptable. Segment and init URLs
    # must be absolute and byte-for-byte identical in the ordered digest.
    fragments = part.get('fragments')
    if not isinstance(fragments, list) or not 2 <= len(fragments) <= 100000:
        return None
    for i, fragment in enumerate(fragments):
        if not isinstance(fragment,dict) or not isinstance(fragment.get('url'),str):
            return None
        if not fragment['url'].startswith(('https://','http://')) or fragment.get('path'):
            return None
        if i or fragment.get('duration') is not None:
            duration = fragment.get('duration')
            if type(duration) not in (float,int) or not 0 < duration < 86400:
                return None
    url = part.get('url')
    if not isinstance(url,str) or not url.startswith(('https://','http://')):
        return None
    parsed = urlsplit(url)
    query = '&'.join(field for field in parsed.query.split('&')
                     if field.partition('=')[0].lower() not in ('sig','signature','expires','token'))
    return hashlib.sha256(parsed._replace(query=query).geturl().encode()).hexdigest()


def same_media(before,after):
    if before.get('is_live') or after.get('is_live'):return False
    if not before.get('id') or before.get('id')!=after.get('id'):return False
    a,b=before.get('duration'),after.get('duration')
    if isinstance(a,bool) or isinstance(b,bool) or not isinstance(a,(int,float)) or not isinstance(b,(int,float)) or not math.isfinite(a) or not math.isfinite(b) or a<=0 or abs(a-b)>1:return False
    def signature(info):
        parts=info.get('requested_formats') or [info]
        return tuple(tuple(p.get(key) for key in ('height','width','fps','vcodec','acodec','ext','protocol','language','audio_channels','asr')) for p in parts)
    return before.get('extractor_key')==after.get('extractor_key') and signature(before)==signature(after)


def source_checkpoint(info):
    keys=('height','width','fps','vcodec','acodec','ext','protocol','language','audio_channels','asr')
    parts=info.get('requested_formats') or [info]
    return {'id':info.get('id'),'duration':info.get('duration'),'is_live':info.get('is_live',False),
        'extractor_key':info.get('extractor_key'),
        'requested_formats':[{key:part.get(key) for key in keys} for part in parts],
        '_representations':[part.get('_representation') for part in parts],
        '_fragments':[fragment_signature(part) for part in parts],
        '_manifests':[manifest_identity(part) for part in parts],
        '_source_urls':[hashlib.sha256(part['url'].encode()).hexdigest() for part in parts if part.get('url')]}


def can_resume_embedded(previous,info):
    current=source_checkpoint(info)
    if not isinstance(previous,dict) or not same_media(previous,info):return False
    before,after=previous.get('_representations'),current['_representations']
    if not isinstance(before, list) or len(before) != len(after) or not after:
        return False
    if any(before) or any(after):
        return all(isinstance(a, dict) and a == b and set(a) == {'resource','etag','size'}
                   and type(a['size']) is int and a['size'] > 0
                   and all(re.fullmatch('[a-f0-9]{64}', str(a[k])) for k in ('resource','etag'))
                   for a,b in zip(before,after))
    fragments = current['_fragments']
    return (all(fragments) and previous.get('_fragments') == fragments
            and len(current['_source_urls']) == len(after)
            and (previous.get('_source_urls') == current['_source_urls']
                 or (all(current['_manifests']) and previous.get('_manifests') == current['_manifests'])))


def guard_resume(ydl, info):
    """Check the transfer response too, since a resource can change after preflight."""
    resources = {part['url']: part['_representation'] for part in info.get('requested_formats') or [info]
                 if part.get('url') and part.get('_representation')}
    if not resources:
        return
    original = getattr(ydl, '_resume_urlopen', ydl.urlopen)
    ydl._resume_urlopen = original
    def checked(request):
        expected = resources.get(getattr(request, 'url', None))
        if not expected:
            return original(request)
        try:
            response = original(request)
        except Exception as error:
            if getattr(error, 'status', None) == 416:
                raise ValueError('Kısmi dosya korundu. HTTP 416.') from error
            raise
        requested = re.fullmatch(r'bytes=(\d+)-(\d*)', request.headers.get('Range',''))
        returned = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', response.headers.get('Content-Range',''))
        tag = hashlib.sha256(response.headers.get('ETag','').encode()).hexdigest()
        if (response.status != 206 or not requested or not returned or requested[1] != returned[1]
                or int(returned[1]) > int(returned[2])
                or int(returned[3]) != expected['size'] or tag != expected['etag']
                or int(returned[2]) != min(int(requested[2] or expected['size']), expected['size']-1)):
            response.close()
            raise ValueError('Kısmi dosya korundu. Kaynak aralığı doğrulanamadı.')
        return response
    ydl.urlopen = checked


def template_has_partial(template):
    if isinstance(template,dict):template=template.get('default','')
    if not isinstance(template,str) or not template:return True
    path=template.replace('%(ext)s','mp4').replace('%%','%')
    return True if '%(' in path else has_partial(path)


def has_partial(filename):
    path=Path(filename);stem=path.stem
    for p in path.parent.iterdir():
        if not p.name.startswith(stem):continue
        if p.suffix=='.ytdl':
            try:
                if p.stat().st_size>32768:return True
                index=json.loads(p.read_text(encoding='utf-8'))['downloader']['current_fragment']['index']
                if type(index) is not int or index!=0:return True
            except (OSError,ValueError,KeyError,TypeError):return True
        elif ('.part' in p.name or p.name[len(stem):].startswith(('.f','.temp'))) and p.stat().st_size>0:return True
    return False


def refresh_source(ydl,url,extractor_key):
    from services.site_resolver import site_resolver
    from services.generic_resolver import generic_resolver
    resolver=site_resolver if extractor_key=='FullHDFilmizlesene' else generic_resolver
    with resolver.lock:
        resolver.cache.pop(url,None)
        resolver.pages.pop(url,None)
        if hasattr(resolver,'jobs'):resolver.jobs.pop(url,None)
    return resolver.extract(ydl,url,fresh=True)
