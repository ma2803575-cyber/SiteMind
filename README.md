# SiteMind AI

**Evidence-based construction progress monitoring.** A site engineer takes photos on a phone, uploads them, and the app turns them into a searchable record of what is actually happening on site: who and what was seen, where, and when. Progress is tracked against the plan, and every work item gets a delay-risk score with the reasons behind it.

The interface is Arabic and right-to-left, because the site engineer and the committee read Arabic. Work items keep their English plan name in brackets, and terms an engineer says in English anyway (YOLOv8n, ONNX Runtime, SQLite) stay in Latin script. All the Arabic wording lives in `sitemind/i18n.py`; nothing stored in the database is translated.

Course graduation project prototype. Runs entirely on one laptop. No paid services, no cloud accounts, no API keys.

---

## Quick start

```bash
cd SiteMindAI
./run.sh
```

That creates a virtual environment, installs the packages, and starts the app on <http://127.0.0.1:5000>. The first run seeds a demo project from `sample_photos/` and takes about 15 seconds, because the detector really runs on all twelve photos.

If you already have the dependencies installed:

```bash
python app.py
```

Other commands:

| Command | What it does |
|---|---|
| `python reset_db.py` | Wipe the database and rebuild the demo project from scratch |
| `python -m sitemind.risk` | Retrain the delay-risk model and print its held-out metrics |
| `python scripts/fetch_sample_photos.py` | Re-download the sample photos (only if you deleted them) |
| `python scripts/setup_voice.py` | Download the Whisper model once (~480 MB) so voice notes work offline |

Tested on Python 3.10 and 3.12, Linux. It should run on Windows and macOS too: the only dependencies are Flask, ONNX Runtime, NumPy, Pillow and scikit-learn.

Voice notes are an optional extra. They need `pip install -r requirements-voice.txt` (faster-whisper, about 40 MB) and then `python scripts/setup_voice.py` once for the model. `./run.sh` installs the extra for you; if that install fails the app still runs and the voice screen says the model is missing.

---

## Put it on a free public link (Render)

The repo is ready for Render's free plan: `render.yaml` (Blueprint), `Procfile`, `.python-version` (3.12.7) and `requirements.txt`.

Two ways, both free. The first is the shortest: it needs no GitHub authorization,
because the repository is public. The second reads `render.yaml` and redeploys on
every push, which needs Render connected to GitHub.

**Shortest: deploy straight from the public repo URL**

1. Sign in at <https://dashboard.render.com>. No card is needed on the free plan.
2. **New +** &rarr; **Web Service** &rarr; choose **Public Git Repository**.
3. Paste `https://github.com/ma2803575-cyber/SiteMind` and press **Connect**.
4. Leave the name (`sitemind`), the language (Python 3) and the branch (`main`) as
   they are. Render fills build command `pip install -r requirements.txt` and start
   command `gunicorn app:app`. Both are correct as filled: `gunicorn.conf.py` in the
   repo binds the port from `$PORT` and sets the workers, threads and timeout.
5. Region **Frankfurt** (closest to Egypt), instance type **Free**.
6. **Deploy Web Service**. The first build takes 3 to 6 minutes.
7. The link is on the service page, of the form `https://sitemind.onrender.com`.

A service deployed this way does not redeploy when you push: use **Manual Deploy**
on its page after a change.

**With render.yaml (redeploys on every push)**

1. **New +** &rarr; **Blueprint**, connect GitHub if asked, and give Render access to
   the `SiteMind` repo.
2. Render reads `render.yaml` and fills everything itself: name `sitemind`, region
   Frankfurt, **Free** plan, the same build and start commands, health check
   `/healthz`, and a generated secret.
3. Press **Apply**. Pushes to `main` then deploy themselves.

What the free link does and does not do:

