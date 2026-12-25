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

Application code cannot change or delete audit events. A database administrator still could; only submission records (milestone 3) get database-level protection.
