"""Live Pakistan government jobs, read only from official pages. Nothing is invented:
a field the source does not publish stays empty."""
import asyncio
import logging
import re
import ssl
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin

import certifi
import httpx
from bs4 import BeautifulSoup

log = logging.getLogger("uvicorn.error")

NJP = "https://njp.gov.pk/jobs/live"
NTS = "https://www.nts.org.pk/new/projectsnew.php"
SPSC = "https://spsc.gov.pk/"
BPSC = "https://bpsc.gob.pk/BPSC/pages?jobs"
FPSC = "https://www.fpsc.gov.pk/Jobs?section=GR"
KPPSC = "https://www.kppsc.gov.pk/advertisement"

# Official sites we link to but cannot read automatically.
MANUAL = [
    ("PPSC (Punjab)", "https://www.ppsc.gop.pk/"),
    ("Punjab Jobs Portal", "https://jobs.punjab.gov.pk/"),
    ("AJK PSC", "https://ajkpsc.gov.pk/"),
    ("PTS", "https://pts.org.pk/Projects"),
    ("ETEA (KP)", "https://etea.edu.pk/"),
]

TTL = 3600          # refresh hourly
RETRY = 300         # sooner when a source failed
PKT = timezone(timedelta(hours=5))


def today() -> date:
    return datetime.now(PKT).date()


def ssl_context() -> ssl.SSLContext:
    # njp.gov.pk and fpsc.gov.pk omit their intermediate certificate; we ship it
    # so that certificate checking can stay on.
    ctx = ssl.create_default_context(cafile=certifi.where())
    ctx.load_verify_locations(Path(__file__).with_name("certs") / "intermediates.pem")
    return ctx


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_date(text: str):
    text = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", clean(text))
    for fmt in ("%d %b %Y", "%d %B %Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


async def fetch(client, url: str) -> BeautifulSoup:
    r = await client.get(url)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")


# ---------------------------------------------------------------- NJP

LEVELS = [  # lowest first; a job's requirement is the lowest level it accepts
    (0, r"\bprimary\b|\bmiddle (?:pass|standard)\b|^middle\b|(?<!computer )\bliterate\b"),
    (1, r"matric|secondary school|\bssc\b|o-level"),
    (2, r"intermediate|higher secondary|\bhssc\b|a-level|\bf\.?a\b|\bf\.?sc\b|\bdae\b"),
    (3, r"bach[ea]l[eo]r|\bbs\b|\bba\b|\bb\.?sc\b|\bmbbs\b|\bbds\b|\bllb\b|\bb\.e\b|16[ -]years?|14[ -]years?|graduat"),
    (4, r"master|\bms\b(?![ -](?:office|word|excel))|\bm\.?sc\b|\bm\.?phil\b|18[ -]years?|\bfcps\b"),
    (5, r"ph\.?d|doctorate"),
]
# A qualification naming a subject needs more than the right level.
SUBJECT = (r"engineer|mbbs|medic|nursing|pharma|law\b|llb|account|finance|comput|software|"
           r"information technology|diploma|statistic|economics|library|veterinar|agricultur|psycholog")


def required_level(chips: list[str], text: str):
    for source in (text, " | ".join(chips)):  # the advert's own words first
        found = [lvl for lvl, rx in LEVELS for part in re.split(r"\|", source) if re.search(rx, part, re.I)]
        if found:
            return min(found)
    return None


def sections(lines: list[str]) -> tuple[str, str]:
    """The advert's own qualification and experience text."""
    found, current = {"q": [], "e": []}, ""
    for line in lines:
        bare = re.sub(r"^[ivx]+\s*[:.)]+\s*", "", line, flags=re.I)
        head = re.match(r"(qualifications?(?:\s*(?:/|and|&)\s*experience)?|experience)\s*(?:[:\-]+\s*(.*))?$", bare, re.I)
        if head:
            current = "q" if head[1].lower().startswith("q") else "e"
            if head[2]:
                found[current].append(head[2])
        elif re.match(r"(job description|job location|place of posting|age limit|skills|responsibilities)\b", bare, re.I):
            current = ""
        elif current:
            found[current].append(line)
    qual, exp = (clean(" ".join(found[k]))[:300] for k in ("q", "e"))
    if not qual and len(joined := clean(" ".join(lines))) < 300 and re.search(r"qualification|pass\b|matric|intermediate|bachelor|master", joined, re.I):
        qual = joined  # some adverts are just "primary pass"
    qual, exp = qual.lstrip(" .:;-"), exp.lstrip(" .:;-")
    if not exp:  # combined "Qualification / Experience" blocks
        exp = clean(" ".join(x for x in found["q"] if re.search(r"experience", x, re.I)))[:300]
    return qual, exp


def needs_subject(level, chips: list[str], text: str) -> bool:
    if level is None or level < 2:
        return "diploma" in text.lower()
    named = re.sub(r"computer literate|ms office|it training", "", f"{text} {' '.join(chips)}", flags=re.I)
    return bool(re.search(SUBJECT + r"|\bin [A-Z]|related|\b(BS|MS|MSc|BSc) [A-Z]", named, re.I))


def required_experience(text: str):
    """Years of experience, 0 for none, None when the advert does not say."""
    if not text:
        return None
    if re.match(r"\W*(nil|none|not required|no experience|fresh|n/?a\b)", text, re.I):
        return 0
    words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "ten": 10, "twelve": 12, "fifteen": 15}
    m = re.search(r"\b(\d{1,2}|%s)\b\s*(?:\(\s*\d+\s*\)\s*)?\+?[\s-]*years?" % "|".join(words), text, re.I)
    if not m:
        return None
    n = m.group(1).lower()
    return words.get(n) or int(n)


