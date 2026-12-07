"""Flag numerical changes and output defects in an English-to-Chinese translation."""
from decimal import Decimal
import re
import unicodedata


NUMBER = re.compile(r'(?<!\d)((?:\d+(?:\.\d+)?|\.\d+))(?:\s*(thousand|million|billion|trillion|万亿|百万|千万|[万亿]))?',re.I)
P_VALUE = re.compile(r'(?<![a-z0-9])p(?:\s*[- ]?value|\s*值)?\s*(<=|>=|[=<>≤≥])\s*(\d*\.\d+|\d+)',re.I)
PCT = re.compile(r'(\d*\.\d+|\d+)\s*(?:%|per\s*cent\b|percent\b)',re.I)
SIGNED = r'[-+]?\s*(?:\d*\.\d+|\d+)'
INTERVAL = re.compile(
    rf'(?:confidence interval|可信区间|置信区间|\bci\b)\s*(?:\(ci\))?\s*[:=,;\[(]*\s*'
    rf'({SIGNED})\s*(?:%\s*)?(?:to|至|到|[,，~～—–-])\s*({SIGNED})', re.I)
WRITTEN = {'zero':0,'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'seven':7,
           'eight':8,'nine':9,'ten':10,'twenty':20,'thirty':30,'forty':40,'fifty':50,
           'sixty':60,'seventy':70,'eighty':80,'ninety':90}
WRITTEN_SCALE = re.compile(r'\b('+'|'.join(WRITTEN)+r') (?=(?:thousand|million|billion|trillion)\b)')
MONTHS={name:i+1 for i,name in enumerate(('january','february','march','april','may','june',
                                           'july','august','september','october','november','december'))}
DATED_MONTH=re.compile(r'\b('+'|'.join(MONTHS)+r')\s+(?=\(?\d{1,4}\b)')
ZH_DIGITS={'零':0,'一':1,'二':2,'两':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9}
ZH_UNIT_VALUE=re.compile(r'([零一二两三四五六七八九十]{1,3})(?=[月万亿])')
SCALE = {'thousand':10**3,'million':10**6,'billion':10**9,'trillion':10**12,'万':10**4,'百万':10**6,'千万':10**7,'亿':10**8,'万亿':10**12}
SMALL = {0:'零',1:'一',2:'二两',3:'三',4:'四',5:'五',6:'六',7:'七',8:'八',9:'九',10:'十'}


def numeric_text(text):
    text = unicodedata.normalize('NFKC', text).lower()
    text = re.sub(r'(?<=\d)[·．](?=\d)', '.', text).replace('−','-')
    text = WRITTEN_SCALE.sub(lambda m:str(WRITTEN[m.group(1)])+' ',text)
    text = DATED_MONTH.sub(lambda m:str(MONTHS[m.group(1)])+'月 ',text)
    def zh_unit(match):
        chars=match.group(1)
        if '十' in chars:
            tens,units=chars.split('十',1)
            if (not tens or tens in ZH_DIGITS) and (not units or units in ZH_DIGITS):
                return str(ZH_DIGITS.get(tens,1)*10+ZH_DIGITS.get(units,0))
        return str(ZH_DIGITS[chars]) if chars in ZH_DIGITS else chars
    text = ZH_UNIT_VALUE.sub(zh_unit,text)
    return re.sub(r'(?<=\d)[,\u2009\u202f ](?=\d{3}(?:[^\d]|$))','',text)


def numbers(text):
    return {Decimal(m.group(1)) * SCALE.get((m.group(2) or '').lower(),1) for m in NUMBER.finditer(text)}


def p_values(text):
    return {({'≤':'<=','≥':'>='}.get(m.group(1),m.group(1)),Decimal(m.group(2))) for m in P_VALUE.finditer(text)}


def percentage_values(text):
    return {Decimal(m.group(1)) for m in PCT.finditer(text)}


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
    introduced = sorted(x for x in right-left if x>10 and x not in percentage_values(original))
    if introduced:
        issues.append('additional numeric values '+', '.join(format(n,'f') for n in introduced[:8]))
    changed_percent = percentage_values(original)^percentage_values(rendered)
    if changed_percent:
        issues.append('changed percentages '+', '.join(format(n,'f') for n in sorted(changed_percent)[:6]))
    if p_values(original)-p_values(rendered):
        issues.append('changed P-value expression')
    if confidence_intervals(original)-confidence_intervals(rendered):
        issues.append('changed or unrecognized confidence interval')
    if ('internet archive' not in original and re.search('互联网档案馆|存档日期|存檔日期',target)) or '(中文(中国' in target:
        issues.append('model-added bibliographic text')
    return issues
