import os
import smtplib
import requests
import urllib.parse
import json
import time
import re
import html as html_lib
import calendar
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from dotenv import load_dotenv
import feedparser
import hashlib
import difflib

load_dotenv()

GMAIL_USER = os.getenv("GMAIL_USER")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD")
RECIPIENT_EMAIL = os.getenv("RECIPIENT_EMAIL", GMAIL_USER)

# Deduplication cache
CACHE_FILE = "sent_items.json"
DEDUP_DAYS = 7  # Don't resend items from the past 7 days


# ---------------------------------------------------------------------------
# Cache management for deduplication
# ---------------------------------------------------------------------------
def hash_item(item_data):
    """Generate a hash for an item to track if it's been sent before."""
    item_str = json.dumps(item_data, sort_keys=True)
    return hashlib.md5(item_str.encode()).hexdigest()

def load_cache():
    """Load the cache of previously sent items."""
    if not os.path.exists(CACHE_FILE):
        return {}
    try:
        with open(CACHE_FILE, 'r') as f:
            return json.load(f)
    except:
        return {}

def save_cache(cache):
    """Save the cache of sent items."""
    with open(CACHE_FILE, 'w') as f:
        json.dump(cache, f, indent=2)

def is_item_new(item_hash, cache):
    """Check if an item is new (not sent in the past DEDUP_DAYS days)."""
    if item_hash not in cache:
        return True
    sent_date = datetime.fromisoformat(cache[item_hash])
    days_ago = (datetime.now() - sent_date).days
    return days_ago >= DEDUP_DAYS

def similarity_ratio(a, b):
    """Calculate similarity between two strings (0-1, higher = more similar)."""
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()

def is_duplicate_in_list(item, existing_items, threshold=0.75):
    """Check if item is similar to any item already in the list."""
    title_key = next((k for k in ['title', 'name'] if k in item), None)
    if not title_key:
        return False

    item_title = item.get(title_key, "").lower()
    for existing in existing_items:
        existing_title = existing.get(title_key, "").lower()
        if similarity_ratio(item_title, existing_title) >= threshold:
            return True
    return False

def filter_new_items(items, key_fields, cache, local_dedup=True):
    """Filter items: remove cache-tracked + local duplicates."""
    new_items = []
    seen_this_run = []

    for item in items:
        # Check against global cache (7-day dedup)
        hash_data = {k: item.get(k) for k in key_fields if k in item}
        item_hash = hash_item(hash_data)
        if not is_item_new(item_hash, cache):
            continue

        # Check against local duplicates in this run (similarity-based)
        if local_dedup and is_duplicate_in_list(item, seen_this_run, threshold=0.75):
            continue

        seen_this_run.append(item)
        new_items.append((item, item_hash))

    return new_items

# ---------------------------------------------------------------------------
# 1. Hugging Face — trending models & spaces (agentic AI search)
# ---------------------------------------------------------------------------
def fetch_huggingface_trending():
    results = []
    endpoints = [
        ("Model", "https://huggingface.co/api/models?search=agentic+AI&sort=lastModified&direction=-1&limit=6"),
        ("Space", "https://huggingface.co/api/spaces?search=AI+agent&sort=lastModified&direction=-1&limit=6"),
    ]
    for kind, url in endpoints:
        try:
            r = requests.get(url, timeout=10)
            if r.status_code == 200:
                for item in r.json()[:5]:
                    item_id = item.get("modelId") or item.get("id", "")
                    base = "spaces/" if kind == "Space" else ""
                    results.append({
                        "type": kind,
                        "name": item_id,
                        "link": f"https://huggingface.co/{base}{item_id}",
                    })
        except Exception as e:
            print(f"  HF {kind} error: {e}")
    return results


# ---------------------------------------------------------------------------
# 2. Major model releases — big labs, shown FIRST in the digest
#    Signals: (a) official lab announcement feeds, (b) Anthropic sitemap,
#             (c) press fallback for labs without a readable feed,
#             (d) brand-new model repos on the labs' Hugging Face orgs.
# ---------------------------------------------------------------------------
MAJOR_RELEASE_WINDOW_DAYS = 3   # only items published/created this recently
HF_MAX_REPOS_PER_ORG = 3
MAJOR_KEY_FIELDS = ['kind', 'lab', 'dedup_id']   # dedup-cache key
HTTP_TIMEOUT = 15
HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; feed-reader)"}

# (lab label, feed URL, strict)
# strict=True  -> general corporate newsroom: needs a known model family
# strict=False -> AI-dedicated lab feed: looser title rules are safe
LAB_FEEDS = [
    ("OpenAI",    "https://openai.com/news/rss.xml",              False),
    ("Google",    "https://deepmind.google/blog/rss.xml",         False),
    ("Google",    "https://blog.google/products/gemini/rss/",     False),
    ("Google",    "https://blog.google/technology/ai/rss/",       False),
    ("Mistral AI", "https://mistral.ai/rss.xml",                  False),
    ("Qwen / Alibaba", "https://qwenlm.github.io/blog/index.xml", False),
    ("Meta",      "https://about.fb.com/news/feed/",              True),
    ("Microsoft", "https://blogs.microsoft.com/feed/",            True),
    ("Microsoft", "https://azure.microsoft.com/en-us/blog/feed/", True),
    ("NVIDIA",    "https://blogs.nvidia.com/feed/",               True),
    ("Amazon",    "https://www.aboutamazon.com/news/rss",         True),
    ("Amazon",    "https://aws.amazon.com/blogs/aws/feed/",       True),
]