CITIES = ["Islamabad", "Rawalpindi", "Lahore", "Karachi", "Peshawar", "Quetta", "Multan", "Faisalabad",
          "Gwadar", "Gawadar", "Hyderabad", "Sukkur", "Sialkot", "Gujranwala", "Bahawalpur", "Sargodha",
          "Abbottabad", "Mardan", "Swat", "Muzaffarabad", "Mirpur", "Gilgit", "Skardu", "Khuzdar", "Turbat",
          "Larkana", "D.G. Khan", "Dera Ghazi Khan", "Dera Ismail Khan", "Kohat", "Chaman", "Taftan", "Zhob"]


def find_city(description_lines: list[str], org: str, title: str) -> str:
    for line in description_lines:
        m = re.match(r"(?:job location|place of posting|location|station)\s*[:\-]\s*(.+)", line, re.I)
        if m:
            return clean(m.group(1)).rstrip(".").removesuffix(", Pakistan")[:80]
    for city in CITIES:
        if re.search(r"\b%s\b" % re.escape(city), f"{org} {title}", re.I):
            return city
    return ""


def parse_njp(soup: BeautifulSoup, url: str) -> dict | None:
    h1 = soup.find("h1")
    if not h1:
        return None
    icon = soup.find("img", src=re.compile("building"))
    org = clean(icon.find_next("p").get_text()) if icon else ""

    def labelled(label):
        p = soup.find("p", string=re.compile(r"^\s*%s\s*$" % label))
        nxt = p.find_next_sibling("p") if p else None
        return clean(nxt.get_text()) if nxt else ""

    def chips(heading):
        h = soup.find("h4", string=re.compile(r"^\s*%s\s*$" % heading))
        box = h.find_next_sibling("div") if h else None
        return [clean(s.get_text()) for s in box.find_all("span")] if box else []

    page = clean(soup.get_text(" "))
    max_age = re.search(r"Max:\s*(\d{2})", page)
    min_age = re.search(r"Min:\s*(\d{2})", page)
    dl = re.search(r"Deadline:?\s*(\d{1,2} [A-Za-z]{3,9} \d{4})", page)
    desc = soup.find(id="job-description-container")
    lines = [clean(x) for x in desc.get_text("\n").split("\n") if clean(x)] if desc else []

    quals = [q for q in chips("Qualifications") if q]
    qual_text, exp_text = sections(lines)
    stated = chips("Experience")  # e.g. "3 Years", set by the employer
    exp_text = exp_text or ", ".join(stated)
    title = clean(h1.get_text())
    if not title or not org:
        return None
    deadline = parse_date(dl.group(1)) if dl else None
    return {
        "title": title,
        "organization": org,
        "city": find_city(lines, org, title),
        "qualification": qual_text or ", ".join(quals[:3]),
        "qualification_level": (level := required_level(quals, qual_text)),
        "needs_subject": needs_subject(level, quals, qual_text),
        "extra_skill": bool(re.search(r"w\.?p\.?m|typing|short ?hand|licen[cs]e", qual_text, re.I)),
        "experience": exp_text,
        "experience_years": required_experience(", ".join(stated) or exp_text),
        "min_age": int(min_age.group(1)) if min_age else None,
        "max_age": int(max_age.group(1)) if max_age else None,
        "domicile": chips("Domicile"),
        "female_only": chips("Gender") == ["Female"] or bool(re.search(
            r"must be (?:a )?female|female candidates only|lady|female helper", f"{title} {qual_text}", re.I)),
        "local_only": bool(re.search(r"resident of", qual_text, re.I)),
        "scale": labelled("Grade"),
        "vacancies": labelled("Vacancies"),
        "deadline": deadline.isoformat() if deadline else "",
        "apply_url": url,
        "source_name": "National Jobs Portal",
    }


