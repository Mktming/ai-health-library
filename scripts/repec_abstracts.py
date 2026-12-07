"""Read abstracts that journal publishers deposited in RePEc's public ReDIF archive."""
from difflib import SequenceMatcher
from pathlib import Path
import html
import re
import subprocess
from urllib.parse import quote


# Archive and series names are assigned by RePEc, rather than inferred from titles.
SERIES = {
    'International Journal of Research in Marketing': 'ijrema',
    'Journal of Business Research': 'jbrese',
    'Research Policy': 'respol',
    'Technological Forecasting and Social Change': 'tefoso',
}


def records(path):
    item, field = {}, ''
    with path.open(encoding='utf-8-sig', errors='replace') as stream:
        for line in stream:
            if line[:1].isspace() and field:
                item[field] += ' ' + line.strip()
                continue
            name, sep, value = line.partition(':')
            if not sep:
                continue
            field = name.casefold()
            if field == 'template-type' and item:
                yield item
                item = {}
            item[field] = value.strip()
    if item:
        yield item


def read_feed(path, titles, clean):
    result = {}
    for item in records(path):
        doi = item.get('x-doi', '').lower()
        if doi not in titles or not item.get('handle', '').lower().startswith('repec:eee:'):
            continue
        text = clean(item.get('abstract', ''))
        if not text:
            continue
        norm = lambda s: re.sub(r'[^\w]+', '', html.unescape(s).casefold())
        first, second = norm(item.get('title', '')), norm(titles[doi])
        if not first or not second or SequenceMatcher(None, first, second).ratio() < 0.85:
            continue
        handle = quote(item['handle'], safe=':,()-')
        result[doi] = {'text': text, 'source': 'RePEc', 'url': 'https://econpapers.repec.org/' + handle}
    return result


def fetch_feed(series, cache):
    # RePEc asks bulk metadata users to use its rsync export instead of crawling article pages.
    destination = Path(cache) / 'repec' / series
    destination.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ['rsync', '-tz', '--timeout=90',
         f'rsync://rsync.repec.org/RePEc-ReDIF/eee/{series}/articles.rdf', str(destination) + '/'],
        check=True, timeout=600, stdout=subprocess.DEVNULL,
    )
    return destination / 'articles.rdf'
