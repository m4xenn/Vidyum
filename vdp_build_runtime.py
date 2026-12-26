"""Release runtime security floor; source development remains independent."""
import sys


def require_secure_python(version=None):
    current=tuple(version or sys.version_info[:3])
    minimums={(3,12):(3,12,16),(3,13):(3,13,18),(3,14):(3,14,10),(3,15):(3,15,2)}
    floor=minimums.get(current[:2])
    if floor is None or current<floor:
        raise RuntimeError('Use a security-patched Python runtime; the audited Windows build uses Python 3.14.10 or newer in that series.')

def package_ui(root, destination):
    """Combine contiguous local assets only. Leave inline scripts and strict scripts separate."""
    from pathlib import Path
    import re
    source = Path(root) / 'src'
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    html = (source/'templates/index.html').read_text(encoding='utf-8')
    assets = []
    for kind, first, last in [('css','studio.css','help.css'),('js','recovery.js','library-locales.js')]:
        def tag(name):
            url = "{{ url_for('static', filename='" + name + "') }}"
            if kind=='js':
                return f'<script src="{url}"></script>'
            return f'<link rel="stylesheet" href="{url}">'
        start = html.index(tag(first))
        end = html.index(tag(last),start)+len(tag(last))
        parts = []
        for line in html[start:end].splitlines():
            match = re.search(r"filename='([a-z0-9-]+\.[a-z]+)'",line)
            if not match or line.strip()!=tag(match[1]) or not match[1].endswith('.'+kind):
                raise ValueError(f'Unexpected asset inside {kind} group: {line}')
            text = (source/'static'/match[1]).read_text(encoding='utf-8')
            if kind=='js' and ('use strict' in text or 'document.currentScript' in text):
                raise ValueError(f'Keep script separate: {match[1]}')
            parts.append('/* '+match[1]+' */\n'+text)
        asset = destination / ('workspace-bundle.'+kind)
        asset.write_text(('\n;\n' if kind=='js' else '\n').join(parts),encoding='utf-8')
        assets.append((str(asset),'static'))
        html = html[:start]+tag(asset.name)+html[end:]
    template = destination / 'index.html'
    template.write_text(html,encoding='utf-8')
    return [*assets,(str(template),'templates')]

