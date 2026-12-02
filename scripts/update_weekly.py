#!/usr/bin/env python3
"""Weekly Crossref journal watch. Public bibliographic metadata only.

Each run requests electronic and print ISSNs, checks the online and publication
date indexes, and deduplicates by DOI. Abstracts inform filtering but are never
published. The 15 medical/science titles also use Europe PMC MED first publication dates. A failed or incomplete query aborts before any catalog is written.
"""
import argparse
import datetime as dt
import html
import gzip
import json
import os
import re
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
ROWS = 200
DAY = dt.timedelta(days=1)
# Require a digital concept and a health concept in the same title/abstract.
# The separate standalone AI branch is deliberately case-sensitive.
DIGITAL = re.compile(r"\b(?:artificial intelligence|machine learning|deep learning|neural networks?|large language models?|language models?|foundation models?|generative (?:AI|model\w*)|computer vision|convolutional networks?|natural language processing|digital (?:health\w*|medic\w*|therap\w*|intervention\w*|human\w*|phenotyp\w*)|mobile health|mhealth|ehealth|wearable\w*|tele(?:health|medicine|monitoring|consultation)\w*|virtual (?:care|consultation|reality|agent)\w*|remote (?:care|patient monitoring|monitoring)|electronic (?:health|medical) records?|chatbots?|conversational (?:agents?|assistants?|AI)|ambient (?:scrib\w*|AI)|clinical decision support|patient portals?|health (?:apps?|platforms?)|symptom checkers?|medical informatics|algorithmic (?:aversion|bias|fairness)|online (?:health\w*|medical|physician\w*|consultation\w*)|digital twin\w*|smartphone\w*|medical robots?|LLMs?)\b", re.I)
AI = re.compile(r"\bAI\b")
HEALTH = re.compile(r"\b(?:health\w*|medicin\w*|medical|biomedic\w*|clinic\w*|patient\w*|hospital\w*|physician\w*|nurs(?:e|es|ing)|caregivers?|diagnos\w*|disease\w*|illness\w*|therapy|therapies|therapeut\w*|ehealth|mhealth|telehealth|telemedicine|radiolog\w*|cancer\w*|oncolog\w*|tumou?rs?|diabet\w*|cardio\w*|depress\w*|mental health|psychiatr\w*|psychotherap\w*|dementia|alzheimer\w*|parkinson\w*|retinopath\w*|pulmonary|hypertension|surger\w*|surgical|mortalit\w*|screening|patholog\w*)\b", re.I)
MANAGEMENT = {"misq","isr","management_science","jcr","jmr","jm"}
# Reduce the amount of full MED metadata to retrieve for general journals. The
# local title/abstract screen below is applied even if the source query matched.
EPMC_TOPICS = (
    '"artificial intelligence"', 'AI', '"machine learning"', '"deep learning"', '"neural network"',
    '"language model"', '"foundation model"', '"computer vision"', '"natural language processing"',
    'digital', 'ehealth', 'mhealth', 'wearable*', 'telehealth', 'telemedicine', 'telemonitor*', 'teleconsult*',
    'virtual', '"remote monitoring"', '"remote care"', '"remote patient monitoring"', '"electronic health record"',
    '"electronic medical record"', 'chatbot*', 'conversational', 'ambient', '"clinical decision support"',
    '"patient portal"', '"health app"', '"health platform"', '"symptom checker"', '"medical informatics"',
    '"algorithmic aversion"', '"algorithmic bias"', '"algorithmic fairness"', 'online', 'smartphone*', '"medical robot"', 'LLM*'
)
IDENTITY = re.compile(r"10\.\d{4,9}/\S+", re.I)


def plain(value):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(value or ""))).split())


def publication_date(item):
    for key in ("published-online", "published-print", "published", "issued"):
        parts = (item.get(key) or {}).get("date-parts") or []
        if parts and len(parts[0]) == 3:
            return dt.date(*parts[0]), key
    return None, None


def article_kind(item, title):
    low = title.lower()
    update = {str(x.get("type", "")).lower() for x in item.get("update-to", [])}
    if "retraction" in update or re.match(r"^(?:retract(?:ion|ed)|withdrawal|withdrawn)\b", low):
        return "撤稿相关通知"
    if update & {"correction","erratum","corrigendum"} or re.match(r"^((author|publisher) )?(addendum|correction|corrigendum|erratum)\b", low):
        return "更正或补充"
    return "期刊条目"


def topic_terms(title, abstract):
    words = title + " " + plain(abstract)
    matches = sorted({m.group().lower() for m in DIGITAL.finditer(words)})
    if AI.search(words):
        matches.append("AI")
    return matches, bool(matches and HEALTH.search(words))