async def njp(client):
    first = await fetch(client, NJP)
    pages = [int(m.group(1)) for a in first.find_all("a", href=True)
             if (m := re.search(r"jobs/live\?page=(\d+)", a["href"]))]
    soups = [first] + list(await asyncio.gather(
        *(fetch(client, f"{NJP}?page={n}") for n in range(2, min(max(pages, default=1), 30) + 1))))
    urls = sorted({a["href"].replace("http://", "https://") for s in soups for a in s.find_all("a", href=True)
                   if re.fullmatch(r"https?://njp\.gov\.pk/jobs/\d+", a["href"])})
    if not urls:
        raise ValueError("no job links found")
    gate = asyncio.Semaphore(8)

    async def one(url):
        async with gate:
            try:
                return parse_njp(await fetch(client, url), url)
            except Exception as e:
                log.warning("NJP %s: %s", url, type(e).__name__)

    jobs = [j for j in await asyncio.gather(*(one(u) for u in urls)) if j]
    if not jobs:
        raise ValueError("no job page could be read")
    return jobs


# ---------------------------------------------------------------- recruitment notices

def notice(title, org, url, source, deadline=None):
    return {"title": title, "organization": org, "apply_url": url, "source_name": source,
            "deadline": deadline.isoformat() if deadline else ""}


async def nts(client):
    soup = await fetch(client, NTS)
    out = []
    for li in soup.select("li.product"):
        a = li.select_one(".product-name a")
        if not a:
            continue
        title = clean(a.get_text())
        if not re.search(r"\bgov|department|ministry|authority|commission", title, re.I):
            continue
        if re.search(r"admission|university|college|scholarship", title, re.I):
            continue
        m = re.search(r"Submission is:\s*(\d{1,2}\w\w\s+[A-Za-z]+\s+\d{4})", clean(li.get_text(" ")))
        out.append(notice(title, "NTS کے ذریعے بھرتی", urljoin(NTS, a["href"]), "NTS",
                          parse_date(m.group(1)) if m else None))
    return out


async def spsc(client):
    soup = await fetch(client, SPSC)
    out = {}
    for a in soup.find_all("a", href=re.compile(r"advertisement/\d{4}/.+\.pdf")):
        text = clean(a.get_text(" "))
        m = re.search(r"(Advertisement\s*\S+).*?Closing dt:\s*(\d\d\.\d\d\.\d{4})", text)
        if m:
            url = urljoin(SPSC, a["href"])
            out[url] = notice(f"SPSC {m.group(1)}", "Sindh Public Service Commission", url, "SPSC",
                              parse_date(m.group(2)))
    return list(out.values())


