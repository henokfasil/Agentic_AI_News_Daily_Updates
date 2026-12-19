# CLAUDE.md — Agentic AI Daily News Bot

## Project Overview

Daily email digest bot that aggregates agentic AI updates and delivers them as a branded
**Helias AI & Analytics** newsletter every evening at 10 PM Paris time.

**Owner:** Helias AI & Analytics  
**Repo:** https://github.com/henokfasil/Agentic_AI_News_Daily_Updates  
**VPS:** `root@72.60.133.179` (Ubuntu 24, SSH via `~/.ssh/vps_key`)  
**Python:** 3.12  
**Delivery:** Gmail SMTP → `hft4866@gmail.com`  
**Contact:** hft4866@gmail.com

---

## File Structure

```
aggregator.py      # Single entry-point: fetch → build HTML → send email
requirements.txt   # feedparser, requests, python-dotenv
.env               # secrets (gitignored) — see .env.example
.env.example       # template: GMAIL_USER, GMAIL_APP_PASSWORD, RECIPIENT_EMAIL
setup.sh           # one-command VPS setup (venv + pip + .env scaffold)
README.md          # public-facing deploy guide
CLAUDE.md          # this file
tests/test_release_detector.py  # labelled headlines for the model-release classifier
```

---

## Architecture

`aggregator.py` has five fetch stages + builder + sender:

| Function | What it does |
|---|---|
| `fetch_huggingface_trending()` | HF REST API — 5 models + 5 spaces matching "agentic AI" / "AI agent", sorted by lastModified |
| `fetch_major_model_releases()` | **Top section.** Big-lab model releases from the last 3 days (`MAJOR_RELEASE_WINDOW_DAYS`): official lab feeds (`LAB_FEEDS`), Anthropic sitemap + article publish date (no RSS exists), press backup for every lab — Hacker News, TechCrunch, The Verge, The Decoder, Ars Technica, VentureBeat (`PRESS_FEEDS`), dropped when an official post covers the same model, and brand-new HF repos by `createdAt` on 16 lab orgs (`LAB_HF_ORGS`) |
| `enrich_major_summaries()` | Adds a 1–2 line description (max 240 chars) to each major-release item being sent, taken from the publisher's own text: feed summary → article meta description / first relevant paragraph → HF model card's first prose paragraph. No AI-generated text. Summaries that are alt-text, title echoes or generic site taglines are dropped (`_is_useful_summary`), so some items show none |
| `enrich_hf_trending()` / `enrich_blog_summaries()` / `summarize_release_notes()` | Same idea for the other sections: HF trending uses the card's `short_description` or first prose paragraph; framework releases use the first changelog bullets of the GitHub release notes; blog posts with an empty feed summary fall back to the article's meta description. All summaries are plain text and HTML-escaped at render time |
| `looks_like_model_release()` | Rule-based headline classifier (model family + version / launch verb). Labelled cases in `tests/test_release_detector.py` — add a case whenever a release is missed or a false alarm appears |
| `fetch_github_releases()` | GitHub Atom feeds — latest release for 14 repos (VS Code, AutoGen, Semantic Kernel, CrewAI, LangGraph, LlamaIndex, PydanticAI, OpenAI Agents SDK, Dify, Agno, LiteLLM, Mem0, n8n, Flowise) |
| `fetch_blog_rss()` | feedparser — 20 RSS feeds across AI labs, dev tools, industry news, research commentary; 2 posts each, capped at 20 |
| `fetch_arxiv_papers()` | arXiv Atom API — searches "agentic AI OR AI agent OR autonomous agent OR multi-agent LLM OR agentic workflow", returns 8 most recent |
| `build_html()` | Renders 5-section Helias-branded email: HF Trending → Model Releases → Framework Releases → Industry News → arXiv → Preface |
| `send_email()` | Gmail SMTP SSL port 465 |

All fetch functions are independent and can be tested individually.

