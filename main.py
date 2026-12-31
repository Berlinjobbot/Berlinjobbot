import os
import re
import json
import html
import base64
import xml.etree.ElementTree as ET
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

HEADERS = {"User-Agent": "Mozilla/5.0"}

# --- ATS slugs (verranno testati automaticamente: se non esistono, vengono ignorati) ---
GREENHOUSE_SLUGS = [
    "raisin", "n26", "sumup", "solarisbank", "solaris", "traderepublic",
    "trade-republic", "mambu", "contentful", "deliveryhero", "zalando",
    "hellofresh", "personio", "wefox", "grover", "taxfix", "clark", "bitpanda"
]
LEVER_SLUGS = [
    "qonto", "tide", "bitpanda", "finleap", "solaris", "raisin"
]
ASHBY_SLUGS = [
    "trade-republic", "traderepublic", "raisin", "n26"
]
PERSONIO_SLUGS = [
    "raisin", "solarisbank", "finleap", "bitpanda", "taxfix"
]

AA_HEADERS = {"X-API-Key": "jobboerse-jobsuche"}
AA_BASE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc"
AA_QUERIES = [
    "Kundenbetreuung", "Zahlungsverkehr", "Complaints", "Operations",
    "Lehrer Geschichte", "Lehrer Politik", "Lehrer Italienisch",
    "Quereinstieg Lehrer", "Sachbearbeiter Ministerium",
    "Online Handel", "SEO Texter", "Photovoltaik",
    "Italienisch", "Kundenservice", "Customer Service", "Customer Support",
    "Sachbearbeiter", "Knowledge Management"
]

# --- Filtri sul titolo ---
EXCLUDE_TITLE_ANY = [
    "praktikum", "praktikant", "ausbildung", "auszubildend",
    "physiotherapeut", "mathelehrer", "mathematiklehrer",
    "monteur", "installateur", "klempner", "heizung",
    "legal counsel", "telefon-marketing",
]
TEACHING_WORDS = ["lehrer", "lehrkraft", "studienrat", "fachlehrer"]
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
BANK_CHECK_TITLES = ["bankkauffrau", "bankkaufmann", "payroll", "rechnungswesen", "forderungsmanagement"]
BANK_REQUIRED_WORDS = ["voraussetzung", "zwingend", "erforderlich", "notwendig", "abgeschlossene ausbildung"]

SALARY_FILTER_MIN = 18.5
SALARY_SCORE_TARGET = 19.5

SCORE_KEYWORDS = {
    "zahlungsverkehr": 14, "payment": 12, "kundenbetreuung": 10, "2. level": 12, "2nd level": 12,
    "complaint": 12, "reklamation": 10, "operations": 8, "kyc": 6, "aml": 6,
    "b2b": 12, "geschichte": 12, "politik": 10, "italienisch": 10, "italiano": 10,
    "quereinstieg": 15, "seiteneinstieg": 15, "direkteinstieg": 15,
    "sachbearbeiter": 8, "ministerium": 10, "ministerien": 10, "senatsverwaltung": 10,
    "online handel": 10, "online-handel": 10, "e-commerce": 10, "ecommerce": 10,
    "seo": 10, "html": 6, "übersetzer": 10, "translation": 8,
    "photovoltaik": 10, "zusammenhänge": 6, "zusammenhang": 6,
    "hybrid": 8, "homeoffice": 4, "remote": 4, "berlin": 4,
    "backoffice": 6, "kundenservice": 5, "customer service": 8, "customer care": 6,
    "einkauf": 3, "logistik": 2, "energiewirtschaft": 3,
}


# Ruoli da scartare in base al titolo (regex)
EXCLUDE_TITLE_REGEX = [
    r"engineer", r"developer", r"software", r"\btax\b", r"steuer", r"audit",
    r"\bhead\b", r"director", r"communications?\b", r"kommunikation",
    r"working student", r"werkstudent", r"elektr(oniker|ofach)", r"accountant",
    r"übersetz", r"translator", r"\b(en|de)\s*[-/>]\s*(de|en)\b",
]

# Punti extra se il ruolo giusto è nel titolo
TITLE_BONUS = {
    r"customer (service|support|care|success)": 35, r"kundenservice|kundenbetreu": 35,
    r"complaint|beschwerde|reklamation": 30, r"sachbearbeit": 25,
    r"lehrer|lehrkraft": 30, r"knowledge": 20,
}


