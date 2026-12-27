import os
import json
import base64
import requests
from datetime import datetime
from xml.sax.saxutils import escape
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_TO"]

HEADERS = {"X-API-Key": "jobboerse-jobsuche"}
BASE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc"

QUERIES = [
    "Lehrer Geschichte",
    "Zahlungsverkehr",
    "Sachbearbeiter",
    "Kundenbetreuung",
    "Photovoltaik",
    "Online Handel",
]

EXCLUDE_ANY = [
    "praktikum", "praktikant", "ausbildung", "auszubildend",
    "mathe", "mathematik", "deutsch", "englisch", "sport", "musik", "kunst",
    "physik", "chemie", "biologie", "informatik",
    "legal counsel", "telefon-marketing", "privatkundenberater", "geschäftskundenberater",
    "hausverwaltung", "kaufmann für büromanagement",
    "technische kundenbetreuung", "monteur", "installateur", "klempner", "heizung",
    "physiotherapeut"
]

ACCOUNTING_EXCLUDE = [
    "buchhalter", "bilanzbuchhalter", "lohnbuchhalter",
    "finanzbuchhalter", "immobilienbuchhalter", "weg-buchhalter",
    "steuerfachangestellte"
]

BANK_CHECK_TITLES = [
    "bankkauffrau", "bankkaufmann", "payroll",
    "rechnungswesen", "forderungsmanagement"
]

BANK_REQUIRED_WORDS = [
    "voraussetzung", "zwingend", "erforderlich", "notwendig", "abgeschlossene ausbildung"
]


def fetch_detail_text(ref):
    b64 = base64.b64encode(ref.encode("utf-8")).decode("utf-8")
    for ep in ["v4/app/jobs", "v2/jobdetails", "v4/jobdetails"]:
        url = f"{BASE}/{ep}/{b64}"
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            if r.status_code == 200:
                d = r.json()
                txt = ""
                if isinstance(d, dict):
                    txt = (d.get("stellenangebotsBeschreibung") or "") + " " + (d.get("beschreibung") or "")
                    if not txt.strip():
                        txt = json.dumps(d, ensure_ascii=False)
                return txt.lower()
        except Exception as e:
            print("DETAIL ERR", ep, ref, e)
    return ""


def fetch_jobs():
    all_jobs = []
    seen = set()

    for q in QUERIES:
        params = {
            "was": q,
            "wo": "Berlin",
            "umkreis": 25,
            "size": 50,
            "page": 1,
            "angebotsart": 1,
        }
        for ep in ["v6/jobs", "v4/jobs"]:
            url = f"{BASE}/{ep}"
            try:
                r = requests.get(url, headers=HEADERS, params=params, timeout=40)
                print("QUERY", q, ep, r.status_code)
                if r.status_code == 200:
                    data = r.json()
                    items = data.get("ergebnisliste") or data.get("stellenangebote") or []
                    for it in items:
                        ref = it.get("refnr") or it.get("referenznummer") or it.get("hashId") or ""
                        if not ref or ref in seen:
                            continue
                        seen.add(ref)
                        title = it.get("titel") or it.get("stellenangebotsTitel") or ""
                        company = it.get("arbeitgeber") or it.get("firma") or ""
                        loc = "Berlin"
                        if isinstance(it.get("arbeitsort"), dict):
                            loc = it["arbeitsort"].get("ort") or "Berlin"
                        all_jobs.append({
                            "ref": ref,
                            "title": title,
                            "company": company,
                            "location": loc,
                            "query": q,
                            "url": f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref}",
                        })
                    break
            except Exception as e:
                print("ERR", q, ep, e)
    return all_jobs


def is_excluded(job):
    title_l = job["title"].lower()

    for w in EXCLUDE_ANY:
        if w in title_l:
            return True, f"titolo contiene '{w}'"

    if any(w in title_l for w in ACCOUNTING_EXCLUDE):
        if "zahlungsverkehr" not in title_l and "payment" not in title_l:
            return True, "contabilità pura senza Zahlungsverkehr/Payment"

    if any(k in title_l for k in BANK_CHECK_TITLES):
        desc_l = fetch_detail_text(job["ref"])
        has_bank_edu = ("bankkauffrau" in desc_l) or ("bankkaufmann" in desc_l)
        has_req = any(r in desc_l for r in BANK_REQUIRED_WORDS)
        if has_bank_edu and has_req:
            return True, "descrizione richiede formazione Bankkaufmann"

    return False, ""


def build_pdf(jobs, path):
    doc = SimpleDocTemplate(path, pagesize=A4,
                            leftMargin=15*mm, rightMargin=15*mm,
                            topMargin=15*mm, bottomMargin=15*mm)
    styles = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8, leading=10)
    story = [
        Paragraph("Arbeitsagentur filtrato - " + datetime.now().strftime("%d.%m.%Y"), styles["Title"]),
        Paragraph("Totale annunci dopo filtri: " + str(len(jobs)), styles["Normal"]),
        Spacer(1, 6*mm)
    ]
    for j in jobs[:80]:
        story.append(Paragraph("<b>" + escape(j["title"] or "(senza titolo)") + "</b>", small))
        story.append(Paragraph("Azienda: " + escape(j["company"] or "-") + " | Ricerca: " + escape(j["query"]), small))
        story.append(Paragraph("Luogo: " + escape(j["location"] or "-"), small))
        story.append(Paragraph('<link href="' + escape(j["url"]) + '">' + escape(j["url"]) + "</link>", small))
        story.append(Spacer(1, 3*mm))
    doc.build(story)


def tg_send(text):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    requests.post(url, data={"chat_id": CHAT_ID, "text": text}, timeout=30)


def tg_send_doc(path, caption):
    url = f"https://api.telegram.org/bot{TOKEN}/sendDocument"
    with open(path, "rb") as f:
        requests.post(url, data={"chat_id": CHAT_ID, "caption": caption}, files={"document": f}, timeout=60)


def main():
    jobs = fetch_jobs()
    print("Total fetched:", len(jobs))

    kept = []
    for j in jobs:
        excl, reason = is_excluded(j)
        if excl:
            print("ESCLUSO:", j["title"], "->", reason)
            continue
        kept.append(j)

    print("Total kept:", len(kept))

    if kept:
        build_pdf(kept, "report.pdf")
        tg_send_doc("report.pdf", f"Arbeitsagentur filtrato: {len(kept)} annunci")
    else:
        tg_send("Arbeitsagentur filtrato: nessun annuncio trovato.")


if __name__ == "__main__":
    main()