# Backup signal for every lab (and the only one for labs that block automated
# readers, e.g. xAI): fast-moving press / aggregator headlines naming a model
# family. Dropped when an official post already covers the same model.
PRESS_FEEDS = [
    ("Hacker News",  "https://hnrss.org/frontpage"),
    ("TechCrunch",   "https://techcrunch.com/category/artificial-intelligence/feed/"),
    ("The Verge",    "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
    ("The Decoder",  "https://the-decoder.com/feed/"),
    ("Ars Technica", "https://arstechnica.com/ai/feed/"),
    ("VentureBeat",  "https://venturebeat.com/category/ai/feed/"),
]
# model family (regex, matched on the family name in a headline) -> lab
PRESS_FAMILY_TO_LAB = [
    (r"claude", "Anthropic"),
    (r"gpt|o[1-9]|sora|dall[- ]?e", "OpenAI"),
    (r"gemini|[a-z]*gemma|veo|imagen|lyria|nano banana|alpha[a-z]+", "Google"),
    (r"llama", "Meta"),
    (r"phi", "Microsoft"),
    (r"grok", "xAI"),
    (r"mistral|codestral|devstral|magistral|pixtral|voxtral|ministral", "Mistral AI"),
    (r"nova|titan", "Amazon"),
    (r"nemotron", "NVIDIA"),
    (r"qwen|qwq|qvq", "Qwen / Alibaba"),
    (r"deepseek", "DeepSeek"),
    (r"kimi", "Moonshot AI"),
    (r"glm", "Zhipu AI"),
    (r"ernie", "Baidu"),
    (r"hunyuan", "Tencent"),
]

# Hugging Face orgs of the same labs (open-weight drops)
LAB_HF_ORGS = [
    ("openai",      "OpenAI"),
    ("google",      "Google"),
    ("meta-llama",  "Meta"),
    ("facebook",    "Meta"),
    ("microsoft",   "Microsoft"),
    ("mistralai",   "Mistral AI"),
    ("nvidia",      "NVIDIA"),
    ("amazon",      "Amazon"),
    ("apple",       "Apple"),
    ("xai-org",     "xAI"),
    ("deepseek-ai", "DeepSeek"),
    ("Qwen",        "Qwen / Alibaba"),
    ("moonshotai",  "Moonshot AI"),
    ("zai-org",     "Zhipu AI"),
    ("CohereLabs",  "Cohere"),
    ("01-ai",       "01.AI"),
]

# --- headline classifier (rule-based; see tests/test_release_detector.py) ---
_FAMILY = (
    r"(?:claude|gpt|o[1-9]|sora|dall[- ]?e|gemini|[a-z]*gemma|veo|imagen|lyria|"
    r"nano banana|alpha[a-z]+|llama|phi|grok|mistral|codestral|devstral|"
    r"magistral|pixtral|voxtral|ministral|nova|titan|nemotron|qwen|qwq|qvq|"
    r"deepseek|kimi|glm|ernie|hunyuan)"
)
_VERSION = r"(?!20\d\d\b)v?\d+(?:\.\d+)*[a-z]?"
_RE_FAMILY = re.compile(rf"\b{_FAMILY}\b", re.I)
# "Claude Fable 5.2", "GPT-Live-1.2", "Gemini 4", "GLM-5.4"
_RE_FAMILY_VERSION = re.compile(rf"\b{_FAMILY}(?:[ -][A-Za-z]+){{0,2}}[ -]?{_VERSION}(?![\w%])", re.I)
_RE_LAUNCH = re.compile(
    r"\b(introducing|announcing|announces|unveil\w*|launch\w*|releas\w*|debut\w*|"
    r"now available|generally available|is here|rolls? out|rolling out)\b", re.I)
# Title *starts* with "<Name> <version>" — catches families not listed above
_RE_NAME_VERSION_START = re.compile(
    rf"^(?:Introducing |Announcing )?[A-Z][\w.]*(?:[ -][A-Z][\w.]*){{0,2}}[ -]{_VERSION}(?![\w%])")
# Title starts with "<FamilyName>: ..."  e.g. "CellGemma: Predicting ..."
_RE_FAMILY_COLON_START = re.compile(rf"^(?:[A-Z][\w-]* )?{_FAMILY}(?: [A-Z][\w-]*)?:", re.I)
_RE_NEGATIVE = re.compile(
    r"^(how|why|what|when|where|inside|behind|\d+ )\b|year in review|highlights|"
    r"\bhelping\b|\bcustomers?\b|\btrends?\b|\btips\b|deprecat|case study|"
    r"\b(lawsuit|sues?|sued|court|ban(s|ned)?)\b", re.I)


def looks_like_model_release(title, strict=False):
    """Heuristic: does this headline announce a new model?

    strict=True is for noisy sources (corporate newsrooms, press) and requires
    a known model family. Precision is favoured over recall there.
    """
    title = " ".join((title or "").split())
    if not title or _RE_NEGATIVE.search(title):
        return False
    family = _RE_FAMILY.search(title)
    family_version = _RE_FAMILY_VERSION.search(title)
    launch = _RE_LAUNCH.search(title)
    if family and launch:
        return True
    if family_version and family_version.start() == 0:    # headline leads with the model
        return True
    if strict:
        return False
    return bool(
        family_version
        or _RE_NAME_VERSION_START.search(title)
        or _RE_FAMILY_COLON_START.search(title)
    )


def _http_get(url):
    r = requests.get(url, headers=HTTP_HEADERS, timeout=HTTP_TIMEOUT)
    r.raise_for_status()
    return r


def _entry_datetime(entry):
    t = entry.get("published_parsed") or entry.get("updated_parsed")
    if not t:
        return None
    return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc)


