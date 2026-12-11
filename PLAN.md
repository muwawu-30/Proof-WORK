# ProVenEthic MVP completion plan

## Audit findings
- [x] Read the project brief, README, application and database code, schema, all templates/static assets, tests, and local configuration.
- [x] Baseline app launch succeeded. Home, sign-up, and login returned 200; `/about` was missing. Protected project, photographer, and dashboard pages correctly redirected anonymous visitors.
- [x] Existing security tests passed at baseline (9 tests): email-code expiry/attempt limits, password reset behavior, admin assessment access, password hashing, and account migration.
- [x] Existing product already had account verification, profile/portfolio pages, opportunity applications, applicant selection, work submissions, completion, feedback, history, and admin assessment routes.
- [x] Missing at baseline: about page, opportunity type (internship/volunteer/project support), manual payment controls, repeatable demo seed, and full marketplace lifecycle coverage.
- [x] Replaced legacy public branding with `ProVenEthic`, updated configuration and documentation, and switched the default DB name. Existing DB data is copied and migrated on first launch.

## Core completion
- [x] Auth: sign-up, login, logout, email verification, role choice, password reset, direct role dashboard access.
- [x] Photographer: profile, profile photo, portfolio upload, browse/filter/apply, status, assessment and performance ratings, verified work history.
- [x] Business: profile, opportunity posting, applicant review, accept and decline, work completion, two-way feedback, manual payment record.
- [x] Opportunity search and filters for type, photography type, location, and deadline.
- [x] Landing and about pages, consistent responsive layout, mobile breakpoints.
- [x] Validation, CSRF protection, password hashing, role/owner access checks, image signature checks, and admin assessment flow.
- [x] Admin assessment remains separate from account approval and does not block dashboard access.

## Quality and ship
- [x] Added repeatable demo data for photographers, fashion retailers, internships, volunteer work, project support, and completed rated work.
- [x] Added end-to-end coverage for profile/portfolio, opportunity search, apply/decline/accept, work delivery, completion, two-way feedback, skill assessment, verified history, and payment. All 10 tests pass.
- [x] Updated README, requirements, environment example, and brief with current setup and demo instructions.
- [x] Confirmed clean diff checks and compiled the Flask/database/test modules. The app and key routes were checked in a fresh server process.
- [x] Committed the MVP code, templates, assets, and tests as `6529908` (`feat: complete ProVenEthic marketplace MVP`).
- [x] Committed the brief and runbook as `62c9fe9` (`docs: finalize ProVenEthic MVP guide`).
- [x] Pushed the MVP commits to `origin/master`.

## Decisions
- Payments are agreed directly; the business records paid status and amount after completion.
- Demo login password is `DemoPass123!`; seed command does not overwrite existing accounts.

## PythonAnywhere deployment
- [x] Confirmed the current PythonAnywhere manual Flask/WSGI setup and free-tier outbound-network constraints.
- [x] Set debug off; load secret, database, SMTP, email mode, and demo verification settings from environment variables or `.env`.
- [x] Require a production secret and use secure session cookies in production; keep a random local-development secret fallback.
- [x] Added `init_db.py` with optional idempotent demo seeding, `wsgi.py`, dependency declarations, and secret/database/upload/venv ignores.
- [x] Added the temporary email-verification bypass, default off.
- [x] Added beginner PythonAnywhere instructions and the exact WSGI import block in `DEPLOY.md`.
- [x] Installed `requirements.txt` in a fresh temporary virtualenv; all 15 tests, compilation, WSGI import, and local HTTP checks pass.
- [x] Committed deployment code and tests as `cd57287` (`feat: prepare ProVenEthic for PythonAnywhere`).
- [x] Committed the runbook as `189b309` (`docs: add PythonAnywhere deployment guide`).
- [x] Pushed both deployment commits to `origin/master`.
