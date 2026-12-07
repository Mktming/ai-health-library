import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'scripts'))
from weekly_observations import weekly_observation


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
