# Explainable Academic Integrity Platform: Implementation Brief

## 1. Your task

Build a working web platform that helps university lecturers screen student submissions for signs of AI-generated text and manipulated video. It is a BSc Computer Science research prototype for the Department of Computer Science, Tharaka University.

Build it in the order given in section 13. After each milestone, run the tests, fix failures and commit before moving on. If a requirement here is impossible or contradictory, stop and ask instead of quietly changing it.

### Rules that must never be broken

1. **Evidence, not verdicts.** The system never states that a student cheated or that work "is AI-generated". Use "screening indicator", "flagged for review" and "risk score".
2. **A human decides.** No concern is ever recorded automatically. Only a lecturer can record one, and only after opening the evidence report.
3. **Everything is explained.** Never show a risk score without the features, typical ranges and contributions behind it.
4. **No invented results.** Never hard-code, simulate or make up accuracy figures, model weights or scores. If no trained model exists, say so in the interface.
5. **Student work stays local.** Never send submissions to an external API. All models run on the server.
6. **Students see only their own work.** Lecturers see only submissions in units assigned to them.

## 2. Technology

| Area | Choice |
|---|---|
| Language | Python 3.12 |
| Web framework | Django, current LTS release |
| Database | PostgreSQL |
| Front end | Django templates, HTMX where useful, simple responsive CSS |
| Text extraction | `pypdf` for PDF, `python-docx` for DOCX |
| Text model | scikit-learn logistic regression |
| Course matching | `sentence-transformers`, default `all-MiniLM-L6-v2` |
| Video | OpenCV for frames and face detection; pre-trained MesoNet-type model if available |
| Background work | Database-backed job table and a `run_worker` management command |
| Tests | pytest and pytest-django |
| Local setup | Docker Compose, with non-Docker steps in the README |

Do not add a JavaScript framework, message broker or microservices. Pin dependencies. Load settings and secrets from environment variables, and provide `.env.example`.

## 3. Roles

| Role | Can do |
|---|---|
| Student | Submit work, view own submissions, view own evidence reports after the lecturer's decision, respond to a report |
| Lecturer | Manage assignments and course materials in assigned units, view reports, record review decisions |
| Admin | Manage users, units, enrolments and lecturer assignments; run record verification; view the audit log |

Admins create accounts or import them by CSV. There is no public registration. Admins do not get access to submission content by default.

## 4. Data model

Adjust field details where needed, but keep these entities and relationships.

- **User**: name, email, registration or staff number, role
- **Unit**: code, title, lecturers, enrolled students
- **Assignment**: unit, title, instructions, due date, accepted types (text, video)
- **CourseMaterial**: unit, optional assignment, file, extracted text, uploader
- **CourseChunk**: material, position, text, embedding, embedding model name
- **Submission**: assignment, student, file, original filename, type, size, version, submitted time, status
- **SubmissionRecord**: chained integrity record (section 8)
- **ScreeningJob**: submission, status, attempts, error, start and finish times
- **TextResult**: extracted text, word count, feature values, risk score (nullable), contributions, model version (nullable)
- **CourseMatch**: text result, submission passage, course chunk, similarity
- **VideoResult**: mode, frames sampled, faces found, frames flagged (nullable), model version (nullable)
- **VideoFrame**: video result, timestamp, image, face box, score (nullable)
- **ModelVersion**: type, version, trained date, configuration, metrics, artifact hash, active flag
- **Review**: submission, lecturer, decision, notes, time
- **StudentResponse**: submission, text, time
- **AuditEvent**: actor, action, object, time

Resubmissions create a new version. Never overwrite an earlier submission.

## 5. Main workflow

1. A student uploads a PDF, DOCX or short video.
2. The system validates it, stores it, calculates its SHA-256 hash and adds a chained record. The student gets a receipt showing the time and hash.
3. A background job screens the file. The page shows queued, processing, complete or failed.
4. The lecturer opens the evidence report.
5. The lecturer chooses one decision: **No action**, **Request discussion** or **Record concern**. Notes are required for the last two.
6. Once a decision is recorded, the student can view their own report and decision, and add a response.

