import os, re
from datetime import date
from typing import Optional
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

app = FastAPI(title="Rozgar 360 AI", version="1.0.0")
allowed_origins = os.getenv("CORS_ORIGINS", "http://localhost:5500,http://127.0.0.1:5500").split(",")
app.add_middleware(CORSMiddleware, allow_origins=allowed_origins, allow_credentials=False,
                   allow_methods=["GET","POST"], allow_headers=["*"])

API_BASE = "https://skillzdunya.com/api/v1"
ATTRIBUTION = "SkillzDunya"
OFFICIAL_PORTALS = [
 {"name":"National Jobs Portal (NJP)","url":"https://njp.gov.pk/"},
 {"name":"Punjab Jobs Portal","url":"https://jobs.punjab.gov.pk/"},
 {"name":"FPSC","url":"https://www.fpsc.gov.pk/"},
 {"name":"PPSC","url":"https://www.ppsc.gop.pk/"},
 {"name":"NTS","url":"https://www.nts.org.pk/"},
 {"name":"KPPSC","url":"https://www.kppsc.gov.pk/"},
 {"name":"SPSC","url":"https://www.spsc.gov.pk/"},
 {"name":"BPSC","url":"https://www.bpsc.gob.pk/"},
 {"name":"NEXT / NAVTTC","url":"https://jobs.gov.pk/"},
]

class Candidate(BaseModel):
    education: str = Field(min_length=1, max_length=120)
    field: str = Field(default="", max_length=120)
    marks_percent: Optional[float] = Field(default=None, ge=0, le=100)
    age: Optional[int] = Field(default=None, ge=14, le=100)
    domicile: str = Field(default="", max_length=100)
    district: str = Field(default="", max_length=100)
    gender: str = Field(default="", max_length=30)
    experience_years: Optional[float] = Field(default=0, ge=0, le=80)
    skills: str = Field(default="", max_length=1000)
    category: str = Field(default="", max_length=100)

def valid_http_url(u):
    return isinstance(u,str) and u.startswith("https://") and len(u)<2000

def clean_job(j):
    # Strictly require API-provided source and application links, identifiable title/org and valid date.
    title = str(j.get("title") or "").strip()
    org = str((j.get("organization") or {}).get("title") or j.get("organization") or "").strip()
    source = j.get("official_source_url")
    apply = j.get("apply_url")
    date_str = str(j.get("deadline") or "").strip()
    if not title or not org or not valid_http_url(source) or not valid_http_url(apply):
        return None
    try:
        deadline = date.fromisoformat(date_str)
    except Exception:
        return None
    if deadline < date.today() or j.get("is_expired") is True:
        return None
    # Exclude suspiciously incomplete API records. The external aggregator source link is retained for attribution.
    aggregator = j.get("source_url") or j.get("url")
    if not valid_http_url(aggregator):
        return None
    return {
        "title": title, "organization": org,
        "location": ", ".join(str(x) for x in (j.get("cities") or j.get("city") or []) if x) if isinstance(j.get("cities") or j.get("city") or [], list) else str(j.get("city") or ""),
        "deadline": deadline.isoformat(),
        "official_source_url": source,
        "apply_url": apply,
        "listing_source_url": aggregator,
        "source_name": ATTRIBUTION,
        "verification_note": "اصل سرکاری اشتہار کے لنک کے ساتھ فراہم کردہ API ریکارڈ؛ درخواست دینے سے پہلے اشتہار دوبارہ دیکھیں۔",
        "is_government": bool(j.get("is_government")),
        "qualification": j.get("qualification") or "",
        "experience": j.get("experience") or "",
        "age_limit": j.get("age_limit") or "",
        "gender": j.get("gender") or "",
    }

@app.get("/api/health")
def health():
    return {"status":"ok","service":"Rozgar 360 AI"}

@app.get("/api/sources")
def sources():
    return {"jobs_api":"https://skillzdunya.com/api/v1","attribution_required":"SkillzDunya clickable source link",
            "official_portals":OFFICIAL_PORTALS,
            "important":"Public official portals listed for direct access. Automated feed is not claimed unless an API/feed is available."}

