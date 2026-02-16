#!/usr/bin/env python3
"""Reddit Posting Tracker — scrapes your Reddit post history via CDP (Chrome DevTools Protocol).

Usage:
  1. Launch Chrome with:  chrome.exe --remote-debugging-port=9222
  2. Run this script:     python reddit_tracker.py
"""

import argparse
import json
import socket
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PwTimeout

SCRIPT_DIR = Path(__file__).resolve().parent
DATA_FILE = SCRIPT_DIR / "data" / "posts.json"
CDP_PORT = 9222


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ── Data layer ───────────────────────────────────────────────────────────────

def load_data():
    if DATA_FILE.exists():
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"username": None, "last_scraped": None, "posts": []}


def save_data(data):
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def merge_posts(existing, new_posts):
    """Merge new posts into existing list, deduplicating by permalink."""
    seen = {p["permalink"] for p in existing}
    merged = list(existing)
    for post in new_posts:
        if post["permalink"] not in seen:
            seen.add(post["permalink"])
            merged.append(post)
    return merged


# ── CDP connection ───────────────────────────────────────────────────────────

def wait_for_cdp():
    """Wait for Chrome's CDP endpoint to be reachable, or exit with instructions."""
    log(f"Checking CDP endpoint on port {CDP_PORT}...")

    # Quick TCP check
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(1)
    try:
        sock.connect(("127.0.0.1", CDP_PORT))
        sock.close()
        log("Port is open.")
    except (ConnectionRefusedError, OSError):
        sock.close()
        print(f"Error: Nothing listening on port {CDP_PORT}.")
        print()
        print("Start Chrome with remote debugging first:")
        print(f'  chrome.exe --remote-debugging-port={CDP_PORT}')
        print()
        print("Then run this script again.")
        sys.exit(1)

    # Verify HTTP endpoint
    cdp_url = f"http://localhost:{CDP_PORT}/json/version"
    log(f"Verifying HTTP endpoint: {cdp_url}")
    for attempt in range(10):
        try:
            resp = urllib.request.urlopen(cdp_url, timeout=3)
            info = resp.read().decode()
            log(f"CDP ready: {info[:120]}")
            return
        except Exception as e:
            if attempt == 0:
                log(f"  Waiting for HTTP... ({e})")
            time.sleep(0.5)

    print(f"Error: Port {CDP_PORT} is open but CDP HTTP endpoint is not responding.")
    print("Make sure Chrome was started with --remote-debugging-port=9222")
    sys.exit(1)


def connect_cdp(pw):
    """Connect Playwright to Chrome via CDP."""
    log("Connecting Playwright to Chrome via CDP...")
    browser = pw.chromium.connect_over_cdp(f"http://localhost:{CDP_PORT}")
    log(f"Connected. Contexts: {len(browser.contexts)}")
    return browser


# ── Auth helpers ─────────────────────────────────────────────────────────────

def detect_username(page):
    """Detect the logged-in username from old.reddit.com."""
    log("Navigating to old.reddit.com to detect login...")
    page.goto("https://old.reddit.com/", wait_until="domcontentloaded")
    log("Page loaded. Looking for logged-in user element...")
    try:
        user_el = page.wait_for_selector("span.user a", timeout=10_000)
        username = user_el.inner_text().strip()
        log(f"Found user element text: '{username}'")
        if username and username.lower() not in ("log in", "sign up", ""):
            return username
    except PwTimeout:
        log("Timed out waiting for user element (not logged in?)")
    return None


# ── Scraper ──────────────────────────────────────────────────────────────────

def parse_post_row(row):
    """Extract post data from a single .thing element on old.reddit.com."""
    try:
        subreddit_el = row.query_selector("a.subreddit")
        title_el = row.query_selector("a.title")
        time_el = row.query_selector("time")
        permalink_el = row.query_selector("a.comments, a.bylink")

        subreddit = subreddit_el.inner_text().strip() if subreddit_el else None
        title = title_el.inner_text().strip() if title_el else None
        timestamp = time_el.get_attribute("datetime") if time_el else None
        permalink = permalink_el.get_attribute("href") if permalink_el else None

        if not subreddit or not title:
            return None

        # Normalise subreddit to r/name format
        if not subreddit.startswith("r/"):
            subreddit = "r/" + subreddit

        # Normalise permalink to relative path
        if permalink and permalink.startswith("https://old.reddit.com"):
            permalink = permalink.replace("https://old.reddit.com", "")
        elif permalink and permalink.startswith("https://www.reddit.com"):
            permalink = permalink.replace("https://www.reddit.com", "")

        return {
            "subreddit": subreddit,
            "title": title,
            "timestamp": timestamp,
            "permalink": permalink or "",
        }
    except Exception:
        return None


