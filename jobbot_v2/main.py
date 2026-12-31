"""Run from repository root: python -m jobbot_v2.main [--send]."""
import argparse
import collections
import json
import os
import tempfile
from pathlib import Path
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from xml.sax.saxutils import escape, quoteattr

from .rules import evaluate, identities, fingerprint, norm
from .sources import fetch_all

ROOT=Path(__file__).resolve().parent

def read_json(path,default=None):
    if not path.exists() and default is not None: return default
    return json.loads(path.read_text(encoding="utf-8"))

def atomic_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as f:
        json.dump(data,f,ensure_ascii=False,indent=2); tmp=Path(f.name)
    tmp.replace(path)

def feedback_keys(feedback):
    out=set()
    for item in feedback.get("rejected",[])+feedback.get("applied",[]):
        if isinstance(item,str): item={"url":item}
        out.update(identities(item))
    return out

def rank(raw,cfg,feedback,state,today):
    stats=collections.Counter()
    previously=state.get("seen",{})
    cutoff=(today-timedelta(days=cfg["repeat_after_days"])).isoformat()
    recent={key for key,day in previously.items() if isinstance(day,str) and day>=cutoff}
    blocked=feedback_keys(feedback)
    candidates=[]
    # Screen each representation first; missing detail cannot outrank fuller matching listing.
    for j in raw:
        ids=identities(j)
        if ids & blocked:
            stats["Già candidato / rifiutato"]+=1; continue
        if ids & recent:
            stats["Già inviato"]+=1; continue
        result=evaluate(j,cfg,today)
        if not result["accepted"]:
            stats[result["reason"]]+=1; continue
        candidates.append({**j,**result,"id":fingerprint(j)})
    candidates.sort(key=lambda j:(j["score"],bool(j.get("description")),len(j.get("description",""))),reverse=True)
    selected=[]; keys=set()
    for j in candidates:
        ids=identities(j)
        if keys & ids:
            stats["Duplicato"]+=1; continue
        keys.update(ids); selected.append(j)
    return selected[:cfg["max_report_jobs"]],stats,len(selected)

def build_pdf(jobs,statuses,stats,total,available,path,today,cfg,dry_run):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, KeepTogether, HRFlowable
    doc=SimpleDocTemplate(str(path),pagesize=A4,leftMargin=15*mm,rightMargin=15*mm,topMargin=14*mm,bottomMargin=15*mm)
    styles=getSampleStyleSheet()
    small=ParagraphStyle("Small2",parent=styles["Normal"],fontSize=9,leading=12,spaceAfter=3)
    heading=ParagraphStyle("JobHeading",parent=styles["Heading3"],fontSize=11,leading=14,spaceAfter=5,textColor=colors.HexColor("#143c51"))
    story=[Paragraph("Berlin Job Bot 2.0",styles["Title"]),Paragraph(f"{today:%d.%m.%Y} | {'PROVA - nessun invio Telegram' if dry_run else 'Report giornaliero'}",small),
           Paragraph(f"Raccolti: {total} | Compatibili nuovi: {available} | Nel PDF: {len(jobs)}",small),
           Paragraph("Punteggi euristici, non probabilità. Requisiti e modalità non confermati sono segnalati. Verificare sempre l'annuncio originale.",small)]
    ok=sum(x["status"]=="ok" for x in statuses)
    story.append(Paragraph(f"Fonti/ricerche: {ok}/{len(statuses)} riuscite integralmente. Indeed, INTERAMT e Land Berlin non interrogati direttamente.",small))
    if not jobs: story.append(Paragraph("Nessuna nuova offerta sopra soglia. Controllare anche la copertura delle fonti.",styles["Heading2"]))
    for label,group in [("PRIORITÀ ALTA",[j for j in jobs if j["score"]>=cfg["high_score"]]),("DA APPROFONDIRE",[j for j in jobs if j["score"]<cfg["high_score"]])]:
        if not group: continue
        story.append(Paragraph(label,styles["Heading2"]))
        for j in group:
            title=escape(j["title"])
            url=j["url"]
            sal=j["salary"]; hr=j["hours"]
            sal_text=((f"{sal['low']:.2f}" if sal["low"]==sal["high"] else f"{sal['low']:.2f}–{sal['high']:.2f}")+" EUR/h (stima da annuncio)") if sal else "non verificabile"
            hour_text=(f"{hr[0]:g}–{hr[1]:g} h/sett." if hr[0]!=hr[1] else f"{hr[0]:g} h/sett.") if hr else ("Teilzeit indicato; ore n.d." if j["part_time"] else "ore n.d.")
            body=[Paragraph(f"{j['score']}/100 | {title}",heading),
                Paragraph(escape(f"{j['company']} | {j['location']} | {j['source']}"),small),
                Paragraph(escape(f"{hour_text} | {j['mode']} | Salario: {sal_text}"+(f" | E{j['grade']}" if j["grade"] else "")),small),
                Paragraph("<b>Motivi:</b> "+escape("; ".join(j["hits"])),small)]
            if j["flags"]: body.append(Paragraph("<b>Da verificare:</b> "+escape("; ".join(j["flags"])),small))
            if url.startswith(("https://","http://")):
                body.append(Paragraph(f"<link href={quoteattr(url)} color='#176b8a'><u>Apri annuncio originale</u></link> | ID {escape(j['id'])}",small))
            body.extend([HRFlowable(width="100%",thickness=.4,color=colors.HexColor("#cfd8dc")),Spacer(1,3*mm)])
            story.append(KeepTogether(body))
    story.append(Paragraph("Controllo qualità",styles["Heading2"]))
    for k,v in stats.most_common(12): story.append(Paragraph(escape(f"{k}: {v}"),small))
    errors=[s for s in statuses if s["status"]!="ok"]
    if errors:
        story.append(Paragraph("Fonti non riuscite / parziali",styles["Heading3"]))
        for x in errors: story.append(Paragraph(escape(f"{x['source']}: {x['status']} ({x['count']} risultati)"),small))
    def footer(canvas,document):
        canvas.setFont("Helvetica",8); canvas.setFillColor(colors.grey)
        canvas.drawRightString(A4[0]-15*mm,9*mm,f"Berlin Job Bot 2.0 | {document.page}")
    doc.build(story,onFirstPage=footer,onLaterPages=footer)