## Email Sections (in order)

1. 🚨 Major Model Releases — Big Labs First (announcements newest-first, then open-weight repos)
2. 🤗 Hugging Face — Trending Models & Spaces
3. ⚙️ Framework & Tool Releases (VS Code · AutoGen · CrewAI · LangGraph & more)
4. 📰 Industry News & Blog Posts
5. 📄 arXiv Research Papers
6. About this digest (preface)

## Blog RSS Sources (20 feeds)

**AI Labs:** Anthropic, OpenAI, Google DeepMind, Meta AI, Microsoft AI, Mistral AI, xAI, NVIDIA
**Open-source:** Hugging Face Blog, LangChain
**Dev Tools:** VS Code, GitHub Blog, GitHub Changelog
**Industry News:** VentureBeat AI, TechCrunch AI, MIT Tech Review, Wired AI
**Research & Commentary:** The Gradient, Import AI (Jack Clark), AI Snake Oil

---

## Branding Rules

The email must always be presented as a **Helias AI & Analytics** publication:

- Header: `Helias AI & Analytics` with tagline `Intelligence · Insight · Innovation`
- Brand colors: deep navy gradient `#0a0a23 → #1a1a6e → #2d2d9e`, accent `#7eb8f7`
- Subject line format: `Helias AI & Analytics | Agentic AI Daily Digest — {date}`
- Footer: company name, copyright, contact email `hft4866@gmail.com`
- Do **not** mention Claude, Anthropic, or any AI tool in the email body

---

## Environment Variables

```bash
GMAIL_USER=hft4866@gmail.com
GMAIL_APP_PASSWORD=<16-char Gmail app password, no spaces>
RECIPIENT_EMAIL=hft4866@gmail.com
```

Gmail app passwords require 2FA on the account. Generate at:
https://myaccount.google.com/apppasswords

---

## VPS Cron Job

Runs daily at **10:00 PM Paris time** (Europe/Paris — auto-adjusts for DST):

```
TZ=Europe/Paris
0 22 * * * /root/agentic_ai_bot/venv/bin/python /root/agentic_ai_bot/aggregator.py >> /root/agentic_ai_bot/cron.log 2>&1
```

UTC equivalent: 20:00 UTC in summer (CEST, UTC+2) · 21:00 UTC in winter (CET, UTC+1)

### ⏰ Troubleshoot Timing Issues

If you're receiving emails at the wrong time:

**1. Check the current cron job:**
```bash
ssh root@72.60.133.179
crontab -l | grep aggregator
```

Look for a line with `0 22 * * *` (22:00 = 10 PM). If it shows a different time (e.g., `0 0` = midnight), that's your issue.

**2. Check the logs for actual execution time:**
```bash
ssh root@72.60.133.179
tail -20 /root/agentic_ai_bot/cron.log
```

Each run logs `[YYYY-MM-DD HH:MM:SS] Starting aggregation...` — this shows the exact time it ran.

**3. Fix the cron timing:**
```bash
ssh root@72.60.133.179
crontab -e
```
Find the aggregator line and change to `0 22 * * *` for 10 PM, or use this format:
- `0 22` = 10:00 PM
- `0 23` = 11:00 PM
- `0 0` = midnight (00:00)
- `30 20` = 8:30 PM

Then save and exit. The `TZ=Europe/Paris` prefix on the line above ensures it uses Paris timezone.

**4. Verify the fix with a test run:**
```bash
ssh root@72.60.133.179
cd /root/agentic_ai_bot && source venv/bin/activate && python aggregator.py
```

This will run immediately and send a test email. Check that you receive it with the correct timestamp in the logs.

---

## Common Tasks

### Test the bot manually
```bash
ssh root@72.60.133.179
cd /root/agentic_ai_bot && source venv/bin/activate && python aggregator.py
```

