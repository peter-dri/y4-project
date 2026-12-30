# Explainable Academic Integrity Platform

A research prototype that helps university lecturers screen student submissions for signs of AI-generated text and manipulated video. It shows screening indicators and the evidence behind them. It never decides that a student has done anything wrong: a lecturer always makes the decision.

BSc Computer Science project, Department of Computer Science, Tharaka University. The full specification is in [IMPLEMENTATION.md](IMPLEMENTATION.md) and design choices are in [docs/decisions.md](docs/decisions.md).

## Status

All nine milestones are built: project setup, accounts and permissions, assignments and uploads, tamper-evident submission records, text extraction with writing-style features, the evidence report with lecturer decisions and student responses, the tools to train and evaluate a model, course-material comparison, video screening, and tools to delete study data. **No model has been trained on real data yet**, so reports show no risk score.

## Run without Docker

You need Python 3.12 and PostgreSQL 18.

1. Create a database user and database. Run `psql -U postgres` (on Windows it is in `C:\Program Files\PostgreSQL\18\bin`), then:

   ```sql
   CREATE ROLE integrity LOGIN CREATEDB PASSWORD 'choose-a-password';
   CREATE DATABASE integrity OWNER integrity;
   ```

   `CREATEDB` lets the tests create a temporary database. Leave it out in production.

2. Create a virtual environment and install the packages.

   Windows PowerShell:

   ```powershell
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements/dev.txt
   Copy-Item .env.example .env
   ```

   Linux or macOS:

   ```sh
   python3.12 -m venv .venv
   .venv/bin/python -m pip install -r requirements/dev.txt
   cp .env.example .env
   ```

3. Edit `.env`: set `DJANGO_SECRET_KEY` and `RECORD_KEY` to two different random values, and put your database password in `DATABASE_URL`.

4. Create the tables, create the first admin account and start the site. On Linux or macOS use `.venv/bin/python`.

   ```powershell
   .venv\Scripts\python manage.py migrate
   .venv\Scripts\python manage.py createsuperuser
   .venv\Scripts\python manage.py runserver
   ```

5. In a second terminal, start the worker that screens submissions. Without it they stay at "Waiting for screening".

   ```powershell
   .venv\Scripts\python manage.py run_worker
   ```

Open <http://localhost:8000>. <http://localhost:8000/healthz/> reports whether the database is reachable.

## Try it with demo data

```powershell
.venv\Scripts\python manage.py load_demo_data
```

This creates a made-up unit with two essays, a video, a decision and a student response, and prints a password for each demo account. Everything is labelled as demo data. It works only with `DJANGO_DEBUG=true`. Use a separate database for a real study, because demo submissions stay in the record chain.

## Run with Docker

Copy `.env.example` to `.env`, set `DJANGO_SECRET_KEY`, `RECORD_KEY` and `POSTGRES_PASSWORD`, then run:

```sh
docker compose up --build
docker compose exec web python manage.py createsuperuser
```

Run the second command in another terminal once the site is up. The worker starts by itself.

## Course-material comparison

Reports can show the parts of a student's work that are closest in meaning to the unit's course materials. This is optional: without it, everything else works and added materials stay at "Waiting to be read".

1. Install the extra packages and download the model once. The packages are large, about 130 MB for PyTorch alone on Windows, and the model is about 90 MB.

   ```powershell
   .venv\Scripts\python -m pip install -r requirements/matching.txt
   .venv\Scripts\python manage.py download_matching_model
   ```

   With Docker the packages are already in the image. Download the model with `docker compose run --rm worker python manage.py download_matching_model`.

2. Restart the worker.
3. A lecturer opens a unit, chooses **Course materials** and adds PDF or DOCX files, for the whole unit or one assignment. Slides must be saved as PDF first.

Students can read matching passages in their own reports, so do not add marking guides or exam papers. Adding or removing a file updates the reports of work that has no decision yet, and lecturers must open those reports again before deciding.

After the download, the model runs on your own computer and no text is sent anywhere.

## Video screening

For a video, the report shows up to 120 still frames, with faces outlined, for the lecturer to inspect. Download the face detector once (under 1 MB). Without it, frames are shown but no faces are marked.

```powershell
.venv\Scripts\python manage.py download_face_detector
```

With Docker, put `docker compose run --rm worker python` in place of `.venv\Scripts\python`.

**Automatic scoring is off by default.** `manage.py video_scoring on` downloads a published 2018 model and scores new videos with it; `off` and `status` do what they say. Read [docs/video-model.md](docs/video-model.md) first: the model has not been evaluated here and does poorly on newer manipulated videos.

Videos may be up to 100 MB, 5 minutes and 4K. Change the first two with `MAX_VIDEO_MB` and `MAX_VIDEO_SECONDS`.

## Accounts

Only admins create accounts; there is no public registration. Sign in as an admin and open **Manage**.

1. Add the units.
2. Open **Users**, then **Import from CSV**, or add people one at a time. The first line of the file must be `name,email,id_number,role,units`, for example:

   ```csv
   name,email,id_number,role,units
   Example Student,student@example.org,EX/001,student,COSC 401;COSC 402
   Example Lecturer,lecturer@example.org,STAFF/001,lecturer,COSC 401
   ```

3. Send each person their own password link. For accounts added one at a time, or for a forgotten password, select the people under **Users** and choose **Create password links for selected users**.

Five wrong passwords block that email at that network address for 15 minutes. To unblock everyone at once, run `manage.py axes_reset`.

