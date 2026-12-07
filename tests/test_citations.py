import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import update_citations as citations


class CitationTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / 'data').mkdir()
        self.path = self.root / 'data/citations.json'
        self.today = '2026-12-08'

    def refresh(self, dois, request):
        papers = [{'doi': doi} for doi in dois]
        with patch.object(citations, 'catalog', return_value={'papers': papers}):
            return citations.refresh(self.root, self.today, request, pause=lambda _: None)

    def test_only_matching_verified_counts_replace_old_counts(self):
        old = {'count': 9, 'checked': '2026-12-01'}
        fresh = {'count': 3, 'checked': self.today}
        citations.write_records(self.path, {'10/a': old, '10/b': old, '10/fresh': fresh})
        calls = []

        def request(url):
            parts = urlsplit(url)
            calls.append(parts.path)
            if parts.path == '/works':
                query = parse_qs(parts.query)
                self.assertEqual(query['filter'], ['doi:10/a,doi:10/b,doi:10/c'])
                return {'items': [{'DOI': '10/A', 'is-referenced-by-count': 0},
                                  {'DOI': '10/b', 'references-count': 84},
                                  {'DOI': '10/unrelated', 'is-referenced-by-count': 25}]}
            if parts.path == '/works/10/b':
                raise HTTPError(url, 404, 'Missing DOI', {}, None)
            return {'DOI': '10/c', 'is-referenced-by-count': -1}

        self.refresh(['10/a', '10/b', '10/c', '10/fresh', ''], request)
        result = json.loads(self.path.read_text())['records']
        self.assertEqual(result, {'10/a': {'count': 0, 'checked': self.today},
                                  '10/b': old, '10/fresh': fresh})
        self.assertEqual(calls, ['/works', '/works/10/b', '/works/10/c'])

    def test_failed_lookup_preserves_fresh_successes_and_previous_values_for_retry(self):
        old = {'count': 7, 'checked': '2026-12-01'}
        citations.write_records(self.path, {'10/b': old})

        def request(url):
            if urlsplit(url).path == '/works':
                return {'items': [{'DOI': '10/a', 'is-referenced-by-count': 1}]}
            raise URLError('Temporary failure')

        with self.assertRaises(RuntimeError):
            self.refresh(['10/a', '10/b'], request)
        self.assertEqual(json.loads(self.path.read_text())['records']['10/b'], old)
        self.refresh(['10/a', '10/b'], lambda url: {'DOI': '10/b', 'is-referenced-by-count': 11})
        result = json.loads(self.path.read_text())['records']
        self.assertEqual(result, {'10/a': {'count': 1, 'checked': self.today},
                                  '10/b': {'count': 11, 'checked': self.today}})

    def test_punctuation_does_not_change_filter_syntax(self):
        def request(url):
            self.assertIn('/10/legacy%2Cnamespace%3Aarticle', url)
            return {'DOI': '10/legacy,namespace:article', 'is-referenced-by-count': 12}

        self.assertEqual(self.refresh(['10/legacy,namespace:article'], request), 1)


if __name__ == '__main__':
    unittest.main()