Before a decision, students see only their receipt, the processing status and any file-reading error, never scores, features or matches. Enforce this on the server for the report, frames and every related endpoint. Close resubmission once a decision is recorded, unless the lecturer reopens it, so students cannot edit their work against the score.

Reject any decision by a lecturer who has not opened the evidence report for that submission version. Check this on the server.

Store each decision as a new row so its history is kept. Show pending submissions neutrally: do not rank students by risk score by default.

## 6. Text screening

### 6.1 Extraction

Extract text from PDF and DOCX. Where practical, exclude the cover page and reference list from feature calculation. Handle these cases clearly:

- Scanned PDF with no text: "No readable text found". Do not score it.
- Fewer than 200 words (configurable): show features with a warning, but no risk score.
- Apparently not English: show a warning, but no risk score.
- Encrypted or corrupt file: fail with a useful message.

### 6.2 Features

| Feature | Definition |
|---|---|
| Sentence-length variation | Standard deviation of words per sentence, divided by the mean |
| Vocabulary variety | MTLD, averaged over forward and backward passes, threshold 0.72 |
| Reading level | Flesch-Kincaid grade level |
| Punctuation patterns | Commas, semicolons, colons, dashes and question marks, each per 100 words |

Keep feature extraction in pure functions with no Django dependency. Make it easy to add a feature later. Handle zero sentences and division by zero.

### 6.3 Risk score

- Standardise features, then use regularised logistic regression.
- Display the score from 0 to 100 with the note: "This is not the probability that the student used AI."
- A feature's contribution is its coefficient multiplied by its standardised value. Show direction and size.
- The typical range is the 5th to 95th percentile of the **human-written development samples**. These come from public datasets, so say in the report that the range may not reflect Tharaka students.
- Save the scaler, coefficients, threshold, ranges and version together.
- **If no trained model is active, show the features and "Risk score not available: no trained model". Never substitute a placeholder score.**

### 6.4 Course-material comparison

- Split course materials and submissions into short passages within the embedding model's token limit.
- Compare them by cosine similarity and show the closest passages side by side with their source.
- Display this **separately from the risk score**.
- Explain in the interface that a low match does not indicate misuse, because students may use other valid sources.

## 7. Video screening

Accept MP4, MOV and WebM. Make the size and duration limits configurable, with defaults of 100 MB and 5 minutes.

1. Extract frames at regular intervals, by default one per second up to 120 frames.
2. Detect faces.
3. Run the active detection mode.

**Mode A: model available.** Score the face crops with a pre-trained MesoNet-type model. Report the number and share of face frames flagged, and show example frames.

**Mode B: manual review.** Show extracted frames and detected faces for the lecturer to inspect. Show no manipulation score. State: "Automatic video screening is not enabled."

Before building Mode A, check that published weights can be obtained, that their licence permits this use, and that they run correctly. Report what you find. If any check fails, ship Mode B. Do not train a video detector from scratch. Do not analyse audio.

Put both modes behind one interface so a model can be added later.

## 8. Submission records

Each new submission appends one `SubmissionRecord` containing:

- sequence number
- submission ID
- pseudonymous student ID
- assignment ID
- file SHA-256
- UTC submission time
- previous record hash
- record hash

Calculate `record_hash` as the SHA-256 of the other fields, serialised as canonical JSON (sorted keys, UTF-8, fixed separators, fixed time format). The first record uses 64 zeros as its previous hash.

Requirements:

