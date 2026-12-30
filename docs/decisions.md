# Design decisions

Newest last. Each entry records what was chosen and why.

## 1. Django 5.2 LTS

The brief asks for the current LTS release. 5.2 supports Python 3.12 and PostgreSQL 18.

## 2. PostgreSQL 18 everywhere

Local setup, Docker Compose and CI use the same major version, so triggers and locking behave the same. Settings reject any other database engine, because the submission records rely on PostgreSQL features.

## 3. Custom user model from the first migration

Django cannot easily change the user model once tables exist. `accounts.User` starts with the default fields; milestone 2 adds the role and registration or staff number.

## 4. One settings file driven by environment variables

`DJANGO_DEBUG` defaults to false, and the secret key and database URL have no default, so a misconfigured deployment stops instead of running insecurely.

## 5. Pinned dependencies

Direct dependencies are listed in `requirements/*.in`. `uv pip compile --universal` pins the full set in `requirements/*.txt`, with markers so the same files work on Windows and Linux.

## 6. Sign in with email, one role per person

Email replaces the username. Emails and ID numbers are normalised before saving, so letter case cannot create duplicates. Django's staff and superuser flags always follow the role, enforced by a database constraint.

## 7. Django's admin site for management

It covers users, units and enrolments without custom screens. Submission content must never be registered there, because admins do not see it by default. Users are deactivated, not deleted, so history keeps its owner.

## 8. Pages are private by default

`LoginRequiredMiddleware` protects every page unless a view opts out. Views find objects through `visible_to(user)` and return 404 for anything else, so a response does not reveal that an object exists.

## 9. Password links instead of temporary passwords

New accounts have no password. An admin creates a link that works once and expires after 3 days, so no password is ever sent or stored in plain text.

## 10. Login limit by email and address together

Blocking by address alone would lock out a whole campus network; blocking by email alone would let anyone lock out another person. The cost is that a distributed attack gets five tries per address.

## 11. Append-only audit log

Application code cannot change or delete audit events. A database administrator still could; only submission records get database-level protection.

## 12. One lock around each new record

Uploads are hashed and stored first. A PostgreSQL advisory lock then covers only the version number, submission row and record, so simultaneous submissions queue briefly and cannot fork the chain. Unique constraints on the sequence and previous hash back this up.

## 13. The chain stores numbers, not foreign keys

Study data can then be deleted without touching the chain. Student IDs are HMAC-SHA-256 values made with `RECORD_KEY`, which is kept outside the database. A missing file counts as purged only if a purge record exists; the purge command itself comes in milestone 9.

## 14. The outside copy is a growing list

`export_latest_hash` adds a line instead of overwriting, and first checks that earlier exports still match. Otherwise a scheduled export could replace the evidence of tampering with a fresh hash.

## 15. Repeated identical uploads

Sending the same file twice in a row returns the existing receipt, so a double click does not create a second version.

## 16. Late work

The brief does not say what happens after the due date. Late work is accepted and marked as late, leaving the decision to the lecturer.

## 17. Extraction runs in a separate process

PDF and Word files come from strangers and can be built to hang a reader. Each file is read in its own process with a time limit, a memory limit on Linux, and none of the platform's secrets in its environment.

## 18. Only prose is analysed

Headings, name lines and short list items without closing punctuation are left out, along with detected cover pages, running headers and reference lists. They are layout, not writing style, and would distort sentence lengths. Training must use the same extraction and `analyse` function as live screening.

## 19. Feature definitions

- Standard deviation is the population form.
- A feature is left empty, not zero, when the text cannot support it, and a text with an empty feature is not scored.
- Punctuation inside numbers, times and web addresses is not counted.
- `VERSION` in `screening/features.py` rises whenever a definition changes, so a model is never used with features it was not trained on.

## 20. Language check without another package

Common function words make up about half of English prose. A text with under 20% is flagged as not English. This is simple to explain and test. It may miss mixed-language work.

## 21. Retry rules

A problem with the file itself fails at once with a message for the student. Any other error is tried three times. A job whose worker disappeared is released after the time limit plus five minutes, and a late result from the old worker is ignored.

## 22. What counts as having read the report

The server accepts a decision only if the audit log shows that this lecturer opened the report for this version after its screening finished. Opening an unfinished report does not count. This proves the report was opened, not that it was read carefully.

## 23. When resubmission is closed

A decision on any version closes the assignment for that student until a lecturer reopens it. It stays open until the next decision. The check runs inside the submission lock, not only on the page.

## 24. Students can read the lecturer's notes

The brief lets students see their report and decision. Hidden notes would undermine that, so the form tells the lecturer that the student will see them.

