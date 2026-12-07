"""Refresh Crossref's received citation counts for the complete library."""

import json
import os
import sys
import time
from datetime import datetime
from http.client import HTTPException
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

from build_site import catalog
from render import DEFAULT_ROOT
from update_weekly import fetch


API = 'https://api.crossref.org/works'
FIELDS = 'DOI,is-referenced-by-count'
REQUEST_ERRORS = (HTTPException, OSError, RuntimeError, ValueError)


def batches(dois):
    batch = []
    size = 0
    for doi in dois:
        encoded_size = len(quote(doi, safe='')) + 10
        if batch and (size + encoded_size > 4000 or len(batch) >= 90):
            yield batch
            batch, size = [], 0
        batch.append(doi)
        size += encoded_size
    if batch:
        yield batch


def lookup(dois, request=fetch):
    """Repeated DOI filters are ORed. A direct lookup handles filter delimiters."""
    params = {}
    if os.getenv('CROSSREF_MAILTO'):
        params['mailto'] = os.environ['CROSSREF_MAILTO']
    if len(dois) == 1:
        url = API + '/' + quote(dois[0], safe='/')
        if params:
            url += '?' + urlencode(params)
        try:
            items = [request(url)]
        except HTTPError as exc:
            if exc.code == 404:
                exc.close()
                return {}
            raise
    else:
        params.update(filter=','.join('doi:' + doi for doi in dois), rows=len(dois), select=FIELDS)
        items = request(API + '?' + urlencode(params)).get('items')
        if not isinstance(items, list):
            raise ValueError('Invalid Crossref result list')
    wanted = set(dois)
    result = {}
    for item in items:
        doi = str(item.get('DOI', '')).strip().casefold()
        count = item.get('is-referenced-by-count')
        if doi in wanted and type(count) is int and count >= 0:
            result[doi] = count
    return result


def write_records(path, records):
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as handle:
        # One record per line keeps weekly changes reviewable.
        handle.write('{"source":"Crossref","records":{\n')
        handle.write(',\n'.join(json.dumps(doi) + ':' + json.dumps(records[doi], separators=(',', ':'))
                                 for doi in sorted(records)))
        handle.write('\n}}\n')
    os.replace(handle.name, path)


def refresh(root, today, request=fetch, pause=time.sleep):
    path = root / 'data' / 'citations.json'
    records = json.loads(path.read_text(encoding='utf-8'))['records'] if path.exists() else {}
    dois = {paper['doi'] for paper in catalog(root)['papers'] if paper['doi']}
    pending = sorted(doi for doi in dois if records.get(doi, {}).get('checked') != today)
    bulk = [doi for doi in pending if ',' not in doi and ':' not in doi]
    singles = [doi for doi in pending if ',' in doi or ':' in doi]
    failed = set()
    consecutive_errors = 0
    updated = 0

    def check(group):
        nonlocal consecutive_errors, updated
        try:
            counts = lookup(group, request)
        except REQUEST_ERRORS as exc:
            failed.update(group)
            print(f'Crossref request failed for {len(group)} DOI(s): {exc}', file=sys.stderr, flush=True)
            # A rejected batch may contain an unsupported filter value.
            if isinstance(exc, HTTPError) and exc.code in {400, 414} and len(group) > 1:
                singles.extend(group)
                consecutive_errors = 0
            else:
                consecutive_errors += 1
                response = exc.__cause__ if isinstance(exc.__cause__, HTTPError) else exc
                if isinstance(response, HTTPError) and response.code == 429:
                    consecutive_errors = 3  # fetch already retried or received a long Retry-After.
            if isinstance(exc, HTTPError):
                exc.close()
        else:
            consecutive_errors = 0
            failed.difference_update(group)
            for doi, count in counts.items():
                records[doi] = {'count': count, 'checked': today}
            updated += len(counts)
            if len(group) > 1:
                singles.extend(doi for doi in group if doi not in counts)
        pause(1)

    for number, group in enumerate(batches(bulk), 1):
        check(group)
        if updated and number % 12 == 0:
            write_records(path, records)
            print(f'Crossref: refreshed {updated} of {len(pending)} DOI(s).', flush=True)
        if consecutive_errors >= 3:
            break
    for doi in singles:
        if consecutive_errors >= 3:
            break
        check([doi])
    if updated:
        write_records(path, records)
    current = sum(records.get(doi, {}).get('checked') == today for doi in dois)
    known = sum(doi in records for doi in dois)
    print(f'Crossref: {current}/{len(dois)} DOI(s) checked on {today}. '
          f'{known - current} retain a previous count, {len(dois) - known} have no count.', flush=True)
    if failed:
        raise RuntimeError('Some Crossref requests failed. Successful updates and older counts were preserved.')
    return current


if __name__ == '__main__':
    refresh(DEFAULT_ROOT, datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat())
