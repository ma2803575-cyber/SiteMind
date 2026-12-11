"""
Voice notes: Egyptian-Arabic speech in, structured site data out.

Two steps, both local and offline once the model is downloaded:

1. Transcription - faster-whisper (a CTranslate2 build of OpenAI Whisper) with
   the `small` model, int8, on the CPU. No API key, no network at runtime.
   The weights (~480 MB) are downloaded once, by `python scripts/setup_voice.py`
   or on the first transcription.

2. Parsing - plain rules, not a language model. The transcript is scanned for a
   work item (Arabic keywords per item), a progress percentage (digits,
   Arabic-Indic digits, or number words followed by "في المية"), a crew count
   ("تمانية عمال") and an equipment count ("لودر وقلاب" counts two). Everything
   the parser is unsure about is left empty for the engineer to fill in, and the
   transcript is always shown next to the fields.

Being honest about quality: Whisper's `small` model handles Egyptian dialect
reasonably on clear speech with site vocabulary, and drops or mangles words on
noisy recordings, on heavy dialect, and on numbers ("تلاتين" and "تلتين" sound
alike). That is why the parsed fields are a draft the engineer confirms, not a
saved fact.
"""

from __future__ import annotations

import os
import re

MODEL_SIZE = os.environ.get("SITEMIND_WHISPER", "small")
_model = None

# Arabic keywords per work-item category (the seed stores the key in work_items.category).
AR_KEYWORDS = {
    "setup": ["تجهيز", "تحويلات", "تحويلة", "الموقع", "setup"],
    "earthworks": ["حفر", "ردم", "تربة", "تربه", "earthwork", "excavation"],
    "subbase": ["الاساس", "الأساس", "طبقة", "سن", "base course", "subbase", "sub-base"],
    "drainage": ["صرف", "مواسير", "بربخ", "خزان", "drainage", "culvert"],
    "asphalt": ["اسفلت", "أسفلت", "الرصف", "رصف", "بيتومين", "asphalt", "paving"],
    "kerbs": ["بردورات", "بردورة", "حواجز", "كتف", "kerb", "curb"],
    "markings": ["دهانات", "علامات", "لوحات", "تسليم", "marking", "signage"],
}

NUMBER_WORDS = {
    "صفر": 0, "واحد": 1, "اتنين": 2, "اثنين": 2, "اتنتين": 2, "تلاتة": 3, "ثلاثة": 3,
    "اربعة": 4, "أربعة": 4, "خمسة": 5, "ستة": 6, "سبعة": 7, "تمانية": 8, "ثمانية": 8,
    "تسعة": 9, "عشرة": 10, "حداشر": 11, "اتناشر": 12, "عشرين": 20, "تلاتين": 30,
    "ثلاثين": 30, "اربعين": 40, "أربعين": 40, "خمسين": 50, "ستين": 60, "سبعين": 70,
    "تمانين": 80, "ثمانين": 80, "تسعين": 90, "مية": 100, "مائة": 100,
}

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

CREW_WORDS = ["عمال", "عامل", "عمالة", "عماله", "رجالة", "طقم"]
EQUIP_WORDS = ["معدات", "معدة", "لودر", "قلاب", "حفار", "بلدوزر", "مدحلة", "عربية", "سيارة", "ونش", "مولد"]
PERCENT_WORDS = ["في المية", "فالمية", "بالمية", "%", "٪"]


class VoiceUnavailable(RuntimeError):
    pass


VOICE_OFF_HELP = (
    "Voice notes need the Whisper speech model (about 480 MB), which this hosted "
    "copy does not carry. Everything else on the site works. Run the project on a "
    "laptop (./run.sh) and the voice screen transcribes Egyptian Arabic there."
)


def availability() -> tuple[bool, str]:
    """Whether voice notes can run here, and the reason when they cannot."""
    mode = (os.environ.get("SITEMIND_VOICE") or "auto").strip().lower()
    if mode in ("0", "off", "false", "no"):
        return False, VOICE_OFF_HELP
    try:
        import faster_whisper  # noqa: F401
    except Exception:
        return False, VOICE_OFF_HELP
    return True, ""


