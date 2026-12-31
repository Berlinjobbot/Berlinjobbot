import json
import tempfile
import unittest
from pathlib import Path
from datetime import date
from unittest.mock import patch
from jobbot_v2.rules import evaluate, salary_info, identities, public_grade, location_status
from jobbot_v2.main import rank, atomic_json, read_json, send_doc, build_pdf
from jobbot_v2.sources import fetch_board, fetch_aa_detail, clean

CFG=json.loads((Path(__file__).resolve().parents[1]/"config.json").read_text())
TODAY=date(2026,12,31)
DESC="Hybrid. Unbefristet. Erfahrung im Kundenservice, CRM, Ticketing, Reklamationen, Zahlungsprüfung und Datenpflege. Italienisch von Vorteil. 23 EUR/h."
def j(t="Customer Support Specialist",d=DESC,c="Firma GmbH",l="Berlin",url="https://example.com/1",**kw):
    return {"title":t,"company":c,"location":l,"description":d,"url":url,"source":"Test",**kw}
def ev(job): return evaluate(job,CFG,TODAY)

class Filters(unittest.TestCase):
    def test_sales_title(self): self.assertFalse(ev(j("Sachbearbeiter Vertriebsinnendienst"))["accepted"])
    def test_sales_body(self): self.assertFalse(ev(j("Customer Success Manager",DESC+" You drive upselling."))["accepted"])
    def test_sales_collaboration(self): self.assertTrue(ev(j(d=DESC+" Zusammenarbeit mit Sales und Marketing."))["accepted"])
    def test_no_sales(self): self.assertTrue(ev(j(d=DESC+" Keine Kaltakquise."))["accepted"])
    def test_inkasso(self): self.assertFalse(ev(j("Customer Support Specialist Inkasso"))["accepted"])
    def test_cook(self): self.assertFalse(ev(j("Koch - Italienisches Cafe"))["accepted"])
    def test_teamlead(self): self.assertFalse(ev(j("Teamleiter Customer Operations"))["accepted"])
    def test_secretary(self): self.assertFalse(ev(j("Bürosachbearbeiter Abteilungssekretariat"))["accepted"])
    def test_dutch(self): self.assertFalse(ev(j("Mitarbeiter Niederländischen Customer Service"))["accepted"])
    def test_optional_dutch(self): self.assertTrue(ev(j(d=DESC+" Dutch is a plus."))["accepted"])
    def test_required_dutch(self): self.assertFalse(ev(j(d=DESC+" Dutch fluent required."))["accepted"])
    def test_spandau(self): self.assertFalse(ev(j(l="Berlin-Spandau"))["accepted"])
    def test_reinickendorf(self): self.assertNotEqual(location_status(j(l="13503 Berlin")), "exclude")
    def test_spandau_mention(self): self.assertTrue(ev(j(d=DESC+" Kunden aus Spandau."))["accepted"])
    def test_grade(self):
        self.assertFalse(ev(j("Sachbearbeiter",DESC+" Entgeltgruppe E6 TV-L"))["accepted"])
        self.assertEqual(public_grade(j(d="E 9a TV-L")),9)
        self.assertTrue(ev(j("Sachbearbeiter",DESC+" E 8 TV-L"))["accepted"])
    def test_teaching(self): self.assertTrue(ev(j("Lehrkraft Geschichte Politik",DESC))["accepted"])
    def test_wrong_subject(self): self.assertFalse(ev(j("Lehrkraft Mathematik"))["accepted"])
    def test_agency(self): self.assertFalse(ev(j(d=DESC+" Arbeitnehmerüberlassung."))["accepted"])
    def test_agency_review(self):
        a=ev(j(c="DIS AG")); self.assertTrue(a["accepted"]); self.assertLess(a["score"],CFG["high_score"])
    def test_onsite(self): self.assertFalse(ev(j(d=DESC+" Kein Homeoffice."))["accepted"])
    def test_unknown_mode_review(self):
        a=ev(j(d="CRM, Ticketing, Zahlungen und Kundenservice.")); self.assertIn("Homeoffice non confermato",a["flags"])
    def test_remote(self):
        self.assertEqual(location_status(j(l="Remote Germany")),"Remote compatibile")
        self.assertEqual(location_status(j(l="Remote USA")),"exclude")
    def test_expired(self): self.assertFalse(ev(j(d=DESC+" Bewerbungsfrist: 20.12.2026"))["accepted"])
    def test_formal(self):
        a=ev(j(d=DESC+" Abgeschlossene kaufmännische Ausbildung erforderlich."))
        self.assertLess(a["score"],CFG["high_score"])
    def test_full_low(self): self.assertFalse(ev(j(d="Hybrid 17 EUR/h. Kundenservice CRM."))["accepted"])
    def test_part_low(self):
        a=ev(j(d="Hybrid. Teilzeit 19 EUR/h. Kundenservice CRM und Ticketing."))
        self.assertTrue(a["accepted"]); self.assertTrue(any("eccezione" in x for x in a["flags"]))
    def test_unknown_text(self):
        a=ev(j(d="")); self.assertLessEqual(a.get("score",0),55)
    def test_generic_noise(self): self.assertFalse(ev(j("Projektleiter Elektrotechnik",DESC+" HTML Zusammenhang Italienisch"))["accepted"])

