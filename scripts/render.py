"""Render the repository's browsable Markdown from the curated and weekly data."""
import argparse
from collections import defaultdict
import hashlib
import html
import json
import os
from pathlib import Path
import re
from urllib.parse import quote, urlsplit

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
GENERATED_MARK = '<!-- Generated from repository data by scripts/render.py. -->'


def plain(value):
    return ' '.join(str(value or '').split())


def md(value):
    text = html.escape(plain(value), quote=False)
    return re.sub(r'([\\\[\]*_`|~])', r'\\\1', text)


def slug_id(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def web_link(label, url):
    if urlsplit(url or '').scheme not in ('http', 'https'):
        raise ValueError(f'Invalid article URL: {url!r}')
    dest = quote(url, safe=':/?&=%#+,;@~-._')
    return f'[{md(label)}]({dest})'


def local_link(label, page, target, anchor=None):
    dest = os.path.relpath(target, Path(page).parent)
    dest = quote(dest, safe='/.-_')
    if anchor:
        dest += '#' + anchor
    return f'[{md(label)}]({dest})'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def reviewed_fulltexts(directory):
    path = directory / 'reviewed-fulltext.json'
    return read(path) if path.exists() else {}


def with_reviewed_fulltext(record, reviewed):
    version = reviewed.get(record['doi'].strip().casefold())
    if not version or record.get('fulltext_url') or record.get('public_file'):
        return record
    return {**record, 'fulltext_url': version['url'], 'fulltext_source': version['source'],
            'fulltext_version': version['version'], 'fulltext_kind': '公开全文'}


def month_page(record):
    date = str(record['date'])
    month = date[5:7] if len(date) >= 7 else 'unknown'
    return Path('browse/journals', record['journal_slug'], str(record['year']), month + '.md')


def anchor(record):
    return 'p-' + slug_id(record['doi'].casefold())


def paper_link(record, page, label=None):
    return local_link(label or record.get('label') or record['title'], page, month_page(record), anchor(record))


def external_links(record, page):
    links = []
    if record.get('public_file'):
        links.append(local_link('库内 PDF', page, record['public_file']))
    if record.get('fulltext_url'):
        links.append(web_link(record.get('fulltext_kind') or '公开全文', record['fulltext_url']))
    doi_url = record.get('doi_url') or record.get('url') or 'https://doi.org/' + record['doi']
    if doi_url != record.get('fulltext_url'):
        links.append(web_link('DOI', doi_url))
    if record.get('note'):
        links.append(local_link('精读笔记', page, record['note']))
    return ' · '.join(links)


def month_entry(record, page):
    line = f'<a name="{anchor(record)}"></a>\n\n### {md(record.get("label") or record["title"])}'
    details = [record['date'], record.get('design') or record.get('kind') or '期刊条目']
    if record.get('topic'):
        details.append(record['topic'])
    parts = [line, ' · '.join(md(x) for x in details)]
    if record.get('label'):
        parts.append(md(record['title']))
    if record.get('why'):
        parts.append(md(record['why']))
    parts.append(external_links(record, page))
    return '\n\n'.join(parts)


def descending(records):
    return sorted(records, key=lambda r: (str(r['date']), r['title'], r['doi']), reverse=True)


def build(root):
    output = {}

    def write(page, parts):
        output[Path(page)] = '\n\n'.join(item for item in parts if item).rstrip() + '\n\n' + GENERATED_MARK + '\n'

    journal_directory = Path('browse/journals/README.md')
    topic_directory = Path('browse/topics/README.md')
    weekly_directory = Path('weekly/README.md')
    home = Path('README.md')
    src = root / 'data'
    curated = read(src / 'reading.json')
    catalog = {}
    for path in sorted((src / 'archive').glob('*.json')):
        for rec in read(path):
            catalog[rec['doi'].casefold()] = rec.copy()
    snapshots = [read(path) for path in sorted((src / 'weeks').glob('*.json'), reverse=True)]
    current_path = src / 'current.json'
    current = read(current_path) if current_path.exists() else None
    if current:
        snapshots = [current, *(s for s in snapshots if s['as_of'] != current['as_of'])]
    for snapshot in reversed(snapshots):
        for rec in snapshot['papers'] + snapshot.get('backfill', []):
            catalog.setdefault(rec['doi'].casefold(), rec.copy())
    for row in curated:
        key = row['doi'].casefold()
        row = dict(row, date=row.get('published') or str(row['year']))
        catalog[key] = {**catalog.get(key, {}), **row}

    reviewed = reviewed_fulltexts(src)
    catalog = {key: with_reviewed_fulltext(record, reviewed) for key, record in catalog.items()}

    journals = read(root / 'config/journals.json')
    by_journal = defaultdict(list)
    for rec in catalog.values():
        by_journal[rec['journal_slug']].append(rec)
    known = {j['slug'] for j in journals}
    if set(by_journal) - known:
        raise ValueError('Unknown journal slug: ' + ', '.join(sorted(set(by_journal)-known)))

    journal_rows = []
    for journal in journals:
        name, slug = journal['title'], journal['slug']
        journal_page = journal_directory.parent / slug / 'README.md'
        articles = descending(by_journal[slug])
        years = defaultdict(list)
        for rec in articles:
            years[str(rec['year'])].append(rec)
        year_links = []
        latest_year_link = ''
        for year, items in sorted(years.items(), reverse=True):
            year_page = journal_page.parent / year / 'README.md'
            if not latest_year_link:
                latest_year_link = local_link(year, journal_directory, year_page)
            year_links.append('- '+local_link(f'{year} 年 · {len(items)} 篇', journal_page, year_page))
            months = defaultdict(list)
            for rec in items:
                months[month_page(rec)].append(rec)
            month_links = []
            for month, works in sorted(months.items(), reverse=True):
                month_name = month.stem + ' 月' if month.stem != 'unknown' else '月份未注明'
                month_links.append('- '+local_link(f'{month_name} · {len(works)} 篇', year_page, month))
                write(month, [f'# {md(name)} · {year} 年 {month_name}', local_link('返回年度目录', month, year_page),
                              *(month_entry(r, month) for r in works)])
            latest = '\n'.join('- '+paper_link(r,year_page) for r in items[:3])
            write(year_page, [f'# {md(name)} · {year} 年', local_link('查看其他年份', year_page, journal_page),
                              '\n'.join(month_links), '## 本年最近发表', latest])
        mode = '全刊跟踪' if journal['mode']=='core_full' else '按医疗与数字技术相关性筛选'
        write(journal_page, [f'# {md(name)}', local_link('全部期刊', journal_page,journal_directory),
                             mode, '\n'.join(year_links) or '当前库中暂无该刊条目。'])
        journal_rows.append('| '+local_link(name,journal_directory,journal_page)+f' | {mode} | {len(articles)} | '+(latest_year_link or '—')+' |')
    write(journal_directory,['# 按期刊和发表时间浏览',local_link('首页',journal_directory,home),
            '数量包含精选文献和已归档的周更条目，同一 DOI 只计一次。点击期刊可选年份，再按月查看。',
            '| 期刊 | 周更范围 | 已入库 | 最近年份 |\n|---|---|---:|---|\n'+'\n'.join(journal_rows)])

    topics = defaultdict(list)
    for record in curated:
        topics[record['topic']].append(catalog[record['doi'].casefold()])
    topic_index = []
    for name, items in topics.items():
        page = topic_directory.parent / (slug_id(name) + '.md')
        topic_index.append('- '+local_link(f'{name} · {len(items)} 篇', topic_directory, page))
        blocks = []
        for rec in sorted(items,key=lambda r: r['number']):
            blocks.append(f'### {paper_link(rec,page)}\n\n{md(rec["journal"])} · {rec["year"]} · {md(rec["design"])}\n\n{md(rec["why"])}\n\n{external_links(rec,page)}')
        write(page, ['# '+md(name),local_link('全部专题',page,topic_directory),*blocks])
    write(topic_directory,['# 按研究专题浏览',local_link('首页',topic_directory,home),'\n'.join(topic_index),
                           local_link('参与组会精读',topic_directory,'docs/reading-guide.md')])

    issues = []
    for snap in snapshots:
        stamp = snap['as_of']
        page = weekly_directory.parent / (stamp + '.md')
        issues.append('- '+local_link(f'{stamp} 周报',weekly_directory,page)+f' · {len(snap["papers"])} 条本期新文 · {len(snap.get("backfill",[]))} 条补录')
        parts = [f'# 新文周报 · {stamp}',local_link('所有周报',page,weekly_directory),
                 f'发表窗口 {snap["window_start"]} 至 {snap["window_end"]}（含首尾）。本期 {len(snap["papers"])} 条。']
        for label, records in [('本期新文',snap['papers']),('本期补录',snap.get('backfill',[]))]:
            parts.append('## '+label)
            if not records:
                parts.append('本期无相应条目。')
            grouped = defaultdict(list)
            for rec in records:
                grouped[rec['journal_slug']].append(rec)
            for journal in journals:
                records_for_j = grouped.get(journal['slug'])
                if not records_for_j:
                    continue
                parts.append(f'### {md(journal["title"])} · {len(records_for_j)} 条')
                entries = []
                for row in descending(records_for_j):
                    rec = catalog[row['doi'].casefold()]
                    entries.append(f'- {md(row["date"])} · {paper_link(rec,page,row["title"])} · '+external_links(rec,page))
                parts.append('\n'.join(entries))
        source = snap['source'].replace('Crossref + Europe PMC (core journals)', 'Crossref，核心刊另核 Europe PMC')
        if source == 'Crossref (21 journals) + Europe PMC (15 medical/science/technical journals)':
            source = 'Crossref（21 刊）及 Europe PMC（其中 15 本医学、科学和技术刊）'
        parts.append(f'数据来自 {md(source)}。按发表日期归期，优先使用在线发表日，同一 DOI 在本期只计一次。综合与管理刊的条目为关键词初筛候选，相关性待组员核对。')
        write(page,parts)
    write(weekly_directory,['# 新文周报',local_link('首页',weekly_directory,home),
                            '每期展示截至更新日的最近 7 天新文。首次建库同时归档 28 天的记录，可在期刊目录查到。后续更新时，来源补登且发表日在当期之前的新记录另列为补录。',
                            '\n'.join(issues) or '首期周报待生成。'])

    weekly_feature = local_link('查看全部周报',home,weekly_directory)
    if current:
        latest_page = weekly_directory.parent / (current['as_of'] + '.md')
        weekly_feature = f'**{local_link("阅读最新一期",home,latest_page)}**　{current["window_start"]} 至 {current["window_end"]} · {len(current["papers"])} 条新文　{weekly_feature}'
    core_count = sum(j['mode']=='core_full' for j in journals)
    note_rows = [r for r in curated if r.get('note')]
    notes = '\n'.join('- '+local_link(r['label'],home,r['note']) for r in note_rows[:5])
    annual_manifests = sorted((root/'data/advisor-year').glob('????-??-??/manifest.json'))
    annual_links = []
    if annual_manifests:
        manifest = read(annual_manifests[-1])
        annual_links.append(f"期刊目录收录 {manifest['start']} 至 {manifest['end']} 的 {manifest['total']:,} 条记录　·　[待查全文清单](https://mktming.github.io/aihealth/#view=missing)")
    write(home,['# AI 与智慧医疗文献库',
               '**[打开文献库网站](https://mktming.github.io/aihealth/)**　·　[本周新文](https://mktming.github.io/aihealth/#view=weekly)　·　[本周观察](https://mktming.github.io/aihealth/#view=observations)　·　[期刊目录](https://mktming.github.io/aihealth/#view=journals)',
               '首次打开网站默认显示英文。点页面顶部的「中文」可切换论文题名与摘要，作者、刊名和日期沿用原文。中英文模式都支持用中文检索。部分摘要需在论文详情中从来源读取，并在本机翻译。',
               '默认的「猜你喜欢」参考当前浏览器「我的清单」里的论文。切换到「最新发表」可按发表日期浏览，切换到「最多引用」可查看 Crossref 的被引次数。每周更新会复查全库有 DOI 的论文。',
               *annual_links,
               weekly_feature,
               f'每周一北京时间 08:17 计划追踪 {len(journals)} 本期刊。{core_count} 本数字医疗专业刊收录窗口内的期刊条目，另外 {len(journals)-core_count} 本按主题筛选。定时任务可能由 GitHub 延后运行。',
               local_link('按期刊与发表年份浏览',home,journal_directory)+'　·　'+local_link(f'按研究专题阅读 {len(curated)} 篇精选',home,topic_directory)+'　·　'+local_link('库内原版 PDF 与授权',home,'papers/README.md'),
               '## 组会精读',notes,
               local_link('推荐论文或登记组会',home,'docs/reading-guide.md')+'　·　'+local_link('精读笔记模板',home,'docs/reading-template.md')])

    # Write once all pages and internal targets have been constructed.
    for path,text in output.items():
        destination=root/path
        destination.parent.mkdir(parents=True,exist_ok=True)
        if not destination.exists() or destination.read_text(encoding='utf-8')!=text:
            destination.write_text(text,encoding='utf-8')
    # A date correction can move the only paper out of a month. Remove only
    # stale views our own generator created, leaving hand-written notes intact.
    for folder in ('browse', 'weekly'):
        for path in (root/folder).rglob('*.md'):
            if path.relative_to(root) not in output and path.read_text(encoding='utf-8').rstrip().endswith(GENERATED_MARK):
                path.unlink()
    return len(output),len(catalog)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=DEFAULT_ROOT)
    args=parser.parse_args()
    pages, records=build(args.root)
    print(f'Rendered {pages} Markdown pages covering {records} distinct DOIs.')