- **Cold start.** A free service sleeps after 15 minutes without visitors and takes about a minute to wake. Open the link yourself a couple of minutes before showing it to anyone.
- **It rebuilds the demo on every boot.** The free plan has no disk, so the database is created and seeded each time the service starts: the two detection models really run over the twelve sample photos, up to a minute on 0.1 CPU. A page opened meanwhile says "Getting the demo ready" and reloads itself.
- **Photos uploaded to the hosted copy are temporary.** They are lost when the service sleeps or redeploys. A long-lived deployment needs a persistent disk or Postgres.
- **Voice notes are switched off there.** The Whisper model is ~480 MB and the free instance has 512 MB of RAM, so `render.yaml` sets `SITEMIND_VOICE=off`. The voice screen explains this and the rest of the site works normally. Voice runs in the local version.

---

## What each screen does

| Screen | URL | What it shows |
|---|---|---|
| **Dashboard** | `/` | Weighted progress against plan, the four riskiest items, the latest evidence, and open alerts. |
| **Upload** | `/upload` | Take or choose photos, pick the work item, date, location. The photo is analysed on the spot and the result is shown with boxes drawn over it. |
| **Evidence** | `/photos` | The searchable history: filter by work item, detected class, date range, or free text over locations, notes and class names. |
| **Photo record** | `/photos/<id>` | One photo, its boxes, every detection stored for it, and any alert that came from it. |
| **Voice note** | `/voice` | Record in Egyptian Arabic, get a transcript plus parsed work item, %, crew and equipment, correct them, save. |
| **Progress vs plan** | `/progress` | Per work item: weight, actual %, planned % for today, variance, evidence count. Update the reported % inline; every update keeps its history. |
| **Delay risk** | `/risk` | One card per active work item: probability, level, the factors that moved the score, and the exact model inputs. |
| **Daily report** | `/reports` | The day's photos, detection counts, alerts with thumbnails, and an Egyptian-Arabic summary line. |

The layout is mobile-first: the upload screen is the one a site engineer uses from a phone in the field.

---

## What is real and what is simulated

This is the part to be straight about in a committee demo.

**Real, running, no shortcuts:**

- **Object detection, two models.** YOLOv8n (COCO weights) finds people and vehicles; a YOLO11n PPE model finds hard hats, hi-vis vests and the two violations (bare head, no vest). Both run through ONNX Runtime on CPU, about 0.4-0.5 s per photo for the pair. Letterboxing, class-aware NMS and coordinate mapping back to the original image are implemented in `sitemind/detector.py`. Every box you see on screen came out of that model.
- **Storage.** SQLite. Every photo, detection, alert, progress update, risk score and daily report is a row. The evidence search queries those tables, not an in-memory list.
- **Progress maths.** Planned % is computed from each work item's dates and its weight in the contract; the project figure is the weighted sum.
- **The delay-risk model.** A real `HistGradientBoostingClassifier`, trained here, evaluated on a held-out split, saved to `models/risk_model.joblib`, and loaded to score work items. Fixed seed, so the numbers reproduce.
- **Voice notes.** faster-whisper (`small`, int8, CPU) transcribes Egyptian Arabic on this machine; a rule-based parser turns the transcript into a work item, a percentage, a crew count and an equipment count. Measured on a 16-second clip on one CPU core: 6 seconds to transcribe, and the four fields parsed correctly. No API key, no network at runtime.
- **The alert rules.** They read the stored evidence: variance against plan, crew counts week over week, equipment with no workers around it, gaps in photo coverage, and the model's own high-risk calls.

**Simulated or demo data:**

- **The delay model's training labels.** No contractor's history of finished projects was available, so `sitemind/risk.py` generates 4,000 simulated work items: a hidden productivity rate, crew and equipment activity, interruptions, and the remaining work against the days left. A simulated item is labelled delayed when its projected finish runs more than three days past plan. The model then has to recover that relationship from the observable features. **It has never seen a real project.** Held-out performance: AUC ≈ 0.89, accuracy ≈ 0.80.
- **The demo project.** "Minya Ring Road - Package 2" is invented: its work items, dates, weights and reported percentages stand in for what a site engineer would enter. The photos are public Wikimedia Commons files (licences in `sample_photos/ATTRIBUTION.md`), not photos of that site.
- **The daily report's numbers** are computed from the stored detections; only the Arabic sentence templates are hand-written.