def _norm_title(title):
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def _lab_for_family(family):
    for pattern, lab in PRESS_FAMILY_TO_LAB:
        if re.fullmatch(pattern, family, re.I):
            return lab
    return None


def _model_keys(title):
    """Normalised model names in a headline, e.g. {'gpt live 1 2', 'gemini 4'}.
    Falls back to bare family names when no version is given."""
    keys = {_norm_title(m.group(0)) for m in _RE_FAMILY_VERSION.finditer(title)}
    return keys or {_norm_title(m.group(0)) for m in _RE_FAMILY.finditer(title)}


SUMMARY_MAX_CHARS = 240


def _clean_text(raw):
    """HTML/entity-laden text -> one plain line."""
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", raw or "", flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(html_lib.unescape(text).split())


def _shorten(text, limit=SUMMARY_MAX_CHARS):
    """Keep whole sentences up to `limit`; otherwise cut at a word boundary."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    head = text[:limit]
    ends = [m.end() for m in re.finditer(r"[.!?](?=\s)", head)]
    if ends and ends[-1] >= 60:
        return head[:ends[-1]]
    return head.rsplit(" ", 1)[0].rstrip(",;:—-") + "…"


_TITLE_STOPWORDS = {
    "introducing", "announcing", "announces", "launches", "launch", "releases",
    "with", "from", "that", "this", "your", "model", "models", "more", "into",
}


def _is_useful_summary(summary, title):
    """Reject alt-text, title echoes and generic site taglines: a summary must
    be a real sentence and mention at least one distinctive word of the title."""
    if len(summary) < 50 or re.match(r"(an? )?(hero )?(image|photo|illustration|logo)\b", summary, re.I):
        return False
    if _norm_title(summary) == _norm_title(title):
        return False
    words = {w for w in re.findall(r"[a-z0-9][a-z0-9.\-]{2,}", title.lower())
             if (len(w) >= 4 or any(c.isdigit() for c in w)) and w not in _TITLE_STOPWORDS}
    low = summary.lower()
    return not words or any(w.strip(".-") in low for w in words)


def _feed_summary(entry):
    summary = _shorten(_clean_text(entry.get("summary", "")))
    return summary if _is_useful_summary(summary, entry.get("title", "")) else ""


def _page_description(page, title):
    """Publisher-written description: meta tags first, then the first body
    paragraph that is actually about the headline."""
    candidates = []
    for pattern in (
        r'<meta[^>]+(?:property|name)="(?:og:description|description|twitter:description)"[^>]+content="([^"]+)"',
        r'<meta[^>]+content="([^"]+)"[^>]+(?:property|name)="(?:og:description|description|twitter:description)"',
    ):
        candidates += re.findall(pattern, page, re.I)
    candidates += re.findall(r"<p\b[^>]*>(.*?)</p>", page, re.S | re.I)[:40]
    for raw in candidates:
        text = _clean_text(raw)
        if len(text) >= 80 or raw in candidates[:6]:
            summary = _shorten(text)
            if _is_useful_summary(summary, title):
                return summary
    return ""


def summarize_model_card(readme):
    """First sentence(s) of real prose in a Hugging Face model card."""
    text = re.sub(r"\A\s*---\n.*?\n---\s*\n", "", readme or "", count=1, flags=re.S)  # YAML header
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)            # images
    text = re.sub(r"\[\s*\]\([^)]*\)", " ", text)                 # badge links left empty
    text = re.sub(r"<[^>]+>", " ", text)                          # inline HTML
    for para in re.split(r"\n\s*\n", text):
        lines = [l.strip() for l in para.splitlines() if l.strip()]
        if not lines or any(l.startswith(("#", "|", "- ", "* ", ">", "1.")) for l in lines):
            continue
        prose = " ".join(lines)
        prose = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", prose)   # [text](url) -> text
        prose = re.sub(r"[*_`]+", "", prose)
        prose = " ".join(html_lib.unescape(prose).split())
        if re.search(r"\s[·|•]\s.*\s[·|•]\s", prose):             # navigation / link bar
            continue
        if len(prose) >= 40 and len(re.findall(r"[A-Za-z]{3,}", prose)) >= 6:
            return _shorten(prose)
    return ""


_CARD_BOILERPLATE = re.compile(
    r"check out the configuration reference|bootstrapped with|"
    r"more information needed|model card (has been )?automatically generated", re.I)


def summarize_hf_card(readme):
    """Description of a Hugging Face model or Space: the author's own
    `short_description` if set, otherwise the card's first prose paragraph."""
    header = re.match(r"\A\s*---\n(.*?)\n---", readme or "", flags=re.S)
    if header:
        short = re.search(r"^short_description:\s*(.+)$", header.group(1), re.M)
        if short:
            text = short.group(1).strip().strip("\"'")
            if len(text) >= 15:
                return _shorten(text)
    summary = summarize_model_card(readme)
    return "" if _CARD_BOILERPLATE.search(summary) else summary