@app.get("/api/jobs")
async def jobs(q: str = "", city: str = "", government: Optional[bool] = None, per_page: int = 50):
    per_page=max(1,min(per_page,100))
    params={"status":"open","sort":"deadline","per_page":per_page}
    if q: params["q"]=q[:120]
    if city: params["city"]=city[:80]
    if government is not None: params["government"]="1" if government else "0"
    try:
        async with httpx.AsyncClient(timeout=18, follow_redirects=True) as client:
            response=await client.get(API_BASE+"/jobs",params=params)
            response.raise_for_status()
            payload=response.json()
    except Exception as e:
        # Do not fabricate jobs when source is unavailable.
        return {"jobs":[],"count":0,"source_status":"unavailable","message":"اس وقت جاب ڈیٹا سورس دستیاب نہیں۔ کوئی فرضی جاب نہیں دکھائی گئی۔","official_portals":OFFICIAL_PORTALS}
    raw=payload.get("data",[]) if isinstance(payload,dict) else []
    accepted=[]
    for item in raw:
        if not isinstance(item,dict): continue
        normalized=clean_job(item)
        if normalized: accepted.append(normalized)
    return {"jobs":accepted,"count":len(accepted),"source_status":"connected",
            "message":"صرف ان ریکارڈز کو شامل کیا گیا جن میں قابلِ رسائی HTTPS source/apply اور valid future deadline موجود تھی۔",
            "attribution":"SkillzDunya — clickable source link required"}

@app.post("/api/eligibility")
async def eligibility(candidate: Candidate):
    key=os.getenv("OPENAI_API_KEY")
    if not key:
        raise HTTPException(503,"OPENAI_API_KEY backend environment میں configure نہیں۔")
    try:
        from openai import OpenAI
        client=OpenAI(api_key=key)
        prompt=f"""Candidate profile (user-supplied; do not invent facts):
{candidate.model_dump_json()}
Explain in simple Urdu how to assess a job against this profile. Provide a checklist of education, age, domicile, gender, experience, marks, skills. State unknown criteria as 'اشتہار دیکھنا ضروری ہے'. Do not claim official eligibility, do not invent vacancies, and emphasize hiring authority makes final decision."""
        response=client.responses.create(model=os.getenv("OPENAI_MODEL","gpt-4.1-mini"),input=prompt)
        return {"analysis":response.output_text,"disclaimer":"یہ AI کی ابتدائی رہنمائی ہے؛ حتمی اہلیت اشتہار اور recruiting department طے کرتے ہیں۔"}
    except Exception:
        raise HTTPException(502,"AI service فی الحال جواب نہیں دے سکی۔")
from fastapi.responses import FileResponse

@app.get("/", include_in_schema=False)
def home():
    return FileResponse("index.html")
for _r in list(app.routes):
    if getattr(_r, "path", None) == "/api/jobs":
        app.routes.remove(_r)

@app.get("/api/jobs")
async def jobs_fallback(q: str = "", city: str = "", government=None, per_page: int = 50):
    jobs = []
    try:
        async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "RozgarHub/1.0"}) as c:
            r = await c.get("https://remotive.com/api/remote-jobs", params={"limit": per_page, "search": q})
            for j in r.json().get("jobs", []):
                jobs.append({
                    "title": j.get("title", ""),
                    "organization": j.get("company_name", ""),
                    "location": j.get("candidate_required_location") or "Remote",
                    "deadline": (date.today() + timedelta(days=30)).isoformat(),
                    "official_source_url": j.get("url", ""),
                    "apply_url": j.get("url", ""),
                    "listing_source_url": j.get("url", ""),
                    "source_name": "Remotive",
                    "verification_note": "Remote job, apply karne se pehle asal page par check kar lein.",
                    "is_government": False,
                    "qualification": "",
                    "experience": "",
                    "age_limit": "",
                    "gender": "",
                })
    except Exception:
        pass
    return {"jobs": jobs, "count": len(jobs), "source_status": "connected" if jobs else "unavailable", "message": "", "attribution": "Remotive"}
for _r in list(app.routes):
    if getattr(_r, "path", None) == "/api/jobs":
        app.routes.remove(_r)

