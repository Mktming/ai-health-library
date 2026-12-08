import hashlib
import csv
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import build_site


class PublicSiteTest(unittest.TestCase):
    def test_initial_catalog_preserves_cold_order_sources_and_full_library_facets(self):
        selected = [{'id':f'c{i}', 'source':'精选', 'date':'2019', 'journal':'Medicine',
                     'note':'guide' if i in (3, 10) else ''} for i in range(12)]
        recent = [{'id':f'r{i}', 'source':'期刊追踪', 'date':'2026-12-01' if i < 11 else '1998-02-01',
                   'journal':'Medicine'} for i in range(13)]
        recent[-1].update(annual=True, annualDate='2008-03-24', journal='Archive only')
        data = {'papers':selected + recent, 'weeklyIds':['c11', 'r10'],
                'weeklyObservation':{'digest':{'papers':[{'id':'r11'}]}}}

        preview = build_site.initial_catalog(data, 'data.js?v=abc')
        self.assertEqual(preview['paperCount'], 25)
        self.assertEqual(preview['fullDataUrl'], 'data.js?v=abc')
        self.assertEqual(preview['weeklyObservation'], data['weeklyObservation'])
        self.assertEqual(preview['weeklyIds'], data['weeklyIds'])
        self.assertEqual(preview['facets'], {'years':['2026','2019','1998'], 'annualMonths':['2008-03'],
                                            'journals':['Archive only','Medicine']})
        self.assertEqual(preview['coldOrderIds'][:8], ['c3','r0','r1','c10','r2','r3','c0','r4'])
        self.assertEqual([i for i in preview['coldOrderIds'] if i in data['weeklyIds']], ['r10','c11'])
        self.assertEqual([p['id'] for p in preview['papers']],
                         ['c0','c1','c2','c3','c4','c5','c6','c10','c11',
                          'r0','r1','r2','r3','r4','r5','r6','r7','r10','r11'])
        self.assertCountEqual(preview['coldOrderIds'], [p['id'] for p in preview['papers']])

    def test_reading_guide_follows_the_reviewed_version_and_language(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            data = root / 'data'
            (data / 'abstracts').mkdir(parents=True)
            (root / 'config').mkdir()
            text = 'Participants said they would contact a physician.'
            paper = {'id':'example', 'doi':'10.1111/a', 'title':'An example'}
            record = {'text':text, 'source':'Journal', 'url':'https://example.org/paper'}
            file = data / 'abstracts/0.json'
            file.write_text(json.dumps({paper['doi']:record}))
            note = {'emphasis':['said they would contact a physician'], 'take':'This study measured intent.'}
            guide = {'source_hash':hashlib.sha256(text.encode()).hexdigest(), 'en':note,
                     'zh':{'emphasis':['联系医生'], 'take':'研究记录了参与者的意愿。'}}
            (root / 'config/abstract-reading-guides.json').write_text(json.dumps({paper['doi']:guide}))
            original = paper.copy()
            build_site.add_translations(data, [original])
            self.assertEqual(original['abstractGuide'], {'en':note})
            file.write_text(json.dumps({paper['doi']:{**record, 'text':text+' Further results.'}}))
            corrected = paper.copy()
            build_site.add_translations(data, [corrected])
            self.assertNotIn('abstractGuide',corrected)

    def test_bilingual_metadata_is_bound_to_the_current_source_text(self):
        with TemporaryDirectory() as temp:
            data = Path(temp)
            def shard(name, value):
                directory = data / name
                directory.mkdir()
                (directory / '0.json').write_text(json.dumps(value), encoding='utf-8')
            def digest(text):
                return hashlib.sha256(text.encode()).hexdigest()
            published = {'id':'selected-1','doi':'10.1111/a','title':'Access to clinics'}
            corrected = {'id':'annual-1','doi':'10.1111/b','title':'A corrected title'}
            no_doi = {'id':'official-only','doi':'','title':'Waiting for care'}
            abstract = {'text':'We observed outpatient attendance.', 'source':'Journal',
                        'url':'https://example.org/paper','license':'CC BY 4.0',
                        'license_url':'https://creativecommons.org/licenses/by/4.0/', 'attribution':'The authors'}
            shard('abstracts', {'10.1111/a':abstract,'10.1111/b':abstract})
            shard('translations', {
                '10.1111/a':{'title_zh':'门诊可及性','title_hash':digest(published['title']),
                             'abstract_zh':'我们记录了门诊就诊情况。','abstract_hash':digest(abstract['text'])},
                '10.1111/b':{'title_zh':'旧题','title_hash':digest('An older title'),
                             'abstract_zh':'旧摘要','abstract_hash':digest('Older abstract')},
                'official-only':{'title_zh':'等候就医','title_hash':digest(no_doi['title'])}
            })
            shard('abstract-locations',{'official-only':{'source':'Crossref','url':'https://example.org/reading',
                   'api_url':'https://api.crossref.org/works/example', 'text':'Never mirror this source text'}})
            shard('abstract-keywords',{'official-only':['等候时间']})
            build_site.add_translations(data,[published,corrected,no_doi])
            self.assertEqual(published['title'],'Access to clinics')
            self.assertEqual(published['titleZh'],'门诊可及性')
            self.assertEqual(published['abstractZh'],'我们记录了门诊就诊情况。')
            self.assertEqual(published['abstractEn'],abstract['text'])
            self.assertEqual(published['abstractLicenseUrl'],abstract['license_url'])
            self.assertEqual(published['abstractAttribution'],abstract['attribution'])
            self.assertNotIn('titleZh',corrected)
            self.assertNotIn('abstractZh',corrected)
            self.assertEqual(corrected['abstractUrl'],abstract['url'])
            self.assertEqual(no_doi['titleZh'],'等候就医')
            self.assertEqual(no_doi['abstractKeywordsZh'],['等候时间'])
            self.assertNotIn('text',no_doi['abstractLocation'])
            self.assertNotIn('abstractZh',no_doi)
            self.assertNotIn('abstractEn',no_doi)

    def test_annual_catalog_merges_dois_and_exports_only_missing_public_texts(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            data = root / 'data'
            folder = data / 'advisor-year/2026-12-07'
            folder.mkdir(parents=True)
            (root / 'config').mkdir()
            (root / 'site').mkdir()
            for name in build_site.STATIC_FILES:
                (root / 'site' / name).write_text('static')
            def put(path, value):
                path.write_text(json.dumps(value))
            def entry(doi, title, date):
                return {'doi': doi, 'journal': 'MIS Quarterly', 'title': title, 'date': date, 'authors': ['A, B']}
            shared = entry('10.1234/mixed', 'Shared', '2026-12-01')
            backed = entry('10.1234/backed', 'Public text', '2026-07-03')
            missing = entry('10.1234/missing', '=quoted,"中文"', '2026-10-03')
            put(data / 'current.json', {'as_of':'2026-12-07', 'window_start':'2026-12-01',
                                       'window_end':'2026-12-07', 'papers':[shared]})
            put(data / 'reading.json', [{**shared,'id':'bookmark','published':'2026-12','year':2026}])
            put(data / 'citations.json', {'source':'Crossref', 'records':{
                shared['doi']:{'count':24,'checked':'2026-12-07'},
                backed['doi']:{'count':0,'checked':'2026-12-07'},
            }})
            put(root / 'config/advisor-journals.json', [{'id':'utd24','label':'UTD24','journals':['MIS Quarterly']}])
            put(root / 'config/search-terms.json', [])
            put(root / 'config/journal-search-aliases.json', {})
            put(folder / 'catalog.json', [
                {**shared,'doi':'10.1234/MIXED','fulltext_url':'https://example.org/author.pdf',
                 'fulltext_source':'Institutional repository','fulltext_version':'accepted manuscript'},
                {**backed, 'fulltext_url':'https://example.org/other.pdf'},
                {**missing, 'wos_status':'Institutional access confirmed. Index unchecked.',
                 'wos_index':'Unchecked', 'institution_access':'Access confirmed',
                 'institution_url':'https://example.org/institution/read'},
                {**entry('', 'Official association paper', '2026-09-01'), 'url':'https://example.org/issue/article'}])
            counts = {'total':4,'withFulltext':2,'missing':2}
            put(folder / 'manifest.json', {'start':'2025-12-08','end':'2026-12-07', **counts,
                'journals':[{'name':'MIS Quarterly',**counts}]})
            dest = root / 'output'
            built = build_site.build(root, dest)
            self.assertEqual(len(built['papers']),4)
            self.assertEqual(built['weeklyIds'],['bookmark'])
            selected = next(p for p in built['papers'] if p['id']=='bookmark')
            self.assertEqual((selected['citationCount'],selected['citationCheckedAt']), (24,'2026-12-07'))
            by_doi = {p['doi']:p for p in built['papers']}
            self.assertEqual(by_doi[backed['doi']]['citationCount'],0)
            self.assertNotIn('citationCount',by_doi[missing['doi']])
            self.assertNotIn('citationCount',by_doi[''])
            self.assertEqual(selected['source'],'精选')
            self.assertEqual(selected['fulltextVersion'],'accepted manuscript')
            self.assertEqual(selected['annualDate'],'2026-12-01')
            self.assertEqual(built['annual']['missing'],2)
            subscriber_paper = next(p for p in built['papers'] if p.get('institutionUrl'))
            self.assertEqual(subscriber_paper['doi'], missing['doi'])
            self.assertEqual(subscriber_paper['institutionUrl'], 'https://example.org/institution/read')
            self.assertFalse(subscriber_paper.get('pdf') or subscriber_paper.get('fulltext'))
            path = dest / 'advisor-missing-fulltext.csv'
            self.assertTrue(path.read_bytes().startswith(b'\xef\xbb\xbf'))
            with path.open(encoding='utf-8-sig',newline='') as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([r['DOI'] for r in rows],['10.1234/missing',''])
            self.assertEqual(rows[1]['DOI 或官方文章页'],'https://example.org/issue/article')
            self.assertEqual(rows[0]['题名'],"'=quoted,\"中文\"")
            self.assertEqual(rows[0]['深大荔园学术检索'], 'https://ss.zhizhen.com/s?sw=10.1234%2Fmissing')
            self.assertEqual(rows[1]['深大荔园学术检索'], 'https://ss.zhizhen.com/s?sw=Official%20association%20paper')
            self.assertEqual(rows[0]['Web of Science 核查状态'], 'Unchecked')
            self.assertEqual(rows[0]['深大订阅全文核查'], 'Access confirmed')
            self.assertEqual(rows[1]['深大订阅全文核查'], '未登记核查结果')
            self.assertNotIn('holdingsLookup', selected)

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

            pdf_bytes = b'%PDF-1.7\nReviewed test attachment\n'
            selected = entry('10.1234/Mixed', 'Selected title')
            selected.update(id='existing-bookmark', published='2026-12', topic='Risk communication',
                            why='Editorial reading note', public_file='papers/paper.pdf',
                            note='docs/notes/paper.md', attribution='© The authors',
                            permission='CC BY 4.0', license_url='https://creativecommons.org/licenses/by/4.0/',
                            sha256=hashlib.sha256(pdf_bytes).hexdigest())
            same = entry('10.1234/MIXED', 'Source title')
            same['fulltext_url'] = 'https://example.org/fulltext'
            other = entry('10.1234/other', 'Corrected title')
            older = entry('10.1234/older', 'Only in an older weekly issue')
            backfill = entry('10.1234/past', 'Late entry')
            backfill['date'] = '2026-11-28'
            current = dict(as_of='2026-12-07', window_start='2026-12-01', window_end='2026-12-07',
                           papers=[same, other], backfill=[backfill])
            put('config/advisor-journals.json', [])
            put('config/search-terms.json', [])
            put('config/journal-search-aliases.json', {})
            put('data/reading.json', [selected])
            put('data/reviewed-fulltext.json', {
                older['doi']: {'url':'https://example.org/open/article','source':'Author archive','version':'Accepted manuscript'},
                same['doi'].lower(): {'url':'https://example.org/alternative','source':'Author archive','version':'Preprint'},
            })
            put('data/weeks/2026-11-30.json', {'papers': [older]})
            put('data/archive/2026-12.json', [{**other, 'title': 'Old title'}])
            put('data/current.json', current)
            put('papers/unlisted.pdf', 'not in the public reading manifest')
            (root / 'papers/paper.pdf').write_bytes(pdf_bytes)
            put('docs/notes/paper.md', 'fixture')
            for name in build_site.STATIC_FILES:
                put('site/' + name, 'public site')
            (root / 'site/index.html').write_text('<script src="initial.js" defer></script>')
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
            self.assertEqual(existing['pdf'], './papers/paper.pdf')
            self.assertEqual((output / 'papers/paper.pdf').read_bytes(), pdf_bytes)
            self.assertFalse((output / 'papers/unlisted.pdf').exists())
            self.assertEqual(existing['pdfAttribution'], selected['attribution'])
            self.assertEqual(existing['pdfLicenseUrl'], selected['license_url'])
            self.assertTrue(existing['note'].endswith('/docs/notes/paper.md'))
            self.assertEqual(records[other['doi']]['title'], other['title'])
            self.assertEqual(records[older['doi']]['fulltext'], 'https://example.org/open/article')
            self.assertEqual(records[older['doi']]['fulltextVersion'], 'Accepted manuscript')
            self.assertEqual(result['weeklyIds'], ['existing-bookmark', hashlib.sha256(other['doi'].encode()).hexdigest()[:20]])
            self.assertTrue((output / 'demo/index.html').is_file())
            self.assertFalse((output / 'unlisted.txt').exists())
            self.assertEqual(json.loads((output / 'data.js').read_text().split(' = ', 1)[1].removesuffix(';\n')), result)
            full_version = hashlib.sha256((output / 'data.js').read_bytes()).hexdigest()[:12]
            initial = (output / 'initial.js').read_bytes()
            initial_version = hashlib.sha256(initial).hexdigest()[:12]
            self.assertIn(f'src="initial.js?v={initial_version}"', (output / 'index.html').read_text())
            preview = json.loads(initial.decode().split(' = ', 1)[1].removesuffix(';\n'))
            self.assertEqual(preview, build_site.initial_catalog(result, f'data.js?v={full_version}'))
            (root / 'papers/paper.pdf').write_bytes(b'Unreviewed replacement')
            with self.assertRaisesRegex(ValueError, 'differs from the reviewed version'):
                build_site.build(root, output)
            self.assertEqual((output / 'papers/paper.pdf').read_bytes(), pdf_bytes)

    def test_attachment_must_exist_inside_the_public_directory(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'papers').mkdir()
            (root / 'draft.pdf').touch()
            (root / 'papers/linked.pdf').symlink_to(root / 'draft.pdf')
            for path in ['papers/missing.pdf', 'draft.pdf', 'papers/../draft.pdf', 'papers/linked.pdf']:
                with self.subTest(path=path), self.assertRaises(ValueError):
                    build_site.attachment_url(root, path, 'papers', '.pdf', 'https://example.org/')

    def test_rejects_non_public_link_protocols_and_embedded_credentials(self):
        for url in ['file:///local/paper.pdf', 'javascript:alert(1)', 'https://u:pass@example.org/paper']:
            with self.subTest(url=url), self.assertRaises(ValueError):
                build_site.public_url(url)


if __name__ == '__main__':
    unittest.main()
