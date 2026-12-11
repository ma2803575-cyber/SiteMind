"""
SiteMind AI - Flask app.

Screens
  /                 dashboard: progress, risk, latest evidence, open alerts
  /upload           upload site photos from a phone, run detection
  /photos           searchable evidence history
  /photos/<id>      one photo with its detections
  /progress         planned vs actual per work item
  /risk             delay risk per work item with the factors behind it
  /reports          daily site report (Arabic summary + evidence)
"""

from __future__ import annotations

import os
import shutil
import threading
import time
import uuid
from datetime import datetime, timedelta

# The engineer reading this site works in Egypt, so the app's "today" is Cairo
# time. Render runs its servers on UTC, which put the dashboard header and the
# daily report a day behind between midnight and 2 AM Cairo. Set before anything
# reads the clock.
os.environ["TZ"] = os.environ.get("SITEMIND_TZ", "Africa/Cairo")
if hasattr(time, "tzset"):
    time.tzset()

from flask import (Flask, abort, flash, redirect, render_template, request,
                   send_from_directory, url_for)

from sitemind import analytics, db, i18n, photos, report, risk, voice
from sitemind.detector import Detector

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__, template_folder="sitemind/templates", static_folder="sitemind/static")
app.config["SECRET_KEY"] = os.environ.get("SITEMIND_SECRET", "sitemind-demo-secret")
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024  # 64 MB per upload request

# The interface is Arabic; these turn stored English names, dates and alert
# sentences into the Arabic the engineer reads. Nothing stored changes.
app.jinja_env.filters.update({
    "item_ar": i18n.item_ar,
    "class_ar": i18n.class_ar,
    "classname_ar": i18n.classname_ar,
    "category_ar": i18n.category_ar,
    "level_ar": i18n.level_ar,
    "status_ar": i18n.status_ar,
    "feature_ar": i18n.feature_ar,
    "note_ar": i18n.note_ar,
    "place_ar": i18n.place_ar,
    "project_ar": i18n.project_ar,
    "location_ar": i18n.location_ar,
    "progress_note_ar": i18n.progress_note_ar,
    # "37.6%" reads as "%37.6" between Arabic words unless the run is isolated
    "pct": lambda value: i18n.isolate_numbers(f"{value}%"),
})
app.jinja_env.globals["alert_ar"] = i18n.alert_ar
app.jinja_env.globals["explain_ar"] = lambda feature, value: i18n.isolate_numbers(
    risk.explain_ar(feature, value))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def current_project():
    row = db.query_one("SELECT * FROM projects ORDER BY id LIMIT 1")
    if not row:
        abort(500, "مفيش مشروع في قاعدة البيانات. شغّل: python reset_db.py")
    return row


def all_work_items(project_id: int):
    return db.query("SELECT * FROM work_items WHERE project_id = ? ORDER BY planned_start, id", (project_id,))


@app.context_processor
def inject_globals():
    project = db.query_one("SELECT * FROM projects ORDER BY id LIMIT 1")
    open_alerts = db.query_one("SELECT COUNT(*) AS c FROM alerts WHERE acknowledged = 0")
    project_day = None
    if project and project["start_date"]:
        start = datetime.strptime(project["start_date"], "%Y-%m-%d").date()
        project_day = (db.today() - start).days + 1
    return {
        "project": project,
        "project_day": project_day,
        "open_alert_count": open_alerts["c"] if open_alerts else 0,
        "today": db.today(),
        "now": datetime.now(),
    }


@app.template_filter("datefmt")
def datefmt(value, fmt="%d %b %Y"):
    if not value:
        return ""
    try:
        return i18n.arabize(datetime.strptime(str(value)[:10], "%Y-%m-%d").strftime(fmt))
    except ValueError:
        return str(value)


@app.template_filter("dtfmt")
def dtfmt(value, fmt="%d %b, %H:%M"):
    if not value:
        return ""
    try:
        return i18n.arabize(datetime.fromisoformat(str(value)).strftime(fmt))
    except ValueError:
        return str(value)


