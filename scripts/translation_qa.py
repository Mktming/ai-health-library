"""Flag numerical changes and output defects in an English-to-Chinese translation."""
from decimal import Decimal
import re
import unicodedata


NUMBER = re.compile(r'(?<!\d)((?:\d+(?:\.\d+)?|\.\d+))(?:[-\s]*(thousand|million|billion|trillion|万亿|百万|千万|[万亿]))?',re.I)
P_VALUE = re.compile(r'(?<![a-z0-9])p(?:\s*[- ]?value|\s*值)?\s*(<=|>=|[=<>≤≥])\s*(\d*\.\d+|\d+)',re.I)
PCT = re.compile(r'(\d*\.\d+|\d+)\s*(?:%|per\s*cent\b|percent\b)(?![-‐‑\s]*points?\b)',re.I)
PCT_RANGE=re.compile(r'(\d*\.\d+|\d+)\s*%?\s*(?:[-~～—]|to|至|到)\s*-?\s*(\d*\.\d+|\d+)\s*(?:%|per\s*cent\b|percent\b)',re.I)
POINTS = re.compile(r'(\d*\.\d+|\d+)\s*(?:(?:%|percentage|percent)[-‐‑\s]*points?\b|个百分点)',re.I)
NEGATIVE_PCT = re.compile(r'(?<![\d%])(?:-\s*|(?:降低|下降|减少)(?:了)?\s*)(\d*\.\d+|\d+)\s*(?:%|percent\b|per\s*cent\b)',re.I)
BETA = re.compile(r'(?:β|\bbeta\b)\s*(?:值)?\s*[:=为]?\s*([-+]?\s*(?:\d*\.\d+|\d+))',re.I)
SIGNED = r'[-+]?\s*(?:\d*\.\d+|\d+)'
INTERVAL = re.compile(
    rf'(?:confidence interval|可信区间|置信区间|\bci\b)\s*(?:[\[(]ci[\])])?\s*(?:为)?\s*[:=,;\[(]*\s*'
    rf'({SIGNED})\s*(?:%\s*)?(?:to|至|到|[,，~～—–-])\s*({SIGNED})', re.I)
WRITTEN = {'zero':0,'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'seven':7,
           'eight':8,'nine':9,'ten':10,'eleven':11,'twelve':12,'thirteen':13,'fourteen':14,
           'fifteen':15,'sixteen':16,'seventeen':17,'eighteen':18,'nineteen':19,
           'twenty':20,'thirty':30,'forty':40,'fifty':50,
           'sixty':60,'seventy':70,'eighty':80,'ninety':90}
WRITTEN_SCALE = re.compile(r'\b('+'|'.join(WRITTEN)+r') (?=(?:thousand|million|billion|trillion)\b)')
MONTHS={name:i+1 for i,name in enumerate(('january','february','march','april','may','june',
                                           'july','august','september','october','november','december'))}
DATED_MONTH=re.compile(r'\b('+'|'.join(MONTHS)+r')\s+(?=\(?\d{1,4}\b)')
COMPOUND_COUNT=re.compile(r'\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)[- ](one|two|three|four|five|six|seven|eight|nine)\b')
HUNDREDS=re.compile(r'\b(one|two|three|four|five|six|seven|eight|nine) hundred(?: (?:and )?(\d{1,2}|'+'|'.join(WRITTEN)+r'))?\b')
DECADES=re.compile(r'\b(\d+|'+'|'.join(WRITTEN)+r') decades?\b')
ZH_DIGITS={'零':0,'一':1,'二':2,'两':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9}
ZH_UNIT_VALUE=re.compile(r'([零一二两三四五六七八九十百千]{1,9})(?=[余多]?[年月万亿个项所家种名例组篇])')
SCALE = {'thousand':10**3,'million':10**6,'billion':10**9,'trillion':10**12,'万':10**4,'百万':10**6,'千万':10**7,'亿':10**8,'万亿':10**12}
SMALL = {0:'零',1:'一',2:'二两',3:'三',4:'四',5:'五',6:'六',7:'七',8:'八',9:'九',10:'十'}


