import hashlib
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import build_site


class PublicSiteTest(unittest.TestCase):
    def test_build_preserves_curated_ids_and_separates_backfill_from_new_papers(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)

            def put(name, content):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(content), encoding='utf-8')

            def entry(doi, title):
                return dict(doi=doi, title=title, journal='Example', date='2026-12-01',
                            authors=['First Author'], year=2026, scope='related_filtered')

            selected = entry('10.1234/Mixed', 'Selected title')
            selected.update(id='existing-bookmark', published='2026-12', topic='Risk communication',
                            why='Editorial reading note', public_file='papers/paper.pdf',
                            note='docs/notes/paper.md')
            same = entry('10.1234/MIXED', 'Source title')
            same['fulltext_url'] = 'https://example.org/fulltext'
            other = entry('10.1234/other', 'Corrected title')
            older = entry('10.1234/older', 'Only in an older weekly issue')
            backfill = entry('10.1234/past', 'Late entry')
            backfill['date'] = '2026-11-28'
            current = dict(as_of='2026-12-07', window_start='2026-12-01', window_end='2026-12-07',
                           papers=[same, other], backfill=[backfill])
            put('config/advisor-journals.json', [])
            put('data/reading.json', [selected])
            put('data/weeks/2026-11-30.json', {'papers': [older]})
            put('data/archive/2026-12.json', [{**other, 'title': 'Old title'}])
            put('data/current.json', current)
            put('papers/paper.pdf', 'fixture')
            put('docs/notes/paper.md', 'fixture')
            for name in build_site.STATIC_FILES:
                put('site/' + name, 'public site')
            put('site/unlisted.txt', 'draft')

            output = root / 'output'
            result = build_site.build(root, output)
            records = {p['doi']: p for p in result['papers']}
            self.assertEqual(len(records), 4)
            existing = records['10.1234/mixed']
            self.assertEqual(existing['title'], 'Selected title')
            self.assertEqual(existing['id'], 'existing-bookmark')
            self.assertEqual(existing['date'], '2026-12')
            self.assertEqual(existing['fulltext'], same['fulltext_url'])
            self.assertTrue(existing['pdf'].endswith('/papers/paper.pdf'))
            self.assertTrue(existing['note'].endswith('/docs/notes/paper.md'))
            self.assertEqual(records[other['doi']]['title'], other['title'])
            self.assertEqual(result['weeklyIds'], ['existing-bookmark', hashlib.sha256(other['doi'].encode()).hexdigest()[:20]])
            self.assertTrue((output / 'demo/index.html').is_file())
            self.assertFalse((output / 'unlisted.txt').exists())
            self.assertEqual(json.loads((output / 'data.js').read_text().split(' = ', 1)[1].removesuffix(';\n')), result)

    def test_attachment_must_exist_inside_the_public_directory(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'papers').mkdir()
            (root / 'draft.pdf').touch()
            for path in ['papers/missing.pdf', 'draft.pdf', 'papers/../draft.pdf']:
                with self.subTest(path=path), self.assertRaises(ValueError):
                    build_site.attachment_url(root, path, 'papers', '.pdf', 'https://example.org/')

    def test_rejects_non_public_link_protocols_and_embedded_credentials(self):
        for url in ['file:///local/paper.pdf', 'javascript:alert(1)', 'https://u:pass@example.org/paper']:
            with self.subTest(url=url), self.assertRaises(ValueError):
                build_site.public_url(url)


if __name__ == '__main__':
    unittest.main()
