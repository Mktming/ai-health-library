"""Build the public GitHub Pages site from the repository's published catalog."""

import argparse
import csv
import hashlib
import json
import shutil
from datetime import date
from pathlib import Path
from urllib.parse import quote, urlsplit

from render import DEFAULT_ROOT, read, reviewed_fulltexts, with_reviewed_fulltext
from weekly_observations import latest_reviewed_observation


REPO = 'Mktming/aihealth'
STATIC_FILES = ('index.html', 'style.css', 'health-flower.svg', 'health-flower-32.png',
                'search.js', 'ranking.js', 'abstract-reader.js', 'abstract-worker.js', 'app.js')
LEGACY_ENTRY = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI 健康文献库</title>
<link rel="icon" type="image/png" sizes="32x32" href="../health-flower-32.png">
<link rel="icon" type="image/svg+xml" sizes="any" href="../health-flower.svg">
<script>location.replace('../' + location.search + location.hash);</script>
<noscript><meta http-equiv="refresh" content="0;url=../"></noscript></head>
<body><a href="../">打开 AI 健康文献库</a></body></html>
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
    if (not relpath.is_relative_to(directory) or '..' in relpath.parts or relpath.suffix != suffix
            or not resolved.is_relative_to(root.resolve() / directory) or not resolved.is_file()):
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


def article(root, tracked, selected=None, *, reviewed=None):
    row = {**tracked, **(selected or {})}
    if not row.get('fulltext_url'):
        row['fulltext_url'] = tracked.get('fulltext_url', '')
    row = with_reviewed_fulltext(row, reviewed or {})
    doi = doi_key(row)
    pdf = attachment_url(root, (selected or {}).get('public_file'), 'papers', '.pdf', './')
    if pdf and not all(selected.get(field) for field in ('permission', 'attribution', 'license_url')):
        raise ValueError(f'Missing PDF sharing information for {doi}')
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
        'fulltext': public_url(row['fulltext_url']),
        **({'fulltextSource': row['fulltext_source'], 'fulltextVersion': row['fulltext_version']}
           if row.get('fulltext_source') and row.get('fulltext_version') else {}),
        'pdf': pdf,
        **({'pdfAttribution': selected['attribution'], 'pdfLicense': selected['permission'],
            'pdfLicenseUrl': public_url(selected['license_url'])} if pdf else {}),
        'note': attachment_url(root, row.get('note'), 'docs/notes', '.md',
                               f'https://github.com/{REPO}/blob/main/'),
        'source': '精选' if selected else '期刊追踪',
        'kind': row.get('kind') or row.get('design') or '',
        'scope': row.get('scope') or '',
    }


def add_annual_catalog(root, papers):
    snapshots = sorted((root / 'data/advisor-year').glob('????-??-??/manifest.json'))
    if not snapshots:
        return None
    source = snapshots[-1]
    manifest = read(source)
    counts = {j['name']: {'name': j['name'], 'total': 0, 'withFulltext': 0, 'missing': 0}
              for j in manifest['journals']}
    for row in read(source.parent / 'catalog.json'):
        doi = doi_key(row)
        official = public_url(row['url']) if not doi else ''
        if not doi and not official:
            raise ValueError('Annual entry requires a DOI or official article URL')
        key = doi or 'official:' + official
        record = papers.get(key)
        if record is None:
            record = {
                'id': hashlib.sha256(key.encode()).hexdigest()[:20],
                'doi': doi, 'title': row['title'], 'journal': row['journal'], 'date': row['date'],
                'authors': row.get('authors') or [], 'source': '导师期刊年度目录',
            }
            if official:
                record['url'] = official
            if row.get('kind') and row['kind'] != '期刊条目':
                record['kind'] = row['kind']
            papers[key] = record
        if record.get('annual'):
            raise ValueError(f'Duplicate annual DOI: {key}')
        record['annual'] = True
        if row.get('date_basis'):
            record['annualDateSource'] = row['date_basis']
        if row.get('working_paper_leads'):
            record['workingPaperLeads'] = [public_url(link) for link in row['working_paper_leads']]
        if record['date'] != row['date']:
            record['annualDate'] = row['date']
        if record['journal'] != row['journal']:
            record['annualJournal'] = row['journal']
        if row.get('wos_status'):
            record['wosStatus'] = row['wos_status']
        if row.get('wos_index'):
            record['wosIndex'] = row['wos_index']
        if row.get('institution_access'):
            record['institutionAccess'] = row['institution_access']
        if row.get('institution_url'):
            record['institutionUrl'] = public_url(row['institution_url'])
        url = public_url(row.get('fulltext_url'))
        if url:
            if not record.get('fulltext'):
                record['fulltext'] = url
            if record['fulltext'] == url:
                record['fulltextSource'] = row.get('fulltext_source') or ''
                record['fulltextVersion'] = row.get('fulltext_version') or ''
        count = counts[row['journal']]
        count['total'] += 1
        if record.get('pdf') or record.get('fulltext'):
            count['withFulltext'] += 1
        else:
            count['missing'] += 1
            record['holdingsLookup'] = 'https://ss.zhizhen.com/s?sw=' + quote(doi or row['title'], safe='')
    if any(counts[j['name']]['total'] != j['total'] for j in manifest['journals']):
        raise ValueError('Annual paper counts differ from the manifest')
    totals = {k: sum(row[k] for row in counts.values()) for k in ('total', 'withFulltext', 'missing')}
    if totals['total'] != manifest['total']:
        raise ValueError('Annual catalog total differs from the manifest')
    return {'start': manifest['start'], 'end': manifest['end'], 'journals': list(counts.values()), **totals}