## 25. The report checks the record each time

Opening a report recalculates the hash of its own file and record. The links between records are covered by `verify_records`, which checks the whole chain.

## 26. Models are stored as numbers, not Python objects

The scaler, coefficients, threshold and ranges are saved together as JSON in the database with a hash. Scoring needs no machine-learning library, loading a model cannot run code, and a changed model is refused.

## 27. How the score is made

Each contribution is a coefficient times a standardised value. The contributions and a starting value are added and passed through the logistic function to give 0 to 100. It is not a probability of AI use, because training balances the two labels and the real share of AI-written work is unknown.

## 28. Threshold

It is the lowest score that keeps cross-validated false positives within the chosen limit on development samples. With few human samples the true rate can still be well above the limit, so evaluation shows confidence intervals.

## 29. What stays together in a split

Samples that share an author, a source sample or identical content. AI samples with neither an author nor a source are grouped by prompt.

## 30. A third set, "extra"

The brief asks for a separate non-native English test but gives the manifest only `public` and `local`. `extra` marks it, so it can never be used for training.

## 31. A person activates a model

Training and evaluation never change what students and lecturers see. Models trained on a dataset whose name starts with "synthetic" cannot be activated by command. Work that already has a decision is never scored again, and rescored work must be opened again before a decision.

## 32. Course matching is a separate, optional install

PyTorch and the model are large and only the worker needs them, so they have their own requirements file. Without them materials wait and the rest of the platform works. The file uses PyTorch's CPU builds, because the default Linux build adds gigabytes of graphics-card packages.

## 33. One fixed embedding model

The code names one published revision of `all-MiniLM-L6-v2` (Apache 2.0) and the SHA-256 of its weights. The worker refuses other weights and never contacts the model's website. Each passage stores the model's name, and passages from another model are never compared. Changing the model therefore means preparing all materials again.

## 34. How passages are made

Whole sentences are packed together up to 126 tokens, because the model was trained on passages of up to 128 including two it adds. Fragments under eight words are left out: a heading resembles anything on the same topic. Course files keep their short lines, because slides consist mostly of them.

## 35. What a report shows

For each passage of the student's work the closest course passage is found, and the five strongest pairs are shown with their cosine similarity. There is no "high" or "low" label or cut-off, because none has been tested on real work here. The comparison never affects the risk score.

## 36. When a comparison changes

Adding or removing material compares undecided work again, and the lecturer must open the changed report before deciding. Reports with a decision keep the matches that were there. Removed material is therefore hidden, not deleted.

## 37. Course materials may be read by students

A student's report quotes the matching passages, so the upload page warns lecturers not to add private documents. Students cannot list or download the files.

## 38. Automatic video scoring exists but is off

The published weights passed the brief's three checks, so both modes were built. Published tests put the model close to guessing on newer deepfakes, so a person must switch it on. Findings are in [video-model.md](video-model.md).

## 39. Every video frame is stepped through

Phones record at varying speeds and browser recordings often do not state their length. Reading from start to end is slower than jumping, but gives correct times and applies the length limit to the real content. The limit is therefore checked by the worker, not at upload.

## 40. Videos are read like other untrusted files

They are opened in a separate process with a time limit and no secrets. Only MP4, MOV and WebM content is accepted, and the reader may open only the file it was given, so a disguised playlist cannot reach other files or websites.

## 41. Lecturers see exactly what was scored

Frames are reduced to 960 pixels and stored. Faces are found and scored on those stored frames. Faces under 64 pixels are not scored. The count is of frames, using the highest-scoring face in each.

## 42. Frame images follow the report's rules

Each image request checks that the person may open that report. Browsers are told not to keep copies, because students share lab computers.

## 43. What a purge keeps

Deleting an account row would break the audit log, so the row stays with its name, email and registration number removed. The record chain is untouched and a purge record explains each missing file. Kept results have no dates or units and are shuffled.

## 44. Confirming a purge

The dry run prints a code made from the number of submissions, the number of accounts and the newest submission. If anything is added in between, the code no longer matches and nothing is deleted.

## 45. The audit log holds numbers, not names

It is permanent, so a name in it could never be removed. An account number identifies someone only while the account does.

## 46. Accessibility check

Sixteen pages, including forms with errors, were scanned with axe-core 4.10.2 against WCAG 2.2 A and AA on 30 December 2026, with no violations. Automatic checks find only some problems, so also try the site with a keyboard and a screen reader.

## 47. Demo data is for development only

Its accounts get random passwords, and the command refuses to run when debug is off. Its submissions join the record chain permanently, like any others, so use a separate database for a real study.