def numeric_text(text):
    text = unicodedata.normalize('NFKC', text).lower()
    text = re.sub(r'(?<=\d)[·．](?=\d)', '.', text).replace('−','-').replace('–','-')
    text = re.sub(r'\b0\s+\.\s+(?=\d)','0.',text)
    text = COMPOUND_COUNT.sub(lambda m:str(WRITTEN[m.group(1)]+WRITTEN[m.group(2)]),text)
    def hundred(match):
        last=match.group(2) or 'zero'
        return str(WRITTEN[match.group(1)]*100+(int(last) if last.isdigit() else WRITTEN[last]))
    text=HUNDREDS.sub(hundred,text)
    text=DECADES.sub(lambda m:str((int(m.group(1)) if m.group(1).isdigit() else WRITTEN[m.group(1)])*10)+' years',text)
    text=re.sub(r'([一二两三四五六七八九]|\d+)\s*个十年',
                lambda m:str((int(m.group(1)) if m.group(1).isdigit() else ZH_DIGITS[m.group(1)])*10)+'年',text)
    text = WRITTEN_SCALE.sub(lambda m:str(WRITTEN[m.group(1)])+' ',text)
    text = DATED_MONTH.sub(lambda m:str(MONTHS[m.group(1)])+'月 ',text)
    def zh_unit(match):
        chars=match.group(1)
        total=0
        digit=None
        for char in chars:
            if char in ZH_DIGITS:
                digit=ZH_DIGITS[char]
            else:
                total+=(digit if digit is not None else 1)*{'十':10,'百':100,'千':1000}[char]
                digit=None
        return str(total+(digit or 0))
    text = re.sub(r'[数幾几][十百千万亿]+','若干',text)
    text = ZH_UNIT_VALUE.sub(zh_unit,text)
    text = re.sub(r'(?<=\d)[余多](?=[万亿])','',text)
    return re.sub(r'(?<![\d.])\d{1,3}(?:[,\u2009\u202f ]\d{3})+(?!\d)',
                  lambda m:re.sub(r'[,\u2009\u202f ]','',m.group()),text)


def numbers(text):
    return {Decimal(m.group(1)) * SCALE.get((m.group(2) or '').lower(),1) for m in NUMBER.finditer(text)}


def p_values(text):
    def comparison(match):
        op={'大于':'>','小于':'<','等于':'=','不超过':'<=','低于':'<','高于':'>'}[match.group(1)]
        return 'p'+op
    text=re.sub(r'p\s*值?\s*(?:均|都|均为|为)?\s*(不超过|大于|小于|等于|低于|高于)',comparison,text)
    return {({'≤':'<=','≥':'>='}.get(m.group(1),m.group(1)),Decimal(m.group(2))) for m in P_VALUE.finditer(text)}


def percentage_values(text):
    explicit={Decimal(m.group(1)) for m in PCT.finditer(text)}
    return explicit|{Decimal(v) for pair in PCT_RANGE.findall(text) for v in pair}


def confidence_intervals(text):
    return {(Decimal(a.replace(' ','')),Decimal(b.replace(' ',''))) for a,b in INTERVAL.findall(text)}


def missing_values(src,dst,translation):
    missing = []
    for value in sorted(src-dst):
        if value in SMALL and any(ch in translation for ch in SMALL[value]):
            continue
        missing.append(format(value,'f'))
    return missing


def check_numbers(source,target):
    original = numeric_text(source)
    rendered = numeric_text(target)
    left,right = numbers(original), numbers(rendered)
    issues = []
    missing = missing_values(left,right,rendered)
    if missing:
        issues.append('missing or changed numeric values '+', '.join(missing[:8]))
    words=set(re.findall(r'\b[a-z]+\b',original))
    written_counts={WRITTEN[w] for w in words if w in WRITTEN}|{MONTHS[w] for w in words if w in MONTHS}
    introduced = sorted(x for x in right-left if x>10 and x not in written_counts and x not in percentage_values(original))
    if introduced:
        issues.append('additional numeric values '+', '.join(format(n,'f') for n in introduced[:8]))
    changed_percent = percentage_values(original)^percentage_values(rendered)
    if changed_percent:
        issues.append('changed percentages '+', '.join(format(n,'f') for n in sorted(changed_percent)[:6]))
    source_negative={Decimal(n) for n in NEGATIVE_PCT.findall(original)}
    if source_negative-{Decimal(n) for n in NEGATIVE_PCT.findall(rendered)}:
        issues.append('changed sign of a percentage')
    source_points={Decimal(n) for n in POINTS.findall(original)}
    if source_points-{Decimal(n) for n in POINTS.findall(rendered)}:
        issues.append('changed percentage-point expression')
    if p_values(original)-p_values(rendered):
        issues.append('changed P-value expression')
    if confidence_intervals(original)-confidence_intervals(rendered):
        issues.append('changed or unrecognized confidence interval')
    if {Decimal(n.replace(' ','')) for n in BETA.findall(original)}-{Decimal(n.replace(' ','')) for n in BETA.findall(rendered)}:
        issues.append('changed beta coefficient')
    if ('internet archive' not in original and re.search('互联网档案馆|存档日期|存檔日期',target)) or '(中文(中国' in target:
        issues.append('model-added bibliographic text')
    return issues
