# TOKLAK PORTALS

Multi-tenant school operating platform for Nigerian schools. Django + Supabase Postgres, deployed on Render.

**Status:** 0.9. Phases A–H plus Omega (the AI that operates the app with confirmation and remembers the school's history), WhatsApp/SMS, installable phone app, reports and PDF report cards, timetable and lesson notes, CBT, child pickup security, NDPA tools, staff and payroll records, and Yorùbá/Igbo/Hausa for parents. See `RELEASE_NOTES.md` and `docs/FEATURE_TRACKER.md`.

**To deploy: follow `DEPLOY_ONCE.md`.**

## Run it on your computer (step by step)

You need Python 3.12 or newer.

1. Open a terminal in this folder.
2. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   # macOS / Linux:
   source .venv/bin/activate
   # Windows (PowerShell):
   .venv\Scripts\Activate.ps1
   ```
3. Install packages:
   ```bash
   pip install -r requirements.txt
   ```
4. Create your local settings file:
   ```bash
   cp .env.example .env        # Windows: copy .env.example .env
   ```
   The defaults (`DJANGO_DEBUG=1`, empty `DATABASE_URL`) use a local SQLite file, so you don't need Supabase to try it.
5. Set up the database:
   ```bash
   python manage.py migrate
   python manage.py createcachetable
   python manage.py sync_permissions
   ```
6. Create your Super Admin account:
   ```bash
   python manage.py createsuperuser
   ```
7. Start the server:
   ```bash
   python manage.py runserver
   ```
8. Open http://127.0.0.1:8000 → **Get started → Head Admin** to register a test school.

Run the tests: `python manage.py test tests`

## Deploy
Follow `DEPLOY_ONCE.md` (one checklist). Background detail is in `docs/DEPLOYMENT.md`.

## Documentation
| File | What's in it |
|---|---|
| docs/TOKLAK_MASTER_SPEC.md | The full product specification |
| docs/EXECUTION_PROMPT.md | How development is run |
| docs/ARCHITECTURE.md | Structure, shared services, decisions |
| docs/FEATURE_TRACKER.md | Every module and its status, with evidence |
| docs/IMPLEMENTATION_PLAN.md | Sprints and next actions |
| docs/DATABASE_DESIGN.md | Tables and conventions |
| docs/API_DOCUMENTATION.md | Every route and its permission |
| docs/SECURITY.md | Controls in place, key rotation |
| docs/TESTING.md | Test suites and last results |
| docs/DEPLOYMENT.md | Render + Supabase, step by step |
| docs/KNOWN_ISSUES.md | Honest list of gaps |
| docs/CHANGELOG.md | What changed |
| docs/INTEGRATION_STATUS.md, API_SETUP_GUIDE.md, API_COST_TRACKER.md, PROVIDER_DEPENDENCIES.md | Third-party services |
