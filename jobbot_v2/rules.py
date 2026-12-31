"""Conservative, explainable screening. No external AI or personal data upload."""
import re
import hashlib
import unicodedata
from datetime import date
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

def norm(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(s or "")).casefold()).strip()

def match(pattern, s):
    return re.search(pattern, s, re.I) is not None

TEACH = r"\b(?:lehrkraft|lehrer\w*|italienischlehrer\w*|studienrät\w*|studienrat|fachlehrer\w*|teacher)\b"
SUBJECT = r"\b(?:geschichte|history|politik|politische bildung|social studies|italienisch\w*|italian|italiano)\b"
WRONG_SUBJECT = r"\b(?:mathe\w*|deutsch|englisch|sport|musik|kunst|physik|chemie|biologie|informatik|geografi\w*|geograph\w*|grundschule|primary school|religion|ethik|wirtschaft|französisch|spanisch|latein)\b"
TITLE_BLOCKS = [
    ("Sales / Vertrieb", r"\b(?:sales\w*|vertrieb\w*|verkauf\w*|account executive|key account manager|account manager|business development|bdr|sdr|telemarketing|kaltakquise|kundenakquise|versicherungsmakler)\b"),
    ("Inkasso / recupero crediti", r"\b(?:inkasso\w*|forderungsmanagement|forderungen?seinzug|mahnwesen|debt collection|collections? (?:agent|specialist|manager|officer|associate|operations)|credit collection|insolvenztabelle)\b"),
    ("Segreteria / reception", r"\b(?:\w*sekretari\w*|empfang\w*|reception\w*|teamassistenz|büroassistenz|office assistant|executive assistant|personal assistant|assistenz (?:der|des) (?:geschäftsführung|vorstands|leitung)|office manager|büromanagement)\b"),
    ("Direzione / ruolo troppo senior", r"\b(?:head of|director|principal|teamleit\w*|team ?lead\w*|bereichsleit\w*|abteilungsleit\w*|geschäftsführ\w*|chief|senior regulatory|referent\w* der geschäftsführung)\b"),
    ("Formazione iniziale / tirocinio", r"\b(?:praktik\w*|internship|intern|werkstudent\w*|working student|auszubildende\w*|trainee|apprentice|ausbildung (?:als|zum|zur))\b"),
    ("Professione fuori profilo", r"\b(?:koch|köch\w*|servicekraft|kellner\w*|gastronom\w*|restaurant\w*|barista|pfleger\w*|pflegefach\w*|arzt|ärzt\w*|physiotherapeut\w*|lagermitarbeiter\w*|kommissionierer\w*|lagerhelfer\w*|monteur\w*|installateur\w*|klempner\w*|elektroniker\w*|ingenieur\w*|engineer\w*|developer\w*|softwareentwickler\w*|projektleiter\w*|product manager|product owner|designer|legal counsel|rechtsanwalt\w*|übersetzer\w*|translator|audit\w*|tax specialist|steuerfach\w*|buchhalter\w*|accountant|payroll)\b"),
    ("Call center / telefonia esclusiva", r"\b(?:call[ -]?center\w*|telefonist\w*|telefonverkäufer\w*)\b"),
    ("Polizia / difesa / sicurezza pubblica", r"\b(?:bundeswehr|bundespolizei|polizei|feuerwehr|verfassungsschutz)\b")
]
# Patterns limited to actual activity, not e.g. 'collaborate with sales'.
DUTY_BLOCKS = [
    ("Mansioni commerciali", r"\b(?:kaltakquise|neukundenakquise|telefonverkauf|verkaufsziele|vertriebsziele|sales targets|sales quotas?|cold calls?|cold calling|lead generation|upsell(?:ing)?|cross[ -]?sell(?:ing)?|cross[ -]?selling|abschluss von versicherungsverträgen|umsatzziele|eigenständige akquise|akquise von neukunden)\b"),
    ("Mansioni Inkasso", r"\b(?:inkassofälle|inkassobearbeitung|bearbeitung von inkasso|forderungsbeitreibung|einzug offener forderungen|schuldnerberatung|kontakt zu schuldnern|debt collection|collect(?:ing)? overdue debts|mahnverfahren|gerichtliches mahnwesen|mahnwesen|mahnungen erstellen)\b"),
    ("Zeitarbeit", r"\b(?:arbeitnehmerüberlassung|zeitarbeit|temporary agency work|temporary staffing assignment)\b"),
    ("Solo telefono", r"\b(?:rein telefonisch|ausschließlich telefonisch|nur telefonisch|exclusively (?:by |on the )?phone|telefonischer dauerbetrieb)\b"),
    ("Turni incompatibili", r"\b(?:nachtdienst|nachtschicht|weekend shifts?|night shifts?|wechselschicht|schichtdienst|rufbereitschaft|wochenenddienst|wochenendarbeit|spätschicht)\b"),
    ("Verbalizzazione / segreteria", r"\b(?:protokollführung|sitzungsprotokolle erstellen|führung des sekretariats|leitung des sekretariats)\b"),
]
# Recognize explicit negation near a matched phrase, not mere presence of positive words.
NEG = r"(?:kein\w*|ohne|no|not|keine?rl?ei|nicht)\s+(?:\w+[ -]){0,2}$"
def positive_match(pattern, s):
    for m in re.finditer(pattern, s, re.I):
        if not re.search(NEG, s[max(0,m.start()-55):m.start()], re.I) and not re.match(r"\s+(?:ist|sind)?\s*(?:nicht erforderlich|not required)",s[m.end():]):
            return True
    return False

