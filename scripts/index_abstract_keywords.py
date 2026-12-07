"""Index Chinese keywords for source-linked abstracts without publishing the abstract text."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re

from fetch_abstracts import atomic, save_shards, sharded
from render import DEFAULT_ROOT
from translate_library import MODEL_ID, Translator, fingerprint, visible_zh


VERSION = '1'
MAX_KEYWORDS = 10
STOP = set("""
a an the and or if either neither whether when while where who which what whose whom than then
be am is are was were will been being do does did doing done can could may might must would should
i we you he she they it us our ours your their its them his her these those there this that such as of
at on in from into for to by off through over under with without per out up between within during before
after across about against among amongst around along about beyond each both all more most least less
very many much few some several enough only also other others same own any too further overall
how however thus thus far subsequently particularly especially therefore consequently furthermore similarly
additionally consistently respectively specifically significant significantly significantly significantly
based using used uses use utilized utilize perform performed conducting conducted analyze analysed analyzed
analysis analyses study studies studying studied research researchers investigating investigated investigate
investigates explore explores explored examining examines examined evaluate evaluating evaluates evaluated
assess assessed assessing determine determined determining estimated estimates estimate estimation compared
comparing compare comparisons comparison presented present presenting reveal revealed reveals suggest suggests
suggested found find findings conclude concludes conclusions conclusion aim aims aimed purpose objectives
objective background introduction methods method methodology methodologies results result discussion
abstract article paper manuscript section example examples evidence reported reports report reporting
show shows showed shown demonstrates demonstrated demonstrate identified identifying identify considered
consider consider including included includes provide provides provided providing demonstrated different
respectively following followed assessed between higher lower high low multiple novel various previous prior
existing future current possible involve involved involving particular important importance impact impacts
implications implication effect effects effective effectiveness influence influences influencing factors factor
relationship relationships role roles contribute contributions contribution directions perspective perspectives
data datasets dataset information approach approaches new better context contexts framework model models
level levels number numbers associated association associations related toward towards extent increased
decreased increase decrease improved improve understanding understand large small point points one two
three four five first second third year years group groups literature statistically positive negative
strong strongly developed developing development evidence support results analyzed design findings
case cases copyright rights reserved all publisher published publication publishing elsevier abstract
http https doi com org www doi et al figure table appendix university authors author keywords available
characteristics outcomes outcome potential participants sample samples field applied applying application
obtained means evaluated significant variables variables consists multiple total examined consisting
although especially despite given frequently often nevertheless rarely mostly already overall initial end
""".split())
WORD = re.compile(r"[a-z][a-z0-9]*|[^\sa-z0-9-]+")
BOILERPLATE = re.compile(r'\b(?:this paper was accepted by\b|supplementa(?:l|ry) materials?\s*:|funding\s*:|acknowledg(?:e)?ments?\s*:)',re.I)
NOISE = {'不够','不坚持','过去','综合','小时','统计','缩写','缩略语','参见文本','抓图','编辑','日记','参考文献',
         '财务确认','收到的财务','已收到','图表','公式','收到','图像文件','伟大的承诺','主要是回顾','需要翻译'}


def glossary_terms(text, vocabulary, size):
    """Prefer bilingual concepts actually present in the abstract, including multiword terms."""
    counts = Counter()
    lengths = {}
    for clause in re.split(r'[^a-zA-Z\d\s-]+',text.lower()):
        words = re.findall('[a-z0-9]+',clause)
        pos = 0
        while pos < len(words):
            for end in range(min(pos+size,len(words)),pos,-1):
                term = ' '.join(words[pos:end])
                if term in vocabulary:
                    zh = vocabulary[term]
                    counts[zh] += 1
                    lengths[zh] = max(lengths.get(zh,0),end-pos)
                    pos=end
                    break
            else:
                pos += 1
    return sorted(counts,key=lambda zh:(-min(lengths[zh],3),-counts[zh],zh))


def candidates(text):
    counts = Counter()
    previous = ''
    for token in WORD.findall(text.lower()):
        if not ('a' <= token[0] <= 'z') or token in STOP or len(token) < 3:
            previous = ''
            continue
        counts[token] += 1
        if previous:
            counts[previous + ' ' + token] += 1
        previous = token
    return counts


def pick_terms(counts, frequencies, count, vocabulary):
    ranked = []
    for term, frequency in counts.items():
        docs = frequencies[term]
        pair = ' ' in term
        if pair and term not in vocabulary and docs < 2 and frequency < 2:
            continue
        weight = math.log1p(frequency) * (1 + min(7.0, math.log((count+1) / (docs+1))))
        ranked.append((weight * (1.35 if pair else 1) * (1.25 if term in vocabulary else 1), term))
    selected, occupied = [], set()
    for _, term in sorted(ranked, key=lambda item: (-item[0], item[1])):
        words = term.split()
        if any(word in occupied for word in words):
            continue
        selected.append(term)
        occupied.update(words)
        if len(selected) == MAX_KEYWORDS:
            break
    return selected


def keyword(text):
    """A search term must be short and may not be a translated clause or sentence."""
    text = text.strip('：: -。().（）')
    if (text in NOISE or re.search(r'Name|jmir 通讯员|KDE|收到的财务',text,re.I)
            or not visible_zh(text) or not 2 <= len(text) <= 16
            or not re.fullmatch(r'[\u3400-\u9fffA-Za-z0-9· -]+',text)):
        return ''
    return text


def run(root, private, model_dir, threads):
    data = root / 'data'
    locations = sharded(data / 'abstract-locations')
    destination = data / 'abstract-keywords'
    old = sharded(destination)
    state_file = data / 'abstract-keyword-state.json'
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    vocab_rows = json.loads((root/'config/search-terms.json').read_text())
    vocabulary = {en:row['zh'][0] for row in vocab_rows for en in row['en']}
    glossary = {en:row['zh'][0] for row in reversed(vocab_rows) for en in row['en']}
    texts = {key:row['text'] for key,row in sharded(private).items() if key in locations and row.get('text')}
    # Retain existing entries when a weekly run fetches only new/due source records.
    result = {key:terms for key,terms in old.items() if key in locations}
    state = {key:stamp for key,stamp in state.items() if key in locations}
    prefix = VERSION + '-' + fingerprint(json.dumps(vocabulary,sort_keys=True))[:8] + ':'
    stamps = {key:prefix+fingerprint(text) for key,text in texts.items()}
    due = {key for key,stamp in stamps.items() if stamp != state.get(key) or key not in result}
    if due:
        counts = {key:candidates(BOILERPLATE.split(text,maxsplit=1)[0]) for key,text in texts.items()}
        frequencies = Counter()
        for terms in counts.values():
            frequencies.update(terms.keys())
        terms_by_paper = {key:pick_terms(counts[key],frequencies,len(texts),vocabulary) for key in sorted(due)}
        cache_file = private / ('keyword-terms-' + MODEL_ID + '-' + VERSION + '.cache')
        cached_terms = json.loads(cache_file.read_text()) if cache_file.exists() else {}
        needed = sorted({t for terms in terms_by_paper.values() for t in terms} - vocabulary.keys() - cached_terms.keys())
        print(f'Keyword index: {len(due)} records, {len(needed)} distinct terms to translate.',flush=True)
        if needed:
            engine = Translator(model_dir,threads)
            for start in range(0,len(needed),384):
                batch = needed[start:start+384]
                cached_terms.update(zip(batch, map(keyword,engine.translate(batch,beam=2))))
                if start % 1920 == 0 or start + len(batch) == len(needed):
                    atomic(cache_file,json.dumps(cached_terms,ensure_ascii=False,sort_keys=True,separators=(',',':')))
                    print(f'  {start+len(batch)}/{len(needed)} terms processed.',flush=True)
        vocabulary = {**cached_terms,**vocabulary}
        for key, terms in terms_by_paper.items():
            # The published index contains a sorted set of short keywords, never sentences.
            result[key] = sorted({vocabulary[t] for t in terms if vocabulary[t]})
            state[key] = stamps[key]
    # Give source-verified glossary concepts precedence over machine-translated search terms.
    size = max((len(term.split()) for term in glossary),default=1)
    for key,text in texts.items():
        preferred = glossary_terms(BOILERPLATE.split(text,maxsplit=1)[0],glossary,size)[:7]
        others = [term for term in result.get(key,[]) if term not in preferred and keyword(term)]
        result[key] = sorted((preferred+others)[:MAX_KEYWORDS])
    save_shards(destination,result)
    state_text = json.dumps(state,sort_keys=True,separators=(',',':'))+'\n'
    if not state_file.exists() or state_file.read_text() != state_text:
        atomic(state_file,state_text)
    print(f'{sum(bool(row) for row in result.values())} source abstracts have searchable Chinese keywords.',flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--private',type=Path,required=True,help='Private abstract JSON shards outside the public repository')
    parser.add_argument('--model-dir',type=Path)
    parser.add_argument('--threads',type=int,default=4)
    args = parser.parse_args()
    if args.private.is_file() or args.private.resolve().is_relative_to(DEFAULT_ROOT.resolve()):
        parser.error('--private must point to a directory outside the public repository')
    run(DEFAULT_ROOT,args.private,args.model_dir,args.threads)
