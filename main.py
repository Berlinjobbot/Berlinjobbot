import os
import re
import json
import base64
import requests
from datetime import datetime
from xml.sax.saxutils import escape
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_TO"]

HEADERS = {"X-API-Key": "jobboerse-jobsuche"}
BASE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc"

QUERIES = [
    "Lehrer Geschichte",
    "Lehrer Politik",
    "Lehrer Italienisch",
    "Quereinstieg Lehrer",
    "Zahlungsverkehr",
    "Kundenbetreuung B2B",
    "Sachbearbeiter Ministerium",
    "Online Handel",
    "SEO Texter",
    "Photovoltaik",
]

# Esclusioni severe sul titolo
EXCLUDE_TITLE_ANY = [
    "praktikum", "praktikant", "ausbildung", "auszubildend",
    "physiotherapeut", "mathelehrer", "mathematiklehrer",
    "monteur", "installateur", "klempner", "heizung",
    "legal counsel", "telefon-marketing",
]

# Materie scolastiche da escludere se il titolo è un ruolo docente
TEACHING_WORDS = ["lehrer", "lehrkraft", "studienrat", "studiendirektor", "fachlehrer"]
ALLOWED_SUBJECTS = ["geschichte", "politik", "politische bildung", "italienisch", "italiano"]
WRONG_SUBJECTS = [
    "mathe", "mathematik", "deutsch", "englisch", "sport", "musik", "kunst",
    "physik", "chemie", "biologie", "informatik", "geografie", "geographie",
    "erdkunde", "religion", "ethik", "wirtschaft", "französisch", "spanisch", "latein"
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

SALARY_FILTER_MIN = 18.5
SALARY_SCORE_TARGET = 19.5

# Parole chiave pesate per il punteggio (profilo ibrido)
SCORE_KEYWORDS = {
    # alta priorità (profilo diretto)
    "zahlungsverkehr": 14, "payment": 12, "kundenbetreuung": 10, "2. level": 12, "2nd level": 12,
    "b2b": 12, "geschichte": 12, "politik": 10, "italienisch": 10, "italiano": 10,
    "quereinstieg": 15, "seiteneinstieg": 15, "direkteinstieg": 15,
    "sachbearbeiter": 8, "ministerium": 10, "ministerien": 10, "senatsverwaltung": 10,
    "online handel": 10, "online-handel": 10, "e-commerce": 10, "ecommerce": 10,
    "seo": 10, "html": 6, "übersetzer": 10, "translation": 8,
    "photovoltaik": 10, "zusammenhänge": 6, "zusammenhang": 6,
    # contesto desiderato
    "hybrid": 8, "homeoffice": 4, "remote": 4, "berlin": 4,
    "b2b-kontakte": 8, "backoffice": 6, "kundenservice": 5, "kundenberatung": 4,
    "einkauf": 3, "logistik": 2, "energiewirtschaft": 3,
}


def fetch_detail(ref, hash_id=""):
    candidates = []
    raw = ref or hash_id
    if raw:
        b64 = base64.b64encode(raw.encode("utf-8")).decode("utf-8")
        candidates.extend([
            f"{BASE}/v4/app/jobs/{b64}",
            f"{BASE}/v4/jobdetails/{b64}",
            f"{BASE}/v2/jobdetails/{b64}",
            f"{BASE}/v4/app/jobs/{raw}",
            f"{BASE}/v4/jobdetails/{raw}",
        ])
    if hash_id and hash_id != raw:
        candidates.append(f"{BASE}/v4/app/jobs/{hash_id}")

    for url in candidates:
        try:
            r = requests.get(url, headers=HEADERS, timeout=20)
            if r.status_code == 200:
                d = r.json()
                desc = ""
                if isinstance(d, dict):
                    desc = (
                        d.get("stellenangebotsBeschreibung")
                        or d.get("beschreibung")
                        or d.get("stellenbeschreibung")
                        or ""
                    )
                    if not desc:
                        desc = json.dumps(d, ensure_ascii=False)
                return desc, d if isinstance(d, dict) else {}
        except Exception as e:
            print("DETAIL ERR", url[:80], e)
    return "", {}


def extract_salary_hourly(text, detail_dict):
    hourly = None
    if isinstance(detail_dict, dict):
        einheit = str(detail_dict.get("verguetungsangabe") or "").upper()
        for k in ("gehaltsspanneVon", "festgehalt"):
            val = detail_dict.get(k)
            if isinstance(val, (int, float)):
                if "STUNDE" in einheit:
                    hourly = float(val)
                elif "JAHR" in einheit:
                    hourly = float(val) / 173.0
                elif "MONAT" in einheit:
                    hourly = float(val) / 173.0
                if hourly:
                    return hourly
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
    for x in re.findall(r'(\d{5,6})\s*(?:€|eur|euro)\s*(?:/|pro|je)?\s*(?:jahr|jahr|p\.a\.)', t):
        try:
            vals.append(float(x) / 173.0 / 12.0)
        except Exception:
            pass
    return max(vals) if vals else hourly


def fetch_jobs():
    all_jobs = []
    seen = set()
    for q in QUERIES:
        params = {
            "was": q,
            "wo": "Berlin",
            "umkreis": 25,
            "size": 30,
            "page": 1,
            "angebotsart": 1,
        }
        for ep in ["v6/jobs", "v4/jobs"]:
            try:
                r = requests.get(f"{BASE}/{ep}", headers=HEADERS, params=params, timeout=40)
                print("QUERY", q, ep, r.status_code)
                if r.status_code == 200:
                    data = r.json()
                    items = data.get("ergebnisliste") or data.get("stellenangebote") or []
                    for it in items:
                        ref = it.get("refnr") or it.get("referenznummer") or ""
                        hash_id = it.get("hashId") or ""
                        key = ref or hash_id
                        if not key or key in seen:
                            continue
                        seen.add(key)
                        title = it.get("titel") or it.get("stellenangebotsTitel") or ""
                        company = it.get("arbeitgeber") or it.get("firma") or ""
                        loc = "Berlin"
                        if isinstance(it.get("arbeitsort"), dict):
                            loc = it["arbeitsort"].get("ort") or "Berlin"
                        all_jobs.append({
                            "ref": ref,
                            "hash": hash_id,
                            "title": title.strip(),
                            "company": company.strip(),
                            "location": loc,
                            "query": q,
                            "url": f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref or hash_id}",
                        })
                    break
            except Exception as e:
                print("LIST ERR", q, ep, e)
    return all_jobs