LANGS = {
    "nl":r"niederländisch\w*|dutch|holländisch\w*", "pl":r"polnisch\w*|polish",
    "pt":r"portugiesisch\w*|portuguese", "tr":r"türkisch\w*|turkish", "ar":r"arabisch\w*|arabic",
    "ru":r"russisch\w*|russian", "uk":r"ukrainisch\w*|ukrainian", "sv":r"schwedisch\w*|swedish",
    "da":r"dänisch\w*|danish", "no":r"norwegisch\w*|norwegian", "fi":r"finnisch\w*|finnish",
    "cs":r"tschechisch\w*|czech", "el":r"griechisch\w*|greek", "zh":r"chinesisch\w*|mandarin|chinese",
    "ja":r"japanisch\w*|japanese", "ko":r"koreanisch\w*|korean",
    "de":r"deutsch\w*|german", "it":r"italienisch\w*|italian|italiano",
    "en":r"englisch\w*|english", "es":r"spanisch\w*|spanish|español", "fr":r"französisch\w*|french",
}
ROLES = [
    ("Insegnamento", TEACH, 45),
    ("Reclami / 2nd level", r"complaint|beschwerdemanagement|reklamationsmanagement|2nd[ -]?level|2\.?[ -]?level|second[ -]?level|beanstandungsmanagement", 48),
    ("Pagamenti / fatture", r"zahlungsverkehr|zahlungsabwicklung|zahlungsprüf|zahlungszuord|payment (?:operations|specialist|processing|support)|payments? analyst|rechnungsbearbeit|rechnungsprüf|invoice (?:processing|specialist)|reconciliation|fraud operations", 48),
    ("Customer Care", r"kundenbetreu|kundenservice|kundendienst|kundenberater|customer (?:service|support|care|experience|success|onboarding)|client (?:care|support|service)|product support|merchant support|member(?:ship)? services|mitgliederbetreu|support (?:associate|agent|specialist)|service desk", 45),
    ("Dati / qualità", r"stammdaten|datenmanagement|datenpflege|datenqualität|data (?:entry|quality|management|operations|integration)|master data|knowledge management|knowledge base", 43),
    ("Amministrazione / ordini", r"sachbearbeit|verwaltungsmitarbeit|verwaltungsfach|fachassistenz|back[ -]?office|auftrags(?:abwicklung|management|bearbeitung)|order (?:management|processing)|studierendenverwaltung|hochschulverwaltung|administrative (?:employee|specialist|coordinator)|administration|kaufmännisch\w* mitarbeit", 40),
    ("Operations", r"customer operations|partner operations|e[ -]?commerce operations|operations (?:associate|specialist|coordinator|manager)|operativen? (?:prozesse|management)", 38),
    ("SEO / documentazione", r"seo (?:texter|content|editor)|content editor|knowledge specialist", 37)
]
EXPERIENCE = [
    ("ticketing / CRM",r"\b(?:crm|intercom|zendesk|ticketsystem|ticketing|support tickets?)\b"),
    ("rimborsi / pagamenti",r"\b(?:rückerstatt\w*|refund\w*|zahlungsprüf\w*|zahlungszuord\w*|payment issues|payment processing|reconciliation|betrugsprüf\w*|fraud investigation\w*)\b"),
    ("gestione ordini",r"\b(?:auftragsbearbeitung|bestell\w*|order management|order processing|reklamationen|complaints)\b"),
    ("dati / sistemi",r"\b(?:erp|datenpflege|datenqualität|data quality|stammdaten|ms office|excel|systempflege)\b"),
    ("Customer Care",r"\b(?:kundenservice|kundenbetreuung|customer support|customer service|customer care|kundenanfragen)\b"),
    ("scrittura / knowledge base",r"\b(?:knowledge base|wissensdatenbank|help center|seo|dokumentation|documentation)\b")
]