def enrich_hf_trending(items):
    """Add a description to each trending model / Space being sent."""
    for item in items:
        if item.get("summary"):
            continue
        base = "spaces/" if item["type"] == "Space" else ""
        try:
            time.sleep(0.3)   # be polite: Hugging Face rate-limits bursts

            readme = _http_get(f"https://huggingface.co/{base}{item['name']}/raw/main/README.md").text
            item["summary"] = summarize_hf_card(readme[:20000])
        except Exception as e:
            print(f"  Summary unavailable [{item['name'][:50]}]: {e}")
    return items


def enrich_blog_summaries(posts):
    """Some feeds (e.g. Google DeepMind) ship no summary: use the article's
    own description instead."""
    for post in posts:
        if post.get("summary") or not post.get("link", "").startswith("http"):
            continue
        try:
            post["summary"] = _page_description(_http_get(post["link"]).text[:300000], post["title"])
        except Exception as e:
            print(f"  Summary unavailable [{post['title'][:50]}]: {e}")
    return posts


def summarize_release_notes(notes_html):
    """1–2 lines from a GitHub release body: the first few changelog bullets,
    or the first paragraph when the notes are prose."""
    body = re.sub(r"<h[1-6]\b.*?</h[1-6]>", " ", notes_html or "", flags=re.S | re.I)
    bullets = []
    for raw in re.findall(r"<li\b[^>]*>(.*?)</li>", body, re.S | re.I):
        text = _clean_text(raw)
        text = re.sub(r"\s+by @[\w-]+.*$", "", text)               # "... by @user in #123"
        text = re.sub(r"\s*\(?(#\d+|https?://\S+)\)?$", "", text).strip(" .;")
        if len(text) < 12 or text.startswith("@") or "first contribution" in text.lower():
            continue
        bullets.append(text)
    if bullets:
        summary = bullets[0]
        for extra in bullets[1:3]:
            if len(summary) + len(extra) + 2 > SUMMARY_MAX_CHARS:
                break
            summary += "; " + extra
        return _shorten(summary)
    for raw in re.findall(r"<p\b[^>]*>(.*?)</p>", body, re.S | re.I) or [body]:
        text = _clean_text(raw)
        if len(text) >= 30 and not text.lower().startswith("full changelog"):
            return _shorten(text)
    return ""


def enrich_major_summaries(items):
    """Fill in a 1–2 line description for each item that lacks one, taken from
    the publisher's own text (article meta description / model card)."""
    for item in items:
        if item.get("summary"):
            continue
        try:
            if item["kind"] == "Open weights":
                time.sleep(0.3)   # be polite: Hugging Face rate-limits bursts
                readme = _http_get(f"https://huggingface.co/{item['title']}/raw/main/README.md").text
                item["summary"] = summarize_hf_card(readme[:20000])
            else:
                item["summary"] = _page_description(_http_get(item["link"]).text[:300000], item["title"])
        except Exception as e:
            print(f"  Summary unavailable [{item['title'][:50]}]: {e}")
        if not item.get("summary") and item["kind"] == "Open weights":
            tags = [t for t in item.get("tags", []) if ":" not in t][:4]
            if item.get("task") or tags:
                item["summary"] = "Model card has no description. Tags: " + ", ".join(
                    ([item["task"]] if item.get("task") else []) + [t for t in tags if t != item.get("task")])
    return items


def _announcement(lab, title, link, published, via=None, summary=""):
    title = " ".join(title.split())
    return {
        "summary": summary,
        "kind": "Press report" if via else "Announcement",
        "lab": lab,
        # dedup-cache id: press reports are keyed by model so that a second
        # outlet covering the same launch tomorrow is not sent again
        "dedup_id": "press:" + "|".join(sorted(_model_keys(title))) if via else _norm_title(title),
        "title": title,
        "link": link,
        "date": published.strftime("%b %d"),
        "published": published.isoformat(),
        "via": via,
    }


def fetch_anthropic_announcements(cutoff):
    """Anthropic publishes no RSS feed: use the sitemap, then confirm each
    candidate's real publish date from the article page (sitemap lastmod also
    changes when old posts are edited)."""
    items = []
    sitemap = _http_get("https://www.anthropic.com/sitemap.xml").text
    pairs = re.findall(
        r"<loc>(https://www\.anthropic\.com/news/[^<]+)</loc>\s*<lastmod>([^<]+)</lastmod>", sitemap)
    recent = []
    for url, lastmod in pairs:
        try:
            modified = datetime.fromisoformat(lastmod.replace("Z", "+00:00"))
        except ValueError:
            continue
        if modified >= cutoff:
            recent.append((modified, url))
    recent.sort(reverse=True)   # most recently touched first
    for _, url in recent[:25]:
        try:
            page = _http_get(url).text
            t = re.search(r'property="og:title" content="([^"]+)"', page)
            d = re.search(r'article:published_time" content="([^"]+)"', page)
            if not t or not d:
                continue
            published = datetime.fromisoformat(d.group(1).replace("Z", "+00:00"))
            # published_time is date-only (midnight UTC): compare by calendar day
            if published.date() < cutoff.date():
                continue
            title = html_lib.unescape(t.group(1))
            if looks_like_model_release(title):
                items.append(_announcement("Anthropic", title, url, published,
                                           summary=_page_description(page, title)))
        except Exception as e:
            print(f"  Anthropic page error [{url}]: {e}")
    return items