def scrape_posts(page, username, limit):
    """Scrape submitted posts from old.reddit.com/user/{username}/submitted/."""
    posts = []
    url = f"https://old.reddit.com/user/{username}/submitted/"
    page_num = 0

    while True:
        page_num += 1
        log(f"Scraping page {page_num}... ({len(posts)} posts so far)")
        page.goto(url, wait_until="domcontentloaded")

        rows = page.query_selector_all("#siteTable > .thing.link")
        if not rows:
            break

        for row in rows:
            post = parse_post_row(row)
            if post:
                posts.append(post)
            if limit > 0 and len(posts) >= limit:
                break

        if limit > 0 and len(posts) >= limit:
            break

        # Find "next" page link
        next_btn = page.query_selector("span.next-button a")
        if next_btn:
            next_url = next_btn.get_attribute("href")
            if next_url:
                url = next_url
            else:
                break
        else:
            break

    log(f"Scraping complete. Got {len(posts)} posts.")
    return posts


# ── CLI output ───────────────────────────────────────────────────────────────

def print_summary(data):
    posts = data.get("posts", [])
    if not posts:
        print("No posts found.")
        return

    now = datetime.now(timezone.utc)

    # Aggregate by subreddit
    subs = {}
    for p in posts:
        sub = p["subreddit"]
        ts = p.get("timestamp")
        if ts:
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            except ValueError:
                dt = None
        else:
            dt = None

        if sub not in subs:
            subs[sub] = {"count": 0, "last": None}
        subs[sub]["count"] += 1
        if dt and (subs[sub]["last"] is None or dt > subs[sub]["last"]):
            subs[sub]["last"] = dt

    # Sort by days since last post, descending (longest gap first)
    def sort_key(item):
        last = item[1]["last"]
        if last is None:
            return float("inf")
        return (now - last).total_seconds()

    sorted_subs = sorted(subs.items(), key=sort_key)

    # Print header
    header = f"{'Subreddit':<24} {'Posts':>5}  {'Last Post':<12} {'Days Ago':>8}"
    print()
    print(f"  User: {data.get('username', '?')}")
    print(f"  Total posts: {len(posts)}")
    if data.get("last_scraped"):
        print(f"  Last scraped: {data['last_scraped']}")
    print()
    print(f"  {header}")
    print(f"  {'-' * len(header)}")

    for sub, info in sorted_subs:
        count = info["count"]
        if info["last"]:
            last_str = info["last"].strftime("%Y-%m-%d")
            days_ago = (now - info["last"]).days
            days_str = str(days_ago)
        else:
            last_str = "unknown"
            days_str = "?"
        print(f"  {sub:<24} {count:>5}  {last_str:<12} {days_str:>8}")

    print()


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Reddit Posting Tracker")
    parser.add_argument(
        "--limit", type=int, default=100,
        help="Max posts to scrape (0 = unlimited, default: 100)",
    )
    parser.add_argument(
        "--cached", action="store_true",
        help="Show results from last scrape without re-scraping",
    )
    args = parser.parse_args()

    data = load_data()

    # --cached: just display and exit
    if args.cached:
        if not data.get("posts"):
            print("No cached data. Run without --cached first.")
            sys.exit(1)
        print_summary(data)
        return

    # Connect to Chrome via CDP
    wait_for_cdp()

    with sync_playwright() as pw:
        browser = connect_cdp(pw)
        context = browser.contexts[0]
        page = context.new_page()

        # Detect username
        username = detect_username(page)

        if not username:
            print("Not logged in to Reddit in this Chrome session.")
            print("Log in to Reddit in the Chrome window, then run this script again.")
            page.close()
            browser.close()
            return

        log(f"Logged in as: {username}")
        log(f"Scraping posts (limit={args.limit or 'unlimited'})...")

        new_posts = scrape_posts(page, username, args.limit)
        log("Closing browser connection...")
        page.close()
        browser.close()

        if new_posts:
            data["username"] = username
            data["last_scraped"] = datetime.now(timezone.utc).isoformat()
            data["posts"] = merge_posts(data.get("posts", []), new_posts)
            save_data(data)
            log(f"Scraped {len(new_posts)} posts ({len(data['posts'])} total after dedup).")
        else:
            log("No new posts found.")

    print_summary(data)


if __name__ == "__main__":
    main()
