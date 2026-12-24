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