def location_status(j):
    loc=norm(j.get("location"))
    desc=norm(j.get("description"))
    if match(r"\bspandau\b|\b135(?:8\d|9\d)\b|\b13629\b",loc) or match(r"\b(?:arbeitsort|einsatzort|dienstort|standort|location)\s*[:–-]?\s*(?:berlin[- ]?)?spandau\b",desc):
        return "exclude"
    if "berlin" in loc:
        return "Berlin"
    if match(r"\b(?:remote|homeoffice|home office|deutschlandweit|bundesweit)\b",loc+" "+norm(j.get("workplace"))):
        if match(r"\b(?:germany|deutschland|deutschlandweit|bundesweit|eu|europe|europa)\b",loc) or match(r"(?:remote|homeoffice).{0,30}(?:germany|deutschland|europa|within the eu)|(?:deutschlandweit|bundesweit).{0,30}(?:remote|homeoffice)",desc):
            return "Remote compatibile"
        if match(r"\b(?:usa|united states|uk|united kingdom|canada|india|france|spain|italy|netherlands|poland)\b",loc):
            return "exclude"
        return "Remote: paese da verificare"
    return "exclude"

def work_mode(j):
    t = norm(j.get("workplace"))+" "+norm(j.get("description"))+" "+norm(j.get("location"))
    if positive_match(r"\b(?:ausschließlich vor ort|nur vor ort|kein homeoffice|no remote work|on[ -]?site only|100\s*% präsenz|on[ -]?site|onsite|vor ort)\b",norm(j.get("workplace"))):
        return "Esclusivamente in sede"
    if match(r"\b(?:kein homeoffice|no remote work|kein mobiles arbeiten|ausschließlich vor ort|nur vor ort|on[ -]?site only|100\s*% präsenz)\b",t):
        return "Esclusivamente in sede"
    if match(r"(?:nur gelegentlich|gelegentliches|occasionally|occasional)\s+(?:homeoffice|remote|mobiles arbeiten)",t):
        return "Homeoffice solo occasionale"
    if positive_match(r"\b(?:hybrid|homeoffice|home office|mobiles arbeiten|remote|telearbeit|mobile working|work from home)\b",t):
        return "Ibrido / remoto indicato"
    return "Modalità non indicata"

