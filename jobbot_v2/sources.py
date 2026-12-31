"""Public ATS feeds and the existing Arbeitsagentur connector. No scraping of gated sites."""
import base64
import html
import json
import re
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from concurrent.futures import ThreadPoolExecutor

from .rules import norm, match, TITLE_BLOCKS, ROLES, location_status

AA_BASE="https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc"
AA_HEADERS={"X-API-Key":"jobboerse-jobsuche"}
HEADERS={"User-Agent":"BerlinJobBot/2.0 (personal job search)", "Accept":"application/json, application/xml, text/xml, */*"}

class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True); self.parts=[]; self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style"): self.skip+=1
        elif tag in ("p","br","div","li","h1","h2","h3","ul","ol","tr"): self.parts.append("\n")
    def handle_endtag(self,tag):
        if tag in ("script","style"): self.skip=max(0,self.skip-1)
        elif tag in ("p","div","li","h1","h2","h3","tr"): self.parts.append("\n")
    def handle_data(self,data):
        if not self.skip: self.parts.append(data)
def clean(raw):
    p=PlainText()
    try: p.feed(html.unescape(str(raw or ""))); return "\n".join(x.strip() for x in "".join(p.parts).splitlines() if x.strip())
    except Exception: return str(raw or "")

def get(url,params=None,headers=None,timeout=18,retries=1):
    if params: url+=("?" if "?" not in url else "&")+urlencode(params)
    req=Request(url,headers={**HEADERS,**(headers or {})})
    for i in range(retries+1):
        try:
            with urlopen(req,timeout=timeout) as r:
                return r.read(12*1024*1024)
        except HTTPError as e:
            if e.code not in (429,500,502,503,504) or i==retries: raise
            time.sleep(2)
        except (URLError,TimeoutError):
            if i==retries: raise
            time.sleep(1)
def get_json(*args,**kwargs): return json.loads(get(*args,**kwargs))

def job(title,company,location,description,url,source,ref="",**kw):
    return {"title":str(title or ""), "company":str(company or ""), "location":str(location or ""),
            "description":clean(description), "url":str(url or ""), "source":source,"ref":str(ref or ""),**kw}

def fetch_board(source,slug):
    label=f"{source}:{slug}"; out=[]
    try:
        if source=="greenhouse":
            data=get_json(f"https://boards-api.greenhouse.io/v1/boards/{quote(slug)}/jobs",{"content":"true"})
            if not isinstance(data.get("jobs"),list): raise ValueError("schema jobs mancante")
            for x in data["jobs"]:
                out.append(job(x.get("title"),slug,(x.get("location") or {}).get("name"),x.get("content"),x.get("absolute_url"),label,x.get("id")))
        elif source=="lever":
            data=get_json(f"https://api.lever.co/v0/postings/{quote(slug)}",{"mode":"json"})
            if not isinstance(data,list): raise ValueError("schema lista mancante")
            for x in data:
                cat=x.get("categories") or {}
                loc=cat.get("location") or ""
                if cat.get("allLocations"): loc=", ".join(cat["allLocations"])
                body="\n".join([x.get("descriptionPlain") or x.get("description") or "",
                    *[str(v.get("text") or "")+"\n"+str(v.get("content") or "") for v in x.get("lists",[])],x.get("additionalPlain") or x.get("additional") or ""])
                out.append(job(x.get("text"),slug,loc,body,x.get("hostedUrl"),label,x.get("id"), employment=cat.get("commitment",""),workplace=x.get("workplaceType","")))
        elif source=="ashby":
            data=get_json(f"https://api.ashbyhq.com/posting-api/job-board/{quote(slug)}",{"includeCompensation":"true"})
            if not isinstance(data.get("jobs"),list): raise ValueError("schema jobs mancante")
            for x in data["jobs"]:
                if x.get("isListed") is False: continue
                locs=[x.get("location") or ""]+[v.get("location","") if isinstance(v,dict) else str(v) for v in x.get("secondaryLocations",[])]
                comp=x.get("compensation") or {}
                # Only summary text with explicit pay basis; do not treat equity/OTE as base salary.
                salary=comp.get("compensationTierSummary","") if isinstance(comp,dict) else ""
                out.append(job(x.get("title"),slug,", ".join(filter(None,locs)),x.get("descriptionHtml") or x.get("descriptionPlain"),x.get("jobUrl"),label,x.get("id"),employment=x.get("employmentType",""),workplace=x.get("workplaceType") or ("remote" if x.get("isRemote") else ""),salary_text=salary))
        elif source=="personio":
            if not re.fullmatch(r"[a-zA-Z0-9-]+\.jobs\.personio\.(?:de|com)",slug): raise ValueError("host Personio non valido")
            root=ET.fromstring(get(f"https://{slug}/xml",{"language":"de"}))
            for x in root.findall(".//position"):
                oid=x.findtext("id")
                if not oid: continue
                loc=", ".join(filter(None,[x.findtext("office")]+[z.text for z in x.findall(".//additionalOffices/office")]))
                desc="\n".join((v.findtext("name") or "")+"\n"+(v.findtext("value") or "") for v in x.findall(".//jobDescription"))
                out.append(job(x.findtext("name"),slug.split(".")[0],loc,desc,f"https://{slug}/job/{oid}",label,oid,employment=(x.findtext("employmentType") or "")+" "+(x.findtext("schedule") or "")))
        else: raise ValueError("sorgente sconosciuta")
        return out,{"source":label,"status":"ok","count":len(out)}
    except HTTPError as e:
        return [],{"source":label,"status":f"HTTP {e.code}","count":0}
    except Exception as e:
        return [],{"source":label,"status":type(e).__name__,"count":0}