def has_word(kw, text):
    """Cerca kw a inizio parola; le sigle brevi devono essere parole intere."""
    end = r"\b" if len(kw) <= 4 else ""
    return re.search(r"\b" + re.escape(kw) + end, text) is not None


def clean_html(raw):
    if not raw:
        return ""
    txt = re.sub(r"<[^>]+>", " ", str(raw))
    return html.unescape(txt)


def extract_salary_hourly(text):
    t = (text or "").lower()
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


def title_exclusion_reason(title):
    tl = (title or "").lower()
    for w in EXCLUDE_TITLE_ANY:
        if w in tl:
            return f"titolo contiene '{w}'"
    for pattern in EXCLUDE_TITLE_REGEX:
        if re.search(pattern, tl):
            return f"ruolo fuori profilo ({pattern})"
    if any(w in tl for w in TEACHING_WORDS):
        has_allowed = any(s in tl for s in ALLOWED_SUBJECTS) or "quereinstieg" in tl or "seiteneinstieg" in tl
        has_wrong = any(s in tl for s in WRONG_SUBJECTS)
        if has_wrong and not any(s in tl for s in ALLOWED_SUBJECTS):
            return "materia scolastica fuori profilo"
        if not has_allowed and has_wrong:
            return "materia scolastica fuori profilo"
    if any(w in tl for w in ACCOUNTING_EXCLUDE):
        if "zahlungsverkehr" not in tl and "payment" not in tl:
            return "contabilità pura senza Zahlungsverkehr/Payment"
    return ""


def compute_score(title, desc_text, hourly):
    text = ((title or "") + " " + (desc_text or "")).lower()
    score = 0
    hits = []
    for kw, weight in SCORE_KEYWORDS.items():
        if has_word(kw, text):
            score += weight
            hits.append(kw)

    areas = 0
    if any(has_word(k, text) for k in ["kundenbetreuung", "b2b", "kundenservice", "2. level", "2nd level", "customer service", "customer care", "complaint"]):
        areas += 1
    if any(has_word(k, text) for k in ["zahlungsverkehr", "payment", "backoffice", "sachbearbeiter", "operations", "kyc"]):
        areas += 1
    if any(has_word(k, text) for k in ["seo", "html", "übersetzer", "translation", "online handel", "e-commerce", "ecommerce", "content"]):
        areas += 1
    if any(has_word(k, text) for k in ["geschichte", "politik", "italienisch", "italiano", "quereinstieg", "ministerium", "senatsverwaltung", "bildung"]):
        areas += 1
    if areas >= 2:
        score += 15
    if areas >= 3:
        score += 10
    if any(has_word(k, text) for k in ["italienisch", "italiano", "spanisch", "español", "englisch", "english"]):
        score += 8
    if any(has_word(k, text) for k in ["quereinstieg", "seiteneinstieg", "direkteinstieg", "ohne referendariat"]):
        score += 15
    if any(has_word(k, text) for k in ["hybrid", "homeoffice", "mobiles arbeiten", "remote"]):
        score += 8
    if "call center" in text or "callcenter" in text:
        score -= 10
    if "rein telefonisch" in text or "nur telefonisch" in text:
        score -= 10
    if hourly is not None:
        if hourly >= SALARY_SCORE_TARGET:
            score += 20
        elif hourly >= SALARY_FILTER_MIN:
            score += 10
    # il testo generico pesa poco, il titolo pesa molto
    score = score // 2
    for pattern, bonus in TITLE_BONUS.items():
        if re.search(pattern, (title or "").lower()):
            score += bonus
    score = max(0, min(100, score))
    return score, list(dict.fromkeys(hits))[:8]


# --- Fetcher ATS ---
def fetch_greenhouse():
    out = []
    for slug in GREENHOUSE_SLUGS:
        url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            print("GH", slug, r.status_code)
            if r.status_code != 200:
                continue
            for it in r.json().get("jobs", []):
                loc = (it.get("location") or {}).get("name") or ""
                if "berlin" not in loc.lower() and "remote" not in loc.lower():
                    continue
                out.append({
                    "title": it.get("title", ""),
                    "company": slug,
                    "location": loc or "Berlin",
                    "description": clean_html(it.get("content", "")),
                    "url": it.get("absolute_url", ""),
                    "source": f"Greenhouse:{slug}",
                    "ref": str(it.get("id", "")),
                    "hash": "",
                })
        except Exception as e:
            print("GH ERR", slug, e)
    return out


