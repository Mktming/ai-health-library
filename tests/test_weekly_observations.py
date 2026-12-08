import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'scripts'))
from weekly_observations import digest_feature, latest_reviewed_observation, pick_papers, weekly_observation


class WeeklyObservationTest(unittest.TestCase):
    def test_public_observation_keeps_last_reviewed_week_until_next_feature_is_ready(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            data = root / 'data'
            for folder in ('weeks','weekly-observations','weekly-news'):
                (data / folder).mkdir(parents=True)
            papers = {}

            def write(folder, day, content):
                (data / folder / (day + '.json')).write_text(json.dumps(content))

            def edition(start, day):
                sources = [f'10/{day}/{i}' for i in range(5)]
                for doi in sources:
                    papers[doi] = {'id':doi, 'title':'AI in clinical diagnosis'}
                picks = [{'doi':doi,'heading':'选题','body':'解读'} for doi in sources]
                news = [{'url':f'https://example.org/{day}/{i}', 'date':day, 'source':'媒体',
                         'region':'国内' if i%2 else '海外','heading':'报道','body':'说明'} for i in range(5)]
                source_ids = sources + [n['url'] for n in news]
                feature = {'headline':day, 'lead':['导语'], 'sections':[{'heading':'小标题',
                           'paragraphs':[{'text':'正文','sources':source_ids}]}]}
                snapshot = {'as_of':day,'window_start':start,'window_end':day,'papers':[{'doi':doi} for doi in sources]}
                write('weeks',day,snapshot)
                return snapshot, {'reviewed':True,'papers':picks,'feature':feature}, {'editorial':True,'news':news}

            old, old_copy, old_news = edition('2026-12-01','2026-12-07')
            current, copy, news = edition('2026-12-08','2026-12-14')
            future, future_copy, future_news = edition('2026-12-15','2026-12-21')
            write('weekly-observations',future['as_of'],future_copy)
            write('weekly-news',future['as_of'],future_news)
            self.assertIsNone(latest_reviewed_observation(root,current,papers))
            write('weekly-observations',old['as_of'],old_copy)
            write('weekly-news',old['as_of'],old_news)
            for article, headlines in [
                ({}, news), ({**copy,'reviewed':False},news), ({**copy,'feature':{}},news),
                ({**copy,'papers':copy['papers'][:4]},news), (copy,{**news,'editorial':False}),
                (copy,{**news,'news':news['news'][:4]}),
                (copy,{**news,'news':[{**n,'region':'国内'} for n in news['news']]}),
                (copy,{**news,'news':[{**n,'url':n['url']+'/corrected'} for n in news['news']]}),
            ]:
                with self.subTest(article=article, headlines=headlines):
                    write('weekly-observations',current['as_of'],article)
                    write('weekly-news',current['as_of'],headlines)
                    public = latest_reviewed_observation(root,current,papers)
                    self.assertEqual((public['weekStart'],public['weekEnd']),('2026-12-01','2026-12-07'))
                    self.assertEqual(public['digest']['feature']['headline'],old['as_of'])
                    self.assertEqual(public['digest']['news'],old_news['news'])
            write('weekly-observations',current['as_of'],copy)
            write('weekly-news',current['as_of'],news)
            public = latest_reviewed_observation(root,current,papers)
            self.assertTrue(public['reviewed'])
            self.assertEqual((public['weekStart'],public['weekEnd']),('2026-12-08','2026-12-14'))
            self.assertEqual(public['digest']['feature']['headline'],current['as_of'])

    def test_feature_resolves_selected_sources_and_rejects_incomplete_or_stale_references(self):
        url = 'https://example.org/News/Event'
        week = {'10/x':{'id':'first'}, '10/y':{'id':'second'}}
        digest = {'papers':[{'id':'first'}], 'news':[{'url':url}]}
        paragraph = {'text':'论文测试的场景与医院里遇到的不同。', 'sources':['10/X',url,'10/x']}
        story = {'headline':'谁来核对回答？', 'lead':['从病例开始。'],
                 'sections':[{'heading':'诊室里的下一步','paragraphs':[paragraph]}]}
        result = digest_feature(story,week,digest)
        self.assertEqual(result['sections'][0]['paragraphs'][0]['sources'], ['first',url])
        self.assertNotIn('paper',result['sections'][0])
        story['sections'][0]['paper'] = '10/X'
        self.assertEqual(digest_feature(story,week,digest)['sections'][0]['paper'],'first')
        for other in ('10/y',url):
            story['sections'][0]['paper'] = other
            self.assertIsNone(digest_feature(story,week,digest))
        story['sections'][0]['paper'] = '10/x'
        story['sections'].append({'heading':'另一节','paragraphs':[{'text':'该期论文','sources':['10/x']}]})
        paragraph['sources'] = [url]
        self.assertIsNone(digest_feature(story,week,digest))
        story['sections'].pop()
        for sources in (['10/x'], ['10/x',url,'10/y'], ['10/x',url.lower()]):
            with self.subTest(sources=sources):
                paragraph['sources'] = sources
                self.assertIsNone(digest_feature(story,week,digest))

    def test_translated_abstract_keeps_labels_highlights_and_a_single_final_reference(self):
        paragraphs = [
            {'label':'方法', 'text':'研究纳入四人。', 'highlight':'原文中没有这句话'},
            {'label':'结果', 'text':'所有结果已有复核。', 'highlight':'已有复核', 'sources':['10/x']},
        ]
        story = {'headline':'本周论文摘要', 'lead':['导语'], 'sections':[
            {'paper':'10/x', 'heading':'研究题名', 'paragraphs':paragraphs}]}
        week = {'10/x':{'id':'x'}}
        feature = digest_feature(story,week,{'papers':[{'id':'x'}], 'news':[]})
        self.assertEqual(feature['sections'][0]['paragraphs'], [
            {'text':'研究纳入四人。', 'label':'方法', 'sources':[]},
            {**paragraphs[1], 'sources':['x']},
        ])

    def test_only_this_weeks_papers_can_support_an_observation(self):
        current = {'as_of':'2026-12-07','window_start':'2026-12-01','window_end':'2026-12-07',
                   'papers':[{'doi':'10.1/new'}], 'backfill':[{'doi':'10.1/old'}]}
        papers = {'10.1/new':{'title':'Telemedicine in primary care','id':'new'},
                  '10.1/old':{'title':'Telehealth for older adults','id':'old'}}
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / 'data/weekly-observations'
            folder.mkdir(parents=True)
            note = {'title':'居家照护','finding':'观察','question':'讨论问题','dois':['10.1/new']}
            (folder/'2026-12-07.json').write_text(json.dumps([note,{**note,'dois':['10.1/old']}]))
            edition = weekly_observation(root,current,papers)
            self.assertEqual(edition['mode'],'editorial')
            self.assertEqual([item['papers'] for item in edition['items']],[['new']])
            following = weekly_observation(root,{**current,'as_of':'2026-12-14'},papers)
            self.assertEqual(following['mode'],'automatic')
            self.assertEqual([p['id'] for p in following['digest']['papers']],['new'])
            empty = weekly_observation(root,{**current,'papers':[]},papers)
            self.assertFalse(empty['items'])
            self.assertIsNone(empty['story'])

    def test_editorial_article_is_bound_to_all_its_sources(self):
        current = {'as_of':'2026-12-07', 'window_start':'2026-12-01', 'window_end':'2026-12-07',
                   'papers':[{'doi':'10.1/a'}, {'doi':'10.1/b'}]}
        papers = {f'10.1/{key}':{'title':'Telemedicine in primary care', 'id':key} for key in ('a','b')}
        story = {'headline':'什么改变了就医意愿？', 'lead':['开篇'], 'closing':['追问'],
                 'sections':[{'heading':'第一个实验','paragraphs':['发现'],'dois':['10.1/A']},
                             {'paragraphs':['另一种测法'],'dois':['10.1/a','10.1/b']}]}
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / 'data/weekly-observations'
            folder.mkdir(parents=True)
            (folder/'2026-12-07.json').write_text(json.dumps(story))
            result = weekly_observation(root,current,papers)
            article = result['story']
            self.assertEqual(result['mode'],'editorial')
            self.assertEqual(article['headline'],story['headline'])
            self.assertEqual(article['sections'][1],{'heading':'','paragraphs':['另一种测法'],'papers':['a','b']})
            self.assertEqual(result['items'][0]['papers'],['a','b'])
            amended = weekly_observation(root,{**current,'papers':[{'doi':'10.1/a'}]},papers)
            self.assertEqual(amended['mode'],'automatic')
            self.assertNotIn('另一种测法',str(amended))
            self.assertNotIn(story['headline'],str(amended))

    def test_five_weekly_picks_exclude_retractions_and_unrelated_items(self):
        week = {str(i):{'id':str(i),'title':'Telemedicine in primary care','date':'2026-12-07'}
                for i in range(8)}
        week['x'] = {'id':'x','title':'Retraction: Telemedicine in primary care'}
        week['y'] = {'id':'y','title':'Market returns and advertising'}
        week['z'] = {'id':'z','title':'Randomized trial of clinical AI for diagnosis',
                     'titleZh':'临床 AI 随机试验','abstractLicenseUrl':'https://creativecommons.org/licenses/by/4.0/',
                     'abstractZh':'方法 人工复核。结果 研究人员报告了用药差异。'}
        picks = pick_papers(week)
        self.assertEqual(len(picks),5)
        self.assertEqual(picks[0]['id'],'z')
        self.assertIn('研究人员报告了用药差异。',picks[0]['body'])
        self.assertFalse({'x','y'} & {p['id'] for p in picks})
        del week['z']['abstractLicenseUrl']
        self.assertFalse(any(p['body'] for p in pick_papers(week)))

    def test_editorial_digest_deduplicates_and_keeps_only_sources_from_the_issue(self):
        current = {'as_of':'2026-12-07','window_start':'2026-12-01','window_end':'2026-12-07',
                   'papers':[{'doi':'10/a'},{'doi':'10/b'}]}
        papers = {key:{'id':key,'title':'Clinical AI in primary care'} for key in ('10/a','10/b','10/old')}
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for sub in ('weekly-observations','weekly-news'):
                (root/'data'/sub).mkdir(parents=True)
            def put(sub, body):
                (root/'data'/sub/'2026-12-07.json').write_text(json.dumps(body))
            def entry(key):
                return {'doi':key,'heading':'这篇说了什么','body':'这是一段简短的编辑稿。'}
            put('weekly-observations',{'papers':[entry('10/a'),entry('10/a'),entry('10/old')]})
            news = {'date':'2026-12-04','region':'国内','source':'来源','url':'https://example.org/item',
                    'heading':'新闻题名','body':'说明'}
            put('weekly-news',{'news':[news,news,{**news,'date':'2026-11-26','url':'https://example.org/old'}]})
            digest = weekly_observation(root,current,papers)['digest']
            self.assertEqual([item['id'] for item in digest['papers']],['10/a','10/b'])
            self.assertEqual(digest['news'],[news])
            put('weekly-news',{'news':[{**news,'url':'javascript:alert(1)'}]})
            with self.assertRaises(ValueError):
                weekly_observation(root,current,papers)
