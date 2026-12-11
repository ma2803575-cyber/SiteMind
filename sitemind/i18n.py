"""Arabic wording for the SiteMind interface.

The app is Arabic and right-to-left: the engineer who runs it, and the committee
he presents to, work in Arabic. Technical names an engineer would say in English
anyway (YOLOv8n, ONNX Runtime, SQLite, sub-base) stay in Latin script, and work
items keep their English plan name in brackets next to the Arabic one.

Everything here is presentation only: no query, score or stored fact changes.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Dates. strftime gives English names on a server with no Arabic locale, so the
# English words are swapped for Arabic ones after formatting. Full names first,
# then abbreviations, or "June" would turn into "يونيوe".
# ---------------------------------------------------------------------------

_EN_AR = {
    "January": "يناير", "February": "فبراير", "March": "مارس", "April": "أبريل",
    "May": "مايو", "June": "يونيو", "July": "يوليو", "August": "أغسطس",
    "September": "سبتمبر", "October": "أكتوبر", "November": "نوفمبر", "December": "ديسمبر",
    "Jan": "يناير", "Feb": "فبراير", "Mar": "مارس", "Apr": "أبريل",
    "Jun": "يونيو", "Jul": "يوليو", "Aug": "أغسطس", "Sep": "سبتمبر",
    "Oct": "أكتوبر", "Nov": "نوفمبر", "Dec": "ديسمبر",
    "Monday": "الاثنين", "Tuesday": "الثلاثاء", "Wednesday": "الأربعاء",
    "Thursday": "الخميس", "Friday": "الجمعة", "Saturday": "السبت", "Sunday": "الأحد",
    "Mon": "الاثنين", "Tue": "الثلاثاء", "Wed": "الأربعاء",
    "Thu": "الخميس", "Fri": "الجمعة", "Sat": "السبت", "Sun": "الأحد",
}

_FULL_FIRST = [k for k in _EN_AR if len(k) > 3] + [k for k in _EN_AR if len(k) <= 3]


_LRI, _PDI = "\u2066", "\u2069"
_NUMBER = re.compile(r"([-+]?\d+(?:[.,+]\d+)*%?)")


def isolate_numbers(text: str) -> str:
    """Keep a number and its sign or % together inside Arabic prose.

    Without this the bidi algorithm renders "-1.8" as "1.8-" and "90%" as "%90"
    when the number sits between Arabic words.
    """
    if not text or _LRI in text:
        return text
    return _NUMBER.sub(lambda m: _LRI + m.group(1) + _PDI, text)


def arabize(text: str) -> str:
    """Replace English month and weekday names in a formatted date with Arabic."""
    if not text:
        return text
    for word in _FULL_FIRST:
        if word in text:
            text = text.replace(word, _EN_AR[word])
    return text


def date_ar(iso: str) -> str:
    """'2026-12-12' -> '12 ديسمبر 2026'."""
    from datetime import datetime
    try:
        return datetime.strptime(str(iso)[:10], "%Y-%m-%d").strftime("%d %b %Y").replace(
            str(datetime.strptime(str(iso)[:10], "%Y-%m-%d").strftime("%b")),
            _EN_AR[datetime.strptime(str(iso)[:10], "%Y-%m-%d").strftime("%b")],
        )
    except (ValueError, KeyError):
        return str(iso)


# ---------------------------------------------------------------------------
# Project, work items, detections
# ---------------------------------------------------------------------------

PROJECT_AR = {
    "Minya Ring Road - Package 2": "الطريق الدائري بالمنيا - الحزمة الثانية",
}
LOCATION_AR = {"Minya, Egypt": "المنيا، مصر"}

ITEM_AR = {
    "Site setup & traffic diversion": "تجهيز الموقع وتحويل المرور",
    "Earthworks & subgrade": "أعمال الحفر والردم",
    "Sub-base & base course": "طبقة الأساس",
    "Drainage & utilities": "أعمال الصرف والمرافق",
    "Asphalt paving - main carriageway": "رصف الأسفلت - الطريق الرئيسي",
    "Kerbs, retaining walls & shoulders": "البردورات والحوائط الساندة والأكتاف",
    "Markings, signage & handover": "العلامات واللوحات والتسليم",
}

# Fallback when a project brings its own work item names: match on the stored key.
CATEGORY_ITEM_AR = {
    "setup": ITEM_AR["Site setup & traffic diversion"],
    "earthworks": ITEM_AR["Earthworks & subgrade"],
    "subbase": ITEM_AR["Sub-base & base course"],
    "drainage": ITEM_AR["Drainage & utilities"],
    "asphalt": ITEM_AR["Asphalt paving - main carriageway"],
    "kerbs": ITEM_AR["Kerbs, retaining walls & shoulders"],
    "markings": ITEM_AR["Markings, signage & handover"],
}

CLASS_AR = {
    "Worker": "عامل",
    "Truck": "شاحنة",
    "Bus": "أتوبيس",
    "Car": "سيارة",
    "Motorcycle": "موتوسيكل",
    "Bicycle": "عجلة",
    "Train": "قطار",
    "Hard hat": "خوذة",
    "Hi-vis vest": "سديرية فسفورية",
    "No hard hat": "من غير خوذة",
    "No hi-vis vest": "من غير سديرية",
}

CLASSNAME_AR = {
    "person": "شخص", "truck": "شاحنة", "bus": "أتوبيس", "car": "سيارة",
    "motorcycle": "موتوسيكل", "bicycle": "عجلة", "train": "قطار",
    "hat": "خوذة", "vest": "سديرية فسفورية", "nohat": "من غير خوذة", "novest": "من غير سديرية",
}

CATEGORY_AR = {
    "personnel": "عمال",
    "equipment": "معدات",
    "vehicle": "عربيات",
    "safety_gear": "معدات وقاية",
    "safety_risk": "نقص وقاية",
    "other": "أخرى",
}

LEVEL_AR = {"high": "عالي", "medium": "متوسط", "low": "منخفض", "none": "-"}
STATUS_AR = {"complete": "خلص", "not_started": "لسه مابدأش", "active": "شغال"}

FEATURE_AR = {
    "progress_variance": "التنفيذ مقابل الخطة",
    "crew_ratio": "العمالة مقابل المخطط",
    "crew_trend": "تغير العمالة (أسبوع بأسبوع)",
    "equipment_rate": "حركة المعدات",
    "photo_gap_days": "أيام من غير صور",
    "open_alerts": "تنبيهات مفتوحة",
    "remaining_days": "أيام فاضلة لنهاية البند",
    "elapsed_frac": "نسبة المدة اللي عدّت",
    "remaining_work": "شغل فاضل",
}

NOTE_AR = {
    "Sub-base layer under compaction": "طبقة أساس تحت الدك",
    "Crew laying base course": "فرقة بترص طبقة الأساس",
    "Backfilling and compaction": "ردم ودك",
    "Base course, second section": "طبقة الأساس، القطاع التاني",
    "Culvert excavation": "حفر بربخ",
    "Base course finishing": "تشطيب طبقة الأساس",
    "Excavator and truck on the drain line": "حفار وشاحنة على خط الصرف",
    "Level check before asphalt": "مراجعة المناسيب قبل الأسفلت",
    "Paving plant mobilising": "محطة الرصف بتتجهز",
    "Trial paving section": "قطاع رصف تجريبي",
    "Paving train working": "فرقة الرصف شغالة",
    "Precast units arriving": "وحدات سابقة الصب بتوصل",
}

PLACE_AR = {
    "Ch. 1+200 - northbound": "ك 1+200 - الاتجاه الشمالي",
    "Ch. 0+400 - access road": "ك 0+400 - طريق الخدمة",
    "Ch. 1+600 - southbound": "ك 1+600 - الاتجاه الجنوبي",
    "Ch. 2+100 - culvert": "ك 2+100 - البربخ",
    "Ch. 1+800 - northbound": "ك 1+800 - الاتجاه الشمالي",
    "Ch. 2+400 - drain trench": "ك 2+400 - خندق الصرف",
    "Ch. 2+000 - southbound": "ك 2+000 - الاتجاه الجنوبي",
    "Ch. 2+600 - plant area": "ك 2+600 - منطقة المحطة",
    "Ch. 2+600 - northbound": "ك 2+600 - الاتجاه الشمالي",
    "Ch. 2+900 - culvert": "ك 2+900 - البربخ",
}

PROGRESS_NOTE_AR = {"weekly progress update": "تحديث التنفيذ الأسبوعي",
                    "site update": "تحديث من الموقع",
                    "from voice note": "من ملاحظة صوتية"}


def project_ar(name: str | None) -> str:
    return PROJECT_AR.get(name or "", name or "")


def location_ar(loc: str | None) -> str:
    return LOCATION_AR.get(loc or "", loc or "")


def item_ar(name: str | None, category: str | None = None) -> str:
    if not name:
        return "غير محدد"
    if name in ITEM_AR:
        return ITEM_AR[name]
    if category and category in CATEGORY_ITEM_AR:
        return CATEGORY_ITEM_AR[category]
    return name


def item_ar_full(name: str | None, category: str | None = None) -> str:
    """Arabic name with the English plan name in brackets, for tables and lists."""
    arabic = item_ar(name, category)
    if name and arabic != name:
        return f"{arabic} ({name})"
    return arabic


def class_ar(label: str | None) -> str:
    return CLASS_AR.get(label or "", label or "")


def classname_ar(name: str | None) -> str:
    return CLASSNAME_AR.get(name or "", name or "")


def category_ar(cat: str | None) -> str:
    return CATEGORY_AR.get(cat or "", cat or "")


def level_ar(level: str | None) -> str:
    return LEVEL_AR.get(level or "", level or "")


def status_ar(status: str | None) -> str:
    return STATUS_AR.get(status or "", status or "")


def feature_ar(key: str | None) -> str:
    return FEATURE_AR.get(key or "", key or "")


def note_ar(note: str | None) -> str:
    if not note:
        return ""
    return NOTE_AR.get(note, note)


def place_ar(place: str | None) -> str:
    if not place:
        return ""
    return PLACE_AR.get(place, place)


def progress_note_ar(note: str | None) -> str:
    if not note:
        return ""
    return PROGRESS_NOTE_AR.get(note, note)


# ---------------------------------------------------------------------------
# English model sentences -> Arabic, used for alerts raised before this change
# and for the risk factors shown next to each score.
# ---------------------------------------------------------------------------

_DESCRIBE_AR = [
    (r"^([\d.]+) points behind plan$", "متأخرين {0} نقطة عن الخطة"),
    (r"^([\d.]+) points ahead of plan$", "سابقين الخطة بـ {0} نقطة"),
    (r"^([\d.]+)% of the planned crew seen in the last 7 days$", "العمالة الحاضرة {0}% من المخطط"),
    (r"^crew presence down ([\d.]+)% week over week$", "عدد العمال قل {0}% عن الأسبوع اللي فات"),
    (r"^crew presence up ([\d.]+)% week over week$", "عدد العمال زاد {0}% عن الأسبوع اللي فات"),
    (r"^([\d.]+) equipment detections per photo in the last 7 days$", "حركة المعدات {0} معدة في الصورة"),
    (r"^no site photo for ([\d.]+) days$", "مفيش صور من الموقع بقالها {0} يوم"),
    (r"^([\d.]+) open alert\(s\) on this item$", "في {0} تنبيه مفتوح على البند"),
    (r"^([\d.]+) days left before the planned finish$", "فاضل {0} يوم على نهاية البند"),
    (r"^([\d.]+)% of the planned duration already elapsed$", "عدّى {0}% من مدة البند"),
    (r"^([\d.]+)% of the work is still to do$", "فاضل {0}% من شغل البند"),
]


def describe_ar(text: str) -> str:
    """Translate one model factor sentence; anything unrecognised is left as it is."""
    text = (text or "").strip()
    for pattern, arabic in _DESCRIBE_AR:
        m = re.match(pattern, text)
        if m:
            return arabic.format(*m.groups())
    return text


def _first(pattern: str, text: str) -> str | None:
    m = re.search(pattern, text or "")
    return m.group(1) if m else None


def alert_ar(a) -> dict:
    """Arabic title and message for one alert row.

    Alerts store the English sentence they were raised with, and the numbers live
    in that sentence, so they are read back out of it. A new alert raised later
    goes through the same path, and an unknown kind falls back to what is stored.
    """
    return {k: isolate_numbers(v) for k, v in _alert_text(a).items()}


def _alert_text(a) -> dict:
    kind = a["kind"] or ""
    item_name = a["work_item_name"] if "work_item_name" in a.keys() else None
    item = item_ar(item_name) if item_name else "بند غير محدد"
    title = a["title"] or ""
    msg = a["message"] or ""

    if kind == "behind_plan":
        n = _first(r"([\d.]+) points behind plan", title)
        t = f"{item}: متأخر {n} نقطة عن الخطة" if n else f"{item}: متأخر عن الخطة"
        g = re.search(r"Actual progress is ([\d.]+)% against ([\d.]+)% planned on (\d{4}-\d{2}-\d{2})", msg)
        m = (f"التنفيذ الفعلي {g.group(1)}% مقابل {g.group(2)}% مخطط يوم {date_ar(g.group(3))}."
             if g else "التنفيذ الفعلي أقل من المخطط على البند ده.")
        return {"title": t, "message": m}

    if kind == "workforce_drop":
        n = _first(r"crew down ([\d.]+)%", title)
        t = f"{item}: العمالة قلت {n}% الأسبوع ده" if n else f"{item}: العمالة قلت الأسبوع ده"
        g = re.search(r"from ([\d.]+) last week to ([\d.]+) this week", msg)
        m = (f"متوسط العمال في الصورة نزل من {g.group(1)} الأسبوع اللي فات لـ {g.group(2)} الأسبوع ده."
             if g else "عدد العمال في الصور قل عن الأسبوع اللي فات.")
        return {"title": t, "message": m}

    if kind == "idle_equipment":
        return {"title": f"{item}: معدات في الموقع ومفيش عمال حواليها",
                "message": "صورة من الأسبوع ده فيها معدات ومفيش ناس حواليها. محتاجة مراجعة على الأرض."}

    if kind == "evidence_gap":
        n = _first(r"no photo evidence for ([\d.]+) days", title)
        t = f"{item}: مفيش صور للبند بقالها {n} يوم" if n else f"{item}: مفيش صور للبند"
        return {"title": t, "message": "مش ممكن نتأكد من التنفيذ في البند ده من صور الموقع الأسبوع ده."}

    if kind == "no_ppe":
        n = _first(r"([\d.]+) safety-gear gap", title)
        t = f"{item}: {n} حالة نقص معدات وقاية الأسبوع ده" if n else f"{item}: نقص معدات وقاية"
        label = _first(r"^(.*?) detected at", msg)
        conf = _first(r"at ([\d.]+)% confidence", msg)
        m = (f"اتشاف «{class_ar(label)}» بثقة {conf}%. راجع معدات الوقاية على الموقع وبلّغ العمال."
             if label and conf else "فيه عمال من غير خوذة أو سديرية. راجع معدات الوقاية على الموقع.")
        return {"title": t, "message": m}

    if kind == "risk_high":
        n = _first(r"Delay risk ([\d.]+)%", title)
        t = f"خطر تأخير {n}% على بند {item}" if n else f"خطر تأخير عالي على بند {item}"
        why = msg.strip()
        if why.startswith("Model:"):
            why = why[len("Model:"):].strip().rstrip(".")
        parts = [describe_ar(p.strip()) for p in why.split(";") if p.strip()]
        m = f"الموديل: {'، '.join(parts)}." if parts else "الموديل شايف إن البند ده فيه خطر تأخير."
        return {"title": t, "message": m}

    return {"title": title, "message": msg}
