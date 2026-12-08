"""Select the issue's papers and attach news published in the same week."""
import json
import re
from datetime import date
from urllib.parse import urlsplit


# Prefer practical questions with published evidence; balance themes among the five picks.
THEMES = {
    '沟通': r'chatgpt|chatbots?|conversational|health literacy|communication|shared decision',
    '诊疗': r'diagnos|screening|clinical decision|detection|treatment|prescri|medication',
    '就医服务': r'clinical workflow|clinician|electronic health record|medical scribe|health service',
    '日常健康': r'wearable|mobile app|digital intervention|telehealth|telemedicine|remote monitor|physical activity',
    '安全与公平': r'algorithmic bias|safety|fairness|privacy|disparit|accessibility',
}
AI = re.compile(r'\b(?:ai|artificial intelligence|machine learning|deep learning|large language models?|generative|chatgpt)\b',re.I)
HEALTH = re.compile(r'patient|clinic|medic|health|disease|therap|hospital|care|diagnos|screening|nurs|cancer',re.I)
DESIGN = re.compile(r'randomi[sz]ed|prospective|external validation|pragmatic|clinical trial|real.world|interview|qualitative',re.I)
SKIP = re.compile(r'^(?:correction|erratum|retraction|withdrawn|editorial[: ]|corrigendum)|\b(?:study protocol|protocol for)\b',re.I)


def pick_papers(week):
    choices = []
    for paper in week.values():
        title = paper['title']
        if SKIP.search(title):
            continue
        themes = [label for label,pattern in THEMES.items() if re.search(pattern,title,re.I)]
        context = title + ' ' + paper.get('journal','')
        if not HEALTH.search(context) or not (themes or AI.search(title)):
            continue
        if not themes:
            themes = ['其他医疗 AI']
        body = paper.get('abstractGuide',{}).get('zh',{}).get('take','')
        if not body and paper.get('abstractLicenseUrl'):
            # Only use a complete result sentence from a structured, available Chinese abstract.
            result = re.search(r'(?:^|[。！？\n]\s*)(?:结果|主要结果)[：:\s]+([^。！？\n]{8,145}[。！？])',
                               paper.get('abstractZh',''))
            if result:
                body = result[1].strip()
        score = 3 * bool(AI.search(title)) + 3 * bool(body) + 2 * bool(DESIGN.search(title))
        choices.append((paper,themes,body,score))
    picks = []
    used_themes = set()
    def priority(item):
        paper, themes, _, score = item
        return (score + 3 * any(label not in used_themes for label in themes),
                paper.get('date',''),paper['id'])

    while choices and len(picks) < 5:
        choice = max(choices,key=priority)
        choices.remove(choice)
        paper, themes, body, _ = choice
        used_themes.update(themes)
        picks.append({'id':paper['id'], 'heading':paper.get('titleZh') or paper['title'], 'body':body})
    return picks


def issue_news(root, current, *, reviewed_only=False):
    path = root / 'data/weekly-news' / (current['as_of'] + '.json')
    if not path.exists():
        return []
    results = []
    links = set()
    edition = json.loads(path.read_text(encoding='utf-8'))
    if reviewed_only and (edition.get('editorial') is not True or len(edition['news']) != 5):
        return []
    for item in edition['news']:
        day = date.fromisoformat(item['date']).isoformat()
        url = urlsplit(item['url'])
        if not (current['window_start'] <= day <= current['window_end']):
            continue
        if url.scheme != 'https' or not url.hostname or url.username is not None:
            raise ValueError('Expected a public HTTPS news source')
        if item['url'] in links:
            continue
        if item['region'] not in ('国内','海外') or not all(
                isinstance(item[k],str) and item[k].strip() for k in ('source','heading','body')):
            raise ValueError('Weekly news needs a region, source and copy')
        results.append({k:item[k] for k in ('date','region','source','url','heading','body')})
        links.add(item['url'])
    return results[:5]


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


