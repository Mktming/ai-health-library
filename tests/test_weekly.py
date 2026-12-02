import datetime as dt
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs,urlsplit

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import update_weekly as watch


def sample(doi, day, title):
    return {"DOI":doi, "title":[title],"published-online":{"date-parts":[list(map(int,day.split("-")))]},
            "ISSN":["1234-8888"],"author":[{"family":"Gao","given":"Mei"}]}


class WeeklyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.journal = {"slug":"isr","title":"Demo Journal","mode":"related_filtered","issns":["1234-8888"]}
        watch.write_json(self.root/"config/journals.json",[self.journal])
        self.rows = [sample("10.1234/ai", "2026-12-02", "AI decision support for patients"),
                     sample("10.1234/rain","2026-12-02","Daily rainfall estimates from AI models"),
                     sample("10.1234/short","2026-12-02","Training in clinical care")]

    def request(self,url):
        if "europepmc" in url:return {"hitCount":0,"resultList":{"result":[]}}
        return {"items":self.rows,"total-results":len(self.rows)}

    def update(self, date):
        with redirect_stdout(io.StringIO()):
            return watch.run(self.root,dt.date.fromisoformat(date),self.request)

    def test_week_and_late_backfill(self):
        self.rows[0]["published-print"]={"date-parts":[[2027,1,1]]}
        current = self.update("2026-12-02")
        self.assertEqual([p["doi"] for p in current["papers"]],["10.1234/ai"])
        self.assertEqual(current["papers"][0]["date"],"2026-12-02")
        self.rows.append(sample("10.1234/back", "2026-11-29","Digital health in hospitals"))
        next_week = self.update("2026-12-09")
        self.assertEqual([p["doi"] for p in next_week["backfill"]],["10.1234/back"])
        self.assertEqual(next_week,self.update("2026-12-09"))
        self.assertEqual(len(list((self.root/"data/weeks").glob("*.json"))),2)

    def test_incomplete_collection_preserves_old_snapshot(self):
        self.update("2026-12-02")
        before={p:p.read_bytes() for p in (self.root/"data").rglob("*.json")}
        def truncated(url):
            return {"items":self.rows,"total-results":6}
        with self.assertRaises(RuntimeError):
            watch.run(self.root,dt.date(2026,12,9),truncated)
        self.assertEqual(before,{p:p.read_bytes() for p in (self.root/"data").rglob("*.json")})

    def test_incomplete_europe_pmc_window_splits_by_day(self):
        start, end = dt.date(2026,12,1), dt.date(2026,12,2)
        def request(url):
            query = parse_qs(urlsplit(url).query)["query"][0]
            if f"[{start} TO {end}]" in query:
                return {"hitCount": 2, "resultList": {"result": []}}
            day = str(start if f"[{start} TO {start}]" in query else end)
            return {"hitCount": 1, "resultList": {"result": [
                {"id": day, "source": "MED", "journalInfo": {"journal": {"issn":"1234-8888"}}}
            ]}}
        rows = list(watch.epmc_items(self.journal, start, end, request))
        self.assertEqual([r["id"] for r in rows], [str(start), str(end)])

    def test_fulltext_needs_matching_article_and_readable_html(self):
        item={"pmcid":"PMC1234","inEPMC":"Y","isOpenAccess":"Y","title":"AI for clinical visits",
              "fullTextUrlList":{"fullTextUrl":[{"site":"Europe_PMC","availabilityCode":"OA","documentStyle":"html","url":"https://europepmc.org/articles/PMC1234"}]}}
        d=dt.date(2026,12,2)
        self.assertEqual(watch.open_link(item,item,d),"https://europepmc.org/articles/PMC1234")
        self.assertFalse(watch.open_link({**item,"embargoDate":"2027-02-02"},item,d))
        self.assertFalse(watch.open_link({**item,"fullTextUrlList":{}},item,d))
        self.assertFalse(watch.open_link(item,{"title":"A different article"},d))

    def test_expected_journal_and_date_precision(self):
        rec = self.rows[0]
        rec["ISSN"]=["0000-0000"]
        with self.assertRaises(ValueError):
            self.update("2026-12-02")
        rec["ISSN"]=self.journal["issns"]
        rec["published-online"]={"date-parts":[[2026,12]]}
        self.assertFalse(self.update("2026-12-02")["papers"])

    def test_two_source_union_and_duplicate_pagination(self):
        j={**self.journal,"mode":"core_full","slug":"clinical"}
        watch.write_json(self.root/"config/journals.json",[j])
        entry={"source":"MED","id":"1","journalInfo":{"journal":{"issn":"1234-8888"}},
               "doi":"10.1234/ai","title":"AI decision support for patients","firstPublicationDate":"2026-12-02"}
        other={**entry,"id":"2","doi":"10.1234/other","title":"Health promotion"}
        def sources(url):
            if "europepmc" in url:return {"hitCount":2,"resultList":{"result":[entry,other]}}
            return self.request(url)
        with redirect_stdout(io.StringIO()):
            report=watch.run(self.root,dt.date(2026,12,2),sources)
        self.assertEqual(len(report["papers"]),4)
        self.assertEqual(report["coverage"][0]["europe_pmc_additions"],1)
        self.assertEqual(next(p for p in report["papers"] if p["doi"]==entry["doi"])["source"],"Crossref + Europe PMC")
        def pages(url):
            cursor=parse_qs(urlsplit(url).query)["cursor"][0]
            return {"items":self.rows[:2] if cursor=="*" else self.rows[2:],"total-results":3,"next-cursor":"next"}
        with mock.patch.object(watch,"ROWS",2):
            self.assertEqual(len(list(watch.source_items(j,"2026-11-05","2026-12-02","pub-date",pages))),3)


if __name__=="__main__":
    unittest.main()
