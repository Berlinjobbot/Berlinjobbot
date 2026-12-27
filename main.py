import os
import re
import requests
import feedparser
from datetime import datetime
from xml.sax.saxutils import escape
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_TO"]

QUERIES = [
    "Lehrer Geschichte",
    "Zahlungsverkehr",
    "Photovoltaik",
    "Sachbearbeiter Ministerium",
    "Online Handel Kundenbetreuung",
    "hybrid"
]

KEYWORDS = [
    "lehrer", "geschichte", "zahlungsverkehr", "zusammenhänge", "zusammenhang",
    "hybrid", "photovoltaik", "sachbearbeiter", "ministerium", "ministerien",
    "online handel", "online-handel", "e-commerce", "kundenbetreuung",
    "2. level", "2nd level", "second level"
]
EXCLUDE_TITLE = ["praktikum", "praktikant", "ausbildung", "auszubildend"]
EXCLUDE_SHIFTS = ["nachtschicht", "wochenendarbeit", "samstagsarbeit", "sonn- und feiertagsarbeit"]

SALARY_FILTER_MIN = 18.5
SALARY_SCORE_TARGET = 19.5


def fetch_indeed_rss():
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    }
    results = []
    seen_links = set()
    for q in QUERIES:
        url = f"https://de.indeed.com/rss?q={requests.utils.quote(q)}&l=Berlin&radius=25&sort=date"
        try:
            r = requests.get(url, headers=headers, timeout=30)
            print("RSS", q, r.status_code)
            if r.status_code != 200:
                continue
            feed = feedparser.parse(r.content)
            for e in feed.entries:
                link = e.get("link", "")
                if not link or link in seen_links:
                    continue
                seen_links.add(link)
                results.append({
                    "title": e.get("title", "").strip(),
                    "company": e.get("source", {}).get("title", "") if isinstance(e.get("source"), dict) else "",
                    "location": e.get("location", "Berlin"),
                    "summary": re.sub(r"<[^>]+>", " ", e.get("summary", "")),
                    "url": link,
                })
        except Exception as ex:
            print("RSS exc", q, ex)
    return results


def parse_salary_hourly(text):
    t = text.lower()
    vals = []
    for x in re.findall(r'(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:€|eur|euro)\s*(?:/|pro|je)?\s*(?:stunde|std\.?|h\b)', t):
        try:
            vals.append(float(x.replace(",", ".")))
        except Exception:
            pass
    for x in re.findall(r'(\d{1,2}[.,]\d{3}|\d{3,5})\s*(?:€|eur|euro)\s*(?:/|pro|je)?\s*(?:monat|mtl)', t):
        try:
            v = float(x.replace(".", "").replace(",", "."))
            if v > 500:
                vals.append(v / 173.0)
        except Exception:
            pass
    return max(vals) if vals else None


def score_job(job, hourly):
    text = (job["title"] + " " + job["summary"]).lower()
    hits = sum(1 for k in KEYWORDS if k in text)
    kw_score = min(60, hits * 15)
    if hourly is None:
        sal_score = 0
    elif hourly >= SALARY_SCORE_TARGET:
        sal_score = 40
    elif hourly >= SALARY_FILTER_MIN:
        sal_score = 20
    else:
        sal_score = 0
    return kw_score + sal_score


def build_pdf(jobs, path):
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=15*mm, rightMargin=15*mm, topMargin=15*mm, bottomMargin=15*mm)
    styles = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8, leading=10)
    story = [
        Paragraph("Berlin Job Report (Indeed RSS) - " + datetime.now().strftime("%d.%m.%Y"), styles["Title"]),
        Paragraph("Annunci trovati: " + str(len(jobs)), styles["Normal"]),
        Spacer(1, 6*mm)
    ]
    for j in jobs:
        story.append(Paragraph("<b>" + escape(j["title"]) + "</b> - " + escape(j["company"]), small))
        story.append(Paragraph("Luogo: " + escape(j["location"]) + " | Score: " + str(j["score"]), small))
        sal = ("%.2f EUR/h" % j["hourly"]) if j.get("hourly") else "non indicato"
        story.append(Paragraph("Salario: " + sal, small))
        story.append(Paragraph('<link href="' + escape(j["url"]) + '">' + escape(j["url"]) + "</link>", small))
        story.append(Spacer(1, 3*mm))
    doc.build(story)


def tg_send_document(path, caption):
    url = f"https://api.telegram.org/bot{TOKEN}/sendDocument"
    with open(path, "rb") as f:
        r = requests.post(url, data={"chat_id": CHAT_ID, "caption": caption}, files={"document": f}, timeout=60)
    print("TG doc:", r.status_code, r.text[:200])


def tg_send_message(text):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    r = requests.post(url, data={"chat_id": CHAT_ID, "text": text}, timeout=30)
    print("TG msg:", r.status_code)


def main():
    raw = fetch_indeed_rss()
    print("Total raw:", len(raw))

    candidates = []
    for j in raw:
        title_l = j["title"].lower()
        if any(w in title_l for w in EXCLUDE_TITLE):
            continue
        text_l = (j["title"] + " " + j["summary"]).lower()
        if any(w in text_l for w in EXCLUDE_SHIFTS) and "keine " not in text_l:
            continue
        hourly = parse_salary_hourly(text_l)
        j["hourly"] = hourly
        if hourly is not None and hourly < SALARY_FILTER_MIN:
            continue
        j["score"] = score_job(j, hourly)
        candidates.append(j)

    candidates.sort(key=lambda x: x["score"], reverse=True)
    print("Candidates:", len(candidates))

    if candidates:
        build_pdf(candidates, "report.pdf")
        tg_send_document("report.pdf", f"Indeed RSS: {len(candidates)} annunci ({datetime.now().strftime('%d.%m.%Y')})")
    else:
        tg_send_message(f"Indeed RSS: nessun annuncio trovato oggi ({datetime.now().strftime('%d.%m.%Y')}).")


if __name__ == "__main__":
    main()
