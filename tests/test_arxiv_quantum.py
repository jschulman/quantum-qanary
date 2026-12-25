"""Tests for collectors/arxiv_quantum.py. Run: python -m unittest discover tests"""

import email.message
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "collectors"))
import arxiv_quantum as aq  # noqa: E402

FEED = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">'
    b"<opensearch:totalResults>17</opensearch:totalResults></feed>"
)


def http_error(code, retry_after=None):
    headers = email.message.Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("http://x", code, "err", headers, io.BytesIO(b""))


class QueryTest(unittest.TestCase):
    def test_only_current_and_previous_month_are_open(self):
        today = aq.datetime(2026, 10, 12)
        self.assertTrue(aq.month_is_open(2026, 10, today))
        self.assertTrue(aq.month_is_open(2026, 9, today))
        self.assertFalse(aq.month_is_open(2026, 8, today))
        new_year = aq.datetime(2026, 1, 2)
        self.assertTrue(aq.month_is_open(2025, 12, new_year))
        self.assertFalse(aq.month_is_open(2025, 11, new_year))

    def test_429_without_retry_after_waits_out_the_block(self):
        # Run 38263106111 gave up after 3s+6s+12s because arXiv sent no Retry-After.
        self.assertEqual(aq.retry_delay(0, None, 429), aq.RETRY_429_FLOOR_SECONDS)
        self.assertEqual(aq.retry_delay(1, None, 429), 60)
        self.assertEqual(aq.retry_delay(4, None, 429), aq.MAX_BACKOFF_SECONDS)
        self.assertEqual(aq.retry_delay(0, "90", 429), 90)
        self.assertEqual(aq.retry_delay(0, None, 503), aq.RATE_LIMIT_SECONDS)

    def test_403_is_retryable_with_floor_and_valid_user_agent(self):
        self.assertIn(403, aq.RETRYABLE_STATUS)
        self.assertGreaterEqual(aq.RETRY_403_FLOOR_SECONDS, 45)
        self.assertGreaterEqual(aq.retry_delay(0, None, 403), 45)
        self.assertLessEqual(aq.retry_delay(4, None, 403), aq.MAX_BACKOFF_SECONDS)
        self.assertIn("https://github.com/jschulman/quantum-qanary", aq.USER_AGENT)
        self.assertNotIn("https://github.com/quantum-qanary)", aq.USER_AGENT)

    def test_query_does_not_use_max_results_zero(self):
        # arXiv's API answers max_results=0 with HTTP 500 (root cause of the all-zero data).
        url = aq.build_arxiv_query("error_correction", 2026, 9)
        self.assertNotIn("max_results=0", url)
        self.assertIn("max_results=1", url)


@mock.patch.object(aq.time, "sleep")
class FetchPaperCountTest(unittest.TestCase):
    def test_retries_403_with_jittered_floor_then_succeeds(self, sleep):
        captured = []

        def fake_urlopen(req, timeout=30):
            captured.append(req.get_header("User-agent"))
            if len(captured) == 1:
                raise http_error(403)
            return io.BytesIO(FEED)

        with mock.patch.object(aq.urllib.request, "urlopen", side_effect=fake_urlopen):
            count, _ = aq.fetch_paper_count("http://x")
        self.assertEqual(count, 17)
        self.assertEqual(len(captured), 2)
        self.assertIn("https://github.com/jschulman/quantum-qanary", captured[0])
        self.assertGreaterEqual(sleep.call_args_list[0].args[0], aq.RETRY_403_FLOOR_SECONDS)
        self.assertLessEqual(sleep.call_args_list[0].args[0], aq.MAX_BACKOFF_SECONDS)

    def test_persistent_403_raises_after_retries(self, sleep):
        with mock.patch.object(aq.urllib.request, "urlopen",
                               side_effect=http_error(403)) as urlopen:
            with self.assertRaises(aq.FetchError):
                aq.fetch_paper_count("http://x")
        self.assertEqual(urlopen.call_count, aq.MAX_ATTEMPTS)

    def test_429_without_retry_after_sleeps_at_least_the_floor(self, sleep):
        with mock.patch.object(aq.urllib.request, "urlopen",
                               side_effect=[http_error(429), io.BytesIO(FEED)]):
            count, _ = aq.fetch_paper_count("http://x")
        self.assertEqual(count, 17)
        self.assertGreaterEqual(sleep.call_args_list[0].args[0], aq.RETRY_429_FLOOR_SECONDS)

    def test_retries_429_honoring_retry_after_then_succeeds(self, sleep):
        with mock.patch.object(aq.urllib.request, "urlopen",
                               side_effect=[http_error(429, "30"), io.BytesIO(FEED)]) as urlopen:
            count, _ = aq.fetch_paper_count("http://x")
        self.assertEqual(count, 17)
        self.assertEqual(urlopen.call_count, 2)
        self.assertGreaterEqual(sleep.call_args_list[0].args[0], 30)

    def test_backoff_is_at_least_politeness_delay(self, sleep):
        with mock.patch.object(aq.urllib.request, "urlopen",
                               side_effect=[http_error(503), io.BytesIO(FEED)]):
            aq.fetch_paper_count("http://x")
        self.assertGreaterEqual(sleep.call_args_list[0].args[0], aq.RATE_LIMIT_SECONDS)

    def test_persistent_server_error_raises_instead_of_returning_zero(self, sleep):
        with mock.patch.object(aq.urllib.request, "urlopen",
                               side_effect=http_error(500)) as urlopen:
            with self.assertRaises(aq.FetchError):
                aq.fetch_paper_count("http://x")
        self.assertEqual(urlopen.call_count, aq.MAX_ATTEMPTS)

    def test_client_error_is_not_retried(self, sleep):
        with mock.patch.object(aq.urllib.request, "urlopen",
                               side_effect=http_error(400)) as urlopen:
            with self.assertRaises(aq.FetchError):
                aq.fetch_paper_count("http://x")
        self.assertEqual(urlopen.call_count, 1)

    def test_feed_without_total_results_raises(self, sleep):
        bad = b'<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
        with mock.patch.object(aq.urllib.request, "urlopen", return_value=io.BytesIO(bad)):
            with self.assertRaises(aq.FetchError):
                aq.fetch_paper_count("http://x")


