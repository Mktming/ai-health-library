"""Read only the publicly displayed abstract from known publishers' article pages."""
import codecs
import hashlib
import json
from html.parser import HTMLParser
from pathlib import Path
import tempfile
from urllib.parse import quote, unquote, urlparse
from urllib.request import Request, urlopen


class UnverifiedArticle(Exception):
    """An error or redirect page omitted the requested article identity."""


class AbstractSection(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.dois = set()
        self.canonical = ''
        self.container = ''
        self.depth = 0
        self.finished = False
        self.text = []

    def handle_starttag(self,tag,attrs):
        attrs = dict(attrs)
        if tag=='meta':
            if (attrs.get('name') or '').lower() in ('citation_doi','bepress_citation_doi'):
                self.dois.add((attrs.get('content') or '').strip().lower())
            if attrs.get('name')=='bepress_citation_abstract_html_url':
                self.canonical=attrs.get('content','').rstrip('/')
        if tag=='link' and attrs.get('rel')=='canonical':
            self.canonical=attrs.get('href','').rstrip('/')
        if self.finished:return
        if self.depth:
            if tag==self.container:self.depth+=1
            if tag in ('p','div','h2','h3','br','li'):self.text.append(' ')
        elif ((tag=='section' and (attrs.get('data-title') or '').lower()=='abstract' and (attrs.get('lang') or 'en').lower().startswith('en')) or
              (tag=='div' and attrs.get('id')=='abstract')):
            self.container=tag;self.depth=1

    def handle_endtag(self,tag):
        if self.depth and tag==self.container:
            self.depth-=1
            if not self.depth:self.finished=True
        if self.depth and tag in ('p','li','h2','h3','div'):self.text.append(' ')

    def handle_data(self,data):
        if self.depth:self.text.append(data)


def publisher_target(p):
    doi=p.get('doi','').lower()
    if doi.startswith('10.1007/'):
        return ('Springer Nature','https://link.springer.com/article/'+quote(doi,safe='/.()-'))
    url=p.get('url','')
    if not doi and urlparse(url).hostname=='aisel.aisnet.org':return ('AIS eLibrary',url)
    return None


def get_publisher_abstract(p,cache,ua):
    source,url=publisher_target(p)
    cached=cache/(hashlib.sha256(url.encode()).hexdigest()+'.publisher.json')
    if cached.is_file():return json.loads(cached.read_text())
    parser=AbstractSection()
    with urlopen(Request(url,headers={'User-Agent':ua,'Accept':'text/html'}),timeout=20) as response:
        # Stop at the abstract; an open-access article may contain a large full text below it.
        decoder=codecs.getincrementaldecoder(response.headers.get_content_charset() or 'utf-8')(errors='replace')
        for _ in range(24):
            chunk=response.read(64*1024)
            if not chunk:break
            parser.feed(decoder.decode(chunk))
            if parser.finished:break
    doi=p.get('doi','').lower()
    valid=doi in parser.dois if doi else url.rstrip('/')==parser.canonical
    if not valid and doi and urlparse(parser.canonical).hostname=='link.springer.com':
        valid=unquote(urlparse(parser.canonical).path).lower()=='/article/'+doi
    if not valid:raise UnverifiedArticle('Publisher did not return the requested article: '+url)
    text=' '.join(''.join(parser.text).split()).removeprefix('Abstract').strip() if parser.finished else ''
    result={'source':source,'url':url,'text':text}
    cache.mkdir(parents=True,exist_ok=True)
    # Each DOI maps to a unique cache key; write atomically for an interrupted harvest.
    with tempfile.NamedTemporaryFile('w',encoding='utf-8',dir=cache,delete=False) as file:
        json.dump(result,file,ensure_ascii=False)
    Path(file.name).replace(cached)
    return result