def normalize(item, journal, earliest, until):
    if not {s.upper() for s in item.get("ISSN", [])} & set(journal["issns"]):
        raise ValueError(f"unexpected or absent ISSN for {item.get('DOI')}")
    doi = (item.get("DOI") or "").strip().lower()
    titles = item.get("title") or []
    if not IDENTITY.fullmatch(doi) or not titles or not plain(titles[0]):
        return None, "missing_identity"
    date, basis = publication_date(item)
    if date is None:
        return None, "imprecise_date"
    if not earliest <= date <= until:
        return None, "outside_by_preferred_date"
    title = plain(titles[0])
    matches, relevant = topic_terms(title,item.get("abstract"))
    if journal["mode"] != "core_full" and not relevant:
        return None, "outside_topic"
    authors = []
    for author in item.get("author", []):
        name = author.get("name") or " ".join(filter(None,[author.get("given"),author.get("family")]))
        if name:
            authors.append(plain(name))
    return dict(doi=doi, title=title, journal=journal["title"], journal_slug=journal["slug"],
                date=date.isoformat(), year=date.year, authors=authors,
                url="https://doi.org/" + quote(doi,safe="/():;.-_"), scope=journal["mode"],
                matched_terms=matches, kind=article_kind(item,title), source="Crossref", date_source=basis), "retained"


def fetch(url):
    # No API key or login. CROSSREF_MAILTO opts into Crossref's polite pool.
    for attempt in range(4):
        try:
            req = Request(url, headers={"User-Agent": "AI-Health-Journal-Watch/1.0", "Accept": "application/json","Accept-Encoding":"gzip"})
            with urlopen(req, timeout=45) as response:
                data = json.load(gzip.GzipFile(fileobj=response)) if response.headers.get("Content-Encoding")=="gzip" else json.load(response)
            if "europepmc/webservices" in url:
                return data
            if data.get("status") != "ok":
                raise RuntimeError("Crossref did not return status=ok")
            return data["message"]
        except HTTPError as e:
            if e.code not in {408, 429, 500, 502, 503, 504} or attempt == 3:
                raise
            header = e.headers.get("Retry-After", "")
            if header.isdigit() and int(header) > 120:
                raise RuntimeError("Crossref requested a longer delay; rerun later") from e
            time.sleep(max(2 ** attempt, int(header) if header.isdigit() else 0))
        except (URLError, TimeoutError, ConnectionError) as e:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def source_items(journal, start, end, field, request=fetch):
    filters = ["type:journal-article",f"from-{field}:{start}",f"until-{field}:{end}"]
    filters += ["issn:" + s for s in journal["issns"]]
    params = dict(filter=",".join(filters), rows=ROWS, cursor="*",
                  select="DOI,title,abstract,author,ISSN,published-online,published-print,published,issued,update-to")
    if os.getenv("CROSSREF_MAILTO"):
        params["mailto"] = os.environ["CROSSREF_MAILTO"]
    ids, seen_pages = set(), set()
    expected = None
    while True:
        page = request("https://api.crossref.org/works?" + urlencode(params))
        if expected is None:
            expected = int(page["total-results"])
        items = page["items"]
        if not isinstance(items,list):
            raise ValueError("invalid Crossref page")
        new_ids = {s.get("DOI","").lower() for s in items}
        if "" in new_ids or len(new_ids)!=len(items) or ids & new_ids:
            raise ValueError(f"duplicate/missing DOI in {journal['slug']} pagination")
        ids.update(new_ids)
        yield from items
        if len(items) < ROWS:
            if len(ids) != expected:
                raise RuntimeError(f"{journal['slug']} incomplete page set: {len(ids)} of {expected}")
            return
        if len(ids) == expected:
            return
        cursor = page.get("next-cursor")
        signature = tuple(sorted(new_ids))
        if not cursor or signature in seen_pages:
            raise RuntimeError(f"stalled pagination in {journal['slug']}")
        seen_pages.add(signature)
        params["cursor"] = cursor


