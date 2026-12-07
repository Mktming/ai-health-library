from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import update_health_news as news


START = date(2026, 12, 1)
END = date(2026, 12, 7)


def row(heading, body='该机构公布了临床试点的具体安排。', region='国内', url=None, day='2026-12-05'):
    return dict(date=day, source='中国新闻网' if region == '国内' else 'NHS England',
                region=region, heading=heading, body=body, url=url or 'https://example.org/' + heading)


class NewsTest(unittest.TestCase):
    def test_publisher_feed_window_topic_original_link_and_opinions(self):
        def item(title='Hospital AI diagnosis launches', link=None, day='Tue, 01 Dec 2026'):
            return (f'<item><title>{title}</title><description>The hospital launched an artificial intelligence tool for clinical imaging.</description>'
                    f'<pubDate>{day} 12:00:00 +0000</pubDate><link>{link or "https://www.england.nhs.uk/story/?utm_source=feed"}</link></item>')
        content = ('<rss><channel>' + item() + item(day='Mon, 30 Nov 2026')
                   + item(link='https://example.com/story/') + item(link='https://www.england.nhs.uk/spons/story/')
                   + item(title='Opinion: AI in hospitals') + '</channel></rss>')
        out = news.feed_news('NHS England', news.FEEDS['NHS England'], START, END, lambda _: content)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['url'], 'https://www.england.nhs.uk/story/')
        self.assertEqual(out[0]['region'], '海外')
        self.assertFalse(news.relevant('A major artificial intelligence update', 'News of a new computer.'))

    def test_domestic_archive_verifies_actual_article_date_and_credit(self):
        page = ('<span id="pubtime_baidu">2026-12-01 12:00</span><span id="source_baidu">来源：中国新闻网</span>'
                '<div class="left_zw"><p>广东省宣布启动面向基层医院的医疗人工智能试点。</p></div><!--正文end-->')
        archive = '<a href="/sh/2026/12-01/123.shtml">广东启动医疗人工智能试点</a>'
        def load(article):
            return news.china_news(START, lambda url: archive if 'scroll-news' in url else article)
        self.assertEqual(load(page)[0]['date'], '2026-12-01')
        self.assertEqual(load(page.replace('2026-12-01 12:00', '2026-11-30 12:00')), [])
        self.assertEqual(load(page.replace('中国新闻网', '外部投稿')), [])

    def test_deduplicates_events_and_favours_both_regions(self):
        release = row('广东发布医疗人工智能发展规划', '广东公布医疗人工智能发展规划，明确基层相关试点。')
        repost = dict(release, source='另一机构', url='https://example.com/second', heading='广东发布医疗人工智能发展规划，新设临床试点')
        international = row('英国医院开始试用放射影像助手', region='海外')
        result = news.select([release, repost, international])
        self.assertEqual(len(result), 2)
        self.assertEqual({r['region'] for r in result}, {'国内', '海外'})
        self.assertLessEqual(len(news.select(result + [dict(release, url=f'https://example.com/{i}',
                                   heading=f'会议{i}') for i in range(10)])), 5)

    def test_translation_preserves_numbers_and_does_not_fabricate_when_offline(self):
        domestic = row('中国医院启动医疗 AI 试点')
        overseas = row('NHS tests artificial intelligence at 12 hospitals', '12 sites have received the software.', region='海外')
        class Translator:
            def translate(self, texts):
                return ['英国 12 家医院试用人工智能', '已经有 3 家医院收到这款软件。']
        self.assertEqual(news.translated([domestic, overseas], Translator), [domestic])
        def unavailable():
            raise OSError('Model unavailable')
        self.assertEqual(news.translated([domestic, overseas], unavailable), [domestic])

    def test_hand_edited_issue_is_untouched_and_shortages_are_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'data').mkdir()
            current = {'as_of': str(END), 'window_start': str(START), 'window_end': str(END)}
            (root/'data/current.json').write_text(json.dumps(current))
            output = root/'week.json'
            data = {'editorial': True, 'news': [row('手工核验的报道')]}
            output.write_text(json.dumps(data))
            with patch.object(news, 'collect', side_effect=AssertionError('Should skip fetch')):
                self.assertEqual(news.update(root, output, None), data)
            old = row('本期仍可使用的报道')
            output.write_text(json.dumps({'news': [old, row('上期报道', day='2026-11-30')]}))
            with patch.object(news, 'collect', return_value=[]):
                result = news.update(root, output, None)
            self.assertEqual(result['news'], [old])
            self.assertIn('海外新闻暂缺', result['coverageNote'])


if __name__ == '__main__':
    unittest.main()