class Salaries(unittest.TestCase):
    def test_monthly_parttime(self): self.assertAlmostEqual(salary_info(j(d="2.500 € brutto pro Monat 20 Stunden pro Woche"))[0]["low"],28.85)
    def test_annual(self): self.assertAlmostEqual(salary_info(j(d="40.000 € pro Jahr, 40 Stunden pro Woche"))[0]["low"],19.23)
    def test_no_hours(self): self.assertIsNone(salary_info(j(d="2.500 € pro Monat"))[0])
    def test_range(self): self.assertEqual(salary_info(j(d="19,50–23 €/h"))[0]["high"],23)
    def test_hourly(self): self.assertEqual(salary_info(j(d="23.50 EUR/h"))[0]["low"],23.5)
    def test_ambiguous_basis(self): self.assertIsNone(salary_info(j(d="Vollzeit oder Teilzeit 20 Stunden pro Woche, 2500 € pro Monat"))[0])
    def test_net(self): self.assertIsNone(salary_info(j(d="netto 20 EUR/h"))[0])
    def test_conflicting(self): self.assertIsNone(salary_info(j(d="20 €/h oder 30 €/h"))[0])
    def test_ote(self): self.assertIsNone(salary_info(j(d="OTE 80.000 € pro Jahr, 40 Stunden pro Woche"))[0])

class Persistence(unittest.TestCase):
    def test_duplicate(self):
        jobs,_,_=rank([j(url="https://example.com/1?utm_source=x"),j(url="https://example.com/2",c="Firma")],CFG,{}, {},TODAY)
        self.assertEqual(len(jobs),1)
    def test_duplicate_branch(self):
        a=j("Mitarbeiter Marktplatz-Support & Kundenservice (m/w/d)",c="Aktiv-Schuh Handelsgesellschaft mbH")
        b=j("Mitarbeiter Marktplatz-Support & Kundenservice (m/w/d)",c="Aktiv-Schuh Handelsgesellschaft mbH - Berlin West",url="https://example.com/2")
        jobs,_,_=rank([a,b],CFG,{}, {},TODAY)
        self.assertEqual(len(jobs),1)
    def test_feedback(self):
        jobs,_,_=rank([j()],CFG,{"applied":[{"url":"https://example.com/1"}]}, {},TODAY); self.assertFalse(jobs)
    def test_seen(self):
        state={"seen":{x:TODAY.isoformat() for x in identities(j())}}
        jobs,_,_=rank([j()],CFG,{},state,TODAY); self.assertFalse(jobs)
    def test_state(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"nested"/"seen.json"; atomic_json(p,{"seen":{"x":"2026-12-31"}}); self.assertIn("x",read_json(p)["seen"])
    def test_pdf(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"r.pdf"; jobs,stats,n=rank([j()],CFG,{}, {},TODAY)
            build_pdf(jobs,[{"source":"test","status":"ok","count":1}],stats,1,n,p,TODAY,CFG,True)
            self.assertTrue(p.read_bytes().startswith(b"%PDF"))
    @patch("jobbot_v2.main.urlopen",side_effect=RuntimeError("secret URL"))
    @patch.dict("os.environ",{"TELEGRAM_TOKEN":"fake","TELEGRAM_TO":"fake"})
    def test_telegram_failure_safe(self,m):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"r.pdf"; p.write_bytes(b"%PDF")
            with self.assertRaisesRegex(RuntimeError,"non confermato") as ctx: send_doc(p,"test")
            self.assertNotIn("secret",str(ctx.exception))

class Sources(unittest.TestCase):
    @patch("jobbot_v2.sources.get_json")
    def test_greenhouse(self,get):
        get.return_value={"jobs":[{"id":1,"title":"Customer Support","location":{"name":"Berlin"},"content":"<p>Text</p>","absolute_url":"https://example.com/1"}]}
        jobs,status=fetch_board("greenhouse","test"); self.assertEqual(status["status"],"ok"); self.assertEqual(jobs[0]["description"],"Text")
    @patch("jobbot_v2.sources.get_json")
    def test_lever_details(self,get):
        get.return_value=[{"text":"Customer Support","categories":{"location":"Berlin"},"lists":[{"text":"Requirements","content":"<li>Upselling</li>"}],"hostedUrl":"https://example.com/1"}]
        jobs,_=fetch_board("lever","test"); self.assertIn("Upselling",jobs[0]["description"])
    @patch("jobbot_v2.sources.get_json")
    def test_ashby(self,get):
        get.return_value={"jobs":[{"title":"Customer Care","location":"Berlin","jobUrl":"https://example.com/1","workplaceType":"Hybrid","isListed":True},{"isListed":False}]}
        jobs,status=fetch_board("ashby","test"); self.assertEqual(len(jobs),1); self.assertEqual(jobs[0]["workplace"],"Hybrid")
    @patch("jobbot_v2.sources.get")
    def test_personio(self,get):
        get.return_value=b"<workzag-jobs><position><id>1</id><name>Customer Care</name><office>Berlin</office><jobDescriptions><jobDescription><name>Tasks</name><value>CRM</value></jobDescription></jobDescriptions></position></workzag-jobs>"
        jobs,status=fetch_board("personio","test.jobs.personio.de"); self.assertEqual(status["status"],"ok"); self.assertIn("CRM",jobs[0]["description"])
    @patch("jobbot_v2.sources.get_json")
    def test_aa_no_raw_json(self,get):
        get.return_value={"other":"HTML Zusammenhang"}; self.assertEqual(fetch_aa_detail("test"),"")
    def test_clean(self): self.assertNotIn("script",clean("<script>bad</script><p>A &amp; B</p>"))

if __name__=="__main__": unittest.main()