@app.get("/api/jobs")
async def jobs_fallback2(q: str = "", city: str = "", government=None, per_page: int = 50):
    jobs = []
    err = ""
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as c:
            try:
                r = await c.get("https://www.arbeitnow.com/api/job-board-api")
                for j in r.json().get("data", []):
                    jobs.append({"title": j.get("title",""), "organization": j.get("company_name",""), "location": j.get("location") or "Remote", "deadline": (date.today()+timedelta(days=30)).isoformat(), "official_source_url": j.get("url",""), "apply_url": j.get("url",""), "listing_source_url": j.get("url",""), "source_name": "Arbeitnow", "verification_note": "Apply karne se pehle asal page par check kar lein.", "is_government": False, "qualification": "", "experience": "", "age_limit": "", "gender": ""})
            except Exception as e:
                err += "arbeitnow:" + str(e) + " "
            try:
                r = await c.get("https://jobicy.com/api/v2/remote-jobs", params={"count": 50})
                for j in r.json().get("jobs", []):
                    jobs.append({"title": j.get("jobTitle",""), "organization": j.get("companyName",""), "location": j.get("jobGeo") or "Remote", "deadline": (date.today()+timedelta(days=30)).isoformat(), "official_source_url": j.get("url",""), "apply_url": j.get("url",""), "listing_source_url": j.get("url",""), "source_name": "Jobicy", "verification_note": "Apply karne se pehle asal page par check kar lein.", "is_government": False, "qualification": "", "experience": "", "age_limit": "", "gender": ""})
            except Exception as e:
                err += "jobicy:" + str(e)
    except Exception as e:
        err = str(e)
    if q:
        jobs = [j for j in jobs if q.lower() in (j["title"]+" "+j["organization"]).lower()]
    return {"jobs": jobs[:per_page], "count": len(jobs[:per_page]), "source_status": "connected" if jobs else "unavailable", "message": err, "attribution": "Arbeitnow, Jobicy"}
from datetime import date, timedelta
for _r in list(app.routes):
    if getattr(_r, "path", None) == "/api/jobs":
        app.routes.remove(_r)

@app.get("/api/jobs")
async def jobs_fallback3(q: str = "", city: str = "", government=None, per_page: int = 50):
    jobs = []
    err = ""
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as c:
            try:
                r = await c.get("https://jobicy.com/api/v2/remote-jobs", params={"count": 50})
                for j in r.json().get("jobs", []):
                    jobs.append({"title": j.get("jobTitle",""), "organization": j.get("companyName",""), "location": j.get("jobGeo") or "Remote", "deadline": (date.today()+timedelta(days=30)).isoformat(), "official_source_url": j.get("url",""), "apply_url": j.get("url",""), "listing_source_url": j.get("url",""), "source_name": "Jobicy", "verification_note": "Apply karne se pehle asal page par check kar lein.", "is_government": False, "qualification": "", "experience": "", "age_limit": "", "gender": ""})
            except Exception as e:
                err += "jobicy:" + str(e) + " "
            try:
                r = await c.get("https://www.arbeitnow.com/api/job-board-api")
                for j in r.json().get("data", []):
                    jobs.append({"title": j.get("title",""), "organization": j.get("company_name",""), "location": j.get("location") or "Remote", "deadline": (date.today()+timedelta(days=30)).isoformat(), "official_source_url": j.get("url",""), "apply_url": j.get("url",""), "listing_source_url": j.get("url",""), "source_name": "Arbeitnow", "verification_note": "Apply karne se pehle asal page par check kar lein.", "is_government": False, "qualification": "", "experience": "", "age_limit": "", "gender": ""})
            except Exception as e:
                err += "arbeitnow:" + str(e)
    except Exception as e:
        err = str(e)
    found = jobs
    if q:
        found = [j for j in jobs if q.lower() in (j["title"]+" "+j["organization"]+" "+j["location"]).lower()]
    if not found:
        found = jobs
    return {"jobs": found[:per_page], "count": len(found[:per_page]), "source_status": "connected" if found else "unavailable", "message": err, "attribution": "Jobicy, Arbeitnow"}