**Not built (and the README should say so):**

- **Speech to structured report.** The original deck mentioned a spoken Egyptian-Arabic daily report. This build has the written Arabic summary; voice input is future work.
- **Multi-user login.** Single project, no authentication. It is a prototype, not a deployed system.
- **A PPE model trained on this project's own sites.** The shipped one is a public Apache-2.0 model (details below), not something fine-tuned here.
- **Planned-vs-actual from photos alone.** Actual % is entered by the engineer. The photos are the evidence behind it, not an automatic measurement of cubic metres placed.

---

## How the pieces fit

```
app.py                     Flask routes, one per screen
sitemind/
  db.py                    SQLite schema, connections, planned-progress maths
  detector.py              YOLOv8 ONNX inference, NMS, class map, categories
  photos.py                store an upload, make a thumbnail, save detections
  analytics.py             per-item statistics, alert rules, risk scoring
  risk.py                  simulation, training, scoring, factor attribution
  report.py                daily stats and the Arabic/English summary
  voice.py                 Whisper transcription and rule-based parsing
  seed.py                  the demo project and its two weeks of evidence
  templates/, static/      Jinja screens and CSS
models/
  yolov8n.onnx             site model, YOLOv8n on COCO (12.8 MB)
  safety_gear.onnx         PPE model, YOLO11n (10.2 MB) - hats, vests, and the gaps
  risk_model.joblib        trained delay model, created on first run
sample_photos/             twelve public site photos + attribution
instance/                  database, uploads, thumbnails (created at runtime)
```

### Database

`projects`, `work_items`, `progress_updates`, `photos`, `detections`, `alerts`, `risk_scores`, `daily_reports`. A detection row carries the photo id, class, category, confidence and the box in pixels, so the box can be redrawn at any size and the record survives without the model.

### Alert rules (`sitemind/analytics.py`)

| Rule | Severity | Fires when |
|---|---|---|
| `behind_plan` | high | Actual progress is 10+ points behind the plan for that date |
| `workforce_drop` | medium | Workers per photo fell more than 40% week over week |
| `idle_equipment` | medium | A photo shows equipment with no workers around it |
| `evidence_gap` | low | An active item has no photo for 5+ days |
| `no_ppe` | high / medium | A photo shows a bare head or a worker without a hi-vis vest (high at 5+ gaps a week) |
| `risk_high` | high | The delay model puts the item above 65% |

An alert stays open until someone acknowledges it; it is not re-raised every day. Every alert keeps the photo (and where relevant the detection) that triggered it, which is what makes it checkable rather than a claim.

### The risk model, in one paragraph

Features per work item: progress variance, crew seen vs planned crew, crew trend week over week, equipment detections per photo, days since the last photo, open alerts, days left to the planned finish, share of the schedule elapsed, and the share of work still to do. Items that are finished or not yet started are not scored: a finished item cannot be late and an item with no evidence has nothing to judge. The "factors" under each score are one-at-a-time ablations: the score is recomputed with that input set back to the training baseline, and the shift in log-odds is reported. It is not SHAP and it is not a causal claim; it says which inputs the model leaned on, which is what an engineer checks first.

To retrain on real data, keep the `FEATURES` list in `risk.py`, build an `(X, y)` pair from finished work items where `y` is "finished after its planned end", and call the same `HistGradientBoostingClassifier`. Nothing else in the app changes.

---

## A three-minute demo script

