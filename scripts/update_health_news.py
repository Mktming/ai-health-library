"""Collect brief, dated AI-health news from publishers, separately from the paper index."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import date, timedelta
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
import html
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

from render import DEFAULT_ROOT
from translation_qa import check_numbers


FEEDS = {
    'Healthcare Dive': 'https://www.healthcaredive.com/feeds/news/',
    'MedTech Dive': 'https://www.medtechdive.com/feeds/news/',
    'STAT': 'https://www.statnews.com/category/health-tech/feed/',
    'NHS England': 'https://www.england.nhs.uk/feed/',
}
CHINA = 'https://www.chinanews.com.cn'
AI = re.compile(r'人工智能|大模型|智能体|深度学习|机器学习|生成式|智能诊断|智能辅助|蚂蚁阿福|(?<![a-z])AI(?![a-z])|\bLLMs?\b|machine learning|deep learning|artificial intelligence|ChatGPT|Claude|Gemini', re.I)
HEALTH = re.compile(r'医疗|医药|医[院师生学]|看病|临床|健康|药物|制药|新药|诊疗|诊断|护理|影像|肿瘤|癌|患者|病人|慢病|手术|康复|中医|筛查|照护|health|medical|clinician|clinical|doctor|physician|patient|pharma|drug|therap|diagnos|hospital|nurs(?:e|ing)|radiolog|cancer|disease|surgery|imaging|\bFDA\b|\bNHS\b', re.I)
SKIP = re.compile(r'/spons(?:or(?:ed)?)?/|webinar|sponsored|\bopinion[:\s]|^\s*commentary:|in this edition|top .{0,32} news|newsletter:|press release roundup|付费推广|广告专题|一周盘点|股价|矿产资源|建筑遗产', re.I)
ACTION = re.compile(r'发布|印发|推出|上线|启动|实施|通过|批准|部署|试点|公布|开放|接入|计划|规则|政策|成立|获批|监管|研发|开发')
CN_ACTOR = re.compile(r'中国|我[国省市]|浙江|北京|上海|深圳|广东|香港|澳门|台湾|钟南山|蚂蚁|阿里巴巴|腾讯|华为|\bChina\b|\bChinese\b|\bHong Kong\b|\bBeijing\b|\bShanghai\b|\bAlibaba\b|\bTencent\b', re.I)
FOREIGN_ACTOR = re.compile(r'美国|英国|欧洲|德国|法国|日本|韩国|印度|澳大利亚|新加坡|加拿大|欧盟|世界卫生组织|\bFDA\b|\bNHS\b', re.I)
SENTENCES = re.compile(r'(?<=[。！？])|(?<=[.!?])\s+(?=[A-Z“"‘])')
FIELDS = ('date', 'region', 'source', 'url', 'heading', 'body')


def fetch(url):
    request = Request(url, headers={'User-Agent': 'AIHealthLibrary/1.0 (+https://github.com/Mktming/aihealth)'})
    with urlopen(request, timeout=15) as response:
        payload = response.read(3_000_001)
        if len(payload) > 3_000_000:
            raise ValueError('Unexpectedly large news response')
        return payload.decode(response.headers.get_content_charset() or 'utf-8', errors='replace')


def plain(value):
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', value or '')).split())


def original(url, origin):
    parts = urlsplit(urljoin(origin, html.unescape(url or '')))
    if (parts.scheme != 'https' or parts.netloc != urlsplit(origin).netloc
            or not parts.path.strip('/') or parts.username or parts.password):
        return ''
    # These publisher feeds use canonical article paths. Query strings are tracking links.
    return urlunsplit((parts.scheme, parts.netloc, parts.path, '', ''))


def in_window(day, start, end):
    return start <= day <= end


def relevant(heading, body=''):
    story = heading + ' ' + body
    return bool(AI.search(story) and HEALTH.search(story) and not SKIP.search(story))


def region(heading, body, domestic_source):
    for text in (heading, body):
        cn, foreign = CN_ACTOR.search(text), FOREIGN_ACTOR.search(text)
        if cn or foreign:
            return '国内' if cn and (not foreign or cn.start() <= foreign.start()) else '海外'
    return '国内' if domestic_source else '海外'


def short_fact(text, chinese):
    sentences = [s.strip() for s in SENTENCES.split(plain(text)) if s.strip()]
    for sentence in sentences:
        if chinese and 12 <= len(sentence) <= 120:
            return sentence
        if not chinese and 5 <= len(sentence.split()) <= 50:
            return sentence
    return ''


def feed_news(name, url, start, end, get):
    rows = []
    for item in ET.fromstring(get(url)).findall('./channel/item'):
        heading = re.sub(r'^STAT\+\s*:\s*', '', plain(item.findtext('title')))
        summary = plain(item.findtext('description'))
        link = original(item.findtext('link'), url)
        try:
            day = parsedate_to_datetime(item.findtext('pubDate') or '').date()
        except (ValueError, TypeError):
            continue
        if not (link and in_window(day, start, end) and relevant(heading, summary)) or SKIP.search(link):
            continue
        body = short_fact(summary, False)
        if heading and body:
            rows.append(dict(date=day.isoformat(), region=region(heading, body, False),
                             source=name, url=link, heading=heading, body=body))
    return rows


def china_news(day, get):
    archive = day.strftime(CHINA + '/scroll-news/%Y/%m%d/news.shtml')
    rows = []
    seen = set()
    for href, label in re.findall(r'<a\b[^>]*?\bhref=["\']([^"\']+)["\'][^>]*>(.*?)</a>', get(archive), re.I | re.S):
        heading = plain(label)
        url = original(href, CHINA)
        if not url or url in seen or not relevant(heading) or not re.search(r'/\d{4}/\d{2}-\d{2}/\d+\.shtml$', url):
            continue
        seen.add(url)
        try:
            page = get(url)
        except (OSError, ValueError) as exc:
            print(f'News article unavailable ({url}): {exc}', file=sys.stderr)
            continue
        stamp = re.search(r'id=["\']pubtime_baidu["\'][^>]*>\s*(\d{4}-\d{2}-\d{2})', page)
        credit = re.search(r'id=["\']source_baidu["\'][^>]*>(.*?)</span>', page, re.S)
        article = re.search(r'class=["\']left_zw["\'][^>]*>(.*?)(?:<!--正文end|<!--编辑|class=["\']left_name|</article>|</body>)', page, re.S)
        if (not stamp or stamp.group(1) != day.isoformat() or not article or not credit
                or not any(s in plain(credit.group(1)) for s in ('中国新闻网', '中国新闻社'))):
            continue
        facts = []
        for para in re.findall(r'<p\b[^>]*>(.*?)</p>', article.group(1), re.S)[:7]:
            text = re.sub(r'^.{0,35}?日电\s*(?:[（(][^）)]{0,45}[）)])?\s*', '', plain(para))
            facts.extend(s.strip() for s in SENTENCES.split(text) if 14 <= len(s.strip()) <= 110
                         and not re.match(r'^([”’。]|同时，|此外，|对此，|因此，|他(?:说|认为)|这(?:一|些|种))', s.strip()))
        if facts:
            # Prefer a concrete development over scene-setting or a generic opening quote.
            def fact_score(s):
                named_action = re.search(r'.{2,26}(?:印发|宣布|发布|正式启动|推出|上线|开展试点)', s)
                subject_missing = re.match(r'^(?:推动|支持|加强|加快|持续提升|探索|着力)', s)
                return 3 * bool(named_action) + 2 * bool(AI.search(s)) + bool(HEALTH.search(s)) - 4 * bool(subject_missing)
            body = max(facts, key=fact_score)
            body = re.sub(r'[（(](?:下称[：:]?|简称)[^）)]{1,30}[）)]', '', body)
            body = re.sub(r'(印发《[^》]+》)，为.{5,80}(?:根基|基础)。$', r'\1。', body)
            speaker = re.match(r'^([\u4e00-\u9fff]{2,4})[：:]', heading)
            if speaker and speaker[1] not in body:
                body = speaker[1] + '表示，' + body
            rows.append(dict(date=stamp.group(1), region=region(heading, body, '/gj/' not in url),
                             source='中国新闻网', url=url, heading=heading, body=body))
    return rows


def collect(start, end, get=fetch):
    days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    rows = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        work = [(day.isoformat(), pool.submit(china_news, day, get)) for day in days]
        work += [(name, pool.submit(feed_news, name, url, start, end, get)) for name, url in FEEDS.items()]
        for source, result in work:
            try:
                rows.extend(result.result())
            except (OSError, ValueError, ET.ParseError) as exc:
                print(f'News source unavailable ({source}): {exc}', file=sys.stderr)
    return rows


def translated(rows, translator):
    english = [row for row in rows if row['source'] != '中国新闻网']
    chinese = [row for row in rows if row['source'] == '中国新闻网']
    if not english:
        return chinese
    try:
        texts = [row[field] for row in english for field in ('heading', 'body')]
        output = translator().translate(texts)
    except (OSError, RuntimeError, ValueError, ImportError) as exc:
        print(f'English news translation unavailable: {exc}', file=sys.stderr)
        return chinese
    if len(output) != len(texts):
        return chinese
    for i, row in enumerate(english):
        src = texts[2*i:2*i+2]
        dst = [s.strip() for s in output[2*i:2*i+2]]
        if all(re.search(r'[\u4e00-\u9fff]{2}', s) and '[INCOMPLETE]' not in s and
               not check_numbers(original_text, s) for original_text, s in zip(src, dst)):
            for n, text in enumerate(src):
                dst[n] = dst[n].replace('不明确不清', '不明朗')
                if 'ambient scribe' in text.lower():
                    dst[n] = dst[n].replace('环境记录员', '诊室语音记录助手')
                if 'faced questions' in text.lower():
                    dst[n] = re.sub(r'受[到过]了?质疑|遭到质疑', '收到了提问', dst[n])
                if 'breakthrough designation' in text.lower():
                    dst[n] = re.sub('突破性(?:认证|批准|许可)', '突破性器械认定', dst[n])
            chinese.append({**row, 'heading': dst[0].rstrip('。'), 'body': dst[1]})
    return chinese


def tokens(text):
    words = re.findall(r'[a-z0-9]+|[\u4e00-\u9fff]+', text.casefold())
    return {part for word in words for part in
            ([word] if word.isascii() else [word[i:i+2] for i in range(len(word)-1)])}


def same_event(a, b):
    if a['url'] == b['url']:
        return True
    # Compare translated headlines across publishers as well as factual leads.
    titles = [re.sub(r'\W+', '', row['heading']).casefold() for row in (a, b)]
    if min(map(len, titles)) > 8 and (titles[0] in titles[1] or titles[1] in titles[0]):
        return True
    if SequenceMatcher(None, *titles).ratio() >= .73:
        return True
    headline_a, headline_b = map(tokens, titles)
    lead_a, lead_b = (tokens(row['body']) for row in (a, b))
    title_overlap = len(headline_a & headline_b) / max(1, min(len(headline_a), len(headline_b)))
    lead_overlap = len(lead_a & lead_b) / max(1, min(len(lead_a), len(lead_b)))
    return title_overlap >= .6 or (title_overlap >= .30 and lead_overlap >= .36)


def select(rows):
    candidates = sorted(rows, key=lambda row: row['date'], reverse=True)
    picked = []
    while candidates and len(picked) < 5:
        candidates.sort(key=lambda row: (
            sum(p['region'] == row['region'] for p in picked),
            not bool(ACTION.search(row['heading'])),
            sum(p['source'] == row['source'] for p in picked),
            -date.fromisoformat(row['date']).toordinal(), row['url']))
        row = candidates.pop(0)
        if not any(same_event(row, other) for other in picked):
            picked.append(row)
    return picked


def update(root, output, translator, get=fetch):
    current = json.loads((root / 'data/current.json').read_text())
    start, end = (date.fromisoformat(current[k]) for k in ('window_start', 'window_end'))
    if not 0 <= (end - start).days <= 6:
        raise ValueError('Expected a weekly news window of at most seven days')
    output = output or root / 'data/weekly-news' / (current['as_of'] + '.json')
    previous = json.loads(output.read_text()) if output.exists() else {}
    if previous.get('editorial') is True:
        print(f'Preserving edited news for {current["as_of"]}.')
        return previous
    existing = [r for r in previous.get('news', []) if all(r.get(k) for k in FIELDS)
                and start.isoformat() <= r['date'] <= end.isoformat()]
    news = select(translated(collect(start, end, get), translator) + existing)
    result = {'news': news}
    if len(news) < 5:
        result['coverageNote'] = f'本期核实到 {len(news)} 条新闻。'
    missing = [r for r in ('国内', '海外') if not any(n['region'] == r for n in news)]
    if missing:
        result['coverageNote'] = result.get('coverageNote', '') + '、'.join(missing) + '新闻暂缺。'
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=output.parent, delete=False) as tmp:
        json.dump(result, tmp, ensure_ascii=False, indent=2)
        tmp.write('\n')
    os.replace(tmp.name, output)
    print(f'{start} to {end}: {len(news)} verified news items -> {output}')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=DEFAULT_ROOT)
    parser.add_argument('--output', type=Path, help='Alternate output file for a dry run')
    model = parser.add_mutually_exclusive_group()
    model.add_argument('--hymt', action='store_true')
    model.add_argument('--hymt-url', help='Existing loopback Hy-MT2 server')
    model.add_argument('--model-dir', type=Path, help='Existing local Argos model directory')
    args = parser.parse_args()
    with ExitStack() as stack:
        def translator():
            if args.hymt or args.hymt_url:
                from translation_server import HyMT, local_server
                return HyMT(args.hymt_url) if args.hymt_url else stack.enter_context(local_server(4))
            from translate_library import Translator
            return Translator(model_dir=args.model_dir)
        update(args.root, args.output, translator)