def fetch_lever():
    out = []
    for slug in LEVER_SLUGS:
        url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            print("LV", slug, r.status_code)
            if r.status_code != 200:
                continue
            for it in r.json():
                loc = ((it.get("categories") or {}).get("location") or "")
                if "berlin" not in loc.lower() and "remote" not in loc.lower():
                    continue
                out.append({
                    "title": it.get("text", ""),
                    "company": slug,
                    "location": loc or "Berlin",
                    "description": clean_html(it.get("descriptionPlain") or it.get("description", "")),
                    "url": it.get("hostedUrl", ""),
                    "source": f"Lever:{slug}",
                    "ref": str(it.get("id", "")),
                    "hash": "",
                })
        except Exception as e:
            print("LV ERR", slug, e)
    return out


def fetch_ashby():
    out = []
    for slug in ASHBY_SLUGS:
        url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            print("AS", slug, r.status_code)
            if r.status_code != 200:
                continue
            for it in r.json().get("jobs", []):
                loc = it.get("location") or ""
                if "berlin" not in loc.lower() and "remote" not in loc.lower():
                    continue
                out.append({
                    "title": it.get("title", ""),
                    "company": slug,
                    "location": loc or "Berlin",
                    "description": clean_html(it.get("descriptionHtml", "")),
                    "url": it.get("jobUrl", ""),
                    "source": f"Ashby:{slug}",
                    "ref": str(it.get("id", "")),
                    "hash": "",
                })
        except Exception as e:
            print("AS ERR", slug, e)
    return out


def fetch_personio():
    out = []
    for slug in PERSONIO_SLUGS:
        url = f"https://{slug}.jobs.personio.de/xml?language=en"
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            print("PE", slug, r.status_code)
            if r.status_code != 200:
                continue
            root = ET.fromstring(r.content)
            for pos in root.findall(".//position"):
                title = (pos.findtext("name") or "").strip()
                office = (pos.findtext("office") or "")
                desc = " ".join([(d.text or "") for d in pos.findall(".//jobDescription/value")])
                if "berlin" not in office.lower() and "remote" not in office.lower() and "berlin" not in desc.lower():
                    continue
                oid = pos.findtext("id") or title[:30]
                out.append({
                    "title": title,
                    "company": slug,
                    "location": office or "Berlin",
                    "description": clean_html(desc),
                    "url": f"https://{slug}.jobs.personio.de/job/{oid}",
                    "source": f"Personio:{slug}",
                    "ref": oid,
                    "hash": "",
                })
        except Exception as e:
            print("PE ERR", slug, e)
    return out


def fetch_arbeitsagentur():
    out = []
    seen = set()
    for q in AA_QUERIES:
        params = {"was": q, "wo": "Berlin", "umkreis": 25, "size": 50, "page": 1, "angebotsart": 1}
        for ep in ["v6/jobs", "v4/jobs"]:
            try:
                r = requests.get(f"{AA_BASE}/{ep}", headers=AA_HEADERS, params=params, timeout=40)
                print("AA", q, ep, r.status_code)
                if r.status_code == 200:
                    items = r.json().get("ergebnisliste") or r.json().get("stellenangebote") or []
                    for it in items:
                        ref = it.get("refnr") or it.get("referenznummer") or ""
                        if not ref or ref in seen:
                            continue
                        seen.add(ref)
                        loc = "Berlin"
                        if isinstance(it.get("arbeitsort"), dict):
                            loc = it["arbeitsort"].get("ort") or "Berlin"
                        out.append({
                            "title": it.get("titel") or it.get("stellenangebotsTitel") or "",
                            "company": it.get("arbeitgeber") or it.get("firma") or "",
                            "location": loc,
                            "description": "",
                            "url": f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref}",
                            "source": "Arbeitsagentur",
                            "ref": ref,
                            "hash": it.get("hashId") or "",
                        })
                    break
            except Exception as e:
                print("AA ERR", q, ep, e)
    return out


def fetch_aa_detail(ref, hash_id):
    raw = ref or hash_id
    if not raw:
        return ""
    b64 = base64.b64encode(raw.encode("utf-8")).decode("utf-8")
    for url in [f"{AA_BASE}/v4/app/jobs/{b64}", f"{AA_BASE}/v4/jobdetails/{b64}", f"{AA_BASE}/v4/app/jobs/{raw}"]:
        try:
            r = requests.get(url, headers=AA_HEADERS, timeout=20)
            if r.status_code == 200:
                d = r.json()
                if isinstance(d, dict):
                    return d.get("stellenangebotsBeschreibung") or d.get("beschreibung") or json.dumps(d, ensure_ascii=False)
        except Exception:
            pass
    return ""