# Salary extraction deliberately avoids inferred hours, OTE and salary bands without currency.
NUMBER = r"(?:\d{1,3}(?:[. ,]\d{3})+(?:[,.]\d{1,2})?|\d+(?:[.,]\d{1,2})?)(?:\s*[kK])?"
UNIT = r"(?:stunde[n]?|std\.?|h\b|hour[s]?|monat[e]?|month[s]?|mtl\.?|jahr(?:es)?|year[s]?|annum|p\.?a\.?)"
SALARY = re.compile(rf"(?:(?:€|eur|euro)\s*)?(?P<a>{NUMBER})\s*(?:(?:€|eur|euro)\s*)?(?:(?:[-–—]|bis|to)\s*(?:(?:€|eur|euro)\s*)?(?P<b>{NUMBER})\s*)?(?:(?:€|eur|euro)\s*)?(?:(?:brutto|gross|base salary)\s*)?(?:/|pro|je|per|im|a)?\s*(?P<u>{UNIT})",re.I)
def val(s):
    x=s.strip().lower().replace(" ","")
    mul=1000 if x.endswith("k") else 1
    x=x.rstrip("k")
    if "," in x and "." in x:
        x=x.replace(".","").replace(",",".") if x.rfind(",")>x.rfind(".") else x.replace(",","")
    elif re.search(r"[.,]\d{3}$",x): x=x.replace(".","").replace(",","")
    else: x=x.replace(",",".")
    return float(x)*mul

def weekly_hours(text):
    t=norm(text)
    found=[]
    for m in re.finditer(r"(?<!\d)(\d{1,2}(?:[.,]\d)?)(?:\s*(?:[-–—]|bis|to)\s*(\d{1,2}(?:[.,]\d)?))?\s*(?:stunden|std\.?|h|hours?)\s*(?:/\s*|pro\s+|per\s+|in der\s+)?(?:woche|week|wöchentlich|weekly)\b|(?<!\d)(\d{1,2}(?:[.,]\d)?)(?:\s*[-–—]\s*(\d{1,2}(?:[.,]\d)?))?\s*wochenstunden\b",t):
        a,b=(m.group(1),m.group(2)) if m.group(1) else (m.group(3),m.group(4))
        v=[float(x.replace(",",".")) for x in (a,b) if x]
        if all(5<=x<=48 for x in v): found+=v
    return (min(found),max(found)) if found else None

def salary_info(j):
    text=norm(j.get("salary_text"))+" "+norm(j.get("description"))
    hours=weekly_hours(norm(j.get("employment"))+" "+text)
    ambiguous_basis=match(r"\b(?:vollzeit|full[ -]?time)\b",text) and match(r"\b(?:teilzeit|part[ -]?time)\b",text)
    candidates=[]
    for m in SALARY.finditer(text):
        # Currency must occur in the actual matched text; avoid matching working hours.
        if not match(r"€|\beur\b|\beuro\b",m.group(0)):
            continue
        context=text[max(0,m.start()-70):m.end()+45]
        if match(r"\b(?:ote|on.target earnings|netto|net salary|provision|commission|bonus|weihnachtsgeld|urlaubsgeld)\b",context):
            continue
        try: amounts=sorted([val(m["a"]),val(m["b"] or m["a"])])
        except ValueError: continue
        unit=m["u"]
        if unit.startswith(("h","std","stunde")):
            if 5<=amounts[0]<=amounts[1]<=250: candidates.append((amounts[0],amounts[1],m.group(0).strip()))
        elif unit.startswith(("mon","mtl")):
            if hours and not ambiguous_basis and 300<=amounts[0]<=amounts[1]<=30000:
                candidates.append((amounts[0]*12/(hours[1]*52),amounts[1]*12/(hours[0]*52),m.group(0).strip()))
        else:
            if hours and not ambiguous_basis and 5000<=amounts[0]<=amounts[1]<=300000:
                candidates.append((amounts[0]/(hours[1]*52),amounts[1]/(hours[0]*52),m.group(0).strip()))
    if not candidates: return None,hours
    # Inconsistent or multiple bases: never reject on an unverified comparison.
    if len({(round(a,2),round(b,2)) for a,b,_ in candidates})>1: return None,hours
    a,b,e=candidates[0]
    return {"low":round(a,2),"high":round(b,2),"evidence":e},hours

def public_grade(j):
    t=norm(j.get("title"))+" "+norm(j.get("description"))
    vals=[int(x) for x in re.findall(r"\b(?:entgeltgruppe|eg|e)\s*[-:]?\s*(\d{1,2})(?:\s*[abc])?\b",t) if 1<=int(x)<=15]
    return min(vals) if vals else None

