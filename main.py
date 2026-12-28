 
        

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