def fetch_lab_announcements(cutoff):
    items = []
    for lab, url, strict in LAB_FEEDS:
        try:
            feed = feedparser.parse(_http_get(url).content)
            for entry in feed.entries[:40]:
                published = _entry_datetime(entry)
                title = entry.get("title", "")
                if not published or published < cutoff:
                    continue
                if looks_like_model_release(title, strict=strict):
                    items.append(_announcement(lab, title, entry.get("link", "#"), published,
                                               summary=_feed_summary(entry)))
        except Exception as e:
            print(f"  Lab feed error [{lab} | {url}]: {e}")
    return items


def fetch_press_announcements(cutoff):
    items = []
    for outlet, url in PRESS_FEEDS:
        try:
            feed = feedparser.parse(_http_get(url).content)
            for entry in feed.entries[:40]:
                published = _entry_datetime(entry)
                title = entry.get("title", "")
                if not published or published < cutoff:
                    continue
                family = _RE_FAMILY.search(title)
                lab = _lab_for_family(family.group(0)) if family else None
                # press writes about existing models constantly (benchmarks,
                # reviews), so a launch verb is mandatory here
                if lab and _RE_LAUNCH.search(title) and looks_like_model_release(title, strict=True):
                    # Hacker News "summaries" are just link boilerplate: leave
                    # empty so the linked article's own description is used
                    summary = "" if outlet == "Hacker News" else _feed_summary(entry)
                    items.append(_announcement(lab, title, entry.get("link", "#"), published,
                                               via=outlet, summary=summary))
        except Exception as e:
            print(f"  Press feed error [{outlet}]: {e}")
    return items


def fetch_lab_hf_repos(cutoff):
    """Brand-new model repos (by createdAt, not lastModified) on big-lab orgs."""
    items = []
    for org_id, lab in LAB_HF_ORGS:
        try:
            url = (f"https://huggingface.co/api/models?author={org_id}"
                   f"&sort=createdAt&direction=-1&limit=10")
            fresh = []
            for m in _http_get(url).json():
                created = m.get("createdAt")
                if not created:
                    continue
                created_dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
                if created_dt >= cutoff:
                    fresh.append((m, created_dt))
            for m, created_dt in fresh[:HF_MAX_REPOS_PER_ORG]:
                repo_id = m.get("id") or m.get("modelId", "")
                extra = len(fresh) - HF_MAX_REPOS_PER_ORG
                items.append({
                    "kind": "Open weights",
                    "lab": lab,
                    "dedup_id": repo_id,
                    "title": repo_id,
                    "link": f"https://huggingface.co/{repo_id}",
                    "date": created_dt.strftime("%b %d"),
                    "published": created_dt.isoformat(),
                    "via": "Hugging Face",
                    "task": m.get("pipeline_tag") or "",
                    "tags": m.get("tags") or [],
                    "summary": "",
                    "more": extra if extra > 0 and m is fresh[HF_MAX_REPOS_PER_ORG - 1][0] else 0,
                })
        except Exception as e:
            print(f"  HF org error [{lab}]: {e}")
    return items