def title_exclusion_reason(title):
    tl = title.lower()
    for w in EXCLUDE_TITLE_ANY:
        if w in tl:
            return f"titolo contiene '{w}'"
    # regola insegnamento: solo storia, politica, italiano o quereinstieg
    if any(w in tl for w in TEACHING_WORDS):
        has_allowed = any(s in tl for s in ALLOWED_SUBJECTS) or "quereinstieg" in tl or "seiteneinstieg" in tl
        has_wrong = any(s in tl for s in WRONG_SUBJECTS)
        if has_wrong and not any(s in tl for s in ALLOWED_SUBJECTS):
            return "materia scolastica fuori profilo"
        if not has_allowed and has_wrong:
            return "materia scolastica fuori profilo"
    # contabilità pura senza Zahlungsverkehr/Payment
    if any(w in tl for w in ACCOUNTING_EXCLUDE):
        if "zahlungsverkehr" not in tl and "payment" not in tl:
            return "contabilità pura senza Zahlungsverkehr/Payment"
    return ""


def compute_score(job, desc_text, hourly):
    text = (job["title"] + " " + desc_text).lower()
    tl = job["title"].lower()
    score = 0
    hits = []

    for kw, weight in SCORE_KEYWORDS.items():
        if kw in text:
            score += weight
            hits.append(kw)

    # bonus ibridismo: combinazione di aree diverse
    areas = 0
    if any(k in text for k in ["kundenbetreuung", "b2b", "kundenservice", "2. level", "2nd level"]):
        areas += 1
    if any(k in text for k in ["zahlungsverkehr", "payment", "backoffice", "sachbearbeiter"]):
        areas += 1
    if any(k in text for k in ["seo", "html", "übersetzer", "translation", "online handel", "e-commerce", "ecommerce", "content"]):
        areas += 1
    if any(k in text for k in ["geschichte", "politik", "italienisch", "italiano", "quereinstieg", "ministerium", "senatsverwaltung", "bildung"]):
        areas += 1
    if areas >= 2:
        score += 15
    if areas >= 3:
        score += 10

    # bonus lingue
    if any(k in text for k in ["italienisch", "italiano", "spanisch", "español", "englisch", "english"]):
        score += 8

    # bonus Quereinstieg
    if any(k in text for k in ["quereinstieg", "seiteneinstieg", "direkteinstieg", "ohne referendariat"]):
        score += 15

    # bonus lavoro ibrido/remoto
    if any(k in text for k in ["hybrid", "homeoffice", "mobiles arbeiten", "remote"]):
        score += 8

    # penalità ruoli monolitici
    if "call center" in text or "callcenter" in text:
        score -= 10
    if "rein telefonisch" in text or "nur telefonisch" in text:
        score -= 10

    # salario
    if hourly is not None:
        if hourly >= SALARY_SCORE_TARGET:
            score += 20
        elif hourly >= SALARY_FILTER_MIN:
            score += 10
    else:
        # salario non indicato: neutro (non penalizza, non premia)
        pass

    score = max(0, min(100, score))
    return score, list(dict.fromkeys(hits))[:8]


