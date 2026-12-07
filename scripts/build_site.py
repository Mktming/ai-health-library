"""Build the public GitHub Pages site from the repository's published catalog."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from urllib.parse import quote, urlsplit

from render import DEFAULT_ROOT, read


REPO = 'Mktming/ai-health-library'
STATIC_FILES = ('index.html', 'style.css', 'app.js')
LEGACY_ENTRY = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI 与智慧医疗文献库</title>
<script>location.replace('../' + location.search + location.hash);</script>
<noscript><meta http-equiv="refresh" content="0;url=../"></noscript></head>
<body><a href="../">打开 AI 与智慧医疗文献库</a></body></html>
"""


def doi_key(row):
    return row['doi'].strip().casefold()


def public_url(url):
    if not url:
        return ''
    target = urlsplit(url)
    if target.scheme != 'https' or not target.hostname or target.username is not None:
        raise ValueError(f'Expected a public HTTPS link: {url!r}')
    return url


def attachment_url(root, filename, directory, suffix, base):
    if not filename:
        return ''
    relpath = Path(filename)
    resolved = (root / relpath).resolve()
    if (relpath.is_absolute() or '..' in relpath.parts or relpath.suffix != suffix
            or not resolved.is_relative_to((root / directory).resolve()) or not resolved.is_file()):
        raise ValueError(f'Unknown {directory} attachment: {filename!r}')
    return base + quote(relpath.as_posix(), safe='/')


def tracked_records(data, current):
    records = {}

    def include(rows):
        for row in rows:
            records[doi_key(row)] = row

    # Older weekly issues preserve entries in case a later archive lacks a row.
    for path in sorted((data / 'weeks').glob('*.json')):
        issue = read(path)
        include(issue['papers'])
        include(issue.get('backfill', []))
    # The monthly archive receives corrections across the full lookback window.
    for path in sorted((data / 'archive').glob('*.json')):
        include(read(path))
    include(current.get('backfill', []))
    include(current['papers'])
    return records


def article(root, tracked, selected=None):
    row = {**tracked, **(selected or {})}
    doi = doi_key(row)
    return {
        'id': row['id'] if selected else hashlib.sha256(doi.encode()).hexdigest()[:20],
        'title': row['title'],
        'authors': row.get('authors') or [],
        'journal': row['journal'],
        'date': (row.get('published') or str(row['year'])) if selected else row['date'],
        'topic': row.get('topic') or '',
        'summary': row.get('why') or '',
        'label': row.get('label') or '',
        'doi': doi,
        'url': public_url(row.get('doi_url') or row.get('url') or 'https://doi.org/' + quote(doi, safe='/')),
        'fulltext': public_url(row.get('fulltext_url') or tracked.get('fulltext_url')),
        'pdf': attachment_url(root, row.get('public_file'), 'papers', '.pdf',
                              f'https://raw.githubusercontent.com/{REPO}/main/'),
        'note': attachment_url(root, row.get('note'), 'docs/notes', '.md',
                               f'https://github.com/{REPO}/blob/main/'),
        'source': '精选' if selected else '期刊追踪',
        'kind': row.get('kind') or row.get('design') or '',
        'scope': row.get('scope') or '',
    }


def catalog(root):
    data = root / 'data'
    current = read(data / 'current.json')
    tracked = tracked_records(data, current)
    papers = {}
    for selected in read(data / 'reading.json'):
        key = doi_key(selected)
        if key in papers:
            raise ValueError(f'Duplicate selected DOI: {key}')
        papers[key] = article(root, tracked.pop(key, {}), selected)
    for key, row in sorted(tracked.items(), key=lambda item: item[1]['date'], reverse=True):
        papers[key] = article(root, row)
    if len({paper['id'] for paper in papers.values()}) != len(papers):
        raise ValueError('Paper IDs must be unique across the library')
    return {
        'asOf': current['as_of'],
        'weekStart': current['window_start'],
        'weekEnd': current['window_end'],
        'weeklyIds': list(dict.fromkeys(papers[doi_key(row)]['id'] for row in current['papers'])),
        'papers': list(papers.values()),
        'groups': read(root / 'config/advisor-journals.json'),
        'topics': list(dict.fromkeys(p['topic'] for p in papers.values() if p['topic'])),
    }


def build(root, output):
    data = catalog(root)
    payload = 'window.LIBRARY_DATA = ' + json.dumps(data, ensure_ascii=False, separators=(',', ':')) + ';\n'
    output.mkdir(parents=True, exist_ok=True)
    for filename in STATIC_FILES:
        shutil.copyfile(root / 'site' / filename, output / filename)
    (output / 'data.js').write_text(payload, encoding='utf-8')
    (output / 'demo').mkdir(exist_ok=True)
    (output / 'demo/index.html').write_text(LEGACY_ENTRY, encoding='utf-8')
    return data


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='Static site output directory')
    args = parser.parse_args()
    result = build(DEFAULT_ROOT, args.output)
    print(f"Published catalog: {len(result['papers'])} DOIs, {len(result['weeklyIds'])} in the latest week.")
