# Security review

Reviewed on 30 December 2026 against section 11 of the brief. This was a review by the developers, not an independent penetration test.

## Checked

| Requirement | How it is met | Evidence |
|---|---|---|
| Passwords, CSRF, sessions | Django's own; secure cookies and HTTPS redirect when debug is off | `check --deploy` gives only two optional HSTS suggestions |
| Login limit | Five wrong passwords block that email at that address for 15 minutes | `test_accounts.py`, `test_security.py` |
| Permission on every object | Every view starts from what the person may see; others get "not found" | Tests for reports, files, frames and materials; a test that every address needs a login |
| Uploads | Random names outside the web root; type checked by content; size limits | `test_submissions.py` |
| Hostile documents and videos | Read in a separate process with a time limit and no secrets; zip-bomb check | `test_extraction.py`, `test_worker.py`, `test_video.py` |
| Escaping | Django templates escape everything, and a content security policy blocks outside and inline scripts | `test_reviews.py`, `test_security.py` |
| Audit | Sign-ins, report views, downloads, decisions, admin changes and purges | Never contains submission text or names |
| Deletion | `purge_study_data` with a dry run and a confirmation code | `test_purge.py`, and a full rehearsal with backup and restore |
| Packages | No known vulnerabilities in `requirements/base.txt` | `pip-audit` on 30 December 2026 |

## Found and fixed in this review

- No content security policy, and private pages could be reopened with the Back button after signing out on a shared computer.
- One student could fill the disk by resubmitting without limit. The limit is now 20 versions of one assignment in 24 hours (`MAX_VERSIONS_PER_DAY`).
- The permanent audit log stored names from admin changes. It now stores account numbers.
- Behind a proxy, the login limit saw one address for everyone, and the HTTPS redirect could loop. See `DJANGO_TRUST_PROXY`.
- The worker could stop if work was purged while it was being screened.

## Remaining risks

- Someone who controls the server or database can read everything. The record chain makes changes to submissions detectable; it does not prevent them.
- Uploads are not scanned for viruses. Lecturers download files that students made, so keep their computers' protection on.
- There is no second sign-in factor.
- An admin who creates a password link could use it. Every link is recorded in the audit log.
- On Windows the reading processes have a time limit but no memory limit.

## Before real use

1. Set `DJANGO_DEBUG=false`, `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`, and serve the site over HTTPS.
2. Behind your own proxy, have it replace `X-Forwarded-Proto`, add the visitor to `X-Forwarded-For` and limit request size to a little over `MAX_VIDEO_MB`. Then set `DJANGO_TRUST_PROXY=true`. Never set it without such a proxy.
3. Use a database account without `CREATEDB`, and never load demo data there.
4. Schedule backups and `export_latest_hash`, and practise a restore. See [backup.md](backup.md).
5. Run `pip-audit` again and update packages.