def _get_model():
    global _model
    if _model is None:
        ok, why = availability()
        if not ok:
            raise VoiceUnavailable(why)
        from faster_whisper import WhisperModel
        try:
            _model = WhisperModel(MODEL_SIZE, device="cpu", compute_type="int8")
        except MemoryError as exc:
            raise VoiceUnavailable(
                "There is not enough memory here to load the Whisper model. Use the "
                "local version, or set SITEMIND_WHISPER=base for a smaller model."
            ) from exc
        except Exception as exc:
            raise VoiceUnavailable(f"The Whisper model could not be loaded: {exc}") from exc
    return _model


def transcribe(path: str) -> dict:
    """Local transcription. Returns text, language and duration."""
    model = _get_model()
    try:
        segments, info = model.transcribe(path, language="ar", beam_size=5, vad_filter=True)
    except MemoryError as exc:
        raise VoiceUnavailable(
            "The machine ran out of memory while transcribing. Try a shorter clip, "
            "or use the local version."
        ) from exc
    text = " ".join(s.text.strip() for s in segments).strip()
    return {
        "text": text,
        "language": info.language,
        "language_probability": round(float(info.language_probability), 3),
        "duration": round(float(info.duration), 1),
        "model": f"faster-whisper {MODEL_SIZE} (int8, CPU)",
    }


def _numbers_in(text: str) -> list[tuple[int, int]]:
    """Every number in the text as (value, position). Digits win over words."""
    found = []
    for m in re.finditer(r"(\d{1,3})", text.translate(AR_DIGITS)):
        found.append((int(m.group(1)), m.start()))
    for word, value in NUMBER_WORDS.items():
        for m in re.finditer(re.escape(word), text):
            found.append((value, m.start()))
    found.sort(key=lambda t: t[1])
    return found


def _first_number_near(text: str, keywords: list[str], window: int = 12) -> int | None:
    """
    A number that sits just before a keyword ("تمانية عمال", "٢ لودر").

    Only numbers before the keyword count, and only within `window` characters:
    in "تمانية عمال ومعاهم لودر" the 8 belongs to the crew, not to the loader.
    """
    nums = _numbers_in(text)
    if not nums:
        return None
    best = None
    for kw in keywords:
        for m in re.finditer(re.escape(kw), text):
            for value, pos in nums:
                gap = m.start() - pos
                if 0 <= gap <= window and (best is None or gap < best[0]):
                    best = (gap, value)
    return best[1] if best else None


def parse(text: str, work_items) -> dict:
    """
    Turn a transcript into draft fields. `work_items` is a list of rows with
    id, name and category (the seed stores a short key there).
    """
    t = text.translate(AR_DIGITS)
    result = {
        "work_item_id": None,
        "work_item_name": None,
        "progress_pct": None,
        "crew": None,
        "equipment": None,
        "note": text,
        "matches": [],
    }

    # Work item: Arabic keyword first, then the English name if it was spoken.
    scores = []
    for item in work_items:
        score = 0
        key = (item["category"] or "").lower()
        for kw in AR_KEYWORDS.get(key, []):
            if kw in t:
                score += 2
        for word in (item["name"] or "").lower().split():
            if len(word) > 3 and word in t.lower():
                score += 1
        if score:
            scores.append((score, item))
    scores.sort(key=lambda s: s[0], reverse=True)
    if scores:
        result["work_item_id"] = scores[0][1]["id"]
        result["work_item_name"] = scores[0][1]["name"]
        result["matches"] = [{"id": i["id"], "name": i["name"], "score": s} for s, i in scores[:3]]

    # Progress percentage: a number right before "في المية".
    for kw in PERCENT_WORDS:
        for m in re.finditer(re.escape(kw), t):
            before = t[max(0, m.start() - 30):m.start()]
            nums = _numbers_in(before)
            if nums:
                value = nums[-1][0]
                if 0 <= value <= 100:
                    result["progress_pct"] = value
                    break
        if result["progress_pct"] is not None:
            break

    result["crew"] = _first_number_near(t, CREW_WORDS)
    result["equipment"] = _first_number_near(t, EQUIP_WORDS)

    # "لودر وقلاب" with no number still means two machines.
    if result["equipment"] is None:
        named = sum(1 for w in ["لودر", "قلاب", "حفار", "بلدوزر", "مدحلة", "ونش"] if w in t)
        if named:
            result["equipment"] = named

    return result