def aa_page(q,page,size,ep):
    p={"was":q,"wo":"Berlin","umkreis":0,"size":size,"page":page,"angebotsart":1}
    d=get_json(f"{AA_BASE}/{ep}",params=p,headers=AA_HEADERS)
    items=d.get("ergebnisliste",d.get("stellenangebote"))
    if not isinstance(items,list): raise ValueError("schema AA mancante")
    return items

def fetch_aa_detail(ref,hash_id=""):
    # Preserve the existing connector's fallback behavior, but never score raw JSON.
    raw=ref or hash_id
    if not raw: return ""
    enc=base64.b64encode(raw.encode()).decode()
    for path in (f"v4/app/jobs/{quote(enc,safe='')}",f"v4/jobdetails/{quote(enc,safe='')}",f"v4/app/jobs/{quote(raw,safe='')}"):
        try:
            d=get_json(f"{AA_BASE}/{path}",headers=AA_HEADERS,timeout=8,retries=0)
            if isinstance(d,dict):
                for container in [d, d.get("stellenangebot"), d.get("stellenangebotsDetails")]:
                    if isinstance(container,dict):
                        for key in ("stellenangebotsBeschreibung","beschreibung"):
                            v=container.get(key)
                            if isinstance(v,str) and v.strip(): return clean(v)
        except Exception: continue
    return ""

def fetch_aa(cfg):
    raw={}; status=[]
    size=cfg["size"]; max_pages=cfg["pages_per_query"]
    ep=None; failures=0
    for q in cfg["queries"]:
        count=0; error=None
        if failures>=3:
            status.append({"source":f"AA:{q}","status":"saltata: 3 errori consecutivi","count":0})
            continue
        for page in range(1,max_pages+1):
            items=None
            for candidate in ([ep] if ep else ["v6/jobs","v4/jobs"]):
                try:
                    items=aa_page(q,page,size,candidate); ep=candidate; break
                except Exception as e: error=type(e).__name__
            if items is None: break
            error=None
            for x in items:
                ref=x.get("refnr") or x.get("referenznummer")
                if not ref: continue
                loc=x.get("arbeitsort") or {}
                if isinstance(loc,dict): loc=" ".join(str(loc.get(k) or "") for k in ("plz","ort")).strip()
                title=x.get("titel") or x.get("stellenangebotsTitel")
                raw.setdefault(ref,job(title,x.get("arbeitgeber") or x.get("firma"),loc,"",f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref}","Arbeitsagentur",ref,hash=x.get("hashId") or ""))
            count+=len(items)
            if len(items)<size: break
            time.sleep(.15)
        status.append({"source":f"AA:{q}","status":"ok" if not error else ("parziale "+error if count else error),"count":count})
        failures=failures+1 if error else 0
    # Prioritize actual matching titles, before spending detail requests.
    eligible=[j for j in raw.values() if location_status(j)!="exclude" and not any(match(p,norm(j["title"])) for _,p in TITLE_BLOCKS)]
    eligible.sort(key=lambda j:max([pts for _,p,pts in ROLES if match(p,norm(j["title"]))]+[0]),reverse=True)
    targets=eligible[:cfg["details_limit"]]
    if targets:
        def enrich(j):
            j["description"]=fetch_aa_detail(j["ref"],j.get("hash")); return j
        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(enrich,targets))
    status.append({"source":"AA: dettagli","status":"ok" if all(j["description"] for j in targets) else "parziale","count":sum(bool(j["description"]) for j in targets),"attempted":len(targets),"eligible":len(eligible)})
    return list(raw.values()),status

def fetch_all(companies,cfg):
    tasks=[(kind,slug) for kind,slugs in companies.items() for slug in slugs]
    raw=[]; statuses=[]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for jobs,status in pool.map(lambda x:fetch_board(*x),tasks):
            raw.extend(jobs); statuses.append(status)
    if cfg["aa"]["enabled"]:
        jobs,ss=fetch_aa(cfg["aa"]); raw.extend(jobs); statuses.extend(ss)
    return raw,statuses