def digest_feature(feature, week, digest):
    """Bind the article to exactly the sources selected for this issue."""
    if not (feature['headline'].strip() and isinstance(feature['lead'], list) and feature['lead']
            and all(text.strip() for text in feature['lead'])):
        return None
    selected = {paper['id'] for paper in digest['papers']}
    source_ids = {doi: paper['id'] for doi, paper in week.items() if paper['id'] in selected}
    source_ids.update({story['url']: story['url'] for story in digest['news']})
    used = set()
    sections = []
    for section in feature['sections']:
        if not section['heading'].strip() or not section['paragraphs']:
            return None
        paragraphs = []
        for paragraph in section['paragraphs']:
            if not paragraph['text'].strip():
                return None
            refs = []
            for key in paragraph.get('sources', []):
                key = key.strip()
                key = key if key.startswith('https://') else key.casefold()
                if key not in source_ids:
                    # A corrected date or a replaced pick invalidates the narrative.
                    return None
                refs.append(source_ids[key])
                used.add(key)
            entry = {'text':paragraph['text'], 'sources':list(dict.fromkeys(refs))}
            label = paragraph.get('label')
            if isinstance(label, str) and label.strip():
                entry['label'] = label.strip()
            highlight = paragraph.get('highlight')
            if isinstance(highlight, str) and highlight and highlight in entry['text']:
                entry['highlight'] = highlight
            paragraphs.append(entry)
        rendered = {'heading':section['heading'], 'paragraphs':paragraphs}
        if 'paper' in section:
            paper_id = source_ids.get(section['paper'].strip().casefold())
            if paper_id not in selected or not any(paper_id in p['sources'] for p in paragraphs):
                return None
            rendered['paper'] = paper_id
        sections.append(rendered)
    if not used or used != source_ids.keys():
        return None
    return {'headline':feature['headline'], 'lead':feature['lead'], 'sections':sections}


def weekly_observation(root, current, papers, *, reviewed_only=False):
    keys = [row['doi'].strip().casefold() for row in current['papers']]
    week = {key: papers[key] for key in keys}
    path = root / 'data' / 'weekly-observations' / (current['as_of'] + '.json')
    edition = json.loads(path.read_text(encoding='utf-8')) if path.exists() else None
    issue = {'asOf':current['as_of'], 'weekStart':current['window_start'], 'weekEnd':current['window_end']}
    if reviewed_only and not (isinstance(edition, dict) and edition.get('reviewed') is True
                              and edition.get('feature') and len(edition['papers']) == 5):
        return None
    if isinstance(edition, list):  # Earlier issues kept a list of standalone notes.
        items = []
        for item in edition:
            refs = resolve_references(item['dois'], week)
            if refs:
                items.append({k:v for k,v in item.items() if k != 'dois'} | {'papers':refs})
        if items:
            return issue | {'mode':'editorial', 'items':items, 'story':None}
    if isinstance(edition, dict) and 'sections' in edition:
        story = editorial_story(edition, week)
        if story:
            return issue | {'mode':'editorial', 'items':legacy_items(story), 'story':story}

    picks = []
    used = set()
    if isinstance(edition, dict):
        for item in edition.get('papers',[]):
            key = item['doi'].strip().casefold()
            if key in week and key not in used:
                pick = {'id':week[key]['id'], 'heading':item['heading'], 'body':item['body']}
                if item.get('abstractLicense') == 'CC BY 4.0':
                    pick['abstractLicense'] = item['abstractLicense']
                picks.append(pick)
                used.add(key)
    # Refill any slots left by corrected publication dates using only this edition's papers.
    existing_ids = {p['id'] for p in picks}
    if reviewed_only and len(picks) != 5:
        return None
    if len(picks) < 5:
        picks.extend(p for p in pick_papers(week) if p['id'] not in existing_ids)
    digest = {'papers':picks[:5], 'news':issue_news(root,current,reviewed_only=reviewed_only)}
    if reviewed_only and (len(digest['news']) != 5 or {n['region'] for n in digest['news']} != {'国内','海外'}):
        return None
    if isinstance(edition, dict) and edition.get('feature'):
        feature = digest_feature(edition['feature'], week, digest)
        if feature:
            digest['feature'] = feature
    if reviewed_only:
        return issue | {'reviewed':True, 'digest':digest} if 'feature' in digest else None
    return issue | {'mode':'editorial' if used else 'automatic', 'items':[], 'story':None,
                    'digest':digest}


def latest_reviewed_observation(root, current, papers):
    """The catalog can advance to a new week while its feature is still being edited."""
    data = root / 'data'
    for path in sorted((data / 'weekly-observations').glob('*.json'), reverse=True):
        if path.stem > current['as_of']:
            continue
        try:
            snapshot = current if path.stem == current['as_of'] else json.loads(
                (data / 'weeks' / path.name).read_text(encoding='utf-8'))
            if snapshot['as_of'] != path.stem or snapshot['window_end'] != path.stem:
                continue
            issue = weekly_observation(root, snapshot, papers, reviewed_only=True)
            if issue and issue.get('reviewed'):
                return issue
        except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError):
            # An incomplete edition must not hide the last verified one.
            continue
    return None