1. **Dashboard.** "This is the site as the system sees it: 36% complete against 38% planned, twelve photos this week, four open alerts."
2. **Upload.** Take a photo, pick the work item, press *Analyse*. "Eight workers and two trucks, found on this machine, in about a third of a second. Each detection is now a row in the database with this photo's time and location."
3. **Evidence.** Search for `truck`. "The record is queryable: by place, by class, by date."
4. **Progress.** "Planned % comes from the schedule and the contract weights; actual % is the engineer's report, and the photos are the evidence behind it."
5. **Delay risk.** "Sub-base is 95% likely to overrun, and it tells you why: 10 points behind, 88% of the planned crew, three open alerts."
6. **Voice note.** Record a sentence in Arabic, press Transcribe, and show the transcript beside the parsed work item, percentage and crew. "It heard thirty percent and eight workers; if it had misheard, I fix it here before saving."
7. **Daily report.** Read the Arabic line, and the voice note with its transcript. "This is what goes to the site manager at the end of the day."

Questions you should expect, and the honest answers:

- *"Is the detection model trained by you?"* No. Two pretrained models run locally: YOLOv8n on COCO for people and vehicles, and a public YOLO11n PPE model for hard hats and vests. Neither was fine-tuned here. Training on your own site photos (helmet colours, formwork, rebar) is the next step, and the app has the slot for it: drop an ONNX file in `models/` and edit the class map.
- *"Is the risk model trained on real data?"* No, on simulated data with a fixed seed, because we had no contractor history. The pipeline is the real deliverable; the labels are the placeholder.
- *"Does the voice part use ChatGPT or a cloud service?"* No. Whisper `small` runs locally through faster-whisper, and the parsing is plain rules. The model is downloaded once at setup.
- *"What happens with no internet?"* Everything still works. Nothing here calls an external service.
- *"Could this scale to many sites?"* The schema already separates projects, and the detector is the only heavy part; it would move to a worker process or a GPU server.

---

## Limits worth knowing

- Detection quality depends on the photo: distant workers in a wide shot are missed, and the model counts people in frame, not the whole gang. Crew counts are a signal, not a headcount.
- The PPE model runs at a 0.30 confidence threshold, which trades a few false positives (a cap read as a hard hat, a dark jacket read as a vest) for catching the gaps. On the sample photos it finds 11 pieces of gear and 4 gaps on a paving crew shot, and nothing at all on a crew with no helmets. Treat a single gap as a prompt to look at the photo, not as a disciplinary finding.
- COCO has no construction equipment class beyond trucks, buses and cars, so an excavator may be missed or read as a truck.
- Egyptian-dialect transcription is good on clear speech and rough on the rest: on the test clip Whisper wrote "النهاردت" for "النهاردة" and "الشغلي" for "الشغل", and it hears "تلاتين" (thirty) and "تلتين" (two thirds) the same way. Numbers are the first thing to check, which is why they sit in editable fields next to the transcript.
- The parser is rule-based: Arabic keyword lists per work item, number words up to 100, and "X عمال" / "X معدات" patterns. A sentence with no keyword leaves the work item empty rather than guessing.
- The planned-progress curve is a straight line between start and end dates. Real contracts use S-curves; the model reads whatever the schedule produces.
- SQLite and a single Flask process are right for a prototype and for a demo, not for a live multi-site deployment.

---

## Credits

Sample photos: Wikimedia Commons, CC BY / CC BY-SA / public domain, individual files and authors listed in `sample_photos/ATTRIBUTION.md`.

Detection weights:
- `models/yolov8n.onnx` - Ultralytics YOLOv8n, pretrained on COCO, AGPL-3.0.
- `models/safety_gear.onnx` - exported from `wesjos/Yolo-hard-hat-safety-vest` on Hugging Face (YOLO11n, classes `hat`, `nohat`, `novest`, `person`, `vest`, mAP@50 0.708), Apache-2.0. Exported to ONNX with Ultralytics 8.4 at 640 px.

Speech: OpenAI Whisper `small` weights, run through faster-whisper (MIT), int8 on CPU.

Everything else was written for this project.