@mock.patch.object(aq.time, "sleep")
@mock.patch.object(aq, "generate_month_range", return_value=[(2026, 8), (2026, 9)])
class MainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, sub in (("OUTPUT_DIR", "processed"), ("RAW_DIR", "raw")):
            patcher = mock.patch.object(aq, name, os.path.join(self.tmp.name, sub))
            patcher.start()
            self.addCleanup(patcher.stop)
        self.output = os.path.join(self.tmp.name, "processed", "paper_counts.json")
        os.makedirs(os.path.dirname(self.output))
        self.argv = mock.patch.object(sys, "argv", ["arxiv_quantum.py"])
        self.argv.start()
        self.addCleanup(self.argv.stop)

    def test_failure_keeps_previous_file_and_exits_nonzero(self, _months, _sleep):
        previous = '{"previous": "good data"}'
        with open(self.output, "w") as f:
            f.write(previous)
        responses = [(5, None), aq.FetchError("HTTP 500")] * len(aq.CATEGORIES)
        with mock.patch.object(aq, "fetch_paper_count", side_effect=responses):
            with self.assertRaises(SystemExit) as exit_ctx:
                aq.main()
        self.assertNotEqual(exit_ctx.exception.code, 0)
        with open(self.output) as f:
            self.assertEqual(f.read(), previous)

    def test_closed_months_reuse_stored_counts(self, months, _sleep):
        months.return_value = [(2025, 1), (2026, 9), (2026, 10)]
        prior = {"categories": {}}
        for cat_key, cat_info in aq.CATEGORIES.items():
            prior["categories"][cat_key] = {
                "label": cat_info["label"],
                "monthly": [
                    {"date": "2025-01", "count": 4},
                    {"date": "2026-09", "count": 1},
                    {"date": "2026-10", "count": 1},
                ],
            }
        with open(self.output, "w") as f:
            json.dump(prior, f)
        frozen = aq.datetime(2026, 10, 12)
        with mock.patch.object(aq, "datetime") as clock:
            clock.now.return_value = frozen
            with mock.patch.object(aq, "fetch_paper_count", return_value=(9, None)) as fetch:
                aq.main()
        # January is closed. September and October are refetched: 2 * 3 categories.
        self.assertEqual(fetch.call_count, 2 * len(aq.CATEGORIES))
        with open(self.output) as f:
            data = json.load(f)
        january = next(m for m in data["categories"]["error_correction"]["monthly"] if m["date"] == "2025-01")
        october = next(m for m in data["categories"]["error_correction"]["monthly"] if m["date"] == "2026-10")
        self.assertEqual(january["count"], 4)
        self.assertEqual(october["count"], 9)

    def test_partial_failure_mid_run_preserves_prior_good_months_and_exits_nonzero(self, months, _sleep):
        months.return_value = [(2026, 8), (2026, 9), (2026, 10)]
        prior = {
            "metadata": {"source": "arxiv API", "last_updated": "2026-10-01", "mock": False},
            "categories": {
                cat_key: {
                    "label": cat_info["label"],
                    "monthly": [
                        {"date": "2026-08", "count": 11},
                        {"date": "2026-09", "count": 12},
                        {"date": "2026-10", "count": 13},
                    ],
                }
                for cat_key, cat_info in aq.CATEGORIES.items()
            },
            "aggregate": [
                {"date": "2026-08", "total": 33},
                {"date": "2026-09", "total": 36},
                {"date": "2026-10", "total": 39},
            ],
        }
        with open(self.output, "w") as f:
            json.dump(prior, f)

        # First open month succeeds, second fails with 403 -> must preserve prior file and exit 1
        frozen = aq.datetime(2026, 10, 12)
        with mock.patch.object(aq, "datetime") as clock:
            clock.now.return_value = frozen
            with mock.patch.object(
                aq, "fetch_paper_count", side_effect=[(14, None), aq.FetchError("HTTP 403 after 6 attempt(s)")]
            ):
                with self.assertRaises(SystemExit) as exit_ctx:
                    aq.main()
        self.assertNotEqual(exit_ctx.exception.code, 0)
        with open(self.output) as f:
            after = json.load(f)
        self.assertEqual(after, prior)

    def test_success_writes_real_counts(self, _months, _sleep):
        with mock.patch.object(aq, "fetch_paper_count", return_value=(7, None)):
            aq.main()
        with open(self.output) as f:
            data = json.load(f)
        self.assertFalse(data["metadata"]["mock"])
        self.assertEqual(data["aggregate"][0]["total"], 7 * len(aq.CATEGORIES))


