"""Labelled headlines for the model-release headline classifier.

Run:  python -m pytest tests/   (or)   python tests/test_release_detector.py
Headlines are real titles sampled from the lab feeds in December 2026.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from aggregator import looks_like_model_release  # noqa: E402

# (title, strict, expected)
CASES = [
    # --- true releases, AI-dedicated lab feeds
    ("Introducing Claude Fable 5.2 and Claude Mythos 5.2", False, True),
    ("Introducing Claude Haiku 4.5", False, True),
    ("Introducing GPT-Live-1.2 with full-duplex video", False, True),
    ("Introducing Gemini Helium", False, True),
    ("Gemini Decision 2: A frontier decision model", False, True),
    ("Lyria 4: Evolving music generation into co-production", False, True),
    ("Nano Banana 3 brings precise creative control to your images", False, True),
    ("Pushing the frontier of natural conversations with Gemini Live 1 and Gemini Live Duplex 1", False, True),
    ("Mistral 5. Nano and Flash", False, True),
    ("Voxtral 3", False, True),
    ("GLM-5.4 is now available on Mistral Cloud, on day zero.", False, True),
    ("Introducing EmbeddingGemma for Biomedicine", False, True),
    ("CellGemma: Predicting cell responses to help accelerate cancer research", False, True),
    ("Qwen3-Coder: Agentic Coding in the World", False, True),
    # --- true releases, strict sources (newsrooms / press)
    ("Meta releases Llama 5 with open weights", True, True),
    ("xAI launches Grok 6 for all users", True, True),
    ("DeepSeek-V4.1 is here, and it is cheaper again", True, True),
    ("Amazon announces Nova 3 Premier", True, True),
    # --- not releases
    ("How Gemini 4 is helping scientists accelerate their research", False, False),
    ("Google’s 2026 year in review: Research breakthroughs for the agentic era", False, False),
    ("How we built Intelligent UI in ChatGPT", False, False),
    ("The biggest upgrade to Gemini Live yet", False, False),
    ("Global post-election report", False, False),
    ("How Brex is testing Daybreak to speed up security reviews", False, False),
    ("Easing power grid congestion", False, False),
    ("Anthropic prices initial public offering", False, False),
    ("3 things we learned from 60 million AI interactions", False, False),
    ("14 of the top Nano Banana trends of 2026", False, False),
    ("Ignite 2026: Building the frontier ecosystem", True, False),
    ("Azure Cobalt 200 VMs now available, proven on real workloads and built for the agentic era", True, False),
    ("Echo Show 16 starts shipping today. Here’s how to make it yours.", True, False),
    ("Meta’s 2026 Highlights: Muse, AI Glasses, and Building a Positive AI Future", True, False),
    ("Shop deals up to 45% off December 19 and 20 during Amazon’s Super Saturday and Sunday", True, False),
    ("Grok faces new lawsuit over image generation", True, False),
    ("Run Gemma 4 faster on desktop with new LiteRT accelerators", True, False),
    # --- press headlines (strict)
    ("Google launches Gemini Helium, a fast new AI model for everyday work and AI agents", True, True),
    ("GPT-Live-1.2 lets ChatGPT see, hear, and speak at the same time", True, True),
]


def test_press_reports_keyed_by_model():
    """Two outlets covering one launch must share a dedup id."""
    from datetime import datetime, timezone
    from aggregator import _announcement, _lab_for_family
    now = datetime.now(timezone.utc)
    a = _announcement("xAI", "xAI launches Grok 6 for all users", "#", now, via="TechCrunch")
    b = _announcement("xAI", "Grok 6 is here", "#", now, via="The Verge")
    assert a["dedup_id"] == b["dedup_id"] == "press:grok 6"
    assert _lab_for_family("Claude") == "Anthropic" and _lab_for_family("GPT") == "OpenAI"
    assert _lab_for_family("EmbeddingGemma") == "Google" and _lab_for_family("banana") is None


def test_summaries():
    from aggregator import summarize_model_card, _is_useful_summary, _shorten, _page_description
    card = (
        "---\nlicense: mit\ntags:\n- x\n---\n\n# GSLM2 6.5B\n\n"
        "[![badge](https://img.shields.io/a.svg)](https://github.com/x)\n\n"
        "Blog · Introduction · Benchmark Results · Quick Start\n\n"
        "<div align=\"center\"><img src=\"logo.svg\"/></div>\n\n"
        "This **spoken language model** accompanies [GSLM2](https://example.org): "
        "multi-stream speech representation learning.\n\n## Files\n\n| a | b |\n|---|---|\n"
    )
    assert summarize_model_card(card) == (
        "This spoken language model accompanies GSLM2: multi-stream speech representation learning.")
    assert summarize_model_card("---\nlicense: mit\n---\n\n# Title only\n") == ""
    # alt-text, title echoes and generic taglines are rejected
    assert not _is_useful_summary("a hero image that reads Gemini Helium, on a dark blue gradient", "Introducing Gemini Helium")
    assert not _is_useful_summary("EmbeddingGemma for Biomedicine", "Introducing EmbeddingGemma for Biomedicine")
    assert not _is_useful_summary(
        "The most powerful AI platform for enterprises. Customize, fine-tune, and deploy AI assistants.",
        "Mistral 5. Nano and Flash")
    assert _is_useful_summary(
        "GPT-Live-1.2 brings full-duplex video to ChatGPT and the OpenAI API.",
        "Introducing GPT-Live-1.2 with full-duplex video")
    page = ('<meta name="description" content="The most powerful AI platform for enterprises, with open models.">'
            "<p>Short.</p><p>Mistral 5 Nano and Flash are our new open-weight models, built for agents "
            "and available today on every major cloud.</p>")
    assert _page_description(page, "Mistral 5. Nano and Flash").startswith("Mistral 5 Nano and Flash are")
    long = "First sentence is here and it is long enough to be kept as it is. " + "word " * 80
    assert _shorten(long) == "First sentence is here and it is long enough to be kept as it is."
    assert _shorten("word " * 80).endswith("…") and len(_shorten("word " * 80)) <= 241


def test_section_summaries():
    from aggregator import summarize_hf_card, summarize_release_notes, build_html
    # Space: author's short_description wins over README boilerplate
    space = ("---\ntitle: AgentShield AI\nsdk: static\nshort_description: AI Agent Security Control Plane\n---\n"
             "# Getting Started with Create React App\n\nThis project was bootstrapped with "
             "[Create React App](https://github.com/facebook/create-react-app).\n")
    assert summarize_hf_card(space) == "AI Agent Security Control Plane"
    # default Space template carries no information
    assert summarize_hf_card(
        "---\ntitle: X\nsdk: static\n---\n\nCheck out the configuration reference at "
        "https://huggingface.co/docs/hub/spaces-config-reference\n") == ""
    # GitHub release notes: changelog bullets, author/PR noise removed
    notes = ("<h2>What's Changed</h2><ul>"
             "<li>Add streaming support for tool calls by @alice in <a href=\"https://github.com/o/r/pull/12\">#12</a></li>"
             "<li>Fix checkpoint race condition in async graphs by @bob in https://github.com/o/r/pull/13</li>"
             "<li>@carol made their first contribution in #14</li></ul>"
             "<p><strong>Full Changelog</strong>: <a href=\"#\">v1.0...v1.1</a></p>")
    assert summarize_release_notes(notes) == (
        "Add streaming support for tool calls; Fix checkpoint race condition in async graphs")
    # prose-style notes
    assert summarize_release_notes(
        "<p>The update addresses these issues, including a fix for a security vulnerability.</p>"
    ).startswith("The update addresses these issues")
    assert summarize_release_notes("") == ""
    # every section renders its description, HTML-escaped
    page = build_html(
        [], [{"type": "Model", "name": "a/b", "link": "#", "summary": "Intent classifier <for> escrow"}],
        [{"name": "LangGraph", "repo": "x/y", "version": "1.1", "link": "#", "updated": "", "summary": "Adds streaming"}],
        [{"source": "S", "title": "T", "link": "#", "summary": "Blog text"}],
        [{"title": "P", "link": "#", "authors": "A", "summary": "Paper text"}])
    for expected in ("Intent classifier &lt;for&gt; escrow", "Adds streaming", "Blog text", "Paper text"):
        assert f'<p class="desc">{expected}</p>' in page


def test_release_detector():
    wrong = [(t, s, e) for t, s, e in CASES if looks_like_model_release(t, strict=s) != e]
    assert not wrong, "Misclassified:\n" + "\n".join(f"  expected={e} strict={s}: {t}" for t, s, e in wrong)


if __name__ == "__main__":
    test_release_detector()
    test_press_reports_keyed_by_model()
    test_summaries()
    test_section_summaries()
    print(f"OK — {len(CASES)} labelled headlines classified correctly")
