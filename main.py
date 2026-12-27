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


def fetch_jobs():
    params = {
        "wo": "Berlin",
        "umkreis": 25,
        "size": 50,
        "page": 1,
        "angebotsart": 1,
    }

    for ep in ["v6/jobs", "v4/jobs", "v4/app/jobs"]:
        url = f"{BASE}/{ep}"
        try:
            r = requests.get(url, headers=HEADERS, params=params, timeout=40)
            print("ENDPOINT", ep, "STATUS", r.status_code)
            if r.status_code == 200:
                data = r.json()
                items = data.get("ergebnisliste") or data.get("stellenangebote") or []
                print("ITEMS", len(items))
                out = []
                for it in items:
                    title = it.get("titel") or it.get("stellenangebotsTitel") or ""
                    company = it.get("arbeitgeber") or it.get("firma") or ""
                    ref = it.get("refnr") or it.get("referenznummer") or it.get("hashId") or ""
                    loc = "Berlin"
                    if isinstance(it.get("arbeitsort"), dict):
                        loc = it["arbeitsort"].get("ort") or "Berlin"
                    url_job = f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref}"
                    out.append({
                        "title": title,
                        "company": company,
                        "location": loc,
                        "url": url_job,
                    })
                return out
            else:
                print("RESP", r.text[:200])
        except Exception as e:
            print("ERR", ep, e)
    return []


def build_pdf(jobs, path):
    doc = SimpleDocTemplate(path, pagesize=A4,
                            leftMargin=15*mm, rightMargin=15*mm,
                            topMargin=15*mm, bottomMargin=15*mm)
    styles = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8, leading=10)
    story = [
        Paragraph("Test Arbeitsagentur - " + datetime.now().strftime("%d.%m.%Y"), styles["Title"]),
        Paragraph("Totale annunci scaricati: " + str(len(jobs)), styles["Normal"]),
        Spacer(1, 6*mm)
    ]
    for j in jobs[:15]:
        story.append(Paragraph("<b>" + escape(j["title"] or "(senza titolo)") + "</b>", small))
        story.append(Paragraph("Azienda: " + escape(j["company"] or "-"), small))
        story.append(Paragraph("Luogo: " + escape(j["location"] or "-"), small))
        story.append(Paragraph('<link href="' + escape(j["url"]) + '">' + escape(j["url"]) + "</link>", small))
        story.append(Spacer(1, 3*mm))
    doc.build(story)


def tg_send(text):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    r = requests.post(url, data={"chat_id": CHAT_ID, "text": text}, timeout=30)
    print("TG msg", r.status_code)


def tg_send_doc(path, caption):
    url = f"https://api.telegram.org/bot{TOKEN}/sendDocument"
    with open(path, "rb") as f:
        r = requests.post(url, data={"chat_id": CHAT_ID, "caption": caption}, files={"document": f}, timeout=60)
    print("TG doc", r.status_code)


def main():
    jobs = fetch_jobs()
    if jobs:
        build_pdf(jobs, "report.pdf")
        tg_send_doc("report.pdf", f"Test Arbeitsagentur: {len(jobs)} annunci")
    else:
        tg_send("Arbeitsagentur: nessun annuncio scaricato (controlla il log).")


if __name__ == "__main__":
    main()
