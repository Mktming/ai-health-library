import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'scripts'))
from weekly_observations import automatic_story, weekly_observation


class WeeklyObservationTest(unittest.TestCase):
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
            self.assertEqual(following['items'][0]['papers'],['new'])
            self.assertIn('1 篇',following['items'][0]['finding'])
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

    def test_evidence_outranks_title_counts_and_stays_attached_to_its_paper(self):
        week = {i:{'title':'Telemedicine in primary care','id':i} for i in ('a','b','c')}
        sample = {'title':'Chatbots for health information','titleZh':'健康信息对话助手','id':'d',
                  'abstractLicenseUrl':'https://creativecommons.org/licenses/by/4.0/',
                  'abstractEn':'Methods We assigned a scenario. Results Participants reported an intention.',
                  'abstractZh':'方法 参与者阅读模拟对话。结果 参与者报告了向医生咨询的意愿。'}
        week['d'] = sample
        week['other'] = {**sample,'id':'other','title':'Retraction: Chatbots for medical advice'}
        story = automatic_story(week)
        self.assertEqual(story['headline'],'健康对话助手')
        self.assertEqual(story['sections'][0]['papers'],['d'])
        self.assertIn('参与者报告了向医生咨询的意愿。',str(story))
        del sample['abstractLicenseUrl']
        self.assertNotIn('向医生咨询的意愿',str(automatic_story(week)))
        self.assertIsNone(automatic_story({'old':week['other']}))
