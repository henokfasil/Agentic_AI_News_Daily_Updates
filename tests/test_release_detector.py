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


def test_release_detector():
    wrong = [(t, s, e) for t, s, e in CASES if looks_like_model_release(t, strict=s) != e]
    assert not wrong, "Misclassified:\n" + "\n".join(f"  expected={e} strict={s}: {t}" for t, s, e in wrong)


if __name__ == "__main__":
    test_release_detector()
    test_press_reports_keyed_by_model()
    print(f"OK — {len(CASES)} labelled headlines classified correctly")
