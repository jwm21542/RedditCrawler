# RedditCrawler
### Because Reddit API is so difficult to acquire, I created a Reddit web crawler/scraper using Selenium to pull comments and comment info from specified subreddits.

### Required Libaries:
- Selenium
- Webdriver Manager
- user_agent

```
pip install webdriver-manager
pip install -U selenium
pip install -U user_agent
```
### Usage:
You can use either the Jupyter notebook file or run the py file from the terminal. To run the py file you will need to update the PATH variable.

The list of subreddits you want to scrape is stored to and called from the SubredditList.xlsx file. You can add or remove from the list as you need to. 

Currently we can only scrape from the last hour, day, week, year, and alltime of the subreddit due to how Reddit website is configured. Change the following line according to how long of a timeframe you require :
```
subreddit_url = f'{sub}/top/?t=week'
```
Instead of 'week' here, put 'hour', 'day', 'year', or 'all'.

### Using ChromeDriver: 
Make sure you have downloaded the latest ChromeDriver file, which you can find [here](https://chromedriver.chromium.org/getting-started), make sure to get the correct one for your OS and Chrome version. It may be necessary to update your Chrome as well.

On line 48, 90 of py file you will see the following line : 
```
driver = webdriver.Chrome(options=options, executable_path=ChromeDriverManager().install())
```

This is to create a driver instance in **Linux**. You will have to change this line if your OS is NOT linux. 

For example, this would be what you would change it to in **Windows**:
```
# Specify the path to the ChromeDriver executable if not added to PATH
chrome_driver_path = 'path/to/chromedriver.exe'

# Create ChromeDriver instance
driver = webdriver.Chrome(executable_path=chrome_driver_path)
```

As reference, please view the file RedditCrawlerResults.csv for what a resulting file would look like.

# 레딧 크롤러
### 레딧 API를 받기 힘들다. API 대신 지정된 서브레딧에서 댓글 및 댓글 정보를 가져오기 위해 Selenium을 사용한 레딧 웹 크롤러/스크래퍼를 만들었습니다.

### 필요한 라이브러리:
- Selenium
- Webdriver Manager
- user_agent

```
pip install webdriver-manager
pip install -U selenium
pip install -U user_agent
```
### 사용법:
주피터 노트북 파일을 사용하거나 터미널에서 py 파일을 실행할 수 있습니다. py 파일을 실행하려면 PATH 변수를 업데이트해야 합니다.

스크랩하려는 서브레딧 목록은 SubredditList.xlsx 파일에 저장되고 호출됩니다. 필요에 따라 목록을 추가하거나 제거할 수 있습니다.

현재 Reddit 웹사이트의 구성에 따라 마지막 1시간, 1일, 1주, 1년, 그리고 영원히(subreddit의 모든 시간)에서만 스크랩할 수 있습니다. 필요한 시간 범위에 따라 다음 줄을 변경하세요: 
```
subreddit_url = f'{sub}/top/?t=week'
```
여기서 'week' 대신에 'hour', 'day', 'year', 또는 'all'을 넣으세요.


### ChromeDriver 사용전: 
최신 ChromeDriver 파일을 다운로드했는지 확인하세요. 여기에서 찾을 수 있습니다. 사용 중인 OS 및 Chrome 버전에 맞는 것을 가져오세요. Chrome을 업데이트해야 할 수도 있습니다.

py 파일의 48, 90번째 줄에서 다음 줄을 볼 수 있습니다:
```
driver = webdriver.Chrome(options=options, executable_path=ChromeDriverManager().install())
```

이것은 **리눅스**에서 드라이버 인스턴스를 만드는 것입니다. 사용 중인 OS가 리눅스가 아닌 경우 이 줄을 변경해야 합니다.

예를 들어, **윈도우**에서는 다음과 같이 변경해야 합니다:
```
# Specify the path to the ChromeDriver executable if not added to PATH
chrome_driver_path = 'path/to/chromedriver.exe'

# Create ChromeDriver instance
driver = webdriver.Chrome(executable_path=chrome_driver_path)
```

참고로, 결과 파일이 어떻게 보일지 RedditCrawlerResults.csv 파일을 확인해주세요.

---

## Current status (2026-11-27) — scraping works again

The DOM route is dead: `old.reddit.com` answers **403** (login-wall "Blocked" page) and the new
`www.reddit.com` UI renders only relative times ("6 days ago"), so exact timestamps were gone.
Reddit's own JSON views work and carry everything the site renders:

```
https://www.reddit.com/r/<sub>/top.json?t=week&limit=100&after=<fullname>
https://www.reddit.com/r/<sub>/comments/<id>.json?limit=500&depth=10&sort=top&raw_json=1
```

- `created_utc` — exact epoch seconds → `post_created_time` as `YYYY-MM-DD HH:MM:SS` (UTC)
- `score` → `post_like`, `body` → `post_detail`, `permalink` → `post_source`
- nested `replies` are walked recursively; `more` nodes are counted and reported
  ("N more comments behind 'load more'"), not silently dropped

**Transport.** Plain `requests` gets 403 from datacenter IPs, while a real Chrome that loads
`www.reddit.com` (and refreshes once if Reddit shows its login wall) receives the JSON. So
`RedditSession` tries `requests` first and falls back to Selenium, warming the session on the
subreddit page before asking for `.json`. A signed-in profile is optional
(`--profile-dir` / `REDDIT_PROFILE_DIR`); the JSON views also work signed out.

Output keeps the original columns and adds provenance:

```
post_detail, platform, post_like, post_created_time, post_source,
author, post_title, subreddit, row_type      # row_type: submission | comment
```

Each submission contributes one `submission` row (title + self text, its score and timestamp)
followed by its `comment` rows. `--no-posts` restores the old comments-only shape.

### Usage

```
pip install -r requirements.txt

python RedditCrawler.py --subs kpop --max-posts 2 --out sample.csv   # live test
python RedditCrawler.py                                             # SubredditList.xlsx
python RedditCrawler.py --time day --append                         # add to the existing CSV
```

`--http` skips Chrome (fast, but Reddit 403s server IPs), `--headful` shows the browser,
`--max-posts N` caps posts per subreddit.

### The dataset

`RedditCrawlerResults.csv` (the repaired 1,080-row file) is untouched. New collections are written
to a separate file by default (`--out`), and `--append` merges into an existing file with
de-duplication on `post_source` + `post_detail`.

### Verified

- 2026-11-27, live in Chrome: `/r/kpop/top.json?t=week` returned posts with `created_utc`
  (`1795224291` → `2026-11-21 01:24:51`), `score` 1927, `num_comments` 56; the thread JSON for
  `1y1kjco` returned comments with `body`, `score` 442/432 and exact `created_utc`, plus a
  `more` node with 23 comments — all parsed by the new code.
- `python -m tests.test_parse` — 15 checks: thread parsing, nested replies and `more` nodes,
  timestamps, URL normalisation, listing pagination via `after`, the Chrome fallback/warm-up,
  append de-duplication — over a trimmed copy of that live JSON.
- Not verified here: a full run in Chrome, because this box has no Chrome binary; from a
  datacenter IP both `requests` and `old.reddit.com` are refused (403), which is why the browser
  path exists.

### 한국어 요약

- `old.reddit.com` DOM 수집은 403/상대시간 때문에 더 이상 쓸 수 없습니다. Reddit JSON 뷰
  (`/r/<sub>/top.json`, `/r/<sub>/comments/<id>.json`)로 바꿨고, 정확한 시각·점수·본문·URL을 그대로 받습니다.
- 서버 IP에서는 `requests` 가 403 이라, 실제 Chrome 이 www.reddit.com 을 한 번 열고(필요하면 새로고침)
  JSON 을 읽는 방식을 기본으로 합니다. 로그인 프로필은 선택 사항입니다.
- 댓글 트리는 재귀적으로 모두 긁고, "load more" 뒤에 남은 댓글 수는 로그로 알려 줍니다.
- 기존 `RedditCrawlerResults.csv`(1,080행)는 건드리지 않고 새 파일로 저장합니다.
