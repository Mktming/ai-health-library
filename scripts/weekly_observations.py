"""Build this week's reading notes using only papers in the published issue."""
import json
import re


# Questions for the group. They describe possible comparisons, not findings
# attributed to the papers returned by a topic match.
TOPICS = [
    ('健康对话助手', r'\b(chatbots?|conversational (agents?|assistants?)|chatgpt)\b',
     '在回答内容相同的情况下，解释为什么建议就医，会改变用户对这条建议的理解吗？'),
    ('临床模型的外部验证', r'\b(external validation|externally validated|external evaluation)\b',
     '同一个模型换到另一家医院后，哪些患者的预测误差变化最大？'),
    ('远程医疗和居家照护', r'\b(telemedicine|telehealth|virtual wards?|hospital at home|remote patient monitoring)\b',
     '把哪些环节放到家里能减少往返就医，又能让需要面诊的人及时就诊？'),
    ('可穿戴设备与健康监测', r'\b(wearables?|smartwatches?|activity trackers?)\b',
     '在家连续佩戴几周后，哪些人更容易中断使用？这会怎样改变监测结果？'),
    ('健康数据的隐私', r'\b(privacy|informed consent|data sharing)\b',
     '把收集什么数据、由谁使用解释清楚后，用户授权或撤回授权的选择会怎样变化？'),
    ('医疗人工智能的公平性', r'\b(algorithmic bias|health equity|health disparities|fairness)\b',
     '按语言、年龄或就医条件分组后，哪些差异仍然存在？'),
    ('健康干预与行为改变', r'\b(behavior change|behaviour change|physical activity|leaderboards?|medication adherence)\b',
     '短期报告的意愿与几周后实际记录的行为是否一致？'),
    ('临床工作中的 AI 工具', r'\b(clinical workflows?|(?:clinical|diagnostic) decision support|clinician[- ]ai|ai[- ]clinician|ambient scribes?)\b',
     '工具进入门诊后，医生会采纳哪些建议，又会把哪些建议退回去重新核对？'),
]


def abstract_evidence(paper):
    """Read complete sentences from separately labeled, licensed passages."""
    passages = {}
    if not paper.get('abstractLicenseUrl'):
        return passages
    for en, zh in [('Results?', '结果'), ('Conclusions?', '结论')]:
        if not re.search(rf'(?:^|[.。!?]\s+|\n)\s*{en}(?:\s|:)', paper.get('abstractEn', ''), re.I):
            continue
        match = re.search(rf'(?:^|[。！？\n]|\s){zh}[：:\s]+([^。！？\n]{{10,210}}[。！？])',
                          paper.get('abstractZh', ''))
        if match:
            passages[zh] = match[1].strip()
    return passages


GENERIC = {'人工智能','大语言模型','机器学习','深度学习','数字健康','系统综述','荟萃分析',
           '外部验证','真实世界','临床试验','研究结果','统计分析','不确定性'}


def recurring_topics(papers):
    # A keyword alone could describe a method in passing, so at least one
    # title must also name the subject.
    mentions = {}
    for paper in papers:
        for key in set(paper.get('abstractKeywordsZh', [])):
            if key not in GENERIC and re.fullmatch(r'[\u3400-\u9fff]{4,12}', key):
                mentions.setdefault(key, []).append(paper)
    for key, records in sorted(mentions.items()):
        if len(records) >= 3 and any(key in p.get('titleZh', '') for p in records):
            yield key, f'涉及“{key}”的这些论文各自衡量了什么？哪些结果值得换一个人群再测一次？', records


