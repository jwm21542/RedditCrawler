"""Offline checks for the Reddit parser (no browser needed).

    python -m tests.test_parse        # from the repo root

tests/fixtures/thread_1y1kjco.json is a trimmed copy of the JSON Reddit
returned for /r/kpop/comments/1y1kjco.json on 2026-11-27: same keys, same
values, long bodies shortened, media fields dropped.
"""
import json
import os
import sys
import unittest
from unittest import mock  # noqa: F401  (used via unittest.mock)

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import RedditCrawler as reddit  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(HERE, "fixtures", "thread_1y1kjco.json")


class ThreadFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(FIXTURE, encoding="utf-8") as handle:
            cls.data = json.load(handle)
        cls.post = cls.data[0]["data"]["children"][0]["data"]
        cls.more = []
        cls.rows = list(reddit.flatten_comments(
            cls.data[1]["data"]["children"], "kpop",
            cls.post["title"], cls.more))

    def test_submission_row(self):
        row = reddit.submission_row(self.post)
        self.assertEqual(row["row_type"], "submission")
        self.assertEqual(row["post_like"], 1927)
        self.assertEqual(row["post_created_time"], "2026-11-21 01:24:51")
        self.assertEqual(row["author"], "CherryBlossomEnding")
        self.assertTrue(row["post_detail"].startswith("VIVIZ (Eunha, SinB, Umji)"))
        self.assertTrue(row["post_source"].startswith(
            "https://www.reddit.com/r/kpop/comments/1y1kjco/"))

    def test_comments(self):
        # two top-level comments + one nested reply (recursion)
        self.assertEqual(len(self.rows), 3)
        first = self.rows[0]
        self.assertEqual(first["author"], "daltorak")
        self.assertEqual(first["post_like"], 444)
        self.assertEqual(first["post_created_time"], "2026-11-21 01:35:34")
        self.assertIn("재판부는 가수의 연예활동", first["post_detail"])
        self.assertTrue(first["post_source"].endswith("/19sy4u4lv7wyt/"))
        nested = self.rows[1]
        self.assertEqual(nested["author"], "ricozee")
        self.assertEqual(nested["post_like"], 125)
        self.assertEqual(nested["post_created_time"], "2026-11-21 02:51:28")
        self.assertIn("maintain exclusivity", nested["post_detail"])
        second = self.rows[2]
        self.assertEqual(second["post_detail"], "Now give them back their name")
        self.assertEqual(second["post_like"], 427)
        self.assertEqual(second["row_type"], "comment")

    def test_more_node_counted_not_rowed(self):
        self.assertEqual(sum(self.more), 23)
        self.assertTrue(all(r["post_detail"] != "" for r in self.rows))

    def test_no_empty_or_deleted_bodies(self):
        rows = list(reddit.flatten_comments([
            {"kind": "t1", "data": {"body": "", "score": 1, "created_utc": 1,
                                    "permalink": "/x", "author": "a"}},
            {"kind": "t1", "data": {"body": "[deleted]", "score": 1,
                                    "created_utc": 1, "permalink": "/y",
                                    "author": "[deleted]"}},
        ], "kpop", "t"))
        self.assertEqual(rows, [])


class TimeParsing(unittest.TestCase):
    def test_epoch(self):
        self.assertEqual(reddit.parse_reddit_time(1795224291.0),
                         "2026-11-21 01:24:51")

    def test_iso(self):
        self.assertEqual(reddit.parse_reddit_time("2024-04-21T23:41:07Z"),
                         "2024-04-21 23:41:07")
        self.assertEqual(reddit.parse_reddit_time("2024-04-21T23:41:07.123+09:00"),
                         "2024-04-21 14:41:07")

    def test_empty(self):
        self.assertIsNone(reddit.parse_reddit_time(None))
        self.assertIsNone(reddit.parse_reddit_time(""))


class Urls(unittest.TestCase):
    def test_normalise(self):
        for value in ("kpop", "/r/kpop", "https://www.reddit.com/r/kpop",
                      "https://www.reddit.com/r/kpop/top/?t=week", "r/kpop/"):
            self.assertEqual(reddit.normalise_sub(value), "kpop", value)

    def test_listing_url(self):
        self.assertEqual(reddit.subreddit_url("/r/kpop", "week"),
                         "https://www.reddit.com/r/kpop/top/.json?t=week&limit=100")

    def test_thread_url(self):
        self.assertEqual(
            reddit.thread_url("/r/kpop/comments/1y1kjco/viviz_eunha/"),
            "https://www.reddit.com/r/kpop/comments/1y1kjco/viviz_eunha.json"
            "?limit=500&depth=10&sort=top&raw_json=1")


