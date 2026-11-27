"""Reddit crawler: subreddit top listings -> posts + full comment trees.

2026-11 rewrite
---------------
The old flow (old.reddit.com DOM + Selenium) is dead: old.reddit answers 403
and the new UI only renders relative times ("6 days ago"), so exact timestamps
were impossible from the DOM.

What works today, verified 2026-11-27: Reddit's own JSON views.

    https://www.reddit.com/r/<sub>/top.json?t=week&limit=100&after=<fullname>
    https://www.reddit.com/r/<sub>/comments/<id>.json?limit=500&sort=top

They return the same data the website renders: ``created_utc`` (exact epoch
seconds), ``score``, ``body``, ``permalink`` and the nested ``replies`` tree.
Plain ``requests`` gets HTTP 403 from datacenter IPs, but a real Chrome that
loads www.reddit.com (and refreshes once if Reddit throws its login wall) gets
the JSON fine - so Selenium is the transport and the JSON is the parser input.
A signed-in Chrome profile (``--profile-dir`` / ``REDDIT_PROFILE_DIR``) is also
picked up when one is available, but the JSON views work signed out too.

Output columns (the repo's schema, plus a few provenance columns):
    post_detail, platform, post_like, post_created_time, post_source,
    author, post_title, subreddit, row_type

``post_created_time`` is the UTC timestamp as ``YYYY-MM-DD HH:MM:SS``.

Run:
    python RedditCrawler.py --subs kpop --max-posts 2 --out sample.csv
    python RedditCrawler.py                    # SubredditList.xlsx, top of week
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import shutil
import time
import warnings

import pandas as pd
import requests
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service

warnings.filterwarnings("ignore")

# CWD. Include / at the end.
PATH = ""
SUBREDDIT_FILE = "SubredditList.xlsx"
RESULT_FILE = "RedditCrawlerResults.csv"
CSV_ENCODING = "utf-8-sig"          # Excel-friendly
BASE = "https://www.reddit.com"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
COLUMNS = ["post_detail", "platform", "post_like", "post_created_time",
           "post_source", "author", "post_title", "subreddit", "row_type"]


# --- driver ----------------------------------------------------------------
def build_options(headless: bool = True, profile_dir: str | None = None,
                  window_size: str = "1400,1000") -> Options:
    options = Options()
    if headless:
        options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--window-size=" + window_size)
    options.add_argument("--lang=en-US")
    options.add_argument("--user-agent=" + USER_AGENT)
    profile_dir = profile_dir or os.environ.get("REDDIT_PROFILE_DIR")
    if profile_dir:
        options.add_argument("--user-data-dir=" + os.path.abspath(profile_dir))
        options.add_argument("--profile-directory=Default")
    return options


def create_driver(options: Options | None = None) -> webdriver.Chrome:
    """Selenium 4 Chrome driver (executable path goes through Service)."""
    options = options or build_options()
    candidates = [
        os.path.join(PATH, "chromedriver") if PATH else None,
        os.environ.get("CHROMEDRIVER_PATH"),
        shutil.which("chromedriver"),
    ]
    executable = next((p for p in candidates if p and os.path.isfile(p)), None)
    if executable:
        service = Service(executable_path=executable)
    else:
        try:
            from webdriver_manager.chrome import ChromeDriverManager
            service = Service(executable_path=ChromeDriverManager().install())
        except Exception as exc:  # noqa: BLE001 - fall back to Selenium Manager
            print(f"webdriver-manager unavailable ({exc}); using Selenium Manager")
            service = Service()
    try:
        return webdriver.Chrome(service=service, options=options)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            "Could not start Chrome. Install Chrome/ChromeDriver, or set "
            "CHROMEDRIVER_PATH to a matching chromedriver binary "
            f"(Selenium said: {str(exc)[:200]})"
        ) from exc


# --- transport -------------------------------------------------------------
class RedditSession:
    """Fetches Reddit JSON, over plain HTTP when allowed, else through Chrome."""

    def __init__(self, driver: webdriver.Chrome | None = None,
                 use_http: bool = True, headless: bool = True,
                 profile_dir: str | None = None, verbose: bool = True):
        self.driver = driver
        self.own_driver = driver is None
        self.use_http = use_http
        self.headless = headless
        self.profile_dir = profile_dir
        self.verbose = verbose
        self.http = requests.Session()
        self.http.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
        })
        self.warmed: set[str] = set()

    # -- drivers
    def _driver(self) -> webdriver.Chrome:
        if self.driver is None:
            self.driver = create_driver(build_options(
                headless=self.headless, profile_dir=self.profile_dir))
        return self.driver

    def _json_from_page(self, url: str):
        driver = self._driver()
        driver.get(url)
        time.sleep(1.0)
        text = driver.execute_script("return document.body ? document.body.innerText : ''")
        try:
            return json.loads(text)
        except ValueError:
            return None

    def _warm_up(self, subreddit: str | None) -> None:
        """Load the subreddit (or reddit home) once, then refresh.

        Reddit sometimes answers the first anonymous page view with a login
        wall; a reload clears it. Doing that once per subreddit is enough.
        """
        key = subreddit or "_home"
        if key in self.warmed:
            return
        driver = self._driver()
        target = f"{BASE}/r/{subreddit}/" if subreddit else BASE + "/"
        if self.verbose:
            print(f"  warming up session on {target}")
        driver.get(target)
        time.sleep(2.0)
        try:
            driver.refresh()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.5)
        self.warmed.add(key)

    def get_json(self, url: str, subreddit: str | None = None,
                 retries: int = 2):
        """Return parsed JSON for a Reddit .json URL, or None."""
        last_error = None
        if self.use_http:
            try:
                response = self.http.get(url, timeout=25)
                if response.status_code == 200:
                    return response.json()
                last_error = f"HTTP {response.status_code}"
            except (requests.RequestException, ValueError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"

        for attempt in range(retries):
            data = self._json_from_page(url)
            if data is not None:
                return data
            if self.verbose:
                print(f"  {url} did not return JSON (attempt {attempt + 1})")
            self._warm_up(subreddit)
            time.sleep(1.5 + random.random())
        if self.verbose:
            print(f"  !! could not fetch {url} ({last_error})")
        return None

    def close(self) -> None:
        if self.own_driver and self.driver is not None:
            self.driver.quit()
            self.driver = None


# --- URLs ------------------------------------------------------------------
def normalise_sub(sub: str) -> str:
    """'kpop', '/r/kpop', 'https://www.reddit.com/r/kpop/top/?t=day' -> 'kpop'."""
    sub = str(sub).strip().rstrip("/")
    if "reddit.com" in sub:
        sub = sub.split("reddit.com", 1)[1]
    parts = [p for p in sub.split("/") if p and p.lower() not in ("r", "top")]
    return parts[0] if parts else ""


def subreddit_url(sub: str, time_filter: str = "week", sort: str = "top") -> str:
    return f"{BASE}/r/{normalise_sub(sub)}/{sort}/.json?t={time_filter}&limit=100"


def thread_url(permalink: str, limit: int = 500) -> str:
    href = permalink if permalink.startswith("http") else BASE + permalink
    href = href.split("?")[0].rstrip("/")
    return f"{href}.json?limit={limit}&depth=10&sort=top&raw_json=1"


# --- parsing ---------------------------------------------------------------
def parse_reddit_time(value) -> str | None:
    """Epoch seconds or ISO-8601 -> 'YYYY-MM-DD HH:MM:SS' (UTC)."""
    if value is None or value == "":
        return None
    try:
        stamp = dt.datetime.fromtimestamp(float(value), dt.timezone.utc)
        return stamp.strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OSError):
        pass
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def iter_listing(session: RedditSession, sub: str, time_filter: str = "week",
                 max_posts: int = 0, pause: float = 1.2):
    """Yield submission dicts for a subreddit's top listing (paginated)."""
    url = subreddit_url(sub, time_filter)
    seen = 0
    after = None
    while url:
        if after:
            url = subreddit_url(sub, time_filter) + f"&after={after}"
        data = session.get_json(url, subreddit=normalise_sub(sub))
        if not data or "data" not in data:
            break
        children = data["data"].get("children", [])
        for child in children:
            post = child.get("data", {})
            if post.get("stickied"):
                continue
            yield post
            seen += 1
            if max_posts and seen >= max_posts:
                return
        after = data["data"].get("after")
        if not children or not after:
            return
        time.sleep(pause)