def fetch_major_model_releases():
    """Announcements first (newest first), then open-weight repos."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=MAJOR_RELEASE_WINDOW_DAYS)
    def safe(fetcher):
        try:
            return fetcher(cutoff)
        except Exception as e:
            print(f"  Major release source error [{fetcher.__name__}]: {e}")
            return []

    official = safe(fetch_anthropic_announcements) + safe(fetch_lab_announcements)
    press = safe(fetch_press_announcements)

    # same post is often syndicated across several feeds of one lab
    seen, unique = set(), []
    for a in official:
        key = (a["lab"], a["dedup_id"])
        if key not in seen:
            seen.add(key)
            unique.append(a)

    # press is a backup signal: keep a report only when no official post (and
    # no earlier press report) already covers the same model of the same lab
    covered = {(a["lab"], k) for a in unique for k in _model_keys(a["title"])}
    for p in sorted(press, key=lambda a: a["published"]):   # earliest report wins
        keys = {(p["lab"], k) for k in _model_keys(p["title"])}
        if keys & covered:
            continue
        covered |= keys
        unique.append(p)

    unique.sort(key=lambda a: a["published"], reverse=True)

    repos = fetch_lab_hf_repos(cutoff)
    repos.sort(key=lambda r: r["published"], reverse=True)
    return unique + repos


# ---------------------------------------------------------------------------
# 3. Framework & tool releases — GitHub Atom feeds
# ---------------------------------------------------------------------------
def fetch_github_releases():
    repos = [
        ("VS Code",            "microsoft/vscode"),
        ("AutoGen",            "microsoft/autogen"),
        ("Semantic Kernel",    "microsoft/semantic-kernel"),
        ("CrewAI",             "crewAIInc/crewAI"),
        ("LangGraph",          "langchain-ai/langgraph"),
        ("LlamaIndex",         "run-llama/llama_index"),
        ("PydanticAI",         "pydantic/pydantic-ai"),
        ("OpenAI Agents SDK",  "openai/openai-agents-python"),
        ("Dify",               "langgenius/dify"),
        ("Agno",               "agno-agi/agno"),
        ("LiteLLM",            "BerriAI/litellm"),
        ("Mem0",               "mem0ai/mem0"),
        ("n8n",                "n8n-io/n8n"),
        ("Flowise",            "FlowiseAI/Flowise"),
    ]
    releases = []
    for name, repo in repos:
        try:
            feed = feedparser.parse(f"https://github.com/{repo}/releases.atom")
            if feed.entries:
                e = feed.entries[0]
                releases.append({
                    "name": name,
                    "repo": repo,
                    "version": e.title,
                    "link": e.link,
                    "updated": e.get("updated", "")[:10],
                    "summary": summarize_release_notes(
                        (e.get("content") or [{}])[0].get("value", "") or e.get("summary", "")),
                })
        except Exception as ex:
            print(f"  GitHub releases error [{name}]: {ex}")
    return releases


# ---------------------------------------------------------------------------
# 4. Industry news & blog posts — expanded RSS list
# ---------------------------------------------------------------------------
def fetch_blog_rss():
    feeds = [
        # AI Labs
        ("Anthropic",        "https://www.anthropic.com/feed.xml"),
        ("OpenAI",           "https://openai.com/blog/rss.xml"),
        ("Google DeepMind",  "https://deepmind.google/blog/rss.xml"),
        ("Meta AI",          "https://about.fb.com/news/feed/"),
        ("Microsoft AI",     "https://blogs.microsoft.com/feed/"),
        ("Mistral AI",       "https://mistral.ai/rss.xml"),
        ("xAI",              "https://x.ai/blog/rss.xml"),
        ("NVIDIA",           "https://blogs.nvidia.com/feed/"),
        # Open-source / HF ecosystem
        ("Hugging Face",     "https://huggingface.co/blog/feed.xml"),
        ("LangChain",        "https://blog.langchain.dev/rss/"),
        # Dev tools
        ("VS Code",          "https://code.visualstudio.com/feed.xml"),
        ("GitHub",           "https://github.blog/feed/"),
        ("GitHub Changelog", "https://github.blog/changelog/feed/"),
        # Industry news
        ("VentureBeat AI",   "https://venturebeat.com/category/ai/feed/"),
        ("TechCrunch AI",    "https://techcrunch.com/category/artificial-intelligence/feed/"),
        ("MIT Tech Review",  "https://www.technologyreview.com/feed/"),
        ("Wired AI",         "https://www.wired.com/feed/category/artificial-intelligence/latest/rss"),
        # Research & commentary
        ("The Gradient",     "https://thegradient.pub/rss/"),
        ("Import AI",        "https://jack-clark.net/feed/"),
        ("AI Snake Oil",     "https://www.aisnakeoil.com/feed"),
    ]
    posts = []
    for name, url in feeds:
        try:
            feed = feedparser.parse(url)
            # Take only the top 1 most recent post per source to avoid duplication
            if feed.entries:
                entry = feed.entries[0]
                summary = entry.get("summary", "")
                posts.append({
                    "source": name,
                    "title": entry.get("title", "No title"),
                    "link":  entry.get("link", "#"),
                    # feeds often ship HTML (images, links): plain text only
                    "summary": _shorten(_clean_text(summary)),
                })
        except Exception as e:
            print(f"  RSS error [{name}]: {e}")
    return posts[:15]  # Cap at 15 total blog posts


# ---------------------------------------------------------------------------
# 5. arXiv research papers
# ---------------------------------------------------------------------------
def fetch_arxiv_papers():
    query = urllib.parse.quote(
        "agentic AI OR AI agent OR autonomous agent OR multi-agent LLM OR agentic workflow"
    )
    url = (
        "http://export.arxiv.org/api/query"
        f"?search_query=all:{query}&start=0&max_results=10"
        "&sortBy=lastUpdatedDate&sortOrder=descending"
    )
    feed = feedparser.parse(url)
    papers = []
    for entry in feed.entries[:8]:
        authors = ", ".join(a.name for a in entry.get("authors", [])[:3]) or "Unknown"
        summary = entry.get("summary", "")
        papers.append({
            "title":   entry.title.replace("\n", " "),
            "summary": _shorten(_clean_text(summary), 300),
            "link":    entry.link,
            "authors": authors,
        })
    return papers


# ---------------------------------------------------------------------------
# HTML email builder
# ---------------------------------------------------------------------------
def build_html(major_releases, hf_trending, gh_releases, blogs, arxiv):
    today = datetime.now().strftime("%B %d, %Y")

    def section_or_empty(items, renderer):
        return "".join(renderer(i) for i in items) if items else \
               "<p style='color:#888;padding:10px 0;'>Nothing new found today.</p>"

    # --- renderers ---
    def desc(item):
        """Optional plain-text description line under an item."""
        text = item.get("summary")
        return f'\n          <p class="desc">{html_lib.escape(text)}</p>' if text else ""

    def hf_item(h):
        icon = "🧠" if h["type"] == "Model" else "🚀"
        return f"""
        <div class="item">
          <span class="badge">{h['type']}</span>
          <a href="{h['link']}">{icon} {h['name']}</a>{desc(h)}
        </div>"""

    def major_item(m):
        esc = html_lib.escape
        icon = {"Open weights": "📦", "Press report": "📰"}.get(m["kind"], "🚀")
        summary = f'\n          <p class="desc">{esc(m["summary"])}</p>' if m.get("summary") else ""
        details = [m["date"], m["kind"]]
        if m.get("task"):
            details.append(m["task"])
        if m.get("via"):
            details.append(f"via {m['via']}")
        if m.get("more"):
            details.append(f"+{m['more']} more new repos from this lab")
        return f"""
        <div class="item major">
          <span class="badge major">{esc(m['lab'])}</span>
          <a href="{esc(m['link'], quote=True)}">{icon} {esc(m['title'])}</a>
          <div class="meta">{esc(' · '.join(details))}</div>{summary}
        </div>"""

    def gh_item(g):
        date = f" <span style='color:#aaa;font-size:11px;'>({g['updated']})</span>" if g["updated"] else ""
        return f"""
        <div class="item">
          <span class="badge gh">Release</span>
          <a href="{g['link']}">⚙️ {g['name']} — {g['version']}</a>{date}{desc(g)}
        </div>"""

    def blog_item(b):
        return f"""
        <div class="item">
          <span class="badge">{b['source']}</span>
          <a href="{b['link']}"> {b['title']}</a>{desc(b)}
        </div>"""

    def arxiv_item(p):
        return f"""
        <div class="item">
          <a href="{p['link']}">{p['title']}</a>
          <div class="meta">✍️ {p['authors']}</div>{desc(p)}
        </div>"""

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8">
<style>
  body{{font-family:'Segoe UI',Arial,sans-serif;background:#eef1f5;margin:0;padding:20px}}
  .wrap{{max-width:700px;margin:0 auto;background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 4px 16px rgba(0,0,0,.12)}}

  .header{{background:linear-gradient(135deg,#0a0a23 0%,#1a1a6e 60%,#2d2d9e 100%);color:#fff;padding:36px 30px 28px;text-align:center}}
  .brand-name{{font-size:22px;font-weight:800;letter-spacing:1px;margin:0 0 4px}}
  .brand-name span{{color:#7eb8f7}}
  .brand-tagline{{font-size:12px;opacity:.65;letter-spacing:2px;text-transform:uppercase;margin:0 0 18px}}
  .digest-title{{font-size:18px;font-weight:600;margin:0 0 6px;border-top:1px solid rgba(255,255,255,.2);padding-top:16px}}
  .digest-date{{font-size:13px;opacity:.75;margin:0}}

  .body{{padding:28px 28px 10px}}
  .intro{{background:#f0f4ff;border-radius:8px;padding:14px 18px;margin-bottom:10px;font-size:13px;color:#444;line-height:1.6}}
  .intro strong{{color:#1a1a6e}}
  h2{{color:#0a0a23;border-bottom:2px solid #1a1a6e;padding-bottom:6px;margin-top:30px;font-size:14px;text-transform:uppercase;letter-spacing:.6px}}
  .item{{background:#f9faff;border-left:4px solid #1a1a6e;padding:11px 14px;margin:8px 0;border-radius:0 8px 8px 0}}
  .item a{{color:#1a1a6e;text-decoration:none;font-weight:700;font-size:13px}}
  .item a:hover{{text-decoration:underline;color:#2d2d9e}}
  .meta{{color:#888;font-size:11px;margin-top:4px}}
  .desc{{color:#555;font-size:12px;margin:5px 0 0;line-height:1.5}}
  .badge{{background:#1a1a6e;color:#fff;padding:2px 7px;border-radius:3px;font-size:10px;font-weight:700;margin-right:5px}}
  .badge.gh{{background:#238636}}
  .badge.major{{background:#b3261e}}
  .item.major{{background:#fff7f5;border-left-color:#b3261e}}

  .footer{{background:#0a0a23;color:#aaa;font-size:12px;padding:22px;text-align:center;margin-top:20px}}
  .footer a{{color:#7eb8f7;text-decoration:none}}
  .footer .company{{color:#fff;font-weight:700;font-size:13px;margin-bottom:6px}}
  hr{{border:none;border-top:1px solid #e8ecf5;margin:0}}
</style>
</head>
<body>
<div class="wrap">

  <div class="header">
    <div class="brand-name">Helias <span>AI</span> &amp; Analytics</div>
    <div class="brand-tagline">Intelligence · Insight · Innovation</div>
    <div class="digest-title">Agentic AI Daily Digest</div>
    <div class="digest-date">{today} &nbsp;·&nbsp; Models · Releases · News · Research</div>
  </div>

  <div class="body">

    <h2>🚨 Major Model Releases — Big Labs First</h2>
    {"".join(major_item(m) for m in major_releases) if major_releases else
     "<p style='color:#888;padding:10px 0;'>No new model releases from the major labs since the last digest.</p>"}

    <h2>🤗 Hugging Face — Trending Models &amp; Spaces</h2>
    {section_or_empty(hf_trending, hf_item)}

    <h2>⚙️ Framework &amp; Tool Releases (VS Code · AutoGen · CrewAI · LangGraph &amp; more)</h2>
    {section_or_empty(gh_releases, gh_item)}

    <h2>📰 Industry News &amp; Blog Posts</h2>
    {section_or_empty(blogs, blog_item)}

    <h2>📄 arXiv Research Papers</h2>
    {section_or_empty(arxiv, arxiv_item)}

    <div class="intro" style="margin-top:28px;">
      <strong>About this digest:</strong> Your daily briefing on <strong>Agentic AI</strong> —
      curated and delivered by <strong>Helias AI &amp; Analytics</strong>. Leading with new model
      releases from the major labs, then open-source framework updates, VS Code &amp; dev tool releases,
      industry news, and the latest academic research on autonomous AI systems.
    </div>

  </div>

  <hr>
  <div class="footer">
    <div class="company">Helias AI &amp; Analytics</div>
    Empowering businesses with cutting-edge AI research and insights.<br><br>
    <a href="mailto:hft4866@gmail.com">Contact Us</a> &nbsp;|&nbsp;
    <a href="https://github.com/henokfasil/Agentic_AI_News_Daily_Updates">GitHub</a><br><br>
    <span style="opacity:.5;font-size:11px">© {datetime.now().year} Helias AI &amp; Analytics. All rights reserved.</span>
  </div>

</div>
</body>
</html>"""


