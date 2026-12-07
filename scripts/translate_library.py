"""Translate bibliographic records with local Argos and optional Tencent Hy-MT2.

Install scripts/translation-requirements.txt with Python 3.12. The model is downloaded
once from the official Argos package index and verified before use.
"""
import argparse
from contextlib import contextmanager, ExitStack
import fcntl
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import urllib.request
import zipfile

from build_site import catalog
from render import DEFAULT_ROOT
from translation_qa import check_numbers


MODEL_ID = 'translate-en_zh-1_9'
MODEL_URL = f'https://argos-net.com/v1/{MODEL_ID}.argosmodel'
MODEL_SHA256 = '433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab'
MODEL_PATHS = ('README.md', 'sentencepiece.model', 'model/config.json',
               'model/model.bin', 'model/shared_vocabulary.json')

# For a failed numerical check, keep the original statistical expressions in
# place and translate the prose around them. Both bounds of a CI stay together.
PROTECTED = re.compile(
    r'\((?=[^()]{0,100}(?:\bCI\b|\bOR\b|\bHR\b|\bRR\b|\bSD\b|\bIQR\b|\bP\s*[<=>]))'
    r'(?:[\d.,%;:±=<>≤≥β−–—/ +\-]|CI|OR|HR|RR|SD|IQR|to|p|n){1,160}\)'
    r'|(?<![a-z0-9])(?:p(?:[- ]value)?|n)\s*[=<>≤≥]{1,2}\s*(?:\d*\.\d+|\d+)'
    r'|(?:[-−]?\d[\d,]*(?:[.·]\d+)?|\.\d+)(?:\s*(?:%|percent\b|per cent\b|thousand\b|million\b|billion\b))?',
    re.I)


