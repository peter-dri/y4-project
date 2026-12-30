# Backup, restore and deleting study data

Three things belong together. A backup without all of them cannot be fully restored:

| What | Where | Why |
|---|---|---|
| Database | PostgreSQL | Accounts, results, decisions and records |
| Private files | `PRIVATE_FILES_ROOT` (default `var/files`) | Submissions, video frames and course files |
| `RECORD_KEY` | `.env` | Without it, the records can no longer be verified |

Keep the key and `CHAIN_EXPORT_FILE` somewhere other than the backup itself. Backups contain student work, so encrypt the drive and limit who can open it.

## Back up

Back up the database first and the files second. Files are only ever added while the platform runs, so every file the database mentions is then in the copy. Do not run `purge_study_data` during a backup.

Windows PowerShell, from the project folder. Each command asks for the database password when it needs it.

```powershell
$to = "E:\integrity-backup\$(Get-Date -Format yyyy-MM-dd)"
New-Item -ItemType Directory $to
& "C:\Program Files\PostgreSQL\18\bin\pg_dump.exe" -h localhost -U integrity -d integrity -Fc --no-owner -f "$to\database.dump"
robocopy var\files "$to\files" /E
.venv\Scripts\python manage.py export_latest_hash
```

`robocopy` reports success with any exit code below 8.

With Docker:

```sh
docker compose exec -T db pg_dump -U integrity -d integrity -Fc --no-owner > database.dump
docker compose cp worker:/data/files ./files-backup
```

## Restore

Restore into a new, empty database, so nothing is overwritten until you know that the backup works.

```powershell
$bin = "C:\Program Files\PostgreSQL\18\bin"
& "$bin\createdb.exe" -h localhost -U integrity integrity_restored
& "$bin\pg_restore.exe" -h localhost -U integrity -d integrity_restored --no-owner --exit-on-error "$to\database.dump"
```

Then, in `.env`, point `DATABASE_URL` at `integrity_restored` and `PRIVATE_FILES_ROOT` at the copied files, keep the original `RECORD_KEY`, and check everything before letting anyone sign in:

```powershell
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py verify_records
```

It should report no problems. Practise this once before the study starts. A backup that has never been restored is only a hope.

## Every day

Schedule both of these with Windows Task Scheduler or cron: the backup, and `manage.py export_latest_hash`. Records removed after the last export may go undetected.

## Delete study data

When the study ends, or when a student withdraws, delete their data. Without `--confirm` the command only shows what it would delete, and prints the code needed to go ahead.

```powershell
.venv\Scripts\python manage.py purge_study_data --student EX/001 --admin admin@example.org --reason "Withdrew from the study"
```

Use `--unit "COSC 401"` for all work in one unit, or `--all` for all work and student accounts.

**Deleted:** the submitted files, video frames, extracted text, results, matches, decisions, notes and responses. With `--student` or `--all`, the account's name, email and registration number are also removed and it can no longer sign in.

**Kept:**

- An anonymised results file in `var/research`, with measurements and decisions but no names, dates, units, notes or text. With very few students, someone who knows them could still guess whose row is whose, so treat it as confidential.
- The record chain, which holds a coded student number, a file hash and a time. `verify_records` then reports those files as purged, not missing.
- The audit log, which refers to accounts by number, and a permanent note of who purged what, when and why. **Never name anyone in the reason.**
- Course materials, which are the lecturers' files.

**Not covered:** backups, downloaded copies and the research samples in `data/`. Delete those yourself, or the data can come back.