def expired(j,today):
    t=norm(j.get("description"))
    for m in re.finditer(r"(?:bewerbungsfrist|bewerbungsschluss|application deadline|bewerben sie sich bis)\s*[: ]*(\d{1,2})[./](\d{1,2})[./](\d{4})",t):
        try:
            if date(int(m[3]),int(m[2]),int(m[1]))<today: return True
        except ValueError: pass
    return False

def canonical_url(url):
    try:
        p=urlsplit(url)
        host=p.netloc.lower()
        # Equivalent ATS public URLs often carry tracking parameters.
        host={"boards.greenhouse.io":"job-boards.greenhouse.io","boards.eu.greenhouse.io":"job-boards.eu.greenhouse.io"}.get(host,host)
        query=urlencode(sorted((k,v) for k,v in parse_qsl(p.query) if not (k.lower().startswith("utm_") or k.lower() in {"gh_src","trk","source","ref","language","action"})))
        return urlunsplit(("https",host,p.path.rstrip("/"),query,""))
    except ValueError: return url or ""

def clean_title(s):
    t=norm(s)
    t=re.sub(r"\([^)]*(?:m/w/d|w/m/d|f/m/d|m/f/d|d/f/m|m/w/x|all genders|gn|f/m/x|d/m/w|m/f/x)[^)]*\)","",t)
    t=re.sub(r"\b(?:m/w/d|w/m/d|f/m/d|m/f/d|all genders)\b","",t)
    t=re.sub(r"[,–-]\s*berlin\s*$","",t)
    return re.sub(r"[^\w]+"," ",t).strip()

def employer_key(s):
    t=norm(s)
    t=re.sub(r"\b(?:gmbh|se|ag|kg|ug|mbh|inc|ltd|co|germany|deutschland|recruiting)\b"," ",t)
    t=re.sub(r"(?:\s*[-–]\s*|\s+)berlin(?:\s+(?:west|ost|mitte|nord|süd))?\s*$","",t.strip())
    return re.sub(r"[^\w]+"," ",t).strip()

def identities(j):
    ids=set()
    if j.get("url"): ids.add("url:"+canonical_url(j["url"]))
    if j.get("company") and j.get("title"):
        ids.add("role:"+employer_key(j["company"])+"|"+clean_title(j["title"]))
    return ids

def fingerprint(j):
    return hashlib.sha256(sorted(identities(j))[0].encode()).hexdigest()[:12] if identities(j) else ""

def teaching_valid(t,d):
    blob=t+" "+d
    return match(SUBJECT,t) or (not match(WRONG_SUBJECT,t) and match(SUBJECT,d))

