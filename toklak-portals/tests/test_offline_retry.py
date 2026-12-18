"""The installed app must not get stuck on the offline page when the internet is fine."""
from django.test import TestCase


class OfflineRetryTests(TestCase):
    def test_service_worker_retries_page_loads(self):
        sw = self.client.get("/sw.js").content.decode()
        self.assertIn("fetchWithRetry(req, 3)", sw)

    def test_offline_page_reconnects_by_itself(self):
        page = self.client.get("/offline/").content.decode()
        self.assertIn("/healthz?t=", page)
        self.assertIn('addEventListener("online"', page)
        self.assertIn("location.reload()", page)
