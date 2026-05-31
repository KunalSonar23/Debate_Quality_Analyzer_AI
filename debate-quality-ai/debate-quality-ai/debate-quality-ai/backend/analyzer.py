import json
import re


# ── Fallback helpers (used if OpenAI is unavailable) ─────────────────────────

TOXIC_WORDS = [
    "stupid", "liar", "corrupt", "nonsense", "idiot", "shameless",
    "fool", "coward", "disgrace", "pathetic", "useless"
]

LOGIC_CONNECTORS = [
    "therefore", "consequently", "however", "furthermore",
    "because", "thus", "moreover", "although", "nevertheless",
    "despite", "since", "hence"
]


def _topic_relevance_score(text, topic):
    if not topic or not text:
        return 50
    topic_words = set(re.findall(r"\w+", topic.lower()))
    text_words  = re.findall(r"\w+", text.lower())
    stop_words  = {"a","an","the","and","or","of","in","to","for","is","are","was","were","it","that","this","with"}
    topic_words -= stop_words
    if not topic_words:
        return 50
    matches   = sum(1 for w in text_words if w in topic_words)
    relevance = int((matches / max(len(text_words), 1)) * 2000)
    return max(10, min(100, relevance))


def _detect_speakers_heuristically(text):
    """Simple regex to estimate number of speakers based on common transcript patterns."""
    # Pattern 1: [Name]: at start of line
    # Pattern 2: Speaker [N]: at start of line
    # Pattern 3: S[N]: at start of line
    
    # We'll use a single combined regex and extract groups carefully
    # We want to identify unique speaker labels.
    
    # Matches: "John:", "Speaker 1:", "S1:", "Host:"
    # We avoid matching colons in the middle of sentences by ensuring start of line or newline.
    matches = re.findall(r"(?:^|\n)\s*([A-Z][a-zA-Z0-9 ]+):", text)
    
    found_speakers = set()
    for m in matches:
        s = m.strip()
        # If it's a name like "Speaker 1", keep it. 
        # We don't need sub-patterns if the first one is broad enough.
        found_speakers.add(s)

    return len(found_speakers) if found_speakers else None


def _heuristic_analyze(text, topic, interruptions, fallacy_count, citation_count, speakers):
    """Fallback rule-based analysis used when OpenAI is not available."""
    text_lower = text.lower()
    words      = text.split()

    toxicity_count = sum(1 for w in TOXIC_WORDS if w in text_lower)
    civility = max(0, 100 - (toxicity_count * 15) - (interruptions * 5))

    if citation_count > 0:
        evidence_score = min(citation_count * 10, 100)
    else:
        numbers = re.findall(r"\d+", text)
        evidence_score = min(int(len(numbers) * 12.5), 100)

    length_bonus    = min(int(len(words) / 2), 50)
    connector_bonus = min(sum(1 for w in LOGIC_CONNECTORS if w in text_lower) * 10, 50)
    argument_clarity = max(40, min(100, length_bonus + connector_bonus))

    logical_consistency = max(0, min(100, int(argument_clarity * 0.8) - (fallacy_count * 10)))
    topic_relevance     = _topic_relevance_score(text, topic)

    detected_speakers = _detect_speakers_heuristically(text) or speakers

    flags = []
    if toxicity_count > 0:
        flags.append("Personal attacks detected")
    if interruptions >= 5:
        flags.append("High interruption count detected")
    elif interruptions >= 3:
        flags.append("Moderate interruptions detected")
    if evidence_score < 30:
        flags.append("Weak evidence support")

    quality = int(
        argument_clarity    * 0.30 +
        evidence_score      * 0.25 +
        logical_consistency * 0.20 +
        civility            * 0.10 +
        topic_relevance     * 0.15
    )

    # Heuristic reasoning explanations (used only in downloadable report)
    h_reasoning = {
        "argument_clarity":    f"Score based on transcript length ({len(words)} words) and presence of {sum(1 for w in LOGIC_CONNECTORS if w in text_lower)} logical connectors (e.g. 'therefore', 'however', 'because').",
        "evidence_usage":      f"Score based on user-reported citations ({citation_count})." if citation_count > 0 else "Score based on count of numeric data points found in the transcript.",
        "logical_consistency": f"Derived from argument clarity score ({argument_clarity}) minus {fallacy_count * 10} points for reported logical fallacies.",
        "civility":            f"Score reduced by {toxicity_count * 15} pts for {toxicity_count} toxic word(s) detected and {interruptions * 5} pts for {interruptions} interruption(s).",
        "topic_relevance":     f"Measured by overlap of topic keyword(s) with transcript words." if topic else "No topic was provided; a default score of 50 was assigned.",
        "overall_quality":     "Weighted formula: 30% Argument Clarity + 25% Evidence Usage + 20% Logical Consistency + 15% Topic Relevance + 10% Civility.",
    }

    return {
        "civility":             civility,
        "evidence_usage":       evidence_score,
        "argument_clarity":     argument_clarity,
        "logical_consistency":  logical_consistency,
        "topic_relevance":      topic_relevance,
        "quality":              quality,
        "score_reasoning":      h_reasoning,
        "flags":                flags,
        "fallacies_detected":   max(0, fallacy_count),
        "interruptions_detected": interruptions,
        "citations_detected":   max(0, citation_count),
        "speakers_detected":    detected_speakers,
    }