def send_doc(path,caption):
    token=os.environ.get("TELEGRAM_TOKEN"); chat=os.environ.get("TELEGRAM_TO")
    if not token or not chat: raise RuntimeError("Telegram Secrets non configurati")
    import uuid
    boundary=uuid.uuid4().hex
    b=b""
    for k,v in (("chat_id",chat),("caption",caption)):
        b+=f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    b+=f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; filename=\"{path.name}\"\r\nContent-Type: application/pdf\r\n\r\n".encode()+path.read_bytes()+f"\r\n--{boundary}--\r\n".encode()
    try:
        req=Request(f"https://api.telegram.org/bot{token}/sendDocument",data=b,headers={"Content-Type":f"multipart/form-data; boundary={boundary}"},method="POST")
        with urlopen(req,timeout=75) as resp: result=json.loads(resp.read())
        if not result.get("ok"): raise RuntimeError("risposta Telegram negativa")
    except Exception as e:
        # Never log URL containing the token.
        raise RuntimeError("Invio Telegram non confermato ("+type(e).__name__+"); memoria non aggiornata") from None

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--send",action="store_true",help="invio reale; default prova senza Telegram")
    parser.add_argument("--fixture",type=Path,help="lista JSON locale per test; mai inviata")
    parser.add_argument("--output",type=Path,default=ROOT/"output")
    parser.add_argument("--state",type=Path,default=ROOT/"state"/"seen.json")
    args=parser.parse_args()
    if args.send and args.fixture: parser.error("--fixture non può essere inviata su Telegram")
    cfg=read_json(ROOT/"config.json"); companies=read_json(ROOT/"companies.json"); feedback=read_json(ROOT/"feedback.json")
    state=read_json(args.state,{"seen":{}})
    today=datetime.now(ZoneInfo("Europe/Berlin")).date()
    if args.fixture: raw=read_json(args.fixture); statuses=[{"source":"Fixture locale","status":"ok","count":len(raw)}]
    else:
        raw,statuses=fetch_all(companies,cfg)
        manual=read_json(ROOT/"manual_jobs.json",[])
        if manual:
            raw.extend([{**j,"manual":True} for j in manual])
            statuses.append({"source":"Import manuale (attualità non verificata)","status":"ok","count":len(manual)})
    jobs,stats,available=rank(raw,cfg,feedback,state,today)
    args.output.mkdir(parents=True,exist_ok=True)
    path=args.output/"berlin_job_report_v2.pdf"
    build_pdf(jobs,statuses,stats,len(raw),available,path,today,cfg,not args.send)
    atom={ "date":today.isoformat(),"fetched":len(raw),"eligible":available,"reported":len(jobs),"exclusions":dict(stats),"sources":statuses,
        "jobs":[{k:v for k,v in j.items() if k not in ("description","hash")} for j in jobs]}
    atomic_json(args.output/"diagnostics.json",atom)
    print(f"Raccolti {len(raw)} | selezionati {available} | nel PDF {len(jobs)}; output: {path}")
    if not args.fixture and not any(s["status"]=="ok" and not s["source"].startswith("AA: dettagli") for s in statuses):
        raise SystemExit("Nessuna fonte riuscita: controlla diagnostics.json")
    if args.send:
        send_doc(path,f"Berlin Job Bot 2.0 | {today:%d.%m.%Y} | {len(jobs)} nuove offerte")
        cutoff=(today-timedelta(days=cfg["repeat_after_days"])).isoformat()
        recent={k:v for k,v in state.get("seen",{}).items() if isinstance(v,str) and v>=cutoff}
        for j in jobs:
            for k in identities(j): recent[k]=today.isoformat()
        atomic_json(args.state,{"seen":recent})
        print("Telegram confermato. Memoria aggiornata.")
    else: print("Modalità prova: nessun messaggio Telegram, nessun aggiornamento memoria.")

if __name__=="__main__": main()
