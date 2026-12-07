"""Look up abstracts by exact DOI. Public data stores licensed text or a source link."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from difflib import SequenceMatcher
import gzip
import hashlib
import html
from html.parser import HTMLParser
from http.client import IncompleteRead
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen

from build_site import DEFAULT_ROOT, catalog
from publisher_abstracts import get_publisher_abstract, publisher_target, UnverifiedArticle
from repec_abstracts import SERIES, fetch_feed, read_feed

CROSSREF = 'https://api.crossref.org/works'
EPMC = 'https://www.ebi.ac.uk/europepmc/webservices/rest/search'
OPENALEX = 'https://api.openalex.org/works'
OPENAIRE = 'https://api.openaire.eu/graph/v4/research-products'
UA = 'AIHealthLibrary/1.0 (https://github.com/Mktming/aihealth)'
SOURCE_ERRORS = (HTTPError, URLError, TimeoutError, ConnectionError, IncompleteRead, json.JSONDecodeError)


def atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        stream.write(text)
    Path(stream.name).replace(path)


def load_url(url, cache, refresh=False):
    cache_file = cache / (hashlib.sha256(url.encode()).hexdigest()+'.json.gz')
    if cache_file.exists() and not refresh:
        with gzip.open(cache_file, 'rt', encoding='utf-8') as stream:
            return json.load(stream)
    for attempt in range(4):
        try:
            request = Request(url, headers={'User-Agent':UA, 'Accept':'application/json'})
            if url.startswith(EPMC+'?') and len(url)>2000:
                request = Request(EPMC+'POST',data=url.split('?',1)[1].encode(),headers={
                    'User-Agent':UA,'Content-Type':'application/x-www-form-urlencoded','Accept':'application/json'})
            with urlopen(request,timeout=45) as response:
                obj = json.load(response)
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=cache_file.parent,delete=False) as stream:
                stream.write(gzip.compress(json.dumps(obj,ensure_ascii=False,separators=(',',':')).encode()))
            Path(stream.name).replace(cache_file)
            return obj
        except SOURCE_ERRORS as err:
            if isinstance(err,HTTPError) and (err.code < 500 and err.code not in (408,429)):
                raise
            if attempt == 3: raise
            delay = 2**attempt
            if isinstance(err,HTTPError) and err.headers.get('Retry-After','').isdigit():
                delay = max(delay,int(err.headers['Retry-After']))
            if delay > 60: raise
            time.sleep(delay)


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.chunks=[]
    def handle_data(self, text):
        self.chunks.append(text)
    def handle_endtag(self,tag):
        if tag.split(':')[-1] in {'p','title','sec','div','h2','h3','li','br'}:
            self.chunks.append(' ')
    def handle_starttag(self,tag,attrs):
        if tag.split(':')[-1] == 'br': self.chunks.append(' ')


def plain(text):
    parser=PlainText(); parser.feed(html.unescape(text or '')); parser.close()
    text=' '.join(''.join(parser.chunks).split())
    text=re.sub(r'^\s*Abstract\s*[:.\-]?\s*(?=[A-Z])','',text)
    # Repeated placeholder or cross-reference notices are not article abstracts.
    if len(text)<22 or re.match(r'^(no abstract|abstract (not|is not)|please see|this (article|item) (has (no|not)|does not have)|open access\. this is an open access article distributed)',text,re.I):
        return ''
    return text


def crossref_license(item):
    for lic in item.get('license',[]):
        if lic.get('content-version','unspecified').lower() not in ('vor','unspecified'): continue
        start=lic.get('start',{}).get('date-time','')[:10]
        if start and start > date.today().isoformat(): continue
        url=lic.get('URL','')
        if urlparse(url).hostname not in ('creativecommons.org','www.creativecommons.org'):continue
        match=re.fullmatch(r'/(?:licenses|licences)/(by(?:-nc)?(?:-sa)?)/(\d\.\d)(?:/.*)?',urlparse(url).path,re.I)
        if match:
            name,version=match.groups()
            return {'license':'CC '+name.upper()+' '+version,'license_url':f'https://creativecommons.org/licenses/{name.lower()}/{version}/'}
        z=re.fullmatch(r'/publicdomain/zero/(1\.0)(?:/.*)?',urlparse(url).path)
        if z:return {'license':'CC0 1.0','license_url':'https://creativecommons.org/publicdomain/zero/1.0/'}
    return {}


def epmc_url(dois):
    return EPMC+'?'+urlencode({'query':' OR '.join('DOI:"'+d+'"' for d in dois),'resultType':'core','format':'json','pageSize':len(dois)})


def urls_for(source, ids):
    if source=='Crossref':
        return CROSSREF+'?'+urlencode({'filter':','.join('doi:'+d for d in ids),'select':'DOI,abstract,license','rows':len(ids)})
    if source=='Europe PMC': return epmc_url(ids)
    if source=='OpenAIRE':
        return OPENAIRE+'?'+urlencode({'filter':'ids.doi:'+'|'.join(ids),'select':'id,pids,mainTitle,descriptions','page_size':100})
    return OPENALEX+'?'+urlencode({'filter':'doi:'+'|'.join(ids),'select':'id,doi,abstract_inverted_index,primary_location','per_page':len(ids)})


def restore(index):
    if not isinstance(index,dict) or not index:return ''
    positions = sorted((pos,word) for word,indices in index.items() for pos in indices)
    if [p for p,_ in positions] != list(range(len(positions))):return ''
    return plain(' '.join(word for _,word in positions))


def load_batch(source, ids, cache):
    requested=set(ids)
    obj=load_url(urls_for(source,ids),cache)
    if source=='Crossref': rows=obj['message']['items']
    elif source=='Europe PMC': rows=obj['resultList']['result']
    else: rows=obj['results']
    result={}
    for row in rows:
        if source=='OpenAIRE':
            matches={(pid.get('value') or '').lower() for pid in row.get('pids',[]) if pid.get('scheme')=='doi'} & requested
            if len(matches)!=1: continue
            doi=next(iter(matches))
        else:
            doi=(row.get('DOI') or row.get('doi') or '').lower().removeprefix('https://doi.org/')
        if doi not in requested: continue
        link='https://doi.org/'+quote(doi,safe='/():;.-_')
        if source=='Crossref':
            text=plain(row.get('abstract','')); lic=crossref_license(row); api=CROSSREF+'/'+quote(doi,safe='/')
        elif source=='Europe PMC':
            text=plain(row.get('abstractText','')); lic={}; api=epmc_url([doi]); link='https://europepmc.org/article/'+quote(row['source'])+'/'+quote(row['id'])
        elif source=='OpenAIRE':
            descriptions=[plain(s) for s in (row.get('descriptions') or []) if isinstance(s,str)]
            text=next((s for s in descriptions if s and s.casefold()!=plain(row.get('mainTitle','')).casefold()),'')
            lic={};api=urls_for(source,[doi]);link='https://explore.openaire.eu/search/publication?pid='+quote(doi,safe='')
        else:
            text=restore(row.get('abstract_inverted_index')); lic={}
            api=OPENALEX+'/'+row['id'].rsplit('/',1)[-1];link=row['id']
        # Indexes occasionally carry only the start of a sentence or an OCR footer.
        if source in ('OpenAlex','OpenAIRE') and (len(text.split())<15 or
                re.search(r'(?:[…]|\.{3})$|\b(?:the|of|a|and|but|as|in|to|for|by)$',text,re.I)):
            text=''
        result[doi]={'text':text,'source':source,'url':link,'api_url':api,**lic}
    return result


def preprint_target(paper):
    link = urlparse(paper.get('fulltext',''))
    if link.hostname != 'arxiv.org':
        return None
    match = re.fullmatch(r'/(?:pdf|abs)/(\d{4}\.\d{4,5})(v\d+)?(?:\.pdf)?/?',link.path)
    return match.group(1) if match else None


def preprint_abstract(paper, identifier, cache):
    api = 'https://api.datacite.org/dois/10.48550/arXiv.' + identifier
    metadata = load_url(api,cache)['data']['attributes']
    if metadata['doi'].lower() != '10.48550/arxiv.' + identifier:
        return {}
    def title_key(text):
        return re.sub(r'[^\w]+','',html.unescape(text).casefold())
    title = title_key(paper['title'])
    titles = [title_key(entry['title']) for entry in metadata.get('titles',[]) if entry.get('title')]
    related = [row.get('relatedIdentifier','').lower() for row in metadata.get('relatedIdentifiers',[])
               if row.get('relationType') in ('IsVersionOf','IsPreprintOf','IsIdenticalTo')]
    if paper.get('doi','').lower() not in related and not any(
            SequenceMatcher(None,title,value).ratio()>=0.86 for value in titles):
        return {}
    text = next((plain(d['description']) for d in metadata.get('descriptions',[])
                 if d.get('descriptionType')=='Abstract' and d.get('description')),'')
    if not text:
        return {}
    rights = crossref_license({'license':[{'URL':r.get('rightsUri','')} for r in metadata.get('rightsList',[])]})
    if rights:
        names = [r['name'] for r in metadata.get('creators',[]) if r.get('name')]
        if names: rights['attribution'] = ', '.join(names)
    return {'text':text,'source':'arXiv 作者稿','url':'https://arxiv.org/abs/'+identifier,
            'api_url':api,**rights}


def sharded(folder):
    return {k:v for f in sorted(folder.glob('*.json')) for k,v in json.loads(f.read_text()).items()}


def save_shards(folder, records):
    shards={}
    for k in sorted(records):
        shard=hashlib.sha256(k.encode()).hexdigest()[0]
        shards.setdefault(shard,{})[k]=records[k]
    for shard in '0123456789abcdef':
        path=folder/(shard+'.json')
        if shard in shards or path.exists():
            blob=json.dumps(shards.get(shard,{}),ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n'
            if not path.is_file() or path.read_text()!=blob:atomic(path,blob)


def run(root, cache, private=None, limit=None, seed_file=None, refresh=False, allow_pending=False):
    papers = catalog(root)['papers']
    by_id = {p.get('doi','').lower() or p['id']:p for p in papers}
    data = root/'data'
    public = sharded(data/'abstracts')
    locations = sharded(data/'abstract-locations')
    checks = sharded(data/'abstract-checks')
    now = date.today()
    due = sorted(k for k in by_id if refresh or now.isoformat() >= checks.get(k,''))[:limit]
    ids = [k for k in due if by_id[k].get('doi')]
    print(f'Checking {len(due)} records ({len(ids)} DOI)',flush=True)
    private_records = sharded(private) if private else {}
    found = {}
    licensed = {}
    failed_sources = {}
    seeds = json.loads(seed_file.read_text()) if seed_file else {}
    for key in due:
        if key in seeds and seeds[key].get('text') and urlparse(seeds[key].get('url','')).scheme=='https':
            found[key]=seeds[key]
    priority = {name:i for i,name in enumerate(('Crossref','Europe PMC','AIS eLibrary','ScienceDirect','Springer Nature','RePEc','OpenAlex','OpenAIRE'))}

    def apply(source, batch, result):
        for key, rec in result.items():
            if rec.get('license_url'):
                licensed[key] = {f:rec[f] for f in ('license','license_url')}
            if rec['text'] and (key not in found or priority[source] <= priority.get(found[key]['source'],99)):
                found[key] = rec

    def flush():
        for key,rec in found.items():
            p=by_id[key]; lic=licensed.get(key,{})
            if not lic and p.get('pdfLicenseUrl'):
                lic=crossref_license({'license':[{'URL':p['pdfLicenseUrl'],'content-version':'vor'}]})
            if rec['source']=='arXiv 作者稿':
                lic={f:rec[f] for f in ('license','license_url') if rec.get(f)}
            if lic:
                authors = ', '.join(p.get('authors',[])) or p['title']
                public[key]={**rec,**lic,'attribution':rec.get('attribution') or p.get('pdfAttribution') or authors}
                locations.pop(key,None)
            elif key not in public:
                locations[key]={f:rec[f] for f in ('source','url','api_url') if rec.get(f)}
            private_records[key]=rec
        save_shards(data/'abstracts',public)
        save_shards(data/'abstract-locations',locations)
        if private: save_shards(private,private_records)

    def collect(plans):
        pools=[]; jobs={}; processed=0
        try:
            for source,keys,size,workers in plans:
                pool=ThreadPoolExecutor(max_workers=workers);pools.append(pool)
                for i in range(0,len(keys),size):
                    batch=keys[i:i+size]
                    jobs[pool.submit(load_batch,source,batch,cache)]=(source,batch)
            for future in as_completed(jobs):
                source,batch=jobs[future]
                try: result=future.result()
                except SOURCE_ERRORS as err:
                    print(f'{source} retry needed for {len(batch)} records: {str(err)[:100]}',flush=True)
                    for key in batch: failed_sources.setdefault(key,set()).add(source)
                    continue
                apply(source,batch,result);processed+=1
                if processed%30==0:
                    flush();print(f'Checked {processed}/{len(jobs)} batches, located {len(found)} abstracts',flush=True)
        finally:
            for pool in pools:pool.shutdown(wait=True)
        flush()

    collect([('Crossref',ids,75,2)])
    wanted=[key for key in ids if key not in found]
    print(f'After Crossref: {len(found)} abstracts, {len(licensed)} known licences, {len(wanted)} DOI to supplement.',flush=True)
    collect([('Europe PMC',wanted,25,3),('OpenAlex',wanted,75,3),('OpenAIRE',wanted,50,3)])
    publisher_keys=[key for key in due if key not in found and publisher_target(by_id[key])]
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs={pool.submit(get_publisher_abstract,by_id[k],cache,UA):k for k in publisher_keys}
        for future in as_completed(jobs):
            key=jobs[future]
            try: result=future.result()
            except (HTTPError,URLError,TimeoutError,ConnectionError,UnverifiedArticle) as exc:
                if not isinstance(exc,HTTPError) or exc.code!=404:
                    failed_sources.setdefault(key,set()).add('Publisher')
                continue
            if result.get('text'): found[key]=result
    for journal, series in SERIES.items():
        titles = {key:by_id[key]['title'] for key in ids if key not in found and by_id[key]['journal']==journal}
        if not titles:
            continue
        try:
            path = fetch_feed(series, cache)
        except (subprocess.SubprocessError,OSError) as exc:
            print(f'RePEc {series} retry needed: {exc}',flush=True)
            for key in titles: failed_sources.setdefault(key,set()).add('RePEc')
            continue
        found.update(read_feed(path, titles, plain))
    for key in ids:
        if key in found or not (arxiv_id:=preprint_target(by_id[key])):
            continue
        try: preprint = preprint_abstract(by_id[key],arxiv_id,cache)
        except SOURCE_ERRORS as exc:
            if not isinstance(exc,HTTPError) or exc.code!=404:
                failed_sources.setdefault(key,set()).add('DataCite')
            continue
        if preprint: found[key]=preprint
    flush()
    # If an authority was unavailable we cannot assert that an abstract is missing.
    # A Crossref failure can also hide translation permission on a known abstract.
    pending={k for k,sources in failed_sources.items() if k not in found or ('Crossref' in sources and k not in public)}
    for key in due:
        if key in pending:checks.pop(key,None);continue
        days=56+int(hashlib.sha256(key.encode()).hexdigest()[:4],16)%84
        checks[key]=(now+timedelta(days=days)).isoformat()
    save_shards(data/'abstract-checks',checks)
    print(f'Public: {len(public)}; external abstracts: {len(locations)}; pending sources: {len(pending)}.',flush=True)
    if pending:
        print('::warning::Some metadata sources were unavailable. Affected records remain due for retry.',flush=True)
        if not allow_pending:raise SystemExit(1)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache',type=Path,help='Private API cache; defaults to a temporary directory')
    parser.add_argument('--private','--private-dir',type=Path,help='Optional private archive for personal reading, outside repository')
    parser.add_argument('--allow-pending',action='store_true',help='Publish partial updates on transient API failures; retry missing sources next run')
    parser.add_argument('--refresh',action='store_true',help='Re-evaluate all records using the supplied API cache')
    parser.add_argument('--seed-private',type=Path,help='Optional trusted, previously verified local abstract records keyed by DOI/id')
    parser.add_argument('--limit',type=int,help='Maximum number of due records to check')
    args=parser.parse_args()
    for output in (args.cache,args.private):
        if output and output.resolve().is_relative_to(DEFAULT_ROOT.resolve()):parser.error('Private cache must be outside the public repository')
    with tempfile.TemporaryDirectory() as temp:
        run(DEFAULT_ROOT,args.cache or Path(temp),args.private,args.limit,args.seed_private,args.refresh,args.allow_pending)