def build_pdf(high, low, path):
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=15*mm, rightMargin=15*mm, topMargin=15*mm, bottomMargin=15*mm)
    styles = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8, leading=10)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontSize=12, leading=14, spaceBefore=8, spaceAfter=6)
    story = [
        Paragraph("Berlin Job Report - " + datetime.now().strftime("%d.%m.%Y"), styles["Title"]),
        Paragraph(f"Alta compatibilità: {len(high)} | Da valutare: {len(low)}", styles["Normal"]),
        Spacer(1, 4*mm),
    ]

    def add_section(title, jobs, color):
        if not jobs:
            return
        story.append(Paragraph(f"<font color='{color}'>{title}</font>", h2))
        story.append(HRFlowable(width="100%", thickness=0.5, color=HexColor(color)))
        story.append(Spacer(1, 2*mm))
        for j in jobs:
            story.append(Paragraph(f"<b>[{j['score']}] {escape(j['title'] or '(senza titolo)')}</b>", small))
            story.append(Paragraph(f"Azienda: {escape(j['company'] or '-')} | Luogo: {escape(j['location'] or '-')} | Fonte: {escape(j['source'])}", small))
            sal = (f"{j['hourly']:.2f} EUR/h") if j.get("hourly") else "non indicato"
            story.append(Paragraph(f"Salario: {sal}", small))
            if j.get("hits"):
                story.append(Paragraph("Segnali: " + escape(", ".join(j["hits"])), small))
            story.append(Paragraph(f"<link href='{escape(j['url'])}'>{escape(j['url'])}</link>", small))
            story.append(Spacer(1, 3*mm))
        story.append(Spacer(1, 3*mm))

    add_section("ALTA COMPATIBILITÀ", high, "#1b5e20")
    add_section("DA VALUTARE / PROFILI IBRIDI", low, "#e65100")
    doc.build(story)


def tg_send(text):
    requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage", data={"chat_id": CHAT_ID, "text": text}, timeout=30)


def tg_send_doc(path, caption):
    with open(path, "rb") as f:
        requests.post(f"https://api.telegram.org/bot{TOKEN}/sendDocument",
                      data={"chat_id": CHAT_ID, "caption": caption}, files={"document": f}, timeout=60)


def main():
    raw = []
    raw.extend(fetch_greenhouse())
    raw.extend(fetch_lever())
    raw.extend(fetch_ashby())
    raw.extend(fetch_personio())
    raw.extend(fetch_arbeitsagentur())
    print("Total fetched:", len(raw))

    # dedup per url/titolo
    dedup = {}
    for j in raw:
        key = (j.get("url") or "") + "|" + (j.get("title") or "").lower()
        if key not in dedup:
            dedup[key] = j
    raw = list(dedup.values())

    kept = []
    for idx, j in enumerate(raw):
        reason = title_exclusion_reason(j["title"])
        if reason:
            print("ESCLUSO:", j["title"], "->", reason)
            continue

        desc = j.get("description") or ""
        if not desc and j["source"] == "Arbeitsagentur" and idx < 600:
            desc = fetch_aa_detail(j.get("ref"), j.get("hash"))
            j["description"] = desc

        hourly = extract_salary_hourly((j["title"] or "") + " " + desc)
        j["hourly"] = hourly
        if hourly is not None and hourly < SALARY_FILTER_MIN:
            print("ESCLUSO salario:", j["title"], hourly)
            continue

        tl = (j["title"] or "").lower()
        dl = desc.lower()
        if any(k in tl for k in BANK_CHECK_TITLES):
            if ("bankkauffrau" in dl or "bankkaufmann" in dl) and any(r in dl for r in BANK_REQUIRED_WORDS):
                print("ESCLUSO Bankkaufmann obbligatorio:", j["title"])
                continue

        score, hits = compute_score(j["title"], desc, hourly)
        j["score"] = score
        j["hits"] = hits
        kept.append(j)

    kept.sort(key=lambda x: x["score"], reverse=True)
    high = [j for j in kept if j["score"] >= 35]
    low = [j for j in kept if j["score"] < 35]
    print("Kept:", len(kept), "High:", len(high), "Low:", len(low))

    if kept:
        build_pdf(high[:40], low[:60], "report.pdf")
        tg_send_doc("report.pdf", f"Report: {len(high)} alta compatibilità, {len(low)} da valutare")
    else:
        tg_send("Nessun annuncio trovato dopo i filtri.")


if __name__ == "__main__":
    main()
