"""Daily site report: the numbers for one day plus a spoken-style Arabic summary."""

from __future__ import annotations

import json
from datetime import date, datetime

from . import analytics, db, i18n, risk

AR_DAYS = {0: "الاثنين", 1: "الثلاثاء", 2: "الأربعاء", 3: "الخميس", 4: "الجمعة", 5: "السبت", 6: "الأحد"}
LEVEL_AR = {"high": "عالي", "medium": "متوسط", "low": "منخفض"}


def day_stats(project_id: int, on: date) -> dict:
    photos = db.query(
        """SELECT p.*, w.name AS work_item_name
           FROM photos p LEFT JOIN work_items w ON w.id = p.work_item_id
           WHERE p.project_id = ? AND date(p.captured_at) = ?
           ORDER BY p.captured_at DESC""",
        (project_id, on.isoformat()),
    )
    det_rows = db.query(
        """SELECT d.category, d.class_name, COUNT(*) AS n
           FROM detections d JOIN photos p ON p.id = d.photo_id
           WHERE p.project_id = ? AND date(p.captured_at) = ?
           GROUP BY d.category, d.class_name""",
        (project_id, on.isoformat()),
    )
    by_cat = {"personnel": 0, "equipment": 0, "vehicle": 0, "safety_gear": 0, "safety_risk": 0, "other": 0}
    for r in det_rows:
        by_cat[r["category"]] = by_cat.get(r["category"], 0) + r["n"]

    alerts = db.query(
        """SELECT a.*, w.name AS work_item_name, p.thumb_filename
           FROM alerts a
           LEFT JOIN work_items w ON w.id = a.work_item_id
           LEFT JOIN photos p ON p.id = a.photo_id
           WHERE a.project_id = ? AND date(a.created_at) = ?
           ORDER BY CASE a.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, a.id DESC""",
        (project_id, on.isoformat()),
    )

    voice = db.query(
        """SELECT v.*, w.name AS work_item_name FROM voice_notes v
           LEFT JOIN work_items w ON w.id = v.work_item_id
           WHERE v.project_id = ? AND v.report_date = ? ORDER BY v.created_at""",
        (project_id, on.isoformat()),
    )

    overview = db.project_overview(project_id, on)
    scored = [r for r in analytics.project_risks(project_id, on, persist=False) if r["probability"] is not None]
    risks = sorted(scored, key=lambda r: r["probability"], reverse=True)
    top_risk = risks[0] if risks else None

    per_item = {}
    for p in photos:
        if p["work_item_name"]:
            per_item[p["work_item_name"]] = per_item.get(p["work_item_name"], 0) + 1
    busiest = max(per_item.items(), key=lambda kv: kv[1]) if per_item else None

    return {
        "date": on.isoformat(),
        "weekday": AR_DAYS[on.weekday()],
        "photos": [dict(p) for p in photos],
        "n_photos": len(photos),
        "detections": by_cat,
        "n_detections": sum(by_cat.values()),
        "class_breakdown": [dict(r) for r in det_rows],
        "alerts": [dict(a) for a in alerts],
        "voice_notes": [dict(v) for v in voice],
        "n_voice": len(voice),
        "n_alerts": len(alerts),
        "progress": {
            "actual": overview["actual_pct"],
            "planned": overview["planned_pct"],
            "variance": overview["variance"],
        },
        "top_risk": {
            "name": top_risk["item"]["name"],
            "level": top_risk["level"],
            "probability": top_risk["probability"],
            "factors": top_risk["factors"],
        } if top_risk else None,
        "busiest_item": {"name": busiest[0], "photos": busiest[1]} if busiest else None,
    }


AR_ALERT = {
    "behind_plan": "بند {item} متأخر عن الخطة",
    "workforce_drop": "العمالة في بند {item} قلت عن الأسبوع اللي فات",
    "idle_equipment": "معدات واقفة في بند {item} ومفيش عمال حواليها",
    "evidence_gap": "مفيش صور حديثة لبند {item}",
    "risk_high": "خطر تأخير عالي على بند {item}",
    "no_ppe": "عمالة من غير خوذة أو سديرية في بند {item}",
}