def flatten_comments(children, subreddit: str, post_title: str,
                     more_fetched: list | None = None):
    """Walk a comment listing (nested 'replies') into flat row dicts."""
    for child in children:
        kind = child.get("kind")
        data = child.get("data", {})
        if kind == "more":
            if more_fetched is not None:
                more_fetched.append(data.get("count", 0))
            continue
        if kind != "t1":
            continue
        body = (data.get("body") or "").strip()
        if body and body not in ("[deleted]", "[removed]"):
            yield {
                "post_detail": body,
                "platform": "Reddit",
                "post_like": data.get("score", 0),
                "post_created_time": parse_reddit_time(data.get("created_utc")),
                "post_source": BASE + data.get("permalink", ""),
                "author": data.get("author"),
                "post_title": post_title,
                "subreddit": subreddit,
                "row_type": "comment",
            }
        replies = data.get("replies")
        if isinstance(replies, dict):
            yield from flatten_comments(replies.get("data", {}).get("children", []),
                                        subreddit, post_title, more_fetched)


def submission_row(post: dict) -> dict:
    title = (post.get("title") or "").strip()
    selftext = (post.get("selftext") or "").strip()
    detail = f"{title}\n\n{selftext}".strip() if selftext else title
    return {
        "post_detail": detail,
        "platform": "Reddit",
        "post_like": post.get("score", 0),
        "post_created_time": parse_reddit_time(post.get("created_utc")),
        "post_source": BASE + post.get("permalink", ""),
        "author": post.get("author"),
        "post_title": title,
        "subreddit": post.get("subreddit"),
        "row_type": "submission",
    }


