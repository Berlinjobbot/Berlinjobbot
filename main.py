import os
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


def fetch_jobs():
    all_jobs = []
    seen = set()

    for q in QUERIES:
        params = {
            "was": q,
            "wo": "Berlin",
            "umkreis": 25,
            "size": 25,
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
                    print("  ITEMS", len(items))
                    for it in items:
                        ref = it.get("refnr") or it.get("referenznummer") or it.get("hashId") or ""
                        if ref in seen:
                            continue
                        seen.add(ref)
                        title = it.get("titel") or it.get("stellenangebotsTitel") or ""
                        company = it.get("arbeitgeber") or it.get("firma") or ""
                        loc = "Berlin"
                        if isinstance(it.get("arbeitsort"), dict):
                            loc = it["arbeitsort"].get("ort") or "Berlin"
                        all_jobs.append({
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


def build_pdf(jobs, path):
    doc = SimpleDocTemplate(path, pagesize=A4,
                            leftMargin=15*mm, rightMargin=15*mm,
                            topMargin=15*mm, bottomMargin=15*mm)
    styles = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8, leading=10)
    story = [
        Paragraph("Test Arbeitsagentur mirato - " + datetime.now().strftime("%d.%m.%Y"), styles["Title"]),
        Paragraph("Totale annunci trovati: " + str(len(jobs)), styles["Normal"]),
        Spacer(1, 6*mm)
    ]
    for j in jobs[:60]:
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
    if jobs:
        build_pdf(jobs, "report.pdf")
        tg_send_doc("report.pdf", f"Arbeitsagentur mirato: {len(jobs)} annunci")
    else:
        tg_send("Arbeitsagentur mirato: nessun annuncio trovato.")


if __name__ == "__main__":
    main()