def arabic_summary(stats: dict) -> list[str]:
    """
    Egyptian-Arabic summary of the day, one sentence per line.

    Separate lines matter: mixing Arabic with English work-item names in a single
    paragraph makes the bidi layout jump around, and the site engineer reads this
    on a phone.
    """
    lines = []
    p = stats["progress"]
    det = stats["detections"]

    if stats["n_photos"]:
        lines.append(
            f"النهاردة {stats['weekday']} نزلت {stats['n_photos']} صورة من الموقع، "
            f"والرؤية لقيت فيها {det['personnel']} عامل و{det['equipment']} معدة."
        )
    else:
        lines.append(f"النهاردة {stats['weekday']} مفيش صور وصلت من الموقع، فمفيش دليل على الحركة.")

    v = p["variance"]
    if v <= -3:
        lines.append(f"التنفيذ الكلي {p['actual']:.0f}% والخطة {p['planned']:.0f}%، يعني متأخرين بحوالي {abs(v):.0f} نقطة.")
    elif v >= 3:
        lines.append(f"التنفيذ الكلي {p['actual']:.0f}% والخطة {p['planned']:.0f}%، يعني سابقين الخطة بـ {v:.0f} نقطة.")
    else:
        lines.append(f"التنفيذ الكلي {p['actual']:.0f}% وماشي مع الخطة ({p['planned']:.0f}%).")

    if stats["busiest_item"]:
        lines.append(f"أكتر بند فيه حركة النهاردة: {i18n.item_ar(stats['busiest_item']['name'])}.")

    gear = det["safety_gear"]
    risk_ppe = det["safety_risk"]
    if gear or risk_ppe:
        if risk_ppe:
            lines.append(f"السلامة: الرؤية لقت {gear} قطعة معدات وقاية، و{risk_ppe} حالة من غير خوذة أو سديرية محتاجة تنبيه للعمال.")
        else:
            lines.append(f"السلامة: الرؤية لقت {gear} قطعة معدات وقاية، ومفيش حالات مخالفة.")

    tr = stats["top_risk"]
    if tr:
        why = "، ".join(risk.explain_ar(f["feature"], f["value"]) for f in tr["factors"][:2])
        line = f"أعلى خطر تأخير على بند {i18n.item_ar(tr['name'])} ({LEVEL_AR[tr['level']]}، {tr['probability'] * 100:.0f}%)"
        lines.append(line + (f"، والسبب: {why}." if why else "."))

    if stats["n_voice"]:
        v = stats["voice_notes"][0]
        bits = []
        if v["progress_pct"] is not None:
            bits.append(f"نسبة {v['progress_pct']:.0f}%")
        if v["crew"]:
            bits.append(f"{v['crew']} عامل")
        if v["equipment"]:
            bits.append(f"{v['equipment']} معدة")
        detail = ("، " + " و".join(bits)) if bits else ""
        lines.append(f"وفي {stats['n_voice']} ملاحظة صوتية من الموقع، أهمها على بند {i18n.item_ar(v['work_item_name'])}{detail}.")

    if stats["n_alerts"]:
        top = stats["alerts"][0]
        what = AR_ALERT.get(top["kind"], "تنبيه").format(item=i18n.item_ar(top.get("work_item_name")))
        plural = "تنبيهات محتاجة" if stats["n_alerts"] > 2 else "تنبيه محتاج"
        lines.append(f"في {stats['n_alerts']} {plural} متابعة، أهمهم: {what}.")
    else:
        lines.append("مفيش تنبيهات جديدة النهاردة.")

    return lines


def english_summary(stats: dict) -> str:
    p = stats["progress"]
    det = stats["detections"]
    parts = []
    if stats["n_photos"]:
        parts.append(
            f"{stats['n_photos']} site photo(s) on {stats['date']}: "
            f"{det['personnel']} worker detection(s), {det['equipment']} equipment detection(s)."
        )
    else:
        parts.append(f"No site photos on {stats['date']}.")
    v = p["variance"]
    relation = "behind" if v < 0 else "ahead of"
    parts.append(f"Overall progress {p['actual']:.0f}% vs {p['planned']:.0f}% planned ({abs(v):.0f} points {relation} plan).")
    if stats["top_risk"]:
        tr = stats["top_risk"]
        parts.append(f"Highest delay risk: {tr['name']} ({tr['level']}, {tr['probability'] * 100:.0f}%).")
    if det.get("safety_gear") or det.get("safety_risk"):
        parts.append(f"PPE: {det['safety_gear']} hard hat / hi-vis detection(s), "
                     f"{det['safety_risk']} gap(s).")
    parts.append(f"{stats['n_alerts']} alert(s) raised." if stats["n_alerts"] else "No new alerts.")
    return " ".join(parts)


def build(project_id: int, on: date | None = None, persist: bool = True) -> dict:
    on = on or db.today()
    stats = day_stats(project_id, on)
    lines = arabic_summary(stats)
    lines = [i18n.isolate_numbers(line) for line in lines]
    stats["summary_ar_lines"] = lines
    stats["summary_ar"] = "\n".join(lines)
    stats["summary_en"] = english_summary(stats)
    if persist:
        db.execute(
            """INSERT INTO daily_reports (project_id, report_date, stats_json, summary_ar, summary_en, created_at)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(project_id, report_date) DO UPDATE SET
                 stats_json = excluded.stats_json,
                 summary_ar = excluded.summary_ar,
                 summary_en = excluded.summary_en,
                 created_at = excluded.created_at""",
            (project_id, on.isoformat(), json.dumps({k: v for k, v in stats.items() if k not in ("photos", "alerts")}),
             stats["summary_ar"], stats["summary_en"], datetime.now().isoformat(timespec="seconds")),
        )
    return stats