def evaluate(j,cfg,today=None):
    today=today or date.today()
    t,d,c = norm(j.get("title")),norm(j.get("description")),norm(j.get("company"))
    def reject(why): return {"accepted":False,"reason":why}
    flags=[]; hits=[]
    if j.get("manual"): flags.append("Import manuale: attualità da verificare")
    if not t or not j.get("url"): return reject("Titolo o URL mancante")
    loc=location_status(j)
    if loc=="exclude": return reject("Fuori Berlino / Spandau / remoto non compatibile")
    if "verificare" in loc: flags.append(loc)
    for reason,p in TITLE_BLOCKS:
        if match(p,t): return reject(reason)
    for extra in cfg.get("extra_exclude_title",[]):
        if norm(extra) and norm(extra) in t: return reject("Esclusione personalizzata titolo")
    for extra in cfg.get("extra_exclude_employers",[]):
        if norm(extra) and norm(extra) in c: return reject("Esclusione personalizzata azienda")
    if match(r"\b(?:bundeswehr|bundespolizei|polizei|feuerwehr|verfassungsschutz)\b",c): return reject("Ente escluso")
    is_teach=match(TEACH,t)
    if is_teach and (not cfg.get("include_teaching") or not teaching_valid(t,d)):
        return reject("Insegnamento: materia non confermata")
    # Agency identity alone does not prove a temp assignment, but flag it.
    if match(r"\b(?:personaldienstleistung\w*|personalservice|zeitarbeit|bankpower|dis ag|perzukunft|arwa|tempton|persona service|perm acon|permacon|orizon|staffcon|personalmanagement|vilo personal|hays|randstad)\b",c):
        flags.append("Intermediario: verificare contratto diretto, non Zeitarbeit")
    for reason,p in DUTY_BLOCKS:
        if positive_match(p,d): return reject(reason+" nel testo")
    # Discard mandatory incompatible languages; optional language references do not exclude.
    for code,p in LANGS.items():
        if code in cfg.get("known_languages",[]): continue
        if match(r"\b(?:"+p+r")\b",t): return reject("Lingua nel titolo non posseduta: "+code)
        for m in re.finditer(r"\b(?:"+p+r")\b",d):
            # Use the same sentence/bullet, so an optional preceding language
            # does not neutralize a separately stated mandatory language.
            left=max(d.rfind(".",0,m.start()),d.rfind(";",0,m.start()),d.rfind("!",0,m.start()))
            right_candidates=[x for x in (d.find(".",m.end()),d.find(";",m.end()),d.find("!",m.end())) if x!=-1]
            right=min(right_candidates) if right_candidates else len(d)
            ctx=d[max(left+1,m.start()-60):min(right,m.end()+60)]
            if match(r"\b(?:von vorteil|wünschenswert|nice to have|a plus|optional|preferred|idealerweise|not required|nicht erforderlich)\b",ctx): continue
            if match(r"\b(?:fluent|native|verhandlungssicher|fließend|muttersprach\w*|zwingend|required|erforderlich|must|c1|c2|b2|kenntnisse vorausgesetzt)\b",ctx):
                # Multiple language alternatives may include a suitable known language.
                if match(r"\b(?:oder|or)\b",ctx):
                    flags.append("Alternative linguistiche da verificare: "+code)
                else: return reject("Lingua richiesta non posseduta: "+code)
    if match(r"(?:deutsch\w* als muttersprache|german native speaker|native german speaker|deutsche muttersprache)\b",t+" "+d):
        return reject("Tedesco madrelingua esplicitamente richiesto")
    if match(r"(?:deutsch\w*|german).{0,35}(?:muttersprach\w*|native|\bc2\b)|(?:muttersprach\w*|native).{0,35}(?:deutsch\w*|german)",t+" "+d):
        flags.append("Tedesco C2 / livello madrelingua: verificare requisito")
    if match(r"\b(?:abgeschlossene (?:kaufmännische|verwaltungstechnische|verwaltungsfachliche|bankkaufmännische) ausbildung|verwaltungslehrgang (?:i|ii|1|2)|bankkaufmann|bankkauffrau|verwaltungsfachangestellte\w*|sozialversicherungsfachangestellte\w*|public management|befähigung für die laufbahn)\b",d):
        flags.append("Qualifica amministrativa/commerciale specifica: equivalenza da verificare")
    if match(r"\b(?:jurist\w*|volljurist\w*|rechtswissenschaft\w*|steuerberater|steuerfachangestellte|medizinische fachangestellte|ingenieurwissenschaft\w*)\b",d) and match(r"\b(?:erforderlich|voraussetzung|abgeschlossen\w*|required|must)\b",d):
        flags.append("Possibile formazione specialistica obbligatoria")
    if match(r"\b(?:freelance|freiberuflich|honorarbasis|selbstständig|selbständig|self.employed)\b",norm(j.get("employment"))+" "+t+" "+d) and not (is_teach and match(r"italienisch|italian|italiano",t+" "+d)):
        # Prefer explicit employment metadata; prose may describe independent working.
        if match(r"\b(?:freelance|freiberuflich|honorarbasis|self.employed)\b",t+" "+norm(j.get("employment"))+" "+d):
            return reject("Freelance / Honorarbasis fuori eccezione")
    if match(r"(?:befristet (?:auf|für)|fixed.term (?:for)?|vertrag (?:für|über))\s*(?:[1-6]|ein|zwei|drei|vier|fünf|sechs)\s*(?:monate?|months?)\b",d):
        return reject("Contratto breve (fino a 6 mesi)")
    grade=public_grade(j)
    if grade is not None and grade<cfg["public_min_grade"]: return reject("Entgeltgruppe inferiore a E"+str(cfg["public_min_grade"]))
    if grade is None and match(r"\b(?:bezirksamt|bundesamt|bundesverwaltungsamt|senatsverwaltung|land berlin|ministerium|universität|hochschule|öffentlicher dienst)\b",c+" "+norm(j.get("source"))): flags.append("Ente pubblico: E7+ da verificare")
    if grade is not None and grade>9: flags.append("Inquadramento oltre E9: responsabilità da verificare")
    if expired(j,today): return reject("Scadenza candidatura superata")
    mode=work_mode(j)
    if cfg.get("exclude_onsite_only") and mode in ("Esclusivamente in sede","Homeoffice solo occasionale"): return reject(mode)
    if mode=="Modalità non indicata": flags.append("Homeoffice non confermato")
    employment=norm(j.get("employment"))+" "+d
    part=match(r"\b(?:teilzeit|part[ -]?time|teilzeitgeeignet)\b",employment)
    sal,hours=salary_info(j)
    if hours and hours[1]<=30: part=True
    if hours and hours[1]<20: flags.append("Meno di 20 ore: valutare")
    if sal is None: flags.append("Retribuzione oraria non verificabile")
    elif sal["high"]<cfg["salary_target_hourly"]:
        if part and cfg.get("allow_part_time_exception") and sal["high"]>=cfg["part_time_exception_min"]:
            flags.append("Stipendio sotto obiettivo: eccezione part-time")
        else: return reject("Retribuzione interamente sotto soglia")
    elif sal["low"]<cfg["salary_target_hourly"]: flags.append("Fascia salariale attraversa soglia")
    role_matches=[(name,pts) for name,p,pts in ROLES if match(p,t)]
    if not role_matches:
        if match(r"\b(?:mitarbeiter|specialist|associate|coordinator|officer|advisor|berater)\b",t):
            body=[(name,pts) for name,p,pts in ROLES if match(p,d)]
            if not body: return reject("Nessuna mansione pertinente identificata")
            role,base=max(body,key=lambda x:x[1]); base-=12
            flags.append("Titolo generico: mansioni da verificare")
        else: return reject("Nessuna mansione pertinente nel titolo")
    else: role,base=max(role_matches,key=lambda x:x[1])
    hits.append(role)
    score=base
    ex=[name for name,p in EXPERIENCE if match(p,d)]
    score+=min(20,5*len(ex)); hits+=ex
    if match(r"\b(?:quereinstieg|seiteneinstieg|vergleichbare qualifikation|vergleichbare berufserfahrung|equivalent experience|career changers?|any degree|politikwissenschaft\w*|social sciences|geisteswissenschaft\w*)\b",d):
        score+=8; hits.append("Accesso / formazione potenzialmente compatibile")
    elif match(r"\b(?:berufserfahrung|professional experience|experience in|experience with)\b",d): score+=4
    if mode=="Ibrido / remoto indicato": score+=10; hits.append("Ibrido / remoto")
    if sal and sal["low"]>=cfg["salary_target_hourly"]: score+=8; hits.append("Retribuzione sopra soglia")
    if grade in cfg.get("prefer_public_grade",[]): score+=5; hits.append("E8/E9")
    if match(r"\b(?:unbefristet|permanent (?:employee|contract|position)|festanstellung)\b",employment): score+=4
    if part: score+=3
    if match(r"\b(?:italienisch\w*|italian|italiano|spanisch\w*|spanish|español)\b",t+" "+d):
        score+=5; hits.append("Italiano / spagnolo")
    elif match(r"\b(?:englisch\w*|english|multilingual|mehrsprachig)\b",d): score+=2
    if not d.strip(): flags.append("Descrizione non disponibile: requisiti non verificati"); score=min(score,55)
    critical=flags
    if critical: score=min(score,cfg["high_score"]-1)
    score=min(100,max(0,score))
    return {"accepted":score>=cfg["min_report_score"],"reason":"Punteggio insufficiente" if score<cfg["min_report_score"] else "", "score":score,"hits":list(dict.fromkeys(hits)),"flags":list(dict.fromkeys(flags)),"role":role,"salary":sal,"hours":hours,"mode":mode,"grade":grade,"part_time":part}