def load_shards(directory):
    records = {}
    for path in sorted(directory.glob('*.json')):
        for key, record in read(path).items():
            if key in records:
                raise ValueError(f'Duplicate record {key} in {path}')
            records[key] = record
    return records


def current_translation(record, field, original):
    if not original or not record.get(field + '_zh'):
        return ''
    digest = hashlib.sha256(original.encode('utf-8')).hexdigest()
    return record[field + '_zh'].strip() if digest == record.get(field + '_hash') else ''


def add_translations(data, papers):
    translations = load_shards(data / 'translations')
    abstracts = load_shards(data / 'abstracts')
    locations = load_shards(data / 'abstract-locations')
    keywords = load_shards(data / 'abstract-keywords')
    guide_path = data.parent / 'config' / 'abstract-reading-guides.json'
    guides = read(guide_path) if guide_path.exists() else {}
    for paper in papers:
        key = paper['doi'] or paper['id']
        translation = translations.get(key, {})
        title = current_translation(translation, 'title', paper['title'])
        if title:
            paper['titleZh'] = title
        abstract = abstracts.get(key)
        if abstract:
            paper['abstractEn'] = abstract['text']
            paper['abstractSource'] = abstract['source']
            paper['abstractUrl'] = public_url(abstract['url'])
            paper['abstractLicense'] = abstract.get('license', '')
            paper['abstractLicenseUrl'] = public_url(abstract.get('license_url'))
            paper['abstractAttribution'] = abstract.get('attribution', '')
            if body := current_translation(translation, 'abstract', abstract['text']):
                paper['abstractZh'] = body
            guide = guides.get(key, {})
            if guide and guide['source_hash'] == hashlib.sha256(abstract['text'].encode()).hexdigest():
                for language, field in (('en', 'abstractEn'), ('zh', 'abstractZh')):
                    note = guide.get(language)
                    if note and all(phrase in paper.get(field, '') for phrase in note['emphasis']):
                        paper.setdefault('abstractGuide', {})[language] = note
        location = locations.get(key)
        if location and not paper.get('abstractZh'):
            paper['abstractLocation'] = {
                'source': location['source'], 'url': public_url(location['url']),
                'api_url': public_url(location.get('api_url')),
            }
        if keywords.get(key):
            paper['abstractKeywordsZh'] = keywords[key]


def add_citation_counts(data, papers):
    path = data / 'citations.json'
    if not path.exists():
        return
    snapshot = read(path)
    if snapshot['source'] != 'Crossref':
        raise ValueError('Unexpected citation data source')
    for doi, item in snapshot['records'].items():
        if doi not in papers:
            continue
        count = item['count']
        if type(count) is not int or count < 0:
            raise ValueError(f'Invalid Crossref citation count for {doi}')
        papers[doi]['citationCount'] = count
        papers[doi]['citationCheckedAt'] = date.fromisoformat(item['checked']).isoformat()


def catalog(root):
    data = root / 'data'
    current = read(data / 'current.json')
    reviewed = reviewed_fulltexts(data)
    tracked = tracked_records(data, current)
    papers = {}
    for selected in read(data / 'reading.json'):
        key = doi_key(selected)
        if key in papers:
            raise ValueError(f'Duplicate selected DOI: {key}')
        papers[key] = article(root, tracked.pop(key, {}), selected, reviewed=reviewed)
    for key, row in sorted(tracked.items(), key=lambda item: item[1]['date'], reverse=True):
        papers[key] = article(root, row, reviewed=reviewed)
    annual = add_annual_catalog(root, papers)
    add_citation_counts(data, papers)
    if len({paper['id'] for paper in papers.values()}) != len(papers):
        raise ValueError('Paper IDs must be unique across the library')
    add_translations(data, papers.values())
    return {
        'asOf': current['as_of'],
        'weekStart': current['window_start'],
        'weekEnd': current['window_end'],
        'weeklyIds': list(dict.fromkeys(papers[doi_key(row)]['id'] for row in current['papers'])),
        'weeklyObservation': latest_reviewed_observation(root, current, papers),
        'papers': list(papers.values()),
        'groups': read(root / 'config/advisor-journals.json'),
        'searchTerms': read(root / 'config/search-terms.json'),
        'journalAliases': read(root / 'config/journal-search-aliases.json'),
        'topics': list(dict.fromkeys(p['topic'] for p in papers.values() if p.get('topic'))),
        'annual': annual,
    }