- Append inside a database transaction with a lock, so simultaneous submissions cannot fork the chain.
- Block updates and deletes in application code **and** with a PostgreSQL trigger.
- Provide `verify_records`, which recalculates every file and record hash and reports missing files, changed files, broken links and sequence gaps.
- Provide `export_latest_hash`, which writes the latest hash and sequence number to a configurable location outside the database. Verification compares against this copy.
- Keep personal details out of the chain, so study data can later be deleted without breaking it. Treat a deliberately purged file as "purged", not "tampered", only if an append-only purge record names the submission, the admin, the time and the reason. A missing file without one is reported as missing.
- Derive the pseudonymous student ID with HMAC-SHA-256 and a secret key held outside the database, not a plain hash.
- Run `export_latest_hash` on a schedule (default daily), ideally to a location the server administrator cannot alter. Document that records removed since the last export may go undetected.

Describe this as **tamper-evident**, never "tamper-proof" or "blockchain".

## 9. Evidence report

This is the most important screen. Show, in order:

1. Notice: "These results are screening indicators. They are not proof of authorship or misconduct."
2. Submission details, file hash and record verification status
3. Risk score, whether it is above the review threshold, and the model version
4. Feature table: value, typical human range, contribution and a plain-language explanation
5. Closest course-material passages
6. Video findings, where relevant
7. Known limits: possible errors with paraphrased text, non-native English writing and unfamiliar data
8. The active model's measured false-positive and false-negative rates with sample counts, shown separately for public and local test data, or "Not yet evaluated"
9. Lecturer decision and student response

Beside the feature table, state: "Values outside the typical range are common in genuine student writing. By definition, about 10% of the human development samples fall outside the range for each feature."

After the lecturer's decision, students see the same evidence for their own work. Use neutral colours, not red for "guilty" and green for "innocent". Never convey meaning by colour alone. The report must work on a phone and print cleanly.

## 10. Research tools

Build these as management commands, separate from live submissions.

### Dataset

Use two sets and never mix them:

| Set | Contents | Used for |
|---|---|---|
| Public | Human and AI-written student essays from published datasets | Training, threshold selection and the main held-out test |
| Local | At least 20 consented human samples from Tharaka students, aiming for 50 or more, plus a similar number of AI samples on the same topics | Final test only |

Read a CSV manifest with: `sample_id, file, set (public|local), dataset, licence, label (human|ai), edited (yes|no), topic, author_id, source_sample_id, tool, prompt, generated_date`.

- Use at least 500 human and 500 AI public samples. Balance the labels, and match topics and lengths across them where possible, so the model does not learn topic or length instead of writing style.
- Leave `author_id` blank only where the author is unknown, as in AI samples. Group those by `source_sample_id`, or by prompt if there is none.
- Generate local AI samples from the assignment question only. Never paste student work into an external AI tool.
- Never use local samples to train, choose features or set the threshold.
- Git-ignore all samples, public and local.

Candidate public datasets, to be confirmed in milestone 6:

- **GEDE** (arXiv 2508.08096): student essays with AI-generated and AI-improved versions. First choice for training.
- **PERSUADE** (GitHub, scrosseye/PERSUADE_corpus): US school essays, human only. A possible source of extra human samples.
- **ChatGPT-Detector-Bias** (Hugging Face, WxWx): includes 91 TOEFL essays by non-native writers. Use as an extra false-positive test, not for training.

Before using any dataset, read its licence at the source and record the licence, version, download date and citation in `docs/datasets.md`. Do not use a dataset whose terms are unclear or forbid this use.

### Commands

- `split_dataset`: split the public set only, about two-thirds development and one-third held-out, stratified by label as closely as grouping allows, with a fixed seed. Keep all samples by one author, and every edited version of a sample, on the same side. Save the split and report the actual proportions.
- `train_text_model`: use development data only. Choose the threshold by cross-validation, aiming for a configurable maximum false-positive rate (default 5%).
- `evaluate_text_model`: report the public held-out set, the local set and any extra non-native English test separately. Never pool them. Warn and log if a test set has already been used.
- `export_usability_results`: calculate SUS scores, TAM averages and Cronbach's alpha from a CSV.

### Evaluation output