def atom_feed(total, *published):
    entries = "".join(f"<entry><published>{d}</published></entry>" for d in published)
    return (
        '<feed xmlns="http://www.w3.org/2005/Atom" '
        'xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">'
        f"<opensearch:totalResults>{total}</opensearch:totalResults>{entries}</feed>"
    )


@mock.patch.object(aq.time, "sleep")
@mock.patch.object(aq, "generate_month_range", return_value=[(2026, 11), (2026, 12)])
class CheckVersusChangeTest(unittest.TestCase):
    """A quiet arXiv weekend is a successful check, not a stale feed."""

    setUp = MainTest.setUp

    def run_main(self, day, **fetch):
        with mock.patch.object(aq, "datetime") as clock:
            clock.now.return_value = datetime(2026, 12, day, 6, 0, tzinfo=timezone.utc)
            with mock.patch.object(aq, "fetch_paper_count", **fetch):
                aq.main()

    def read(self):
        with open(self.output) as f:
            return json.load(f)

    def test_unchanged_counts_record_the_check_and_keep_the_change_date(self, _months, _sleep):
        feed = atom_feed(7, "2026-12-17T18:00:00Z")
        self.run_main(18, return_value=(7, feed))
        self.run_main(20, return_value=(7, feed))
        meta = self.read()["metadata"]
        self.assertEqual(meta["last_updated"], "2026-12-18")
        self.assertEqual(meta.get("last_checked"), "2026-12-20T06:00:00Z")
        self.assertEqual(meta.get("last_check_result"), "counts_unchanged")
        self.assertEqual(meta.get("newest_paper_date"), "2026-12-17")

    def test_newest_paper_date_is_the_latest_published_entry(self, _months, _sleep):
        feeds = [(7, atom_feed(7, "2026-12-10T01:00:00Z")), (7, atom_feed(7, "2026-12-24T10:42:24Z"))] * 3
        self.run_main(25, side_effect=feeds)
        self.assertEqual(self.read()["metadata"].get("newest_paper_date"), "2026-12-24")

    def test_empty_reply_over_stored_counts_fails_and_keeps_the_file(self, _months, _sleep):
        self.run_main(18, return_value=(7, None))
        before = self.read()
        with self.assertRaises(SystemExit) as exit_ctx:
            self.run_main(20, return_value=(0, None))
        self.assertNotEqual(exit_ctx.exception.code, 0)
        self.assertEqual(self.read(), before)

    def test_failed_fetch_does_not_advance_last_checked(self, _months, _sleep):
        self.run_main(18, return_value=(7, None))
        before = self.read()
        with self.assertRaises(SystemExit):
            self.run_main(20, side_effect=aq.FetchError("HTTP 500"))
        self.assertEqual(self.read(), before)

    def test_query_asks_for_newest_first(self, _months, _sleep):
        url = aq.build_arxiv_query("error_correction", 2026, 12)
        self.assertIn("sortBy=submittedDate", url)
        self.assertIn("sortOrder=descending", url)