@app.template_filter("signed")
def signed(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return value
    # a bare "-1.8" between Arabic words renders as "1.8-" without the isolate
    return i18n.isolate_numbers(f"+{v:.1f}" if v > 0 else f"{v:.1f}")


# ---------------------------------------------------------------------------
# Static file serving for uploaded evidence
# ---------------------------------------------------------------------------

@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(db.UPLOAD_DIR, filename)


@app.route("/thumbs/<path:filename>")
def thumb_file(filename):
    return send_from_directory(db.THUMB_DIR, filename)


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@app.route("/")
def dashboard():
    project = current_project()
    pid = project["id"]
    today = db.today()
    overview = db.project_overview(pid, today)
    risks = [r for r in analytics.project_risks(pid, today, persist=False) if r["probability"] is not None]
    risks.sort(key=lambda r: r["probability"], reverse=True)

    latest = db.query(
        """SELECT p.*, w.name AS work_item_name FROM photos p
           LEFT JOIN work_items w ON w.id = p.work_item_id
           WHERE p.project_id = ? ORDER BY p.captured_at DESC, p.id DESC LIMIT 6""",
        (pid,),
    )
    alerts = db.query(
        """SELECT a.*, w.name AS work_item_name, p.thumb_filename
           FROM alerts a
           LEFT JOIN work_items w ON w.id = a.work_item_id
           LEFT JOIN photos p ON p.id = a.photo_id
           WHERE a.project_id = ? AND a.acknowledged = 0
           ORDER BY CASE a.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, a.created_at DESC
           LIMIT 5""",
        (pid,),
    )
    week = db.query_one(
        """SELECT COUNT(*) AS photos, SUM(n_personnel) AS personnel, SUM(n_equipment) AS equipment,
                  SUM(n_safety_gear) AS safety_gear, SUM(n_safety_risk) AS safety_risk,
                  SUM(n_detections) AS detections
           FROM photos WHERE project_id = ? AND date(captured_at) >= ?""",
        (pid, (today - timedelta(days=6)).isoformat()),
    )
    last_report = db.query_one(
        "SELECT * FROM daily_reports WHERE project_id = ? ORDER BY report_date DESC LIMIT 1", (pid,)
    )

    progress_rows = []
    for it in overview["items"]:
        planned = db.planned_pct(it["planned_start"], it["planned_end"], today)
        progress_rows.append({
            "id": it["id"], "name": it["name"], "weight": it["weight"],
            "actual": it["actual_pct"], "planned": planned,
            "variance": round(it["actual_pct"] - planned, 1),
        })

    return render_template(
        "dashboard.html",
        overview=overview,
        progress_rows=progress_rows,
        risks=risks[:4],
        latest=latest,
        alerts=alerts,
        week=week,
        last_report=last_report,
        active_page="dashboard",
    )


# ---------------------------------------------------------------------------
# Upload + detection
# ---------------------------------------------------------------------------

@app.route("/upload", methods=["GET", "POST"])
def upload():
    project = current_project()
    items = all_work_items(project["id"])

    if request.method == "POST":
        files = [f for f in request.files.getlist("photos") if f and f.filename]
        if not files:
            flash("اختار صورة واحدة على الأقل.", "error")
            return redirect(url_for("upload"))

        work_item_id = request.form.get("work_item_id") or None
        work_item_id = int(work_item_id) if work_item_id else None
        captured = request.form.get("captured_at") or None
        if captured:
            captured = captured.replace("T", " ") + ":00" if len(captured) <= 16 else captured
            captured = captured.replace(" ", "T")
        location = (request.form.get("location_label") or "").strip() or None
        note = (request.form.get("note") or "").strip() or None
        try:
            gps_lat = float(request.form.get("gps_lat")) if request.form.get("gps_lat") else None
            gps_lon = float(request.form.get("gps_lon")) if request.form.get("gps_lon") else None
        except ValueError:
            gps_lat = gps_lon = None

        from PIL import Image

        detector = Detector.get()
        ids = []
        for f in files:
            try:
                with Image.open(f.stream) as im:
                    pid = photos.process_image(
                        im, project_id=project["id"], work_item_id=work_item_id,
                        captured_at=captured, location_label=location,
                        gps_lat=gps_lat, gps_lon=gps_lon,
                        original_name=f.filename, note=note, detector=detector,
                    )
                    ids.append(pid)
            except Exception as exc:  # a broken image should not kill the batch
                flash(f"مش عارف نعالج {f.filename} ({exc}).", "error")

        if ids:
            analytics.evaluate_alerts(project["id"])
            report.build(project["id"])
            flash(f"اتحللت {len(ids)} صورة، والكشوف اتخزنت وبقت قابلة للبحث.", "ok")
        return redirect(url_for("upload", done=",".join(str(i) for i in ids)))

    done_ids = request.args.get("done", "")
    results = []
    for pid in [x for x in done_ids.split(",") if x.strip().isdigit()]:
        row = db.query_one(
            """SELECT p.*, w.name AS work_item_name FROM photos p
               LEFT JOIN work_items w ON w.id = p.work_item_id WHERE p.id = ?""",
            (int(pid),),
        )
        if row:
            results.append({"photo": row, "boxes": photos.boxes_for_photo(row)})

    return render_template("upload.html", items=items, results=results, active_page="upload")


# ---------------------------------------------------------------------------
# Evidence history
# ---------------------------------------------------------------------------

@app.route("/photos")
def photo_list():
    project = current_project()
    q = (request.args.get("q") or "").strip()
    item = request.args.get("work_item") or ""
    category = request.args.get("category") or ""
    date_from = request.args.get("from") or ""
    date_to = request.args.get("to") or ""
    min_conf = request.args.get("min_conf") or ""

    sql = """SELECT p.*, w.name AS work_item_name FROM photos p
             LEFT JOIN work_items w ON w.id = p.work_item_id
             WHERE p.project_id = ?"""
    params: list = [project["id"]]

    if item:
        sql += " AND p.work_item_id = ?"
        params.append(int(item))
    if date_from:
        sql += " AND date(p.captured_at) >= ?"
        params.append(date_from)
    if date_to:
        sql += " AND date(p.captured_at) <= ?"
        params.append(date_to)
    if q:
        sql += """ AND (p.location_label LIKE ? OR p.note LIKE ? OR p.original_name LIKE ? OR EXISTS (
                       SELECT 1 FROM detections d WHERE d.photo_id = p.id AND d.class_name LIKE ?))"""
        params += [f"%{q}%"] * 4
    if category:
        sql += """ AND EXISTS (SELECT 1 FROM detections d
                               WHERE d.photo_id = p.id AND d.category = ?"""
        params.append(category)
        if min_conf:
            sql += " AND d.confidence >= ?"
            params.append(float(min_conf))
        sql += ")"
    elif min_conf:
        sql += """ AND EXISTS (SELECT 1 FROM detections d
                               WHERE d.photo_id = p.id AND d.confidence >= ?)"""
        params.append(float(min_conf))

    sql += " ORDER BY p.captured_at DESC, p.id DESC LIMIT 120"
    rows = db.query(sql, tuple(params))

    return render_template(
        "photos.html", photos=rows, items=all_work_items(project["id"]),
        filters={"q": q, "work_item": item, "category": category,
                 "from": date_from, "to": date_to, "min_conf": min_conf},
        active_page="photos",
    )


@app.route("/photos/<int:photo_id>")
def photo_detail(photo_id):
    row = db.query_one(
        """SELECT p.*, w.name AS work_item_name FROM photos p
           LEFT JOIN work_items w ON w.id = p.work_item_id WHERE p.id = ?""",
        (photo_id,),
    )
    if not row:
        abort(404)
    boxes = photos.boxes_for_photo(row)
    counts = {}
    for b in boxes:
        counts[b["category"]] = counts.get(b["category"], 0) + 1
    alerts = db.query(
        """SELECT a.*, w.name AS work_item_name FROM alerts a
           LEFT JOIN work_items w ON w.id = a.work_item_id
           WHERE a.photo_id = ? ORDER BY a.created_at DESC""",
        (photo_id,),
    )
    return render_template("photo.html", photo=row, boxes=boxes, counts=counts,
                           alerts=alerts, active_page="photos")


# ---------------------------------------------------------------------------
# Progress vs plan
# ---------------------------------------------------------------------------

@app.route("/progress")
def progress():
    project = current_project()
    today = db.today()
    overview = db.project_overview(project["id"], today)
    items = []
    for it in overview["items"]:
        planned = db.planned_pct(it["planned_start"], it["planned_end"], today)
        updates = db.query(
            "SELECT * FROM progress_updates WHERE work_item_id = ? ORDER BY created_at",
            (it["id"],),
        )
        evidence = analytics.photo_stats_for_item(it["id"], today, 30)
        items.append({
            "item": it,
            "planned": planned,
            "actual": it["actual_pct"],
            "variance": round(it["actual_pct"] - planned, 1),
            "updates": updates,
            "evidence": evidence,
        })
    return render_template("progress.html", overview=overview, items=items,
                           active_page="progress")


@app.route("/progress/<int:work_item_id>", methods=["POST"])
def update_progress(work_item_id):
    item = db.query_one("SELECT * FROM work_items WHERE id = ?", (work_item_id,))
    if not item:
        abort(404)
    try:
        pct = float(request.form.get("pct", ""))
    except ValueError:
        flash("نسبة التنفيذ لازم رقم من 0 لـ 100.", "error")
        return redirect(url_for("progress"))
    pct = max(0.0, min(100.0, pct))
    note = (request.form.get("note") or "").strip() or "site update"
    db.execute(
        "UPDATE work_items SET actual_pct = ?, updated_at = ? WHERE id = ?",
        (pct, datetime.now().strftime("%Y-%m-%dT%H:%M:%S"), work_item_id),
    )
    db.execute(
        "INSERT INTO progress_updates (work_item_id, pct, note, created_at) VALUES (?,?,?,?)",
        (work_item_id, pct, note, datetime.now().strftime("%Y-%m-%dT%H:%M:%S")),
    )
    analytics.evaluate_alerts(item["project_id"])
    report.build(item["project_id"])
    flash(f"{i18n.item_ar(item['name'], item['category'])} اتحدث لـ {pct:.0f}%.", "ok")
    return redirect(url_for("progress"))


# ---------------------------------------------------------------------------
# Risk
# ---------------------------------------------------------------------------

@app.route("/risk")
def risk_view():
    project = current_project()
    today = db.today()
    all_risks = analytics.project_risks(project["id"], today, persist=False)
    risks = sorted([r for r in all_risks if r["probability"] is not None],
                   key=lambda r: r["probability"], reverse=True)
    unscored = [r for r in all_risks if r["probability"] is None]
    bundle = risk.load()
    return render_template("risk.html", risks=risks, unscored=unscored, metrics=bundle["metrics"],
                           model_version=bundle["model_version"],
                           trained_at=bundle["trained_at"], active_page="risk")


@app.route("/risk/recompute", methods=["POST"])
def recompute_risk():
    project = current_project()
    analytics.evaluate_alerts(project["id"])
    report.build(project["id"])
    flash("تم إعادة حساب المخاطر من آخر الأدلة وتحديث التنبيهات.", "ok")
    return redirect(url_for("risk_view"))


# ---------------------------------------------------------------------------
# Daily report
# ---------------------------------------------------------------------------

@app.route("/reports")
def reports():
    project = current_project()
    day = request.args.get("date") or db.today().isoformat()
    try:
        on = datetime.strptime(day, "%Y-%m-%d").date()
    except ValueError:
        on = db.today()
    stats = report.build(project["id"], on, persist=True)

    history = db.query(
        "SELECT report_date FROM daily_reports WHERE project_id = ? ORDER BY report_date DESC LIMIT 14",
        (project["id"],),
    )
    prev_day = (on - timedelta(days=1)).isoformat()
    next_day = (on + timedelta(days=1)).isoformat()
    return render_template("report.html", stats=stats, on=on, history=history,
                           prev_day=prev_day, next_day=next_day, active_page="reports")


# ---------------------------------------------------------------------------
# Voice notes: Egyptian Arabic in, structured fields out
# ---------------------------------------------------------------------------

@app.route("/voice", methods=["GET", "POST"])
def voice_note():
    project = current_project()
    items = all_work_items(project["id"])
    draft = None
    error = None

    if request.method == "POST":
        f = request.files.get("audio")
        if not f or not f.filename:
            error = "سجّل ملاحظة صوتية أو اختار ملف الأول."
        else:
            ext = os.path.splitext(f.filename)[1].lower() or ".webm"
            if ext not in (".webm", ".wav", ".mp3", ".m4a", ".ogg", ".oga", ".opus", ".mp4"):
                ext = ".webm"
            stem = f"v{datetime.now().strftime('%Y%m%d%H%M%S')}{uuid.uuid4().hex[:6]}"
            audio_path = os.path.join(db.VOICE_DIR, stem + ext)
            f.save(audio_path)
            try:
                tr = voice.transcribe(audio_path)
                parsed = voice.parse(tr["text"], items)
                draft = {
                    "audio_filename": os.path.basename(audio_path),
                    **tr,
                    **parsed,
                    "report_date": request.form.get("report_date") or db.today().isoformat(),
                }
            except voice.VoiceUnavailable as exc:
                error = str(exc)
            except Exception as exc:  # bad audio, missing decoder, ...
                error = f"مش عارف نفرّغ التسجيل ده: {exc}"

    notes = db.query(
        """SELECT v.*, w.name AS work_item_name FROM voice_notes v
           LEFT JOIN work_items w ON w.id = v.work_item_id
           WHERE v.project_id = ? ORDER BY v.created_at DESC LIMIT 12""",
        (project["id"],),
    )
    voice_ok, voice_reason = voice.availability()
    return render_template("voice.html", items=items, draft=draft, error=error,
                           notes=notes, voice_ok=voice_ok, voice_reason=voice_reason,
                           active_page="voice")


@app.route("/voice/save", methods=["POST"])
def voice_save():
    project = current_project()
    transcript = (request.form.get("transcript") or "").strip()
    if not transcript:
        flash("مفيش حاجة تتحفظ.", "error")
        return redirect(url_for("voice_note"))

    work_item_id = request.form.get("work_item_id") or None
    work_item_id = int(work_item_id) if work_item_id else None
    pct = request.form.get("progress_pct") or None
    crew = request.form.get("crew") or None
    equip = request.form.get("equipment") or None
    report_date = request.form.get("report_date") or db.today().isoformat()
    now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

    db.execute(
        """INSERT INTO voice_notes (project_id, work_item_id, audio_filename, transcript, parsed_json,
                                    progress_pct, crew, equipment, note, model, duration, report_date, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (project["id"], work_item_id, request.form.get("audio_filename") or None, transcript,
         request.form.get("parsed_json") or None,
         float(pct) if pct else None, int(crew) if crew else None, int(equip) if equip else None,
         (request.form.get("note") or "").strip() or None,
         request.form.get("model") or None,
         float(request.form.get("duration")) if request.form.get("duration") else None,
         report_date, now),
    )

    if work_item_id and pct:
        db.execute("UPDATE work_items SET actual_pct = ?, updated_at = ? WHERE id = ?",
                   (max(0.0, min(100.0, float(pct))), now, work_item_id))
        db.execute("INSERT INTO progress_updates (work_item_id, pct, note, created_at) VALUES (?,?,?,?)",
                   (work_item_id, float(pct), "from voice note", now))

    analytics.evaluate_alerts(project["id"])
    report.build(project["id"], datetime.strptime(report_date, "%Y-%m-%d").date())
    flash("الملاحظة الصوتية اتسجلت في التقرير اليومي.", "ok")
    return redirect(url_for("reports", date=report_date))


@app.route("/alerts/<int:alert_id>/ack", methods=["POST"])
def ack_alert(alert_id):
    db.execute("UPDATE alerts SET acknowledged = 1 WHERE id = ?", (alert_id,))
    flash("تم تأكيد التنبيه.", "ok")
    return redirect(request.referrer or url_for("dashboard"))


@app.route("/healthz")
def healthz():
    return {"status": "ok", "photos": db.query_one("SELECT COUNT(*) AS c FROM photos")["c"]}


# ---------------------------------------------------------------------------
# Startup: schema + demo seed
# ---------------------------------------------------------------------------
# A hosted instance starts with an empty filesystem, so the database has to be
# created and seeded on every boot. Seeding runs the real detector over the
# sample photos: a few seconds on a laptop, but up to a minute on a free
# instance. So it runs in a background thread - the server binds its port
# straight away - and any page opened while it works shows a short "getting the
# demo ready" screen instead of an error.

_seed = {"started": False, "done": False, "error": None, "seconds": None}
_seed_lock = threading.Lock()


def _run_seed() -> None:
    started = time.time()
    try:
        from sitemind.seed import seed
        seed()
        _seed["done"] = True
    except Exception as exc:  # a seeding bug must not take the whole app down
        _seed["error"] = str(exc)
        app.logger.exception("Seeding the demo data failed")
    finally:
        _seed["seconds"] = round(time.time() - started, 1)


PRESEED_DIR = os.path.join(BASE_DIR, "seed_instance")


def _restore_preseeded() -> bool:
    """Copy the demo data shipped with the repo instead of re-running the detector.

    A hosted instance starts with an empty disk, and running the two detection
    models on a free server takes minutes, so the seeded database, uploads and
    thumbnails are committed under seed_instance/ and copied into place on boot.
    """
    src_db = os.path.join(PRESEED_DIR, "sitemind.db")
    if not os.path.exists(src_db):
        return False
    try:
        os.makedirs(db.INSTANCE_DIR, exist_ok=True)
        shutil.copy2(src_db, db.DB_PATH)
        for name, target in (("uploads", db.UPLOAD_DIR), ("thumbs", db.THUMB_DIR)):
            src = os.path.join(PRESEED_DIR, name)
            if os.path.isdir(src):
                shutil.copytree(src, target, dirs_exist_ok=True)
        return True
    except Exception:
        app.logger.exception("Restoring the pre-seeded demo data failed")
        return False


def start_up(background: bool = True) -> None:
    db.init_db()
    row = db.query_one("SELECT COUNT(*) AS c FROM projects")
    if row and row["c"]:
        _seed["done"] = True
        return
    if _restore_preseeded():
        _seed["done"] = True
        return
    if not background:
        _run_seed()
        return
    with _seed_lock:
        if _seed["started"] or _seed["done"]:
            return
        _seed["started"] = True
    threading.Thread(target=_run_seed, name="sitemind-seed", daemon=True).start()


@app.before_request
def _serve_while_seeding():
    """Say what is happening instead of failing while the demo data is built."""
    if _seed["done"] or request.endpoint in ("healthz", "static"):
        return None
    return render_template("setup.html", seed=_seed), 503


start_up(background=os.environ.get("SITEMIND_SEED_BACKGROUND", "1") != "0")


if __name__ == "__main__":
    while not (_seed["done"] or _seed["error"]):
        time.sleep(0.2)
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=os.environ.get("SITEMIND_DEBUG") == "1")
