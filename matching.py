"""Scores a job against what the user told us, with reasons in simple Urdu.
Rule based: the same profile and advert always give the same score."""
import re

LEVEL_NAMES = {0: "مڈل / پرائمری", 1: "میٹرک", 2: "انٹرمیڈیٹ", 3: "بیچلر", 4: "ماسٹر", 5: "پی ایچ ڈی"}
USER_LEVELS = {"matric": 1, "inter": 2, "bachelor": 3, "master": 4}
# Which domicile a city usually belongs to, to flag adverts limited to another one.
PROVINCES = {
    "islamabad": "islamabad",
    **dict.fromkeys(["rawalpindi", "lahore", "multan", "faisalabad", "sialkot", "gujranwala", "bahawalpur",
                     "sargodha", "dera ghazi khan", "d.g. khan"], "punjab"),
    **dict.fromkeys(["karachi", "hyderabad", "sukkur", "larkana"], "sindh"),
    **dict.fromkeys(["peshawar", "abbottabad", "mardan", "swat", "kohat", "dera ismail khan"], "khyber"),
    **dict.fromkeys(["quetta", "gwadar", "khuzdar", "turbat", "chaman", "taftan", "zhob"], "balochistan"),
}


def match(job: dict, level: int | None, age: int | None, city: str, experience: float | None) -> dict:
    """Weights: qualification 45, age 25, experience 15, city 15. A requirement the
    user clearly fails caps the total, so such a job never looks like a good match."""
    score, cap, reasons = 0, 100, []

    def add(points, ok, text):
        nonlocal score
        score += points
        reasons.append({"ok": ok, "text": text})

    need = job["qualification_level"]
    if level is not None:
        if need is None:
            cap = min(cap, 60)
            add(20, None, "تعلیم کی شرط واضح نہیں، اشتہار دیکھیں۔")
        elif level >= need:
            add(45, True, f"آپ کی تعلیم کافی ہے (کم از کم {LEVEL_NAMES[need]} چاہیے)۔")
            if job["needs_subject"]:
                cap = min(cap, 75)
                reasons.append({"ok": None, "text": "اس جاب کے لیے خاص مضمون یا ڈپلومہ چاہیے، اشتہار میں ضرور دیکھیں۔"})
            if job["extra_skill"]:
                cap = min(cap, 85)
                reasons.append({"ok": None, "text": "ٹائپنگ، شارٹ ہینڈ یا لائسنس کی اضافی شرط بھی ہے۔"})
        else:
            cap = min(cap, 25)
            add(0, False, f"اس جاب کے لیے کم از کم {LEVEL_NAMES[need]} چاہیے۔")

    if age is not None:
        low, high = job["min_age"], job["max_age"]
        if low is None and high is None:
            add(15, None, "عمر کی حد درج نہیں۔")
        elif low is not None and age < low:
            cap = min(cap, 20)
            add(0, False, f"کم از کم عمر {low} سال ہے۔")
        elif high is not None and age > high:
            cap = min(cap, 35)
            add(0, False, f"زیادہ سے زیادہ عمر {high} سال ہے (سرکاری رعایت مل سکتی ہے، اشتہار دیکھیں)۔")
        else:
            add(25, True, "آپ کی عمر مقررہ حد میں ہے۔")

    if experience is not None:
        years = job["experience_years"]
        if years is None:
            add(8, None, "تجربے کی شرط واضح نہیں۔")
        elif years == 0:
            add(15, True, "تجربہ ضروری نہیں۔")
        elif experience >= years:
            add(15, True, f"آپ کا تجربہ کافی ہے ({years} سال چاہیے)۔")
        else:
            cap = min(cap, 40)
            add(0, False, f"{years} سال کا تجربہ چاہیے۔")

    if city:
        where = job["city"].lower().replace("gawadar", "gwadar")
        mine = city.lower().replace("gawadar", "gwadar")
        if where and mine in where:
            add(15, True, "جاب آپ کے شہر میں ہے۔")
        elif not where or re.search(r"pakistan|anywhere|balochistan|punjab|sindh|khyber", where):
            add(8, None, "جاب کا شہر واضح نہیں یا پورے پاکستان میں ہو سکتا ہے۔")
        else:
            add(3, False, f"جاب کسی اور جگہ ہے: {job['city']}")

    # Percent of the points the user's answers could earn.
    possible = (45 if level is not None else 0) + (25 if age is not None else 0) \
        + (15 if experience is not None else 0) + (15 if city else 0)
    # The form does not ask these, so such a job must not show as a full match.
    if job["female_only"]:
        cap = min(cap, 70)
        reasons.append({"ok": None, "text": "یہ نوکری صرف خواتین کے لیے ہے۔"})
    if job["local_only"]:
        cap = min(cap, 70)
        reasons.append({"ok": None, "text": "صرف اسی علاقے کے مستقل رہائشی درخواست دے سکتے ہیں۔"})
    if job["domicile"]:
        allowed = ", ".join(job["domicile"])
        province = PROVINCES.get(city.lower().replace("gawadar", "gwadar"))
        if province and province not in allowed.lower():
            cap = min(cap, 45)
            reasons.append({"ok": False, "text": f"صرف {allowed} ڈومیسائل والوں کے لیے ہے، آپ کے شہر سے مختلف ہے۔"})
        else:
            reasons.append({"ok": None, "text": f"{allowed} کا ڈومیسائل ضروری ہے، اپنا ڈومیسائل ضرور ملائیں۔"})
    return {"score": min(cap, round(100 * score / possible)), "reasons": reasons}