def epmc_items(journal, start, end, request):
    issns = " OR ".join("ISSN:" + issn for issn in journal["issns"])
    params = {"query":f"({issns}) AND SRC:MED AND FIRST_PDATE:[{start} TO {end}]",
              "format":"json", "pageSize":100, "resultType":"core", "cursorMark":"*"}
    if journal["mode"] != "core_full":
        params["query"] += " AND (" + " OR ".join("TITLE_ABS:" + term for term in EPMC_TOPICS) + ")"
    seen = set()
    while True:
        page = request("https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + urlencode(params))
        items = page["resultList"]["result"]
        for item in items:
            key = (item["source"],item["id"])
            if key in seen:
                raise ValueError("Europe PMC returned duplicate records across pages")
            seen.add(key)
            journal_meta = item["journalInfo"]["journal"]
            if not set(journal["issns"]) & {journal_meta.get("issn"),journal_meta.get("essn")}:
                raise ValueError("Europe PMC returned unexpected journal: " + item["id"])
            yield item
        if len(seen) == int(page["hitCount"]):
            return
        cursor = page.get("nextCursorMark")
        if not items or not cursor or cursor == params["cursorMark"]:
            raise RuntimeError("Europe PMC page set incomplete: "+journal["slug"])
        params["cursorMark"] = cursor


def open_link(item, record, until):
    """Require an explicit, nonembargoed Europe PMC HTML link for this DOI."""
    pmcid = item.get("pmcid","")
    if not re.fullmatch(r"PMC[1-9]\d*",pmcid) or item.get("inEPMC")!="Y":
        return ""
    embargo = item.get("embargoDate") or item.get("embargoedDate")
    if embargo and str(embargo)[:10] > until.isoformat():
        return ""
    def tokens(title):
        return set(re.findall(r"\w+",plain(title).lower()))
    want = tokens(record["title"])
    got = tokens(item.get("title"))
    if not want or len(want & got) / len(want) < .7:
        return ""
    for loc in item.get("fullTextUrlList",{}).get("fullTextUrl",[]):
        if (loc.get("site")=="Europe_PMC" and loc.get("documentStyle")=="html"
                and loc.get("availabilityCode") in {"OA","F"} and pmcid in loc.get("url","")):
            return "https://europepmc.org/articles/"+pmcid
    return ""


def resolve_open_links(records, until, request=fetch):
    # The journal queries already return these fields on MED matches. Only the
    # remaining DOI-only records require a second look-up.
    ids = sorted(d for d,r in records.items() if "fulltext_url" not in r and '"' not in d)
    for offset in range(0,len(ids),25):
        batch=ids[offset:offset+25]
        query="SRC:MED AND ("+" OR ".join('DOI:"'+d+'"' for d in batch)+")"
        params={"query":query,"resultType":"core","format":"json","pageSize":100}
        page=request("https://www.ebi.ac.uk/europepmc/webservices/rest/search?"+urlencode(params))
        if len(page["resultList"]["result"])!=int(page["hitCount"]):
            raise RuntimeError("incomplete Europe PMC DOI lookup")
        for item in page["resultList"]["result"]:
            doi=(item.get("doi") or "").lower().strip()
            if doi in batch:
                link=open_link(item,records[doi],until)
                if link:
                    records[doi]["fulltext_url"]=link
        for doi in batch:
            records[doi].setdefault("fulltext_url","")
        if request is fetch:
            time.sleep(.3)


def supplement(journal, earliest, until, request, papers):
    result = {"europe_pmc_records":0,"europe_pmc_additions":0,"europe_pmc_no_doi":0}
    for item in epmc_items(journal,earliest,until,request):
        result["europe_pmc_records"] += 1
        doi = (item.get("doi") or "").lower().strip()
        if not IDENTITY.fullmatch(doi):
            result["europe_pmc_no_doi"] += 1
            continue
        pub_date = dt.date.fromisoformat(item["firstPublicationDate"])
        if not earliest <= pub_date <= until:
            raise ValueError("Europe PMC returned unexpected first publication date")
        title = plain(item.get("title"))
        if not title:
            raise ValueError("missing Europe PMC title for "+doi)
        terms,relevant = topic_terms(title,item.get("abstractText"))
        record = papers.get(doi)
        if not record and journal["mode"]!= "core_full" and not relevant:
            continue
        if record:
            if record["journal_slug"] != journal["slug"]:
                raise ValueError("conflicting journal for "+doi)
            if record["source"] == "Europe PMC":
                continue  # Separate MED components can share a DOI.
            record["source"] = "Crossref + Europe PMC"
            if record["date_source"] != "published-online" and pub_date.isoformat() < record["date"]:
                record.update(date=pub_date.isoformat(),year=pub_date.year,date_source="firstPublicationDate")
        else:
            author_names = []
            for author in item.get("authorList",{}).get("author",[]):
                name = author.get("collectiveName") or " ".join(filter(None,[author.get("firstName"),author.get("lastName")])) or author.get("fullName")
                if name:
                    author_names.append(plain(name))
            papers[doi] = dict(doi=doi,title=title,journal=journal["title"],journal_slug=journal["slug"],
                               date=pub_date.isoformat(),year=pub_date.year,authors=author_names,
                               url="https://doi.org/"+quote(doi,safe="/():;.-_"),scope=journal["mode"],matched_terms=terms,
                               kind=article_kind({},title),source="Europe PMC",date_source="firstPublicationDate")
            result["europe_pmc_additions"] += 1
        papers[doi]["fulltext_url"] = open_link(item,papers[doi],until)
    return result


def read_json(path, fallback):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else fallback


def sorted_papers(records):
    return sorted(records, key=lambda p:(p["date"], p["doi"]), reverse=True)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == data:
        return
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        f.write(data)
        pending = Path(f.name)
    pending.replace(path)


def run(root, as_of, request=fetch):
    start = as_of - 6 * DAY
    normal_earliest = as_of - 27 * DAY
    data = root / "data"
    previous = read_json(data/"current.json", {})
    if previous.get("as_of", "") > as_of.isoformat():
        raise ValueError("--as-of predates the latest published snapshot")
    earliest = normal_earliest
    if previous:
        # Catch up after a prolonged outage while preserving a full overlap.
        earliest = min(earliest,dt.date.fromisoformat(previous["as_of"]) - 20*DAY)
    archive = {p["doi"]:p for path in sorted((data/"archive").glob("????-??.json"))
               for p in read_json(path, [])}
    old_ids = set(archive)
    fresh, coverage = {}, []
    journals = read_json(root/"config/journals.json", [])
    if not journals:
        raise ValueError("missing journal configuration")
    for journal in journals:
        raw = {}
        for field in ("online-pub-date","pub-date"):
            for item in source_items(journal,earliest,as_of,field,request):
                raw[item["DOI"].strip().lower()] = item
            if request is fetch:
                time.sleep(1)
        counts = {}
        for item in raw.values():
            paper, reason = normalize(item,journal,earliest,as_of)
            counts[reason] = counts.get(reason,0)+1
            if paper:
                doi = paper["doi"]
                if doi in fresh and paper["journal_slug"]!=fresh[doi]["journal_slug"]:
                    raise ValueError("same DOI matched two different journals: "+doi)
                fresh[doi] = paper
        extra = supplement(journal,earliest,as_of,request,fresh) if journal["slug"] not in MANAGEMENT else {}
        coverage.append(dict(journal_slug=journal["slug"], journal=journal["title"],
                             source_records=len(raw)+extra.get("europe_pmc_additions",0), crossref_records=len(raw),
                             retained=counts.get("retained",0)+extra.get("europe_pmc_additions",0), screening=counts, **extra))
        print(journal["slug"], coverage[-1]["source_records"], "records,",coverage[-1]["retained"],"retained",flush=True)
    resolve_open_links(fresh,as_of,request)
    archive.update(fresh)
    snapshot_path = data/"weeks"/(as_of.isoformat()+".json")
    old_snapshot = read_json(snapshot_path,{})
    prior_backfill = {p["doi"] for p in old_snapshot.get("backfill", [])}
    candidates = ({doi for doi in fresh if doi not in old_ids} | prior_backfill) if previous and (previous["as_of"]!=as_of.isoformat() or len(list((data/"weeks").glob("*.json"))) > 1) else set()
    report = dict(as_of=as_of.isoformat(), window_start=start.isoformat(), window_end=as_of.isoformat(),
                  lookback_days=(as_of-earliest).days+1, source="Crossref (21 journals) + Europe PMC (15 medical/science/technical journals)",coverage=coverage,
                  papers=sorted_papers(p for p in fresh.values() if p["date"] >= start.isoformat()),
                  backfill=sorted_papers(archive[d] for d in candidates
                                         if d in archive and archive[d]["date"] < start.isoformat()))
    groups = {}
    for p in archive.values():
        groups.setdefault(p["date"][:7],[]).append(p)
    # Up to this line all queries and transformations have completed without disk mutation.
    for month, records in sorted(groups.items()):
        write_json(data/"archive"/(month+".json"), sorted_papers(records))
    write_json(snapshot_path, report)
    write_json(data/"current.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of",type=dt.date.fromisoformat,
                        default=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date())
    parser.add_argument("--root",type=Path,default=ROOT)
    args = parser.parse_args()
    report = run(args.root, args.as_of)
    print(f"{report['window_start']} through {report['window_end']}: {len(report['papers'])} this week; "
          f"{len(report['backfill'])} late-indexed.")