class ListingPagination(unittest.TestCase):
    """iter_listing must follow `after` and stop when it is null."""

    class FakeSession:
        verbose = False

        def __init__(self):
            self.urls = []

        def get_json(self, url, subreddit=None):
            self.urls.append(url)
            if "after=" in url:
                return {"kind": "Listing", "data": {
                    "after": None,
                    "children": [{"kind": "t3", "data": {"id": "b", "title": "second",
                                                         "stickied": False}}]}}
            return {"kind": "Listing", "data": {
                "after": "t3_a",
                "children": [{"kind": "t3", "data": {"id": "a", "title": "first",
                                                     "stickied": False}},
                             {"kind": "t3", "data": {"id": "pin", "title": "pinned",
                                                     "stickied": True}}]}}

    def test_follows_after_once(self):
        session = self.FakeSession()
        posts = [p["id"] for p in reddit.iter_listing(session, "kpop", "week", pause=0)]
        self.assertEqual(posts, ["a", "b"])          # pinned post skipped
        self.assertEqual(len(session.urls), 2)       # exactly two pages, no loop
        self.assertTrue(session.urls[1].endswith("&after=t3_a"))
        self.assertTrue(session.urls[0].startswith(
            "https://www.reddit.com/r/kpop/top/.json?t=week"))

    def test_max_posts(self):
        session = self.FakeSession()
        posts = list(reddit.iter_listing(session, "kpop", "week", max_posts=1, pause=0))
        self.assertEqual(len(posts), 1)
        self.assertEqual(len(session.urls), 1)


class ChromeFallback(unittest.TestCase):
    """When plain HTTP is refused, the session warms up in Chrome once."""

    class FakeDriver:
        def __init__(self):
            self.visits = []
            self.refreshed = 0
            self.quit_called = False

        def get(self, url):
            self.visits.append(url)

        def refresh(self):
            self.refreshed += 1

        def quit(self):
            self.quit_called = True

        def execute_script(self, script):
            return ""

    def test_warm_up_and_retry(self):
        sleep = unittest.mock.patch("RedditCrawler.time.sleep", lambda *_: None)
        sleep.start()
        self.addCleanup(sleep.stop)
        driver = self.FakeDriver()
        session = reddit.RedditSession(driver=driver, use_http=True, verbose=False)

        class Denied(requests.Session):
            def get(self, *args, **kwargs):
                raise requests.ConnectionError("403 from this network")

        session.http = Denied()
        answers = iter([None, {"kind": "Listing", "data": {"children": [], "after": None}}])
        session._json_from_page = lambda url: next(answers)

        data = session.get_json("https://www.reddit.com/r/kpop/top/.json?t=week", "kpop")
        self.assertEqual(data["kind"], "Listing")
        self.assertEqual(driver.visits, ["https://www.reddit.com/r/kpop/"])
        self.assertEqual(driver.refreshed, 1)
        self.assertTrue(session.warmed)

        # a second call reuses the warm session, no extra warm-up navigation
        answers2 = iter([{"kind": "Listing", "data": {"children": [], "after": None}}])
        session._json_from_page = lambda url: next(answers2)
        session.get_json("https://www.reddit.com/r/kpop/top/.json?t=day", "kpop")
        self.assertEqual(len(driver.visits), 1)

    def test_owned_driver_is_quit(self):
        driver = self.FakeDriver()
        session = reddit.RedditSession(driver=driver, use_http=False, verbose=False)
        session.close()
        self.assertFalse(driver.quit_called)   # caller owns this driver

        owned = reddit.RedditSession(use_http=False, verbose=False)
        owned.driver = self.FakeDriver()       # pretend the driver was created
        self.assertTrue(owned.own_driver)
        owned.close()
        self.assertTrue(owned.driver is None)


class Saving(unittest.TestCase):
    def test_append_dedupes(self):
        import tempfile
        import pandas as pd
        with open(FIXTURE, encoding="utf-8") as handle:
            post = json.load(handle)[0]["data"]["children"][0]["data"]
        frame = pd.DataFrame([reddit.submission_row(post)])
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "out.csv")
            reddit.save_csv(frame, path)
            reddit.save_csv(frame, path, append=True)
            again = pd.read_csv(path, encoding="utf-8-sig")
        self.assertEqual(len(again), 1)
        self.assertEqual(list(again.columns), reddit.COLUMNS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