def automatic_story(week):
    papers = [p for p in week.values() if not re.match(r'^(Correction|Retraction|Erratum)\b',p['title'],re.I)]
    if not papers:
        return None
    evidence = {paper['id']: abstract_evidence(paper) for paper in papers}
    candidates = []
    for title, pattern, question in TOPICS:
        matched = [p for p in papers if re.search(pattern, p['title'], re.I)]
        if matched:
            candidates.append((title, question, matched))
    candidates.extend(recurring_topics(papers))
    # A paper with a quotable abstract can anchor an issue even if its topic
    # is new to the library. This also avoids elevating title counts to findings.
    for p in papers:
        if evidence[p['id']]:
            candidates.append((p.get('titleZh') or p['title'], '', [p]))
    if not candidates:
        return None

    def strength(candidate):
        matched = candidate[2]
        return (min(2, sum(bool(evidence[p['id']]) for p in matched)), len(matched))

    title, question, matched = max(candidates, key=strength)
    matched = sorted(matched, key=lambda p:(not bool(evidence[p['id']]), p['id']))
    lead = [f'这一周，{len(matched)} 篇新文谈到了{title}。'] if question else []
    selected = matched[:2]
    if not any(evidence[p['id']] for p in selected):
        names = '和'.join('《' + (p.get('titleZh') or p['title']) + '》' for p in selected)
        return {'headline':title, 'lead':lead,
                'sections':[{'heading':'', 'paragraphs':[f'可以从{names}读起。'],
                             'papers':[p['id'] for p in selected]}], 'closing':[question]}
    sections = []
    for paper in selected:
        name = paper.get('titleZh') or paper['title']
        quotes = evidence[paper['id']]
        attribution = f'《{name}》的作者' if title != name else '作者'
        paragraphs = []
        if quotes.get('结果'):
            paragraphs.append(f'{attribution}在摘要中报告，“{quotes["结果"]}”')
        if quotes.get('结论'):
            intro = '在摘要结尾，作者写道' if paragraphs else f'{attribution}写道'
            paragraphs.append(f'{intro}，“{quotes["结论"]}”')
        if not paragraphs:
            paragraphs.append(f'同一话题下，本周还可以读到《{name}》。')
        sections.append({'heading':'', 'paragraphs':paragraphs, 'papers':[paper['id']]})
    return {'headline': title, 'lead':lead, 'sections':sections, 'closing':[question] if question else []}


def resolve_references(dois, week):
    keys = [doi.strip().casefold() for doi in dois]
    if not keys or any(key not in week for key in keys):
        return []
    return list(dict.fromkeys(week[key]['id'] for key in keys))


def editorial_story(edition, week):
    sections = []
    for section in edition['sections']:
        refs = resolve_references(section['dois'], week)
        # The lead and closing can rely on any cited paper. Never display a
        # partial feature after a date change removes one of its sources.
        if not refs:
            return None
        entry = {'heading':section.get('heading',''), 'paragraphs':section['paragraphs'], 'papers':refs}
        if 'figure' in section:
            entry['figure'] = section['figure']
        sections.append(entry)
    if sections:
        return {'headline':edition['headline'], 'lead':edition['lead'], 'sections':sections,
                'closing':edition['closing']}
    return None


def legacy_items(story):
    if not story:
        return []
    return [{'title':story['headline'], 'finding':'\n\n'.join(
                 story['lead'] + [paragraph for section in story['sections'] for paragraph in section['paragraphs']]),
             'question':'\n\n'.join(story['closing']),
             'papers':list(dict.fromkeys(p for section in story['sections'] for p in section['papers']))}]


def weekly_observation(root, current, papers):
    keys = [row['doi'].strip().casefold() for row in current['papers']]
    week = {key: papers[key] for key in keys}
    path = root / 'data' / 'weekly-observations' / (current['as_of'] + '.json')
    edition = json.loads(path.read_text(encoding='utf-8')) if path.exists() else None
    issue = {'asOf':current['as_of'], 'weekStart':current['window_start'], 'weekEnd':current['window_end']}
    if isinstance(edition, list):  # Earlier issues kept a list of standalone notes.
        items = []
        for item in edition:
            refs = resolve_references(item['dois'], week)
            if refs:
                items.append({k:v for k,v in item.items() if k != 'dois'} | {'papers':refs})
        if items:
            return issue | {'mode':'editorial', 'items':items, 'story':None}
    story = editorial_story(edition, week) if isinstance(edition, dict) else None
    mode = 'editorial' if story else 'automatic'
    story = story or automatic_story(week)
    return issue | {'mode':mode, 'items':legacy_items(story), 'story':story}
