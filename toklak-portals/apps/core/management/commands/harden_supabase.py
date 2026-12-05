"""Enable Row Level Security on every table in the public schema.

Why: Supabase exposes the `public` schema through its Data API to anyone holding
the anon key (which is meant to be public). TOKLAK talks to Postgres only through
Django, so these tables must not be reachable through that API. RLS with no
policies denies the `anon` and `authenticated` roles entirely, while Django's
connection role (the table owner) is unaffected.

Safe to run on every deploy. Does nothing on non-Postgres databases.
"""
from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = "Enable RLS (deny-by-default) on all public tables. Run after migrate on Supabase."

    def handle(self, *args, **options):
        if connection.vendor != "postgresql":
            self.stdout.write("Not PostgreSQL; skipping.")
            return
        with connection.cursor() as cur:
            cur.execute(
                "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relkind = 'r' AND NOT c.relrowsecurity"
            )
            tables = [r[0] for r in cur.fetchall()]
            for t in tables:
                cur.execute(f'ALTER TABLE public."{t}" ENABLE ROW LEVEL SECURITY')
        self.stdout.write(self.style.SUCCESS(f"RLS enabled on {len(tables)} table(s)."))