Produce JSON and Markdown reports containing:

- TP, TN, FP and FN counts
- accuracy = (TP + TN) / all
- false-positive rate = FP / (FP + TN)
- false-negative rate = FN / (FN + TP)
- 95% Wilson confidence intervals and ROC AUC
- separate results for edited and unedited AI samples
- comparison with a simple baseline (a single-feature classifier), on the same held-out samples
- a statement that local results are preliminary, with the sample count and confidence interval beside every local rate

SUS scoring: odd items minus 1, even items as 5 minus the response, then the sum multiplied by 2.5.

## 11. Security and privacy

- Use Django's password hashing, CSRF protection and secure session settings. Rate-limit login.
- Check permissions on the server for every object, including file downloads and frame images.
- Store uploads outside the public web root, under random names.
- Validate file type by content as well as extension, and enforce size limits.
- Protect against DOCX zip bombs and set processing timeouts.
- Escape all extracted text when displaying it.
- Audit logins, report views, downloads, decisions and admin changes. Never log submission text.
- Provide `purge_study_data` with a dry run and explicit confirmation. Keep only anonymised results.
- Document database and file backup and restore steps.

## 12. Testing

Cover at least:

- **Unit:** extraction, every feature against hand-calculated examples, score contributions, hashing
- **Integration:** upload through screening, report, decision and student response
- **Permissions:** a student cannot open another student's report, file or frame; a lecturer cannot open another unit's work; a student cannot open their own report before a decision; a lecturer cannot record a decision before opening the report
- **Integrity:** changing a stored file, editing a record or deleting a record is detected; simultaneous submissions keep one valid chain
- **Failure cases:** empty, scanned, corrupt, encrypted, oversized and disguised files; video with no faces
- **Missing models:** the platform works fully with no trained text model and no video weights
- **Data leakage:** no author or source sample appears in both splits, and training rejects local samples

Tests may use small synthetic files, clearly marked as synthetic. Never present results from them as research findings. Tests must not need internet access.

## 13. Build order

1. Project setup, Docker, settings, CI and README
2. Accounts, roles, units, enrolments and permissions
3. Assignments, uploads, chained records and verification
4. Background worker, text extraction and features
5. Evidence report, lecturer review and student response
6. Dataset, training and evaluation commands; risk score in the report
7. Course-material comparison
8. Video Mode B, then Mode A only if the weights pass the checks
9. Security review, purge command, accessibility and documentation

### Schedule

The deadline is about 8 April 2027, 15 weeks from 24 December 2026.

| Weeks | Work |
|---|---|
| 1–2 | Milestones 1–2 |
| 3–4 | Milestone 3 |
| 5–6 | Milestone 4 |
| 7–8 | Milestone 5 |
| 9–10 | Milestone 6 |
| 11 | Milestone 7 |
| 12 | Milestone 8, Mode B |
| 13 | Milestone 9 |
| 14–15 | Usability study analysis, fixes and buffer |

Collect samples alongside weeks 1–8. If work falls behind, drop video Mode A first, then milestone 7. Never drop milestone 9.

## 14. Definition of done

- A new developer can run the platform by following the README.
- Demo data shows the full student and lecturer workflow, labelled as demo data.
- All tests pass.
- `verify_records` passes on clean data and catches deliberate tampering.
- No screen presents a result as proof of misconduct.
- The README lists known limitations and any requirement not completed.

## 15. Out of scope

Handwritten work, OCR, audio analysis, languages other than English, integration with existing university systems, plagiarism checking against the internet, automatic penalties and mobile apps.

## 16. Working conventions

- Make small, focused commits with clear messages.
- Commit under the repository owner's Git identity. Do not add co-author lines or AI attribution.
- Never commit secrets, student data, uploads or downloaded model weights.
- Record important design decisions in `docs/decisions.md`.

**Start by** inspecting the repository, summarising your plan and listing any blocking questions. Then begin milestone 1.
