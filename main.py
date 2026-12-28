import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import jobs as feed
from matching import USER_LEVELS, match

app = FastAPI(title="Rozgar 360 AI", version="2.0.0")
allowed_origins = os.getenv("CORS_ORIGINS", "http://localhost:5500,http://127.0.0.1:5500").split(",")
app.add_middleware(CORSMiddleware, allow_origins=allowed_origins, allow_credentials=False,
                   allow_methods=["GET","POST"], allow_headers=["*"])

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

@app.get("/api/health")
def health():
    return {"status":"ok","service":"Rozgar 360 AI"}

@app.get("/api/jobs")
async def jobs(q: str = Query("", max_length=80), qualification: str = "",
               age: Optional[int] = Query(None, ge=14, le=80), city: str = Query("", max_length=60),
               experience: Optional[float] = Query(None, ge=0, le=60)):
    items, notices, sources = await feed.snapshot()
    level = USER_LEVELS.get(qualification.lower())
    city = city.strip()
    needle = q.strip().lower()
    if needle:
        text = lambda j: " ".join([j["title"], j["organization"], j.get("city", ""), j.get("qualification", "")]).lower()
        items = [j for j in items if needle in text(j)]
        notices = [n for n in notices if needle in text(n)]
    matched = level is not None or age is not None or bool(city) or experience is not None
    by_deadline = lambda j: j["deadline"] or "9999"
    if matched:
        items = [{**j, **match(j, level, age, city, experience)} for j in items]
        items.sort(key=lambda j: (-j["score"], by_deadline(j)))
    else:
        items = sorted(items, key=by_deadline)
    return {"jobs": items, "count": len(items), "notices": sorted(notices, key=by_deadline),
            "sources": sources, "matched": matched}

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

@app.get("/", include_in_schema=False)
def home():
    return FileResponse(Path(__file__).with_name("index.html"))