# ── OpenAI-powered analysis ───────────────────────────────────────────────────

_SYSTEM_PROMPT = """\
You are an expert debate judge and rhetorician with 20+ years of experience \
evaluating parliamentary, academic, and public policy debates. \
You provide objective, granular, evidence-based scores and constructive feedback.
"""

_USER_PROMPT_TEMPLATE = """\
Analyze the following debate transcript.

TOPIC: {topic}
USER-REPORTED SPEAKERS: {speakers}
USER-REPORTED INTERRUPTIONS: {interruptions}
USER-REPORTED LOGICAL FALLACIES: {fallacies}
USER-REPORTED EVIDENCE CITATIONS: {citations}

TRANSCRIPT:
\"\"\"
{transcript}
\"\"\"

Return ONLY a valid JSON object (no markdown, no backticks) with this exact structure:

{{
  "scores": {{
    "argument_clarity": <0-100 integer>,
    "evidence_usage": <0-100 integer>,
    "logical_consistency": <0-100 integer>,
    "civility": <0-100 integer>,
    "topic_relevance": <0-100 integer>,
    "overall_quality": <0-100 integer>
  }},
  "score_reasoning": {{
    "argument_clarity": "<1-2 sentences explaining why this score was given>",
    "evidence_usage": "<1-2 sentences explaining why this score was given>",
    "logical_consistency": "<1-2 sentences explaining why this score was given>",
    "civility": "<1-2 sentences explaining why this score was given>",
    "topic_relevance": "<1-2 sentences explaining why this score was given>",
    "overall_quality": "<1 sentence holistic summary of the weighted calculation>"
  }},
  "detected_counts": {{
    "speakers": <integer — number of distinct speakers you detect talking in the transcript>,
    "interruptions": <integer — count of interruptions you detect in the transcript, \
factoring in the user-reported value>,
    "logical_fallacies": <integer — count of logical fallacies you detect>,
    "evidence_citations": <integer — count of factual citations/data points used>
  }},
  "issue_flags": [
    "<short flag phrase 1>",
    "<short flag phrase 2>"
  ],
  "detailed_analysis": "<3-5 sentence paragraph covering argument structure, \
evidence quality, logical reasoning, civility / tone, topic adherence, \
and any notable speech / audio patterns inferred from the text>",
  "recommendation": "<1-2 actionable sentences telling the debater exactly \
what to improve most urgently>"
}}

Scoring guide:
- argument_clarity:    How clearly structured and logical the claims are (sentence structure, signposting, transitions).
- evidence_usage:      Quantity and quality of data, statistics, and expert citations.
- logical_consistency: Absence of logical fallacies; consistency of reasoning.
- civility:            Respectful tone; absence of personal attacks and inflammatory language.
- topic_relevance:     How closely the speech stays on the given topic.
- overall_quality:     Holistic weighted score (30% clarity, 25% evidence, 20% logic, 15% relevance, 10% civility).

Issue flags should be short, capitalised phrases like "Ad hominem detected", "Weak evidence support", \
"Frequent topic drift", "High interruption rate", "Strawman argument present".

If the transcript is very short or clearly not a proper debate, score accordingly and \
flag "Insufficient debate content".
"""


