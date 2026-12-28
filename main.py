
import os
from typing import Optional
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

app = FastAPI(title="Rozgar 360 AI", version="2.0.0")

allowed_origins = [
    x.strip()
    for x in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5500,http://127.0.0.1:5500"
    ).split(",")
    if x.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"]
)

OFFICIAL_PORTALS = [
    {"name": "National Jobs Portal (NJP)", "url": "https://njp.gov.pk/"},
    {"name": "Punjab Jobs Portal", "url": "https://jobs.punjab.gov.pk/"},
    {"name": "FPSC", "url": "https://www.fpsc.gov.pk/"},
    {"name": "PPSC", "url": "https://www.ppsc.gop.pk/"},
    {"name": "NTS", "url": "https://www.nts.org.pk/"},
    {"name": "KPPSC", "url": "https://www.kppsc.gov.pk/"},
    {"name": "SPSC", "url": "https://www.spsc.gov.pk/"},
    {"name": "BPSC", "url": "https://www.bpsc.gob.pk/"},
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


def normalize(title, company, location, url, source):
    if not title or not company or not isinstance(url, str) or not url.startswith("https://"):
        return None

    return {
        "title": str(title).strip(),
        "organization": str(company).strip(),
        "location": str(location or "Remote").strip(),
        "deadline": "اصل اشتہار میں دیکھیں",
        "official_source_url": url,
        "apply_url": url,
        "listing_source_url": url,
        "source_name": source,
        "verification_note": "درخواست سے پہلے اصل اشتہار اور اہلیت چیک کریں۔",
        "is_government": False,
        "qualification": "",
        "experience": "",
        "age_limit": "",
        "gender": ""
    }


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "Rozgar 360 AI"}


@app.get("/api/sources")
def sources():
    return {
        "official_portals": OFFICIAL_PORTALS,
        "message": "سرکاری پورٹلز پر تازہ آسامیاں براہ راست چیک کریں؛ اس backend میں سرکاری live feed منسلک نہیں۔"
    }


@app.get("/api/jobs")
async def jobs(
    q: str = "",
    city: str = "",
    government: Optional[bool] = None,
    per_page: int = 50
):
    limit = max(1, min(per_page, 100))

    if government is True:
        return {
            "jobs": [],
            "count": 0,
            "source_status": "official_portals_only",
            "message": "سرکاری نوکریوں کی live API منسلک نہیں۔ سرکاری portals چیک کریں۔",
            "official_portals": OFFICIAL_PORTALS
        }

    result = []
    errors = []

    async with httpx.AsyncClient(
        timeout=20,
        follow_redirects=True,
        headers={"User-Agent": "Rozgar360AI/2.0"}
    ) as client:

        try:
            r = await client.get(
                "https://jobicy.com/api/v2/remote-jobs",
                params={"count": 50}
            )
            r.raise_for_status()

            for j in r.json().get("jobs", []):
                item = normalize(
                    j.get("jobTitle"),
                    j.get("companyName"),
                    j.get("jobGeo") or "Remote",
                    j.get("url"),
                    "Jobicy"
                )

                if item:
                    result.append(item)

        except Exception:
            errors.append("Jobicy feed unavailable")

        try:
            r = await client.get(
                "https://www.arbeitnow.com/api/job-board-api"
            )
            r.raise_for_status()

            for j in r.json().get("data", []):
                item = normalize(
                    j.get("title"),
                    j.get("company_name"),
                    j.get("location") or "Remote",
                    j.get("url"),
                    "Arbeitnow"
                )

                if item:
                    result.append(item)

        except Exception:
            errors.append("Arbeitnow feed unavailable")

    if q.strip():
        term = q.strip().lower()
        result = [
            j for j in result
            if term in (
                j["title"] + " " +
                j["organization"] + " " +
                j["location"]
            ).lower()
        ]

    if city.strip():
        term = city.strip().lower()
        result = [
            j for j in result
            if term in j["location"].lower()
            or "remote" in j["location"].lower()
        ]

    result = result[:limit]

    return {
        "jobs": result,
        "count": len(result),
        "source_status": "connected" if result else "unavailable",
        "message": "; ".join(errors),
        "attribution": "Jobicy, Arbeitnow",
        "official_portals": OFFICIAL_PORTALS
    }


@app.post("/api/eligibility")
async def eligibility(candidate: Candidate):
    key = os.getenv("OPENAI_API_KEY")

    if not key:
        raise HTTPException(
            503,
            "OPENAI_API_KEY Railway environment variable configured nahi hai."
        )

    try:
        from openai import OpenAI

        client = OpenAI(api_key=key)

        prompt = (
            "Candidate profile:\n"
            + candidate.model_dump_json()
            + "\nExplain in simple English how to compare against a job ad. "
            "Checklist education, age, domicile, gender, experience, marks "
            "and skills. Unknown criteria must be marked as requiring the "
            "official advertisement. Do not invent jobs or claim final eligibility."
        )

        response = client.responses.create(
            model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
            input=prompt
        )

        return {
            "analysis": response.output_text,
            "disclaimer": "AI guidance only; hiring authority decides final eligibility."
        }

    except Exception:
        raise HTTPException(502, "AI service could not respond.")


@app.get("/", include_in_schema=False)
def home():
    return FileResponse("index.html")