async def bpsc(client):
    soup = await fetch(client, BPSC)
    heading = soup.find("h2", string=re.compile("Consolidated Advertisement"))
    if not heading:
        return []
    number = re.search(r"(\d+)/(\d{4})", heading.get_text())
    pdf = BPSC
    if number:
        label = re.compile(r"Advertisement\s+no\.?\s*%s-0?%s\b" % (number[2], int(number[1])), re.I)
        cell = soup.find("td", string=label)
        link = cell.find_parent("tr").find("a", href=True) if cell else None
        pdf = urljoin(BPSC, link["href"]) if link else BPSC
    table = heading.find_next("table")
    out, dept = {}, ""
    for el in table.find_all(["b", "li"]):
        if el.name == "b":
            dept = clean(el.get_text())
        else:
            post = clean(el.get_text())
            out[(dept, post)] = notice(post, f"{dept}, Balochistan", pdf, "BPSC")
    return list(out.values())


async def fpsc(client):
    text = clean((await fetch(client, FPSC)).get_text(" "))
    if "No active Jobs" not in text:
        raise ValueError("FPSC page has content we cannot read yet")
    return []


async def kppsc(client):
    text = clean((await fetch(client, KPPSC)).get_text(" "))
    if "No active advertisement" not in text:
        raise ValueError("KPPSC page has content we cannot read yet")
    return []


SOURCES = [
    ("National Jobs Portal (NJP)", "https://njp.gov.pk/jobs/live", njp),
    ("NTS", NTS, nts),
    ("SPSC (Sindh)", SPSC, spsc),
    ("BPSC (Balochistan)", BPSC, bpsc),
    ("FPSC", FPSC, fpsc),
    ("KPPSC", KPPSC, kppsc),
]


# ---------------------------------------------------------------- cache

_cache = {"jobs": [], "notices": [], "sources": [], "at": 0.0, "ttl": TTL}
_items: dict = {}
_lock = asyncio.Lock()


async def refresh():
    async with _lock:
        if _cache["at"] and time.monotonic() - _cache["at"] < _cache["ttl"]:
            return
        async with httpx.AsyncClient(timeout=25, follow_redirects=True, verify=ssl_context(),
                                     headers={"User-Agent": "Mozilla/5.0 (Rozgar360)"}) as client:
            results = await asyncio.gather(
                *(asyncio.wait_for(fn(client), 90) for _, _, fn in SOURCES), return_exceptions=True)
        statuses, failed = [], False
        for (name, url, fn), result in zip(SOURCES, results):
            if isinstance(result, BaseException):
                failed = True
                log.warning("%s: %s %s", name, type(result).__name__, result)
                # Keep the last good copy, but say the source is down now.
                statuses.append({"name": name, "url": url, "status": "error", "count": len(_items.get(name, []))})
            else:
                _items[name] = result
                statuses.append({"name": name, "url": url, "status": "ok" if result else "empty",
                                 "count": len(result)})
        statuses += [{"name": n, "url": u, "status": "manual", "count": 0} for n, u in MANUAL]
        _cache.update(
            jobs=_items.get(SOURCES[0][0], []),
            notices=[i for name, _, _ in SOURCES[1:] for i in _items.get(name, [])],
            sources=statuses, at=time.monotonic(), ttl=RETRY if failed else TTL)


async def snapshot():
    if not _cache["at"]:
        await refresh()
    elif time.monotonic() - _cache["at"] >= _cache["ttl"] and not _lock.locked():
        asyncio.create_task(refresh())   # serve the old copy while refreshing
    open_now = lambda items: [i for i in items if not i["deadline"] or i["deadline"] >= today().isoformat()]
    return open_now(_cache["jobs"]), open_now(_cache["notices"]), _cache["sources"]