## Reviewing work

1. A lecturer opens an assignment and chooses **Open report** beside a submission.
2. After reading the finished report, they record **No action**, **Request discussion** or **Record concern**. The last two need notes, which the student can read.
3. The student can then open the same report and send a response. Before a decision they see only their receipt, the status and any problem reading the file.

A decision closes resubmission for that student and assignment. The lecturer can reopen it from the report. A new decision never replaces an earlier one; both stay in the history.

## Submission records

Every submission adds a record that includes the file's SHA-256 hash and the hash of the record before it. Changing or removing a file or record therefore shows up when the chain is checked. This makes the records tamper-evident: it detects changes, it does not prevent them.

```powershell
.venv\Scripts\python manage.py verify_records
.venv\Scripts\python manage.py export_latest_hash
```

`verify_records` exits with an error if it finds a problem. Admins can also run it from **Check records** on the site.

`export_latest_hash` saves the latest hash to `CHAIN_EXPORT_FILE`. Run it daily with Windows Task Scheduler or cron, and point it at storage the server administrator cannot alter. It refuses to run if the database no longer matches an earlier export.

Uploads are stored in `PRIVATE_FILES_ROOT` (default `var/files`). See [docs/backup.md](docs/backup.md) for backing up, restoring and deleting study data.

## Training and evaluating a model

Datasets, their licences and the samples still needed are listed in [docs/datasets.md](docs/datasets.md). Keep samples in `data/`, which Git ignores.

1. Write a CSV manifest beside the samples (TXT, PDF or DOCX) with these columns:

   ```
   sample_id,file,set,dataset,licence,label,edited,topic,author_id,source_sample_id,tool,prompt,generated_date
   ```

   `set` is `public` for training data, `local` for Tharaka samples, or `extra` for another test set such as non-native English essays. `label` is `human` or `ai`, and `edited` is `yes` or `no`. Never put a student's name in the manifest.

2. Split the public samples once, then train, evaluate and activate. The training command prints the model's version.

   ```powershell
   .venv\Scripts\python manage.py split_dataset data/manifest.csv
   .venv\Scripts\python manage.py train_text_model data/manifest.csv --max-fpr 0.05
   .venv\Scripts\python manage.py evaluate_text_model VERSION data/manifest.csv
   .venv\Scripts\python manage.py activate_text_model VERSION
   ```

   Try different settings with `train_text_model` only. Evaluate once, at the end: every extra use of a test set makes its results less trustworthy, and the platform records each one.

Reports are saved in `var/research`. Add `--rescore-undecided` when activating to score earlier work that has no decision yet.

For the usability study, `export_usability_results answers.csv` needs the columns `sus_1` to `sus_10`, and optionally `pu_1`, `peou_1`, `att_1`, `bi_1` and so on. Use `--tam-max 7` for a seven-point TAM scale.

## Tests and checks

```powershell
.venv\Scripts\python -m pytest -n 4
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m ruff format --check .
```

One test uses the real matching model and is skipped where it is not installed. GitHub Actions runs the same checks without that model, and builds the Docker image.

## Change a dependency

Edit the `.in` file in `requirements/`, then regenerate the pinned files:

```powershell
.venv\Scripts\python -m pip install uv
.venv\Scripts\python -m uv pip compile --universal --python-version 3.12 requirements/base.in -o requirements/base.txt
.venv\Scripts\python -m uv pip compile --universal --python-version 3.12 requirements/dev.in -c requirements/base.txt -o requirements/dev.txt
.venv\Scripts\python -m uv pip compile --universal --python-version 3.12 --index-strategy unsafe-best-match --emit-index-url requirements/matching.in -o requirements/matching.txt
```

## Known limitations

- **Not completed from the brief:** no text model has been trained and no accuracy measured, because the datasets and local samples are still being collected. Video scoring is built but off and not evaluated.
- The Docker setup and GitHub Actions have not been confirmed to work.
- Remaining security risks, and what to do before real use, are in [docs/security.md](docs/security.md).
- Course-material comparison finds similar meaning, not copied text, and its model was trained mainly on English. Its results on real course notes have not been measured. Tables, images and scanned pages in course files are not read, and a match gives a passage number, not a page number.
- The platform sends no notifications. Students and lecturers have to sign in to see new reports, decisions and responses.
- PDFs store lines, not paragraphs, so paragraphs, cover pages, headers and reference lists are found by estimate and can be wrong. Text in Word tables, text boxes and footnotes is not analysed.
- Syllable counts, and so the reading level, are estimates. The language check only measures how many common English words appear.
- On Windows the extraction process has a time limit but no memory limit.
- Someone with full database access could remove records added since the last export without being detected, or rewrite the chain if they can also alter the outside copy.
- Video screening looks at still frames only. It ignores sound and movement between frames, and may miss small, turned or badly lit faces. Each video can add about 10 MB of frames.
- The video length limit is checked during screening, not at upload. Password-protected PDFs are accepted at upload and reported when they are screened.
- File size is checked after the upload arrives. In production, also set a request size limit in the web server.
- The platform does not send email. Admins pass on password links themselves, and an admin who creates a link could use it, so every link is recorded in the audit log.
- Behind a reverse proxy, set `DJANGO_TRUST_PROXY` as described in [docs/security.md](docs/security.md), or the login limit sees one address for everyone.
- Never commit student work, dataset samples, model weights or `.env`. The `.gitignore` covers the expected locations, but check before committing.