### Deploy an update
```bash
# 1. Edit aggregator.py locally, commit and push
git add aggregator.py && git commit -m "..." && git push origin main

# 2. Pull on VPS
ssh root@72.60.133.179 'cd /root/agentic_ai_bot && git pull origin main'
```

### Add a new RSS feed source
In `fetch_blog_rss()`, append to the `feeds` list:
```python
("Source Name", "https://example.com/rss.xml"),
```

### Add a new data source (e.g. YouTube, Reddit)
Add a new `fetch_*()` function, call it in `main()`, pass results to `build_html()`,
and add a renderer and section in `build_html()`.

---

## Dependencies

```
feedparser==6.0.11    # RSS/Atom parsing + arXiv API (Atom feed)
requests==2.31.0      # Hugging Face REST API calls
python-dotenv==1.0.1  # .env loading
```

No external AI API calls. No database. No state between runs.

---

## Deduplication & Filtering

The bot now tracks all items sent in the past **7 days** using a `sent_items.json` cache:
- **How it works**: Each item (HF model, blog post, paper, etc.) is hashed and cached after sending
- **Smart filtering**: If an item appears in multiple runs within 7 days, only the first email includes it
- **No false positives**: Identical items with slightly different metadata are deduplicated
- **Cache location**: `sent_items.json` (created automatically on first run, gitignored)
- **Reset cache**: Delete `sent_items.json` to allow resending of older items

### What counts as "new"?
- Blog posts / news with different titles (same source)
- Model releases from different labs
- GitHub releases with new version numbers
- arXiv papers with different titles

### What gets filtered?
- Yesterday's trending HF model that's still trending today
- A blog post reappearing in RSS feeds
- Research paper that's in two feeds

---

## Known Constraints

- **arXiv**: Public API, no key needed. Rate limit: be polite (1 request per run is fine).
- **Hugging Face**: Public API endpoints used, no token needed for search/list.
- **Gmail SMTP**: App password (not account password). Port 465 SSL. Requires 2FA on account. App password on file: stored in `/root/agentic_ai_bot/.env` on VPS.
- **Deduplication**: Uses MD5 hash of item fields. Items older than 7 days can be resent if they reappear.
- **VPS**: Hostinger Ubuntu 24 VPS. Can be silently stopped by Hostinger — if cron stops firing, check VPS status first.
- **GitHub Atom feeds**: No auth needed. Some repos may have no releases yet — those are silently skipped.
- **xAI RSS**: Feed URL may be unstable — silently skipped on error, does not block the rest.
- **Major model releases**: the headline classifier is heuristic. Known misses: launches whose title has neither a version number nor a launch verb (e.g. "Advancing X with Gemini Titanium"), and brand-new family names in corporate newsrooms. xAI blocks automated readers (403), so Grok is covered only via press headlines and the `xai-org` HF org. Anthropic detection depends on the site's sitemap and `og:title` / `article:published_time` meta tags.
- **Timeliness**: the digest runs once a day, so a release can be up to ~24 h old when it arrives.

---

## Roadmap / Next Steps

### Subscriber Management (planned: end of July 2026)
- Sign up for **Brevo** (free tier: 300 emails/day, unlimited contacts)
- Create Brevo subscription form → share URL on LinkedIn
- Migrate bot from Gmail SMTP to Brevo SMTP
- Bot will send to all Brevo contacts automatically

### LinkedIn Audience Validation (in progress)
- Post a teaser on LinkedIn (Helias AI & Analytics company page)
- Ask audience to comment "YES" or react with 🔥 to gauge interest
- Target: 10+ reactions = proceed with Brevo setup
- Recommended post: Option B (show actual email screenshot + CTA)

### Future Ideas
- Add YouTube source (latest AI channel uploads via YouTube Data API v3)
- Add Papers With Code trending section
- Add Reddit r/MachineLearning / r/LocalLLaMA highlights
- Add weekly summary digest (separate Sunday edition)
- Deduplication across consecutive days