def publish_pdfs(root, output):
    public_files = {Path(row['public_file']): row for row in read(root / 'data/reading.json')
                    if row.get('public_file')}
    destination = output / 'papers'
    if destination.resolve() == (root / 'papers').resolve() or destination.is_symlink():
        raise ValueError('PDF output must be separate from the source directory')
    for existing in destination.rglob('*'):
        if existing.is_symlink() or (existing.is_file() and existing.relative_to(output) not in public_files):
            raise ValueError(f'Unlisted file in PDF output: {existing.name}. Use a clean build directory.')
    for relative, row in public_files.items():
        # The catalog has already validated that the path belongs to papers/.
        content = (root / relative).read_bytes()
        if hashlib.sha256(content).hexdigest() != row.get('sha256'):
            raise ValueError(f'PDF differs from the reviewed version: {relative}')
        path = output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def initial_catalog(data, full_url):
    papers = data['papers']
    # The first page alternates curated and recent records (see ranking.js).
    # Keep a full page from each pool so either one may be empty.
    page_size = 8
    selected = sorted((p for p in papers if p['source'] == '精选'),
                      key=lambda p: bool(p.get('note')), reverse=True)
    recent = sorted((p for p in papers if p['source'] != '精选'),
                    key=lambda p: p['date'], reverse=True)
    included = {p['id'] for p in selected[:page_size] + recent[:page_size]}
    included.update(data['weeklyIds'])
    # A new catalog can still display the previous week's reviewed feature.
    issue = data['weeklyObservation'] or {}
    included.update(p['id'] for p in issue.get('digest', {}).get('papers', []))
    # Keep each preview record's relative order even if earlier non-weekly
    # records from either pool were omitted.
    cold_order_ids = []
    for i in range(max(len(selected), (len(recent) + 1) // 2)):
        group = selected[i:i+1] + recent[2*i:2*i+2]
        cold_order_ids.extend(p['id'] for p in group if p['id'] in included)
    years = {p['date'][:4] for p in papers}
    annual_months = {(p.get('annualDate') or p['date'])[:7] for p in papers if p.get('annual')}
    facets = {
        'years': sorted((year for year in years if len(year) == 4 and year.isascii() and year.isdigit()), reverse=True),
        'annualMonths': sorted((month for month in annual_months if len(month) == 7), reverse=True),
        'journals': sorted({p['journal'] for p in papers}),
    }
    return {**data, 'paperCount': len(papers), 'fullDataUrl': full_url,
            'facets': facets, 'coldOrderIds': cold_order_ids,
            'papers': [p for p in papers if p['id'] in included]}


def write_catalog_script(path, data):
    payload = 'window.LIBRARY_DATA = ' + json.dumps(data, ensure_ascii=False, separators=(',', ':')) + ';\n'
    content = payload.encode('utf-8')
    path.write_bytes(content)
    return f'{path.name}?v={hashlib.sha256(content).hexdigest()[:12]}'


def build(root, output):
    data = catalog(root)
    output.mkdir(parents=True, exist_ok=True)
    publish_pdfs(root, output)
    for filename in STATIC_FILES:
        shutil.copyfile(root / 'site' / filename, output / filename)
    full_url = write_catalog_script(output / 'data.js', data)
    initial_url = write_catalog_script(output / 'initial.js', initial_catalog(data, full_url))
    index = output / 'index.html'
    html = index.read_text(encoding='utf-8').replace('src="initial.js"', f'src="{initial_url}"')
    index.write_text(html, encoding='utf-8')
    if data['annual']:
        missing = [p for p in data['papers'] if p.get('annual') and not (p.get('fulltext') or p.get('pdf'))]
        # Stable ordering keeps a journal together and the newest paper first.
        missing.sort(key=lambda p: p.get('annualDate', p['date']), reverse=True)
        missing.sort(key=lambda p: p.get('annualJournal', p['journal']).casefold())
        with (output / 'advisor-missing-fulltext.csv').open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(['期刊', '发表日期', '题名', '作者', 'DOI', 'DOI 或官方文章页', '公开全文状态', 'Web of Science 核查状态', '工作论文线索（待核）', '深大荔园学术检索', '深大订阅全文核查'])
            for p in missing:
                cells = [p.get('annualJournal', p['journal']), p.get('annualDate', p['date']), p['title'],
                         ', '.join(p['authors']), p['doi'], p.get('url') or 'https://doi.org/' + quote(p['doi'], safe='/'),
                         '暂未确认公开入口', p.get('wosIndex') or p.get('wosStatus') or '未登记核查结果', ' '.join(p.get('workingPaperLeads', [])),
                         p.get('holdingsLookup', ''), p.get('institutionAccess') or '未登记核查结果']
                writer.writerow(["'" + field if field.lstrip().startswith(('=', '+', '-', '@')) else field
                                 for field in cells])
    (output / 'demo').mkdir(exist_ok=True)
    (output / 'demo/index.html').write_text(LEGACY_ENTRY, encoding='utf-8')
    return data


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='Static site output directory')
    args = parser.parse_args()
    result = build(DEFAULT_ROOT, args.output)
    print(f"Published catalog: {len(result['papers'])} records, {len(result['weeklyIds'])} in the latest week.")