def tz_clock(*utc_instants, local_offset_hours=-6):
    """A datetime that respects the requested timezone and can tick.

    now(tz) converts the instant to tz; now() gives naive local time. Each read
    takes the next instant, and the last one repeats.
    """
    pending = list(utc_instants)
    local = timezone(timedelta(hours=local_offset_hours))

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            instant = pending.pop(0) if len(pending) > 1 else pending[0]
            if tz is None:
                return instant.astimezone(local).replace(tzinfo=None)
            return instant.astimezone(tz)

    return Clock


@mock.patch.object(aq.time, "sleep")
class ClockZeroAndMockTest(unittest.TestCase):
    setUp = MainTest.setUp

    def run_main(self, clock, **fetch):
        with mock.patch.object(aq, "datetime", clock):
            with mock.patch.object(aq, "fetch_paper_count", **fetch) as fetched:
                aq.main()
        return fetched

    def read(self):
        with open(self.output) as f:
            return json.load(f)

    def write_stored(self, counts, **metadata):
        categories = {
            key: {"label": info["label"], "monthly": [{"date": d, "count": c} for d, c in counts.items()]}
            for key, info in aq.CATEGORIES.items()
        }
        with open(self.output, "w") as f:
            json.dump({"metadata": metadata, "categories": categories}, f)

    def test_run_crossing_midnight_utc_on_december_31_uses_one_instant(self, _sleep):
        clock = tz_clock(
            datetime(2026, 12, 31, 23, 59, 59, tzinfo=timezone.utc),
            datetime(2027, 1, 1, 0, 0, 1, tzinfo=timezone.utc),
        )
        self.run_main(clock, return_value=(7, None))
        data = self.read()
        self.assertEqual(data["aggregate"][-1]["date"], "2026-12")
        self.assertEqual(data["metadata"]["last_updated"], "2026-12-31")
        self.assertEqual(data["metadata"]["last_checked"], "2026-12-31T23:59:59Z")

    def test_dates_follow_utc_when_local_time_is_still_last_year(self, _sleep):
        clock = tz_clock(datetime(2027, 1, 1, 3, 0, tzinfo=timezone.utc))
        self.run_main(clock, return_value=(7, None))
        data = self.read()
        self.assertEqual(data["aggregate"][-1]["date"], "2027-01")
        self.assertEqual(data["metadata"]["last_updated"], "2027-01-01")

    @mock.patch.object(aq, "generate_month_range", return_value=[(2026, 11), (2026, 12)])
    def test_single_paper_month_may_drop_to_zero(self, _months, _sleep):
        self.write_stored({"2026-11": 1, "2026-12": 7}, mock=False)
        counts = [(0, None), (7, None)] * len(aq.CATEGORIES)
        self.run_main(tz_clock(datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc)), side_effect=counts)
        self.assertEqual(self.read()["aggregate"][0], {"date": "2026-11", "total": 0})

    @mock.patch.object(aq, "generate_month_range", return_value=[(2026, 11), (2026, 12)])
    def test_two_stored_papers_dropping_to_zero_is_a_bad_reply(self, _months, _sleep):
        self.write_stored({"2026-11": 2, "2026-12": 7}, mock=False)
        with open(self.output) as f:
            before = f.read()
        with self.assertRaises(SystemExit) as exit_ctx:
            self.run_main(tz_clock(datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc)), return_value=(0, None))
        self.assertNotEqual(exit_ctx.exception.code, 0)
        with open(self.output) as f:
            self.assertEqual(f.read(), before)

    @mock.patch.object(aq, "generate_month_range", return_value=[(2025, 1), (2026, 12)])
    def test_counts_from_a_mock_file_are_not_reused(self, _months, _sleep):
        self.write_stored({"2025-01": 4, "2026-12": 40}, mock=True)
        fetched = self.run_main(
            tz_clock(datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc)), return_value=(9, None)
        )
        # Nothing is reused: the closed month is fetched too.
        self.assertEqual(fetched.call_count, 2 * len(aq.CATEGORIES))
        self.assertEqual([row["total"] for row in self.read()["aggregate"]], [27, 27])


if __name__ == "__main__":
    unittest.main()