def analyze_text_with_openai(client, text, topic="", interruptions=0,
                              fallacy_count=0, citation_count=0, speakers=1):
    """
    Use OpenAI GPT-4o to score and analyse a debate transcript.
    Returns the same dict shape as _heuristic_analyze so the rest of the app
    needs no changes.
    """
    prompt = _USER_PROMPT_TEMPLATE.format(
        topic=topic or "General Debate",
        speakers=speakers,
        interruptions=interruptions,
        fallacies=fallacy_count,
        citations=citation_count,
        transcript=text[:12000],   # respect context window
    )

    response = client.chat.completions.create(
        model="gpt-4o",
        messages=[
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user",   "content": prompt},
        ],
        temperature=0.3,
        max_tokens=1000,
        response_format={"type": "json_object"},
    )

    raw = response.choices[0].message.content
    data = json.loads(raw)

    scores    = data.get("scores", {})
    reasoning = data.get("score_reasoning", {})
    counts    = data.get("detected_counts", {})
    flags     = data.get("issue_flags", [])

    return {
        # scores
        "argument_clarity":     int(scores.get("argument_clarity",    50)),
        "evidence_usage":       int(scores.get("evidence_usage",       50)),
        "logical_consistency":  int(scores.get("logical_consistency",  50)),
        "civility":             int(scores.get("civility",             80)),
        "topic_relevance":      int(scores.get("topic_relevance",      50)),
        "quality":              int(scores.get("overall_quality",       50)),
        # per-score reasoning (for downloadable report only)
        "score_reasoning": {
            "argument_clarity":    reasoning.get("argument_clarity",    ""),
            "evidence_usage":      reasoning.get("evidence_usage",      ""),
            "logical_consistency": reasoning.get("logical_consistency", ""),
            "civility":            reasoning.get("civility",            ""),
            "topic_relevance":     reasoning.get("topic_relevance",     ""),
            "overall_quality":     reasoning.get("overall_quality",     ""),
        },
        # detected counts
        "speakers_detected":      int(counts.get("speakers",            speakers)),
        "interruptions_detected": int(counts.get("interruptions",       interruptions)),
        "fallacies_detected":     int(counts.get("logical_fallacies",   fallacy_count)),
        "citations_detected":     int(counts.get("evidence_citations",  citation_count)),
        # rich text
        "flags":                flags,
        "ai_analysis":          data.get("detailed_analysis", ""),
        "ai_recommendation":    data.get("recommendation", ""),
    }


# ── Public API called by app.py ───────────────────────────────────────────────

def analyze_text(text, topic="", interruptions=0, fallacy_count=0,
                 citation_count=0, speakers=1, openai_client=None):
    """
    Main entry point.  Uses OpenAI when a client is provided,
    falls back to heuristics otherwise.
    """
    if openai_client is not None:
        try:
            return analyze_text_with_openai(
                openai_client, text, topic,
                interruptions, fallacy_count, citation_count, speakers
            )
        except Exception as exc:
            print(f"[analyzer] OpenAI call failed — falling back to heuristics. Error: {exc}")

    return _heuristic_analyze(text, topic, interruptions, fallacy_count, citation_count, speakers)


def generate_analysis_text(metrics, speakers=1):
    """
    Returns the detailed analysis string.
    If AI produced one, use it; otherwise fall back to the rule-based template.
    """
    if metrics.get("ai_analysis"):
        return metrics["ai_analysis"]

    # Use detected speakers if available, fallback to input
    s_count = metrics.get("speakers_detected", speakers)

    # ── Heuristic fallback ──
    analysis = "Multiple speakers present structured positions. " if s_count > 1 else "The speaker presents structured positions. "
    analysis += "Arguments are clear and coherent. " if metrics["argument_clarity"] > 70 else "Argument flow can be clearer and better structured. "
    analysis += "Evidence is used effectively. " if metrics["evidence_usage"] > 60 else "More data-backed evidence would strengthen the case. "

    if metrics["topic_relevance"] > 70:
        analysis += "The debate remains closely aligned to the topic. "
    elif metrics["topic_relevance"] > 40:
        analysis += "The debate is mostly on topic with minor drift. "
    else:
        analysis += "The debate frequently drifts away from the topic. "

    analysis += "Logical consistency is strong. " if metrics["logical_consistency"] > 70 else "Some reasoning gaps reduce logical consistency. "
    analysis += "The tone remains respectful." if metrics["civility"] >= 80 else "The tone includes some friction or inflammatory language."
    return analysis


def get_recommendation(metrics):
    """
    Returns the recommendation string.
    If AI produced one, use it; otherwise fall back to the rule-based lookup.
    """
    if metrics.get("ai_recommendation"):
        return metrics["ai_recommendation"]

    # ── Heuristic fallback ──
    scores = {
        "evidence_usage":      metrics["evidence_usage"],
        "logical_consistency": metrics["logical_consistency"],
        "topic_relevance":     metrics["topic_relevance"],
        "civility":            metrics["civility"],
        "argument_clarity":    metrics["argument_clarity"],
    }
    weakest = min(scores, key=scores.get)
    recommendations = {
        "evidence_usage":      "Add specific facts, figures, and reliable citations.",
        "logical_consistency": "Tighten reasoning by linking each claim clearly to its supporting evidence.",
        "topic_relevance":     "Stay focused on the main debate topic throughout the argument.",
        "civility":            "Reduce interruptions and avoid personal attacks to improve discourse quality.",
        "argument_clarity":    "Use a clearer structure: claim, evidence, and conclusion.",
    }
    return recommendations[weakest]