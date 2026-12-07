import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import index_abstract_keywords as index


class AbstractKeywordTest(unittest.TestCase):
    def test_index_retains_unchanged_records_and_drops_removed_locations(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = root/'data'
            private = root/'private'
            (root/'config').mkdir()
            (root/'config/search-terms.json').write_text(json.dumps([
                {'en':['empathy'],'zh':['共情']},{'en':['patients'],'zh':['患者']},
            ]))
            index.save_shards(data/'abstract-locations',{'old':{},'new':{}})
            index.save_shards(data/'abstract-keywords',{'old':['门诊'],'removed':['已移除']})
            index.save_shards(private,{'new':{'text':'Empathy in patients.'}})
            with patch.object(index,'Translator',side_effect=AssertionError('unexpected translation')):
                index.run(root,private,None,1)
                result = index.sharded(data/'abstract-keywords')
                self.assertEqual(result,{'old':['门诊'],'new':['共情','患者']})
                index.run(root,private,None,1)
                self.assertEqual(index.sharded(data/'abstract-keywords'),result)
                index.save_shards(private,{'new':{'text':'Empathy.'}})
                index.run(root,private,None,1)
                self.assertEqual(index.sharded(data/'abstract-keywords')['new'],['共情'])

    def test_extracted_terms_are_short_and_stop_at_punctuation(self):
        words = index.candidates('Consent forms; delayed care. This analysis studied patients.')
        self.assertIn('consent forms',words)
        self.assertNotIn('forms delayed',words)
        self.assertNotIn('analysis',words)
        self.assertTrue(all(len(t.split(' ')) <= 2 for t in words))
        self.assertEqual(index.keyword('在患者同意后，我们记录了候诊情况。'),'')
        self.assertEqual(index.keyword('患者同意'),'患者同意')
        self.assertEqual(index.keyword('切拉语Name'),'')

    def test_complete_domain_terms_are_prioritized(self):
        vocabulary = {'large language model':'大语言模型','model':'模型',
                      'oncology':'肿瘤学','adverse events':'不良事件'}
        text = 'A large language model in oncology. Adverse; events were recorded.'
        self.assertEqual(index.glossary_terms(text,vocabulary,3),['大语言模型','肿瘤学'])
