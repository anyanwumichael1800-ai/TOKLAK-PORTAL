"""Installable app: manifest, service worker (static-only cache), offline page."""
from django.test import TestCase


class PWATests(TestCase):
    def test_manifest(self):
        r = self.client.get("/manifest.webmanifest")
        self.assertEqual(r["Content-Type"], "application/manifest+json")
        data = r.json()
        self.assertEqual(data["display"], "standalone")
        self.assertTrue(any(i.get("purpose") == "maskable" for i in data["icons"]))

    def test_service_worker_never_caches_pages(self):
        r = self.client.get("/sw.js")
        self.assertEqual(r["Content-Type"], "application/javascript")
        self.assertEqual(r["Service-Worker-Allowed"], "/")
        body = r.content.decode()
        self.assertIn('url.pathname.startsWith("/static/")', body)
        self.assertNotIn("{%", body)
        self.assertIn("/offline/", body)

    def test_offline_page_and_head_tags(self):
        self.assertContains(self.client.get("/offline/"), "You're offline")
        home = self.client.get("/")
        self.assertContains(home, 'rel="manifest"')
        self.assertContains(home, "js/pwa.js")
