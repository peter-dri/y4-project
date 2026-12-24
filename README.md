# Explainable Academic Integrity Platform

A research prototype that helps university lecturers screen student submissions for signs of AI-generated text and manipulated video. It shows screening indicators and the evidence behind them. It never decides that a student has done anything wrong: a lecturer always makes the decision.

BSc Computer Science project, Department of Computer Science, Tharaka University. The full specification is in [IMPLEMENTATION.md](IMPLEMENTATION.md) and design choices are in [docs/decisions.md](docs/decisions.md).

## Status

Milestone 1 of 9 is complete: project setup. There are no accounts, uploads or screening yet.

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

3. Edit `.env`: set `DJANGO_SECRET_KEY`, and put your database password in `DATABASE_URL`.

4. Create the tables and start the site. On Linux or macOS use `.venv/bin/python`.

   ```powershell
   .venv\Scripts\python manage.py migrate
   .venv\Scripts\python manage.py runserver
   ```

Open <http://localhost:8000>. <http://localhost:8000/healthz/> reports whether the database is reachable.

## Run with Docker

Copy `.env.example` to `.env`, set `DJANGO_SECRET_KEY` and `POSTGRES_PASSWORD`, then run:

```sh
docker compose up --build
```

## Tests and checks

```powershell
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m ruff format --check .
```

GitHub Actions runs the same checks and builds the Docker image.

## Change a dependency

Edit `requirements/base.in` or `requirements/dev.in`, then regenerate the pinned files:

```powershell
.venv\Scripts\python -m pip install uv
.venv\Scripts\python -m uv pip compile --universal --python-version 3.12 requirements/base.in -o requirements/base.txt
.venv\Scripts\python -m uv pip compile --universal --python-version 3.12 requirements/dev.in -c requirements/base.txt -o requirements/dev.txt
```

## Known limitations

- Milestones 2 to 9 are not built yet.
- Never commit student work, dataset samples, model weights or `.env`. The `.gitignore` covers the expected locations, but check before committing.