def build_pdf(high, low, path):
    doc = SimpleDocTemplate(path, pagesize=A4,
                            leftMargin=15*mm, rightMargin=15*mm,
                            topMargin=15*mm, bottomMargin=15*mm)
    styles = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8, leading=10)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontSize=12, leading=14, spaceBefore=8, spaceAfter=6)
    story = [
        Paragraph("Berlin Job Report - " + datetime.now().strftime("%d.%m.%Y"), styles["Title"]),
        Paragraph(f"Alta compatibilità: {len(high)} | Da valutare / profili ibridi: {len(low)}", styles["Normal"]),
        Spacer(1, 4*mm),
    ]

    def add_section(title, jobs, color):
        if not jobs:
            return
        story.append(Paragraph(f"<font color='{color}'>{title}</font>", h2))
        story.append(HRFlowable(width="100%", thickness=0.5, color=HexColor(color)))
        story.append(Spacer(1, 2*mm))
        for j in jobs:
            story.append(Paragraph(
                f"<b>[{j['score']}] {escape(j['title'] or '(senza titolo)')}</b>", small))
            story.append(Paragraph(
                f"Azienda: {escape(j['company'] or '-')} | Luogo: {escape(j['location'] or '-')} | Ricerca: {escape(j['query'])}",
                small))
            sal = (f"{j['hourly']:.2f} EUR/h") if j.get("hourly") else "non indicato"
            story.append(Paragraph(f"Salario: {sal}", small))
            if j.get("hits"):
                story.append(Paragraph("Segnali: " + escape(", ".join(j["hits"])), small))
            story.append(Paragraph(
                f"<link href='{escape(j['url'])}'>{escape(j['url'])}</link>", small))
            story.append(Spacer(1, 3*mm))
        story.append(Spacer(1, 3*mm))

    add_section("ALTA COMPATIBILITÀ", high, "#1b5e20")
    add_section("DA VALUTARE / PROFILI IBRIDI", low, "#e65100")
    doc.build(story)


def tg_send(text):
    requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                  data={"chat_id": CHAT_ID, "text": text}, timeout=30)


def tg_send_doc(path, caption):
    with open(path, "rb") as f:
        requests.post(f"https://api.telegram.org/bot{TOKEN}/sendDocument",
                      data={"chat_id": CHAT_ID, "caption": caption},
                      files={"document": f}, timeout=60)


def main():
    raw_jobs = fetch_jobs()
    print("Total fetched:", len(raw_jobs))

    kept = []
    for idx, j in enumerate(raw_jobs):
        reason = title_exclusion_reason(j["title"])
        if reason:
            print("ESCLUSO:", j["title"], "->", reason)
            continue

        desc_text = ""
        detail_dict = {}
        if idx < 90:  # limite per non superare i tempi
            desc_text, detail_dict = fetch_detail(j["ref"], j["hash"])

        hourly = extract_salary_hourly(desc_text, detail_dict)
        j["hourly"] = hourly

        if hourly is not None and hourly < SALARY_FILTER_MIN:
            print("ESCLUSO salario:", j["title"], hourly)
            continue

        tl = j["title"].lower()
        dl = desc_text.lower()
        if any(k in tl for k in BANK_CHECK_TITLES):
            if ("bankkauffrau" in dl or "bankkaufmann" in dl) and any(r in dl for r in BANK_REQUIRED_WORDS):
                print("ESCLUSO Bankkaufmann obbligatorio:", j["title"])
                continue

        score, hits = compute_score(j, desc_text, hourly)
        j["score"] = score
        j["hits"] = hits
        kept.append(j)

    kept.sort(key=lambda x: x["score"], reverse=True)
    high = [j for j in kept if j["score"] >= 55]
    low = [j for j in kept if j["score"] < 55]

    print("Kept:", len(kept), "High:", len(high), "Low:", len(low))

    if kept:
        build_pdf(high[:40], low[:60], "report.pdf")
        tg_send_doc("report.pdf", f"Berlin Job Report: {len(high)} alta compatibilità, {len(low)} da valutare")
    else:
        tg_send("Nessun annuncio trovato dopo i filtri.")


if __name__ == "__main__":
    main()
