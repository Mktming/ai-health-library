import json
from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import translate_library as translation
from translation_qa import check_numbers
from translation_server import HyMT


class TranslationTests(unittest.TestCase):
    def test_quantities_and_p_value(self):
        source='Among 1,800 participants, 12.5% improved (P < .001; 95% CI −2.3 to −0.4).'
        result='在 1800 名参与者中，12.5% 有所改善（P＜0.001；95% CI：−2.3 至 −0.4）。'
        self.assertFalse(check_numbers(source,result))
        self.assertTrue(check_numbers(source,result.replace('P＜','P＝')))
        self.assertTrue(check_numbers(source,result.replace('12.5%','125%')))
        self.assertTrue(check_numbers(source,result.replace('−0.4','0.4')))
        self.assertFalse(check_numbers('2 million records.','共 200 万条记录。'))
        self.assertTrue(check_numbers('Difference −1.7%; β=−.45.','差异为 1.7%，β=.45。'))
        self.assertFalse(check_numbers('An increase of 2.60%-points.','上升 2.60 个百分点。'))
        self.assertFalse(check_numbers('Thirty-four local models.','34 个本地模型。'))
        self.assertFalse(check_numbers('Twenty-one players (all p > .05).','21 名选手，所有 P 值均大于 0.05。'))
        self.assertFalse(check_numbers('Over the past six decades.','过去六十年。'))
        self.assertFalse(check_numbers('In volumes 108455, 172.','在 108455，172 卷中。'))
        self.assertFalse(check_numbers('β = − 0 . 39','β=−0.39'))

    def test_title_hash_and_retries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); folder=root/'data/translations'
            args=SimpleNamespace(field='title',reviewed_only=False,hymt=False,hymt_url=None,
                                 issues=root/'issues.json',model_dir=None,threads=1)
            orig='User trust'; key='10.1000/abc'; source=[(key,orig)]
            with patch.object(translation,'translated_rows',return_value=source), patch.object(translation,'Translator') as engine:
                engine.return_value.translate.return_value=['用户信任']
                with ExitStack() as resources:
                    self.assertEqual(translation.run(root,args,resources),0)
                    self.assertEqual(translation.run(root,args,resources),0)
                engine.assert_called_once()
                self.assertEqual(translation.read_records(folder)[key]['title_hash'],translation.fingerprint(orig))
                (root/'config').mkdir()
                reviewed={key:{'title_hash':translation.fingerprint(orig),'title_zh':'使用者的信任'}}
                (root/'config/reviewed-zh-titles.json').write_text(json.dumps(reviewed))
                args.reviewed_only=True
                with ExitStack() as resources:
                    translation.run(root,args,resources)
                self.assertEqual(translation.read_records(folder)[key]['title_zh'],'使用者的信任')
                source[0]=(key,orig+' and privacy')
                with ExitStack() as resources:
                    translation.run(root,args,resources)
                self.assertNotEqual(translation.read_records(folder)[key]['title_hash'],translation.fingerprint(source[0][1]))

    def test_invalid_wording_and_local_server_address(self):
        self.assertTrue(translation.quality_issue('Diabetic retinopathy','糖尿病肾上腺病'))
        self.assertFalse(translation.quality_issue('Diabetic retinopathy','糖尿病视网膜病变'))
        self.assertTrue(translation.quality_issue('Income and labor','原始内容存档于二〇一八年'))
        self.assertTrue(translation.quality_issue('The study found…','[INCOMPLETE]'))
        source='This study was not able to demonstrate noninferiority of deep learning.'
        self.assertTrue(translation.quality_issue(source,'本研究未能证明深度学习更优。'))
        self.assertFalse(translation.quality_issue(source,'本研究未能证实深度学习的非劣效性。'))
        with self.assertRaises(ValueError):
            HyMT('https://unrelated.example')

    def test_runtime_failure_checkpoints_good_rows_and_hides_bad_translation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/'data/translations'
            good='The sample included 40 participants.'
            bad='The study included 120 people.'
            translation.write_batch(folder,{'b':{'abstract_hash':translation.fingerprint(bad),'abstract_zh':'共 20 人。'}})
            args=SimpleNamespace(field='abstract',reviewed_only=False,hymt=False,hymt_url='http://localhost',
                                 issues=root/'issues.json',model_dir=None,threads=1)
            with patch.object(translation,'translated_rows',return_value=[('a',good),('b',bad)]), \
                 patch.object(translation,'Translator') as primary,patch('translation_server.HyMT') as strong:
                primary.return_value.translate.return_value=['样本包含 40 名参与者。','共 20 人。']
                strong.return_value.translate.side_effect=ConnectionError('retry service unavailable')
                with self.assertRaises(ConnectionError),ExitStack() as resources:
                    translation.run(root,args,resources)
            rows=translation.read_records(folder)
            self.assertEqual(rows['a']['abstract_zh'],'样本包含 40 名参与者。')
            self.assertEqual(rows['b']['abstract_zh'],'')

    def test_concurrent_editor_can_replace_pending_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            translation.write_batch(folder,{'x':{'title_zh':'已校对译文'}})
            translation.write_batch(folder,{'x':{'title_zh':''}},expected={'x':{'title_zh':'旧译文'}})
            self.assertEqual(translation.read_records(folder)['x']['title_zh'],'已校对译文')

    def test_weekly_abstracts_prefer_strong_model_and_reuse_previous(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source='Among 40 patients, 25% had symptoms.'
            args=SimpleNamespace(field='abstract',reviewed_only=False,hymt=False,hymt_url='http://localhost',
                                 prefer_hymt_abstracts=True,issues=None,model_dir=None,threads=1)
            with patch.object(translation,'translated_rows',return_value=[('a',source)]), \
                 patch.object(translation,'Translator') as argos,patch('translation_server.HyMT') as strong:
                strong.return_value.translate.return_value=['40 名患者中，25% 有症状。']
                with ExitStack() as resources:
                    self.assertEqual(translation.run(root,args,resources),0)
                    self.assertEqual(translation.run(root,args,resources),0)
                strong.return_value.translate.assert_called_once()
                argos.assert_not_called()


if __name__=='__main__':
    unittest.main()
