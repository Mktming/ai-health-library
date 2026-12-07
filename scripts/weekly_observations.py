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
    ('医疗人员如何使用人工智能', r'\b(clinical workflow|clinical decision support|clinician[- ]ai|ai[- ]clinician|ambient scribes?)\b',
     '工具进入日常工作后，医务人员节省了哪些步骤，又多花了多少时间复核建议？'),
]


def conclusion(paper):
    """Quote a complete, explicitly labeled sentence from a licensed translation."""
    original = paper.get('abstractEn', '')
    if not paper.get('abstractLicenseUrl') or not re.search(r'\bconclusions?\b',original,re.I):
        return ''
    match = re.search(r'(?:^|[。！？\n]|\s)结论[：:\s]+([^。！？]{12,160}[。！？])',
                      paper.get('abstractZh', ''))
    return match[1].strip() if match else ''


def automatic(week):
    topics = []
    for title, pattern, question in TOPICS:
        matches = [p for p in week.values()
                   if not re.match(r'^(Correction|Retraction|Erratum)\b', p['title'], re.I)
                   and re.search(pattern,p['title'],re.I)]
        if matches:
            matches.sort(key=lambda p:(not bool(conclusion(p)), p['id']))
            topics.append((len(matches), title, question, matches))
    topics.sort(key=lambda topic: -topic[0])
    used = set()
    items = []
    for count, title, question, matches in topics:
        cited = [p for p in matches if p['id'] not in used][:2]
        if not cited:
            continue
        observation = f'本期有 {count} 篇新文的题名涉及{title}。'
        if line := conclusion(cited[0]):
            observation += f'下列第一篇论文在摘要中写道，“{line.rstrip("。！？")}”。'
        items.append({'title':title,'finding':observation,'question':question,'papers':[p['id'] for p in cited]})
        used.update(p['id'] for p in cited)
        if len(items) == 3:
            break
    # Leave room for a recurring subject outside the editorial topic list.
    # Require independent papers and a literal title match, since keywords
    # alone can describe a method in passing.
    generic = {'人工智能','大语言模型','机器学习','深度学习','数字健康','系统综述','荟萃分析',
               '外部验证','真实世界','临床试验','研究结果','统计分析','不确定性'}
    mentions = {}
    for paper in week.values():
        if re.match(r'^(Correction|Retraction|Erratum)\b',paper['title'],re.I):
            continue
        for key in set(paper.get('abstractKeywordsZh',[])):
            if re.fullmatch(r'[\u3400-\u9fff]{4,12}',key) and key not in generic:
                mentions.setdefault(key,[]).append(paper)
    for term, records in sorted(mentions.items(),key=lambda pair:(-len(pair[1]),pair[0])):
        in_title = [p for p in records if term in p.get('titleZh','')]
        if len(records) < 3 or not in_title or any(term in item['title'] for item in items):
            continue
        independent = [p for p in in_title if p['id'] not in used]
        if not independent:
            continue
        cited = independent + [p for p in records if p not in independent and p['id'] not in used]
        if len(cited) < 2:
            continue
        items = items[:2] + [{'title':term,
                 'finding':f'本周有 {len(records)} 篇新文的摘要检索词包含“{term}”，其中 {len(in_title)} 篇也在中文题名中提到它。',
                 'question':f'这些论文围绕“{term}”用了哪些评价指标？哪些结果适合拿到另一个人群或场景中验证？',
                 'papers':[p['id'] for p in cited[:2]]}]
        break
    return items


def weekly_observation(root, current, papers):
    keys = [row['doi'].strip().casefold() for row in current['papers']]
    week = {key: papers[key] for key in keys}
    edition = root / 'data' / 'weekly-observations' / (current['as_of'] + '.json')
    selected = []
    if edition.exists():
        for item in json.loads(edition.read_text(encoding='utf-8')):
            references = [week.get(doi.casefold()) for doi in item['dois']]
            if references and all(references):
                selected.append({k:v for k,v in item.items() if k != 'dois'} |
                                {'papers':[paper['id'] for paper in references]})
    return {'asOf':current['as_of'], 'weekStart':current['window_start'], 'weekEnd':current['window_end'],
            'mode':'editorial' if selected else 'automatic', 'items':selected or automatic(week)}