def fingerprint(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def model_path(cache):
    target = cache / MODEL_ID
    if (target / '.package-sha256').is_file() and (target / '.package-sha256').read_text() == MODEL_SHA256:
        return target
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        archive = Path(tmp) / 'download'
        with urllib.request.urlopen(MODEL_URL, timeout=90) as response, archive.open('wb') as out:
            shutil.copyfileobj(response, out)
        with archive.open('rb') as file:
            actual = hashlib.file_digest(file, 'sha256').hexdigest()
        if actual != MODEL_SHA256:
            raise ValueError('Unexpected English → Chinese model package checksum')
        with zipfile.ZipFile(archive) as z:
            for path in MODEL_PATHS:
                dest = Path(tmp) / MODEL_ID / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                with z.open(f'{MODEL_ID}/{path}') as source, dest.open('wb') as out:
                    shutil.copyfileobj(source, out)
        target.mkdir(exist_ok=True)
        for name in MODEL_PATHS:
            (target/name).parent.mkdir(parents=True,exist_ok=True)
            os.replace(Path(tmp)/MODEL_ID/name,target/name)
        marker = Path(tmp)/'complete'
        marker.write_text(MODEL_SHA256)
        os.replace(marker,target/'.package-sha256')
    return target


def clean_source(text):
    text = re.sub(r'</?[a-zA-Z][\w:-]*(?:\s[^<>]*)?/?>', '', text)
    text = re.sub(r'(?<=\d)·(?=\d)', '.', text)
    text = re.sub(r'\b0\s+\.\s+(?=\d)', '0.',text)
    return ' '.join(html.unescape(text).split())


def sentence_chunks(text):
    """Keep punctuation and abbreviations; limit decoding to individual sentences."""
    text = clean_source(text)
    return [piece for piece in re.split(r'(?<=[?!。！？])\s+|(?<=[.])\s+(?=[A-Z\d“"(])', text) if piece]


def visible_zh(text):
    return any('\u3400' <= c <= '\u9fff' for c in text)


# Fix known domain-specific readings only when the corresponding English term
# occurs in this passage. For example, "novels" in a literature study stays 小说.
TERM_CORRECTIONS = (
    (r'^(?!.*amnesty international).*\b(?:AI|artificial intelligence)\b', r'大赦国际|人工情报', '人工智能'),
    (r'\b(?:generative|gen\s?AI)\b', r'(?:基因(?:性|型)?|遗传(?:性|型)?)\s*(?:AI|人工智能)|\bGeneral AI\b', '生成式人工智能'),
    (r'\blanguage model', r'语文模[型式]|语言模式', '语言模型'),
    (r'\bbrand equity\b', r'品牌公平', '品牌资产'),
    (r'^(?=.*\bsmoking\b).*\bcontinuous abstinence rate\b',r'中非共和国|持续禁欲率','持续戒烟率'),
    (r'\bcumulat(?:ive|ed) abnormal returns?\b',r'中非共和国|碳减排目标','累积异常收益率'),
    (r'\bconfidence interval',r'置信间隔','置信区间'),
    (r'\bconversational agents?\b',r'(?<=对话)代理商','智能体'),
    (r'\breinforcement learning\b', r'加强学习', '强化学习'),
    (r'\babusive supervision\b', r'虐待监督', '辱虐管理'),
    (r'\bdeep learning\b', '深层学习', '深度学习'),
    (r'\b(?:systematic|systematically) review', r'系统(?:性)?(?:文献)?审查', '系统综述'),
    (r'\bscoping review', r'(?:范围界定|范围)(?:性)?审查', '范围综述'),
    (r'\bmeta[- ]analys', r'(?:梅塔|META)分析', '荟萃分析'),
    (r'\brandomi[sz]ed controlled trial', r'随机控制(?:审判|试验|实验)', '随机对照试验'),
    (r'\b(?:clinical|randomi[sz]ed|controlled) trial', r'(?:临床|随机|对照)审判', '临床试验'),
    (r'\bcohort stud', r'(?:合奏|组群|群组)研究', '队列研究'),
    (r'\brecommender system', '建议系统', '推荐系统'),
    (r'\bchatbot', r'聊天(?:器|者)', '聊天机器人'),
    (r'\bconversational agent', r'谈话代理|对话代理', '对话智能体'),
    (r'\bdigital human', '数字人类', '数字人'),
    (r'\binvasive ventilation\b', r'(?:入侵性|侵入性|侵袭性)通风', '有创机械通气'),
    (r'\bnovel (?:algorithm|method|approach|strategy|framework|system|dataset|scheme|mechanism|technique|model|design|architecture|procedure|solution)', r'小说(?:式)?', '新型'),
    (r'\bpost[- ]?stroke\b', '邮箱病人', '卒中后患者'),
)


def edit_terms(source, result):
    for source_pattern, target_pattern, replacement in TERM_CORRECTIONS:
        if re.search(source_pattern, source, re.I):
            result = re.sub(target_pattern, replacement, result, flags=re.I)
    result = re.sub(r'(?<=[\u3400-\u9fff])\s*,\s*(?=[\u3400-\u9fff])', '，', result)
    result = re.sub(r'(?<=[\u3400-\u9fff])\s*:\s*(?=[\u3400-\u9fff])', '：', result)
    punctuation={'.':'。','?':'？','!':'！',';':'；'}
    result = re.sub(r'(?<=[\u3400-\u9fff])[.?!;](?=\s|$|[\u3400-\u9fff])',
                    lambda m:punctuation[m.group()],result)
    return re.sub(r'(?<=[。？！])[ \t]+(?=[\u3400-\u9fff])', '', result).strip()


class Translator:
    def __init__(self, model_dir=None, threads=4):
        import ctranslate2
        import sentencepiece as sp
        if model_dir is None:
            model_dir = model_path(Path(os.getenv('XDG_CACHE_HOME') or Path.home() / '.cache') / 'aihealth-translation')
        model_dir = Path(model_dir)
        self.model = ctranslate2.Translator(str(model_dir / 'model'), device='cpu', compute_type='int8',
                                            intra_threads=threads, inter_threads=1)
        self.tokens = sp.SentencePieceProcessor(model_file=str(model_dir / 'sentencepiece.model'))

    def translate(self, texts, beam=3):
        # Source token chunks are explicit, so long publisher abstracts are not truncated.
        tokenized, owners = [], []
        for index, text in enumerate(texts):
            for sentence in sentence_chunks(text):
                ids = self.tokens.encode(sentence, out_type=str)
                while ids:
                    end = min(len(ids), 150)
                    if end < len(ids):
                        while end > 100 and not ids[end].startswith('▁'):
                            end -= 1
                    tokenized.append(ids[:end])
                    owners.append(index)
                    ids = ids[end:]
        translated = [[] for _ in texts]
        if tokenized:
            output = self.model.translate_batch(tokenized, max_batch_size=48, beam_size=beam,
                                                max_input_length=0, max_decoding_length=350,
                                                repetition_penalty=1.05, return_end_token=True)
            for index, row in zip(owners, output):
                pieces = row.hypotheses[0]
                if not pieces or pieces[-1] != '</s>':
                    translated[index].append(' [INCOMPLETE] ')
                    continue
                translated[index].append(self.tokens.decode_pieces(pieces[:-1]).replace('▁',' ').strip())
        return [edit_terms(source, ' '.join(parts)) for source,parts in zip(texts, translated)]

    def preserve_numbers(self, source, previous):
        sentences = sentence_chunks(source)
        # Infer each sentence intact first. Fragmenting ordinary prose would
        # change word order even when its original translation is satisfactory.
        rendered = self.translate(sentences)
        for i,(sentence,translation) in enumerate(zip(sentences,rendered)):
            if not check_numbers(sentence,translation):
                continue
            sequence, prose = [], []
            cursor = 0
            for match in PROTECTED.finditer(sentence):
                sequence.extend([sentence[cursor:match.start()], match.group()])
                cursor = match.end()
            sequence.append(sentence[cursor:])
            slots = [n for n in range(0,len(sequence),2) if re.search('[a-zA-Z]',sequence[n])]
            for n in slots:
                prose.append(sequence[n])
            for n,text in zip(slots,self.translate(prose)):
                sequence[n] = text
            rendered[i] = ' '.join(s.strip() for s in sequence if s.strip())
        candidate = edit_terms(source, ' '.join(rendered))
        return candidate if not check_numbers(source,candidate) and not diagnose(source,candidate) else previous


def diagnose(source, target):
    if not target or '[INCOMPLETE]' in target or '<unk>' in target:
        return 'empty or incomplete decoding'
    if not visible_zh(target):
        return 'no Chinese text'
    if len(clean_source(source)) > 65 and len(target) < len(clean_source(source)) * 0.12:
        return 'implausibly short'
    if re.search(r'(.{3,22})\1{4}', target):
        return 'repeated output'
    if '⁇' in target or ('internet archive' not in source.lower() and re.search(r'互联网档案馆|原始内容存档于|存档日期|\(中文\((简体|中国)',target)):
        return 'unknown token or model-added text'
    return ''


def quality_issue(source, target):
    source = clean_source(source)
    defect = diagnose(source,target)
    if defect:
        return defect
    for original, required in [(r'\bdiabetic retinopathy\b','视网膜'),
                               (r'\binvasive (?:mechanical )?ventilation\b','通气'),
                               (r'\bdiscrete choice experiment','离散选择'),
                               (r'\barousal and valence\b',r'效价|情感价|情绪价|愉悦度')]:
        if re.search(original,source,re.I) and not re.search(required,target):
            return 'unrecognized specialist terminology: '+original
    if re.search(r'(?:not (?:able to |possible to )?(?:demonstrate|establish)|failed to (?:demonstrate|establish)) non[- ]?inferiority',source,re.I):
        if not re.search(r'(?:未|不|无法|不能|尚无)[^。；\n]{0,45}非劣|非劣[^。；\n]{0,18}(?:未|不|无法|尚无)',target):
            return 'noninferiority result needs review'
    if '中非共和国' in target and not re.search('Central African Republic',source,re.I):
        return 'unrecognized expansion of CAR'
    if '大赦国际' in target and not re.search('Amnesty',source,re.I):
        return 'unrecognized expansion of AI'
    return '; '.join(check_numbers(source,target))


def read_records(folder):
    rows = {}
    for file in sorted(folder.glob('*.json')):
        rows.update(json.loads(file.read_text()))
    return rows


@contextmanager
def writer_lock(folder):
    # Keep locks outside the catalog to avoid shipping transient state.
    lock = Path(tempfile.gettempdir()) / ('aihealth-translation-' + fingerprint(str(folder.resolve())) + '.lock')
    with lock.open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def write_batch(folder, changes, expected=None):
    folder.mkdir(parents=True, exist_ok=True)
    buckets = {}
    for key, delta in changes.items():
        buckets.setdefault(fingerprint(key)[0], {})[key] = delta
    with writer_lock(folder):
        for shard, delta in buckets.items():
            file = folder / f'{shard}.json'
            rows = json.loads(file.read_text()) if file.exists() else {}
            dirty = False
            for key, changeset in delta.items():
                if expected and key in expected and any(rows.get(key,{}).get(k)!=v for k,v in expected[key].items()):
                    continue
                if all(rows.get(key,{}).get(k)==v for k,v in changeset.items()):
                    continue
                rows.setdefault(key, {}).update(changeset)
                dirty = True
            if not dirty:
                continue
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=folder, delete=False) as out:
                json.dump(rows, out, ensure_ascii=False, sort_keys=True, indent=1)
                out.write('\n')
            os.replace(out.name, file)