def scrape_thread(session: RedditSession, post: dict,
                  include_post: bool = True) -> pd.DataFrame:
    """Fetch one submission's JSON thread and return its rows."""
    rows = []
    if include_post:
        rows.append(submission_row(post))
    data = session.get_json(thread_url(post.get("permalink", "")),
                            subreddit=post.get("subreddit"))
    if isinstance(data, list) and len(data) >= 2:
        more = []
        rows.extend(flatten_comments(data[1].get("data", {}).get("children", []),
                                     post.get("subreddit"), post.get("title"),
                                     more))
        if more and session.verbose:
            print(f"    {sum(more)} more comments behind 'load more' "
                  f"({len(more)} nodes)")
    return pd.DataFrame(rows, columns=COLUMNS)


def scrape_subreddit(session: RedditSession, sub: str, time_filter: str = "week",
                     max_posts: int = 0, include_posts: bool = True,
                     pause: float = 1.5) -> pd.DataFrame:
    frames = []
    for index, post in enumerate(iter_listing(session, sub, time_filter, max_posts), 1):
        title = (post.get("title") or "")[:70]
        print(f"[{normalise_sub(sub)}] {index}. {title}")
        try:
            frame = scrape_thread(session, post, include_posts)
            print(f"    +{len(frame)} rows "
                  f"({int(post.get('num_comments') or 0)} comments on reddit)")
            frames.append(frame)
        except Exception as exc:  # noqa: BLE001
            print(f"    !! {type(exc).__name__}: {exc}")
        time.sleep(pause + random.random())
    if not frames:
        return pd.DataFrame(columns=COLUMNS)
    return pd.concat(frames, ignore_index=True)


# --- output ----------------------------------------------------------------
def save_csv(frame: pd.DataFrame, path: str, append: bool = False) -> pd.DataFrame:
    """Write results; with append, merge with the existing file and de-duplicate."""
    if append and os.path.isfile(path):
        old = pd.read_csv(path, encoding="utf-8-sig")
        for column in COLUMNS:
            if column not in old.columns:
                old[column] = None
        frame = pd.concat([old[COLUMNS], frame[COLUMNS]], ignore_index=True)
    frame = frame.drop_duplicates(subset=["post_source", "post_detail"])
    frame.to_csv(path, index=False, encoding=CSV_ENCODING)
    print(f"wrote {len(frame)} rows -> {path}")
    return frame


def load_subreddit_list(path: str = SUBREDDIT_FILE) -> list[str]:
    subs = pd.read_excel(PATH + path)
    return [normalise_sub(url) for url in subs["url"]]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Scrape subreddit posts and comments.")
    parser.add_argument("--subs", help="comma-separated subreddits (default: "
                                       f"{SUBREDDIT_FILE})")
    parser.add_argument("--time", default="week",
                        choices=["hour", "day", "week", "month", "year", "all"])
    parser.add_argument("--max-posts", type=int, default=0,
                        help="posts per subreddit (0 = all on the listing)")
    parser.add_argument("--out", default=RESULT_FILE)
    parser.add_argument("--append", action="store_true",
                        help="merge with the existing CSV instead of replacing it")
    parser.add_argument("--no-posts", action="store_true",
                        help="comments only (old behaviour)")
    parser.add_argument("--http", action="store_true",
                        help="plain requests only, never start Chrome")
    parser.add_argument("--headful", action="store_true")
    parser.add_argument("--profile-dir",
                        help="Chrome user-data-dir of a signed-in Reddit profile")
    args = parser.parse_args(argv)

    subs = ([normalise_sub(s) for s in args.subs.split(",") if s.strip()]
            if args.subs else load_subreddit_list())

    session = RedditSession(use_http=not args.http, headless=not args.headful,
                            profile_dir=args.profile_dir)
    if not args.http:
        try:   # fail early with a readable message instead of a traceback
            session._driver()
        except RuntimeError as exc:
            print(f"!! {exc}")
            print("   (--http skips Chrome but Reddit refuses datacenter IPs)")
            return 2
    try:
        frames = []
        for sub in subs:
            frame = scrape_subreddit(session, sub, args.time, args.max_posts,
                                     include_posts=not args.no_posts)
            frames.append(frame)
        result = (pd.concat(frames, ignore_index=True) if frames
                  else pd.DataFrame(columns=COLUMNS))
        if result.empty:
            print("no rows collected")
            return 1
        print(result[["post_created_time", "post_like", "author"]].head(8).to_string())
        save_csv(result, PATH + args.out, append=args.append)
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
