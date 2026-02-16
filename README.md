# Reddit Posting Tracker

Scrapes your Reddit post history and shows a summary of where and when you posted, sorted by recency.

Uses Chrome DevTools Protocol (CDP) to connect to your real Chrome browser, so Reddit sees a normal browsing session (no bot detection issues).

## Prerequisites

- **Python 3.10+**
- **Google Chrome** installed
- **Playwright** Python package

## Setup

```bash
pip install -r requirements.txt
playwright install chromium
```

## Usage

### 1. Start Chrome with remote debugging

Close any running Chrome windows first, then launch Chrome with the debugging flag:

```
chrome.exe --remote-debugging-port=9222
```

Chrome will open normally. Make sure you are **logged into Reddit** in this browser session.

### 2. Run the scraper

In a separate terminal:

```bash
python reddit_tracker.py
```

The script connects to Chrome, detects your Reddit username, scrapes your post history from `old.reddit.com`, and prints a summary table.

## Commands

| Command | Description |
|---------|-------------|
| `python reddit_tracker.py` | Scrape up to 100 posts (default) and display summary |
| `python reddit_tracker.py --limit 200` | Scrape up to 200 posts |
| `python reddit_tracker.py --limit 0` | Scrape all posts (unlimited) |
| `python reddit_tracker.py --cached` | Display results from the last scrape without connecting to Chrome |

## Output

The summary table shows each subreddit you posted in, the number of posts, the date of your most recent post there, and how many days ago that was. Subreddits are sorted by recency (longest gap first).

```
  User: ExampleUser
  Total posts: 89
  Last scraped: 2026-02-16T10:23:16+00:00

  Subreddit                Posts  Last Post    Days Ago
  -----------------------------------------------------
  r/python                     5  2026-02-15          1
  r/learnprogramming           3  2026-02-10          6
  ...
```

Scraped data is saved to `data/posts.json` and is merged with previous results on each run (deduplicated by permalink).

## Troubleshooting

**"Nothing listening on port 9222"** -- Chrome wasn't started with `--remote-debugging-port=9222`, or it's not running. Verify by opening `http://localhost:9222/json/version` in a browser tab.

**"Not logged in to Reddit"** -- You aren't logged into Reddit in the Chrome session. Log in at `reddit.com` in the Chrome window and run the script again.

**Port conflict** -- If another process uses port 9222, pick a different port in both the Chrome flag and the `CDP_PORT` constant in `reddit_tracker.py`.