def translated_rows(root, field):
    rows = catalog(root)['papers']
    if field == 'title':
        return [(row['doi'].lower() or row['id'], row['title']) for row in rows]
    abstracts = read_records(root/'data'/'abstracts')
    keys = {row['doi'].lower() or row['id'] for row in rows}
    return [(key,row['text']) for key,row in abstracts.items() if key in keys and row.get('text')]


def save_issues(path, issues):
    if path is None:
        return
    path.parent.mkdir(parents=True,exist_ok=True)
    payload=json.dumps(issues,ensure_ascii=False,indent=2,sort_keys=True)+'\n'
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as out:
        out.write(payload)
    os.replace(out.name,path)


def run(root, args, stack):
    dest = root/'data'/'translations'
    translated = read_records(dest)
    engine = None
    strong = None
    issues = {}
    for field in ('title','abstract'):
        if args.field not in ('all',field):
            continue
        reviews = root/'config'/f'reviewed-zh-{field}s.json'
        checked = json.loads(reviews.read_text()) if reviews.is_file() else {}
        zh, sha = field+'_zh', field+'_hash'
        changes, pending, obsolete, expected = {}, [], {}, {}
        for key, text in translated_rows(root,field):
            digest = fingerprint(text)
            row = translated.get(key,{})
            reviewed = checked.get(key,{})
            if reviewed.get(sha) == digest and reviewed.get(zh):
                if row.get(sha) != digest or row.get(zh) != reviewed[zh]:
                    changes[key] = {zh:reviewed[zh],sha:digest}
            elif not args.reviewed_only:
                cached = row.get(zh,'')
                valid = row.get(sha) == digest and cached and not quality_issue(text,cached)
                if not valid:
                    pending.append((key,text,digest))
                    if cached:
                        obsolete[key]={zh:'',sha:digest}
                        expected[key]={zh:cached,sha:row.get(sha)}
        write_batch(dest,changes)
        write_batch(dest,obsolete,expected=expected)
        if not pending:
            print(f'{field}: up to date', flush=True)
            continue
        if strong is None and (args.hymt or args.hymt_url):
            from translation_server import HyMT, local_server
            strong = HyMT(args.hymt_url) if args.hymt_url else stack.enter_context(local_server(args.threads))
        primary_is_strong = bool(strong and (field=='title' or getattr(args,'prefer_hymt_abstracts',False)))
        if engine is None and not primary_is_strong:
            engine = Translator(args.model_dir,args.threads)
        cache = {}
        size = 192 if field == 'title' and not strong else 24
        print(f'{field}: translating {len(pending)} records', flush=True)
        for start in range(0,len(pending),size):
            batch = pending[start:start+size]
            texts = list(dict.fromkeys(text for _,text,_ in batch if text not in cache))
            if texts:
                first = strong if primary_is_strong else engine
                cache.update(zip(texts,first.translate(texts)))
            retry = [text for text in texts if quality_issue(text,cache[text])]
            if retry:
                # A retry may hit an unavailable model. Commit this batch's
                # valid primary results before attempting the other backend.
                good = {key:{zh: cache[text],sha:digest} for key,text,digest in batch
                        if text not in retry and not quality_issue(text,cache[text])}
                write_batch(dest,good)
                if strong and not primary_is_strong:
                    cache.update(zip(retry,strong.translate(retry)))
                else:
                    if engine is None:
                        engine = Translator(args.model_dir,args.threads)
                    cache.update(zip(retry,engine.translate(retry,beam=5)))
            changes = {}
            for key,text,digest in batch:
                result = cache[text]
                if field == 'abstract' and check_numbers(text,result):
                    if engine is None:
                        engine = Translator(args.model_dir,args.threads)
                    result = engine.preserve_numbers(text,result)
                issue = quality_issue(text,result)
                if issue:
                    issues.setdefault(key,{})[field] = issue
                    if len(issues) < 15: print(f'Skipped {key}: {field}: {issue}',file=sys.stderr)
                else:
                    changes[key] = {zh:result,sha:digest}
            write_batch(dest,changes)
            save_issues(args.issues,issues)
            print(f'{field}: {min(start+size,len(pending))}/{len(pending)} processed, {len(issues)} flagged',flush=True)
    save_issues(args.issues,issues)
    return len(issues)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=DEFAULT_ROOT)
    parser.add_argument('--field',choices=('title','abstract','all'),default='all')
    parser.add_argument('--model-dir',type=Path)
    parser.add_argument('--threads',type=int,default=min(os.cpu_count() or 2,4))
    parser.add_argument('--issues',type=Path)
    parser.add_argument('--reviewed-only',action='store_true',
                        help='Apply current editorial translations without running inference')
    backend=parser.add_mutually_exclusive_group()
    backend.add_argument('--hymt',action='store_true',help='Start the verified local Linux Hy-MT2 server on demand')
    backend.add_argument('--hymt-url',help='Use an already running Hy-MT2 loopback server')
    parser.add_argument('--prefer-hymt-abstracts',action='store_true',
                        help='Use Hy-MT2 first for new abstracts; fallback if its output fails validation')
    behavior=parser.add_mutually_exclusive_group()
    behavior.add_argument('--strict',action='store_true',help='Fail with status 2 on outstanding translations (default)')
    behavior.add_argument('--allow-review',action='store_true',
                          help='Save validated records and report quality flags; runtime failures still raise')
    args=parser.parse_args()
    if args.prefer_hymt_abstracts and not (args.hymt or args.hymt_url):
        parser.error('--prefer-hymt-abstracts requires --hymt or --hymt-url')
    with ExitStack() as resources:
        failed = run(args.root,args,resources)
    if failed:
        print(f'{failed} records need translation review', file=sys.stderr)
        if not args.allow_review: sys.exit(2)
