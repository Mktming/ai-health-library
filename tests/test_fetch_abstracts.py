import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import fetch_abstracts as abstracts
from publisher_abstracts import AbstractSection, publisher_target
from repec_abstracts import read_feed


class SourceMetadataTest(unittest.TestCase):
    def test_version_licence_and_translation(self):
        def rights(name, version='vor', start='2020-01-01'):
            return abstracts.crossref_license({'license':[{
                'URL': 'https://creativecommons.org/licenses/'+name+'/4.0/',
                'content-version':version, 'start':{'date-time':start},
            }]})
        self.assertEqual(rights('by-nc', 'VoR')['license'], 'CC BY-NC 4.0')
        self.assertFalse(rights('by-nd'))
        self.assertFalse(rights('by', 'am'))
        self.assertFalse(rights('by', start='9999-12-31'))

    def test_catalogue_scope_and_truncated_index(self):
        batch={'results':[
            {'id':'https://openalex.org/W1','doi':'https://doi.org/10.1/a',
             'abstract_inverted_index':{'Truncated':[0],'sentence':[1]}},
            {'id':'https://openalex.org/W2','doi':'https://doi.org/10.1/b','abstract_inverted_index':None},
        ]}
        with patch.object(abstracts, 'load_url', return_value=batch):
            result = abstracts.load_batch('OpenAlex', ['10.1/a'], Path('.'))
        self.assertEqual(list(result), ['10.1/a'])
        self.assertEqual(result['10.1/a']['text'], '')
        self.assertEqual(abstracts.restore({'only':[0],'third':[2]}), '')

    def test_article_section_ends_before_body(self):
        page = AbstractSection()
        page.feed('<meta name="citation_doi" content="10.1/A"><section data-title="Abstract">'
                  '<h2>Abstract</h2><p>We test this question in <i>two</i> studies.</p>'
                  '</section><section data-title="Results">Private body text</section>')
        self.assertTrue(page.finished)
        self.assertEqual(page.dois, {'10.1/a'})
        self.assertIn('two', ''.join(page.text))
        self.assertNotIn('Private body', ''.join(page.text))
        self.assertIsNone(publisher_target({'url':'https://aisel.aisnet.org.example.com/article'}))

    def test_arxiv_abstract_uses_the_author_version_and_its_own_rights(self):
        paper={'doi':'10.1/a','title':'A hospital scheduling model','fulltext':'https://arxiv.org/pdf/2501.12345'}
        metadata={'data':{'attributes':{
            'doi':'10.48550/arxiv.2501.12345','titles':[{'title':paper['title']}],
            'descriptions':[{'descriptionType':'Other','description':'Journal reference supplied.'},
                            {'descriptionType':'Abstract','description':'Authors describe their hospital scheduling model.'}],
            'rightsList':[{'rightsUri':'https://arxiv.org/licenses/nonexclusive-distrib/1.0/'}],
        }}}
        self.assertEqual(abstracts.preprint_target(paper),'2501.12345')
        with patch.object(abstracts,'load_url',return_value=metadata):
            record=abstracts.preprint_abstract(paper,'2501.12345',Path('.'))
            self.assertEqual(record['text'],'Authors describe their hospital scheduling model.')
            self.assertNotIn('license_url',record)
            self.assertFalse(abstracts.preprint_abstract({**paper,'title':'Different research'},'2501.12345',Path('.')))

    def test_repec_matches_both_doi_and_title(self):
        fields = ('Template-type: ReDIF-Article 1.0\nTitle: An article on hospitals\n'
                  'X-DOI: 10.1/A\nAbstract: This study compares hospitals\n and clinics.\n'
                  'Handle: RePEc:eee:jbrese:test\n')
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'articles.rdf'
            path.write_text(fields)
            result=read_feed(path, {'10.1/a':'An article on hospitals'}, abstracts.plain)
            self.assertEqual(result['10.1/a']['text'], 'This study compares hospitals and clinics.')
            self.assertFalse(read_feed(path, {'10.1/a':'Entirely different work'}, abstracts.plain))
            self.assertFalse(read_feed(path, {'10.1/b':'An article on hospitals'}, abstracts.plain))