# ---------------------------------------------------------------------------
# Email sender
# ---------------------------------------------------------------------------
def send_email(subject, html_body):
    if not GMAIL_USER or not GMAIL_APP_PASSWORD:
        raise ValueError("GMAIL_USER and GMAIL_APP_PASSWORD must be set in .env")
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = GMAIL_USER
    msg["To"]      = RECIPIENT_EMAIL
    msg.attach(MIMEText(html_body, "html"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(GMAIL_USER, GMAIL_APP_PASSWORD)
        smtp.sendmail(GMAIL_USER, RECIPIENT_EMAIL, msg.as_string())
    print(f"✅ Email sent to {RECIPIENT_EMAIL}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    start_time = datetime.now()
    print(f"\n[{start_time.strftime('%Y-%m-%d %H:%M:%S')}] Starting aggregation...")
    print(f"  📧 Deduplication: tracking sent items from past {DEDUP_DAYS} days")

    # Load cache
    cache = load_cache()
    items_sent_before = len(cache)
    print(f"  📦 Cache loaded: {items_sent_before} items previously sent")

    print("  → Major model releases (big labs)...")
    major_raw = fetch_major_model_releases()
    # exact-key dedup only: fuzzy title matching would merge sibling models
    major_filtered = [item for item, _ in filter_new_items(major_raw, MAJOR_KEY_FIELDS, cache, local_dedup=False)][:20]
    print(f"     {len(major_raw)} total, {len(major_filtered)} new (after dedup)")
    enrich_major_summaries(major_filtered)   # only for items actually being sent

    print("  → Hugging Face trending...")
    hf_trending_raw = fetch_huggingface_trending()
    hf_trending_filtered = [item for item, _ in filter_new_items(hf_trending_raw, ['name', 'type'], cache)][:8]
    enrich_hf_trending(hf_trending_filtered)
    print(f"     {len(hf_trending_raw)} total, {len(hf_trending_filtered)} new (after dedup)")

    print("  → GitHub framework/tool releases...")
    gh_releases_raw = fetch_github_releases()
    gh_releases_filtered = [item for item, _ in filter_new_items(gh_releases_raw, ['name', 'version'], cache)][:10]
    print(f"     {len(gh_releases_raw)} total, {len(gh_releases_filtered)} new (after dedup)")

    print("  → Industry blogs & news...")
    blogs_raw = fetch_blog_rss()
    blogs_filtered = [item for item, _ in filter_new_items(blogs_raw, ['title', 'source'], cache)][:12]
    enrich_blog_summaries(blogs_filtered)
    print(f"     {len(blogs_raw)} total, {len(blogs_filtered)} new (after dedup)")

    print("  → arXiv papers...")
    arxiv_raw = fetch_arxiv_papers()
    arxiv_filtered = [item for item, _ in filter_new_items(arxiv_raw, ['title', 'authors'], cache)][:6]
    print(f"     {len(arxiv_raw)} total, {len(arxiv_filtered)} new (after dedup)")

    # Only send if there are new items
    if not any([major_filtered, hf_trending_filtered, gh_releases_filtered, blogs_filtered, arxiv_filtered]):
        print(f"  ⏭️  No new items found. Skipping email.")
        print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Aggregation complete (no changes)")
        return

    today = datetime.now().strftime("%B %d, %Y")
    html = build_html(major_filtered, hf_trending_filtered, gh_releases_filtered, blogs_filtered, arxiv_filtered)
    send_email(f"Helias AI & Analytics | Agentic AI Daily Digest — {today}", html)

    # Update cache with newly sent items
    for items, key_fields in [
        (major_raw, MAJOR_KEY_FIELDS),
        (hf_trending_raw, ['name', 'type']),
        (gh_releases_raw, ['name', 'version']),
        (blogs_raw, ['title', 'source']),
        (arxiv_raw, ['title', 'authors']),
    ]:
        for item in items:
            hash_data = {k: item.get(k) for k in key_fields if k in item}
            item_hash = hash_item(hash_data)
            cache[item_hash] = datetime.now().isoformat()

    save_cache(cache)
    print(f"  💾 Cache updated: {len(cache) - items_sent_before} new items tracked")
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Aggregation complete ✅")


if __name__ == "__main__":
    main()
