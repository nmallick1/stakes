"""Deterministic checks and metrics for a Markdown blog post, used by the shipped "Blog writer" rubric.

Usage:
    python blog_check.py <post.md> [--check NAME ...] [--min-minutes 5] [--max-minutes 8] [--wpm 238]
                         [--min-readability 50]
    python blog_check.py <post.md> --metric NAME

Checks (all run unless --check selects some). The shipped rubric gates only on reading-time, visuals
and readability, the writer's explicit requirements. The others are a writer's lint: their fixed
limits flag most published human posts too, so treat a finding as a prompt to reread, not a rule.
    reading-time     prose words fit the target reading time
    ai-punctuation   no em dashes, en dashes only in numeric ranges, few emoji, no decorative
                     characters (an arrow in a menu path such as "Settings → General" is fine),
                     sentence-case headings, bold used sparingly
    ai-phrases       no researched AI-tell words or phrases; hedges and word triads kept rare
    text-walls       no paragraph longer than the sentence or word limit
    visuals          enough images or diagrams for the length, each with a text alternative
    sentence-rhythm  sentence length averages in range, varies, and has no very long sentence
    readability      Flesch reading ease above --min-readability (default 50; aim for 60-70)

Prints a JSON report. Exit code 0 when every selected check passes, 1 when any fails, 2 on usage
errors.

Metrics (--metric NAME; prints counts, then the value alone on the last line; exit 1 under 300
prose words or 10 sentences):
    human-likeness       % of human-typical style (100 minus it is AI-typical), the weighted share of
                         the three signals below, each mapped between human and LLM calibration values
    ai-pattern-density   AI-tell phrases and marker words, em dashes beyond 4 per 1,000 words,
                         decorative symbols, emoji beyond 2 or in headings, all per 1,000 words
    sentence-variation   standard deviation of sentence length divided by its mean
    nominalization-rate  -tion, -sion, -ment, -ness or -ity words per 1,000 prose words, each word
                         counted at most 3 times
    readability          Flesch reading ease, counting each list item as a sentence
Calibrated on 22 human blog posts from before 2022 (12 for tuning, 10 held out) and 18 LLM posts on
the same topics: the median human post scored 97% human-typical and the median LLM post 60%, and
20 of 22 human posts clear the shipped rubric's quality bar against 7 of 18 LLM posts. An LLM told
to write short and conversational cleared the bar in 10 of 10 posts, so an independent judge panel remains
part of the rubric. These measure style, not authorship; never use them to accuse a writer.
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import re
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

# Reading time. Brysbaert (2019) estimates 238 words per minute for silent reading of English
# non-fiction by adults.
DEFAULT_WPM = 238
DEFAULT_MIN_MINUTES = 5.0
DEFAULT_MAX_MINUTES = 8.0

# ai-punctuation
MAX_EMOJIS = 2
MAX_BOLD_PER_1000_WORDS = 3
MIN_BOLD_ALLOWED = 2
TITLE_CASE_MIN_CAPITALIZED = 2

# ai-phrases
MAX_HEDGES_PER_1000_WORDS = 5
MIN_HEDGES_ALLOWED = 2
MAX_TRIADS_PER_1000_WORDS = 3
MIN_TRIADS_ALLOWED = 2

# text-walls (GOV.UK: paragraphs of no more than 5 sentences)
MAX_PARAGRAPH_SENTENCES = 5
MAX_PARAGRAPH_WORDS = 120

# visuals
WORDS_PER_VISUAL = 500
MIN_VISUALS = 1

# sentence-rhythm
MIN_RHYTHM_SENTENCES = 5
MIN_AVG_SENTENCE_WORDS = 8
MAX_AVG_SENTENCE_WORDS = 22
MIN_SENTENCE_STDEV = 4.0
MAX_SENTENCE_WORDS = 35

CHECKS = ("reading-time", "ai-punctuation", "ai-phrases", "text-walls", "visuals", "sentence-rhythm", "readability")
# Flesch (1948): aim for 60-70 (plain English); 50 is the rubric's minimum passing score.
DEFAULT_MIN_READABILITY = 50.0
METRICS = ("human-likeness", "ai-pattern-density", "sentence-variation", "nominalization-rate", "readability")
MIN_METRIC_WORDS = 300  # below this the rates are too noisy to score
MIN_METRIC_SENTENCES = 10
# human-likeness combines these signals: (weight, ((value, human-typical share 0-1), ...) sorted by value).
# Anchors sit between the human and LLM distributions in calibration (see the module docstring).
HUMAN_SIGNALS = {
    "ai-pattern-density": (3, ((3.0, 1.0), (5.0, 4 / 7), (8.0, 0.0))),
    "sentence-variation": (2, ((0.38, 0.0), (0.48, 4 / 7), (0.55, 1.0))),
    "nominalization-rate": (1, ((15.0, 1.0), (20.0, 4 / 7), (30.0, 0.0))),
}

# Words LLMs overuse far beyond human rates, beyond those already in AI_PHRASES. Reinhart et al. 2025
# (https://arxiv.org/abs/2410.16107): GPT-4o used camaraderie 162x, amidst 100x, palpable 95x the human
# rate; Liang et al. 2024 (https://arxiv.org/abs/2403.07183): "commendable" rose 9.8x in peer reviews.
MARKER_WORDS = re.compile(r"\b(?:camaraderie|amidst|palpable|commendable)\b", re.IGNORECASE)
# A proxy, not the paper's tagger (Reinhart et al. 2025: GPT-4o used nominalizations 2.1x as often as
# human writers). Longest sentence and paragraph are not metrics: in calibration on pre-2022 human posts
# and LLM posts on the same topics, human writers had the longer ones, and a comma-plus-"-ing"
# participial-clause proxy flagged human writers about as often as LLMs.
NOMINALIZATION = re.compile(r"\b[a-z]{3,}(?:tion|sion|ment|ness|ity)s?\b", re.IGNORECASE)
NOMINALIZATION_CAP = 3  # each distinct word counts at most this often, so a topic noun ("question") can't dominate
# Em dashes count only beyond the rate human writers use: about 3 per 1,000 words in an exploratory
# sample (https://ericfreeburg.com/last-fingerprint/), and one 2022 human post in calibration used 7.8.
EM_DASH_ALLOWANCE_PER_1000 = 4
VOWEL_GROUP = re.compile(r"[aeiouy]+")

EM_DASH = "\u2014"
EN_DASH = "\u2013"
DECORATIVE = set("\u2192\u2190\u2191\u2193\u2194\u21d2\u21d0\u21d4\u27f6\u27f5\u2794\u279c\u27a1"
                 "\u25b6\u25ba\u25c0\u25c4\u2022\u25e6\u25aa\u25ab\u25a0\u25a1\u25cf\u25cb\u25c6\u25c7"
                 "\u2605\u2606\u2713\u2714\u2717\u2718\u2726\u2727\u2728\u2756\u203b\u2705\u274c\u2b50")
ARROWS = "\u2192\u21d2\u27f6\u2794\u279c\u27a1"
# "Settings → General": an arrow between a word and a capitalized UI label is a menu path, not decoration.
MENU_PATH_ARROW = re.compile(r"(?<=[\w)\]\"'\u201d\u2019])\s?[" + ARROWS + r"]\s?(?=[\"'\u201c\u2018]?[A-Z])")
EMOJI_RANGES = ((0x1F000, 0x1FAFF), (0x2600, 0x27BF), (0x2B00, 0x2BFF), (0x2300, 0x23FF))
EMOJI_MODIFIERS = {0x200D, 0xFE0E, 0xFE0F, *range(0x1F3FB, 0x1F400)}

# (label, pattern, source). Sources: "wikipedia" = Wikipedia:Signs of AI writing;
# "liang2024" = Liang et al. 2024, words most disproportionately used by LLMs in arXiv abstracts;
# "product-owner" = phrases the Blog writer profile's owner asked to avoid (not an external source).
AI_PHRASES = [
    ("delve", r"\bdelv(?:e|es|ed|ing)\b", "wikipedia"),
    ("tapestry", r"\btapestr(?:y|ies)\b", "wikipedia"),
    ("testament", r"\btestament\b", "wikipedia"),
    ("landscape as an abstract noun",
     r"\b(?:evolving|ever-evolving|changing|ever-changing|shifting|digital|business|tech|technology"
     r"|competitive|current|modern|today(?:'|\u2019)s|AI|media|regulatory|security|threat)\s+landscape\b"
     r"|\blandscape\s+of\b", "wikipedia"),
    ("realm", r"\brealms?\b", "liang2024"),
    ("pivotal", r"\bpivotal\b", "liang2024"),
    ("intricate", r"\bintricate(?:ly)?\b|\bintricacies\b", "liang2024"),
    ("showcase", r"\bshowcas(?:e|es|ed|ing)\b", "liang2024"),
    ("underscore as a verb", r"\bunderscor(?:es|ed|ing)\b", "wikipedia"),
    ("meticulous", r"\bmeticulous(?:ly)?\b", "wikipedia"),
    ("interplay", r"\binterplay\b", "wikipedia"),
    ("bolster", r"\bbolster(?:s|ed|ing)?\b", "wikipedia"),
    ("garner", r"\bgarner(?:s|ed|ing)?\b", "wikipedia"),
    ("foster", r"\bfoster(?:s|ed|ing)?\b", "wikipedia"),
    ("vibrant", r"\bvibrant\b", "wikipedia"),
    ("enduring", r"\benduring\b", "wikipedia"),
    ("boasts", r"\bboasts\b", "wikipedia"),
    ("deep dive", r"\bdeep[- ]dives?\b", "wikipedia"),
    ("plays a key role", r"\bplays? an? (?:crucial|pivotal|vital|key|significant|critical) role\b", "wikipedia"),
    ("serves or stands as", r"\b(?:serves|stands) as an?\b", "wikipedia"),
    ("valuable insights", r"\bvaluable insights?\b", "wikipedia"),
    ("resonates with", r"\bresonat(?:e|es|ed|ing) with\b", "wikipedia"),
    ("puffery", r"\b(?:indelible mark|deeply rooted|setting the stage for|focal point|key turning point"
     r"|nestled|in the heart of|groundbreaking|renowned|diverse array)\b", "wikipedia"),
    ("not just X, but Y",
     r"\bnot (?:just|only|merely|simply)\b[^.!?]{0,80}?\b(?:but|it(?:'|\u2019)s|it is|they(?:'|\u2019)re|they are)\b",
     "wikipedia"),
    ("summary closer", r"\b(?:in conclusion|in summary|to sum up|to summari[sz]e|in closing)\b", "wikipedia"),
    ("it's important to note",
     r"\bit(?:(?:'|\u2019)s| is) (?:important|worth|crucial) (?:to note|noting)\b", "wikipedia"),
    ("chatbot residue",
     r"\bI hope this helps\b|\bas an AI language model\b|\bas a large language model\b"
     r"|\bmy (?:last )?knowledge (?:update|cutoff)\b|\bCertainly!|\bGreat question\b", "wikipedia"),
    ("hedging disclaimer",
     r"\bbased on (?:the )?available information\b|\bspecific details are (?:limited|scarce)\b"
     r"|\bnot widely (?:available|documented|disclosed)\b", "wikipedia"),
    ("sentence-initial Additionally", r"(?:^|(?<=[.!?] ))Additionally\b", "wikipedia"),
    ("in today's world", r"\bin today(?:'|\u2019)s\b[^.!?]{0,40}?\bworld\b|\bfast-paced world\b",
     "product-owner"),
    ("ever-evolving", r"\bever-(?:evolving|changing)\b", "product-owner"),
    ("absolute or hype claim",
     r"\b(?:game[- ]chang(?:er|ers|ing)|revolutionary|unparalleled|cutting-edge"
     r"|unlock the (?:full )?(?:power|potential)|harness the power)\b", "product-owner"),
]
CASE_SENSITIVE = {"sentence-initial Additionally", "foster"}  # "Foster" is also a surname
COMPILED_PHRASES = [(label, re.compile(pattern, 0 if label in CASE_SENSITIVE else re.IGNORECASE), source)
                    for label, pattern, source in AI_PHRASES]
HEDGES = re.compile(r"\b(?:perhaps|possibly|arguably|potentially|presumably|seemingly|somewhat"
                    r"|to some extent|in some ways|it seems|it could be argued|generally speaking)\b",
                    re.IGNORECASE)
TRIAD = re.compile(r"\b([^\W\d_]+), ([^\W\d_]+),? (?:and|or) ([^\W\d_]+)\b")
SMALL_WORDS = {"a", "an", "the", "and", "but", "or", "nor", "for", "so", "yet", "at", "by", "in", "of",
               "on", "to", "up", "as", "is", "it", "vs", "via", "with", "from", "into", "over", "than"}

WORD = re.compile(r"[^\W_]+(?:['\u2019-][^\W_]+)*")
SENTENCE_BREAK = re.compile(r"(?<=[.!?])[\"'\u201d\u2019)\]]*\s+(?=[\"'\u201c\u2018(\[]?[A-Z0-9])")
FENCE = re.compile(r"^[\s>]*(`{3,}|~{3,})\s*([\w-]*)")  # also inside list items and blockquotes
CONTAINER = re.compile(r"^[\s>]*")
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
RULE = re.compile(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$")
LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
QUOTE = re.compile(r"^\s*>\s?(.*)$")
TABLE_SEPARATOR = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")
IMAGE = re.compile(r"!\[([^\]]*)\]\(\s*([^)\s]*)[^)]*\)|!\[([^\]]*)\]\[([^\]]*)\]")
HTML_IMAGE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
HTML_ALT = re.compile(r"\balt\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", re.IGNORECASE)
HTML_SRC = re.compile(r"\bsrc\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", re.IGNORECASE)
INLINE_CODE = re.compile(r"`+[^`]*`+")
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)|\[([^\]]*)\]\[[^\]]*\]")
URL = re.compile(r"<?https?://[^\s>)]+>?")
HTML_TAG = re.compile(r"<[^>]+>")
BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*|__(?=\S)(.+?)(?<=\S)__")
EMPHASIS = re.compile(r"(\*{1,3})(?=\S)(.+?)(?<=\S)\1|(?<!\w)(_{1,3})(?=\S)(.+?)(?<=\S)\3(?!\w)")
ITALIC_CAPTION = re.compile(r"^\s*([*_]).+\1\s*$")
MERMAID_A11Y = re.compile(r"^\s*acc(?:Title|Descr)\b")


@dataclass
class Block:
    kind: str  # heading, paragraph, item, quote or table
    parts: list[tuple[int, str]] = field(default_factory=list)  # (line number, cleaned text)

    @property
    def text(self) -> str:
        return " ".join(t for _, t in self.parts)

    def line_at(self, offset: int) -> int:
        position = 0
        for number, text in self.parts:
            position += len(text) + 1
            if offset < position:
                return number
        return self.parts[-1][0]


@dataclass
class Post:
    blocks: list[Block]
    images: list[dict]
    diagrams: list[dict]
    bold: list[int]  # line number of each bold span

    @property
    def prose(self) -> list[Block]:
        return [b for b in self.blocks if b.kind in ("paragraph", "item", "quote")]

    @property
    def words(self) -> int:
        return sum(len(WORD.findall(b.text)) for b in self.blocks)


def finding(line: int | None, message: str) -> dict:
    return {"line": line, "message": message}


def clean(line: str, number: int, post: Post) -> str:
    """Prose text of one Markdown line; records the images and bold spans it contains."""
    line = INLINE_CODE.sub(" code ", line)
    for match in IMAGE.finditer(line):
        alt = match.group(1) if match.group(1) is not None else match.group(3)
        src = match.group(2) if match.group(1) is not None else match.group(4)
        post.images.append({"line": number, "alt": alt.strip(), "src": (src or "").strip()})
    line = IMAGE.sub(" ", line)
    for match in HTML_IMAGE.finditer(line):
        alt, src = HTML_ALT.search(match.group(0)), HTML_SRC.search(match.group(0))
        post.images.append({"line": number, "alt": (alt.group(1) or alt.group(2) or "").strip() if alt else "",
                            "src": (src.group(1) or src.group(2) or "").strip() if src else ""})
    line = HTML_IMAGE.sub(" ", line)
    line = LINK.sub(lambda m: m.group(1) if m.group(1) is not None else m.group(2), line)
    line = URL.sub(" ", line)
    line = HTML_TAG.sub(" ", line)
    post.bold.extend(number for _ in BOLD.finditer(line))
    for _ in range(3):
        line = EMPHASIS.sub(lambda m: m.group(2) if m.group(1) else m.group(4), line)
    return " ".join(line.split())


def parse(markdown: str) -> Post:
    lines = markdown.splitlines()
    post = Post([], [], [], [])
    current: Block | None = None
    i = 0
    if lines and lines[0].strip() == "---":
        end = next((j for j in range(1, len(lines)) if lines[j].strip() in ("---", "...")), None)
        if end is not None:
            i = end + 1
    while i < len(lines):
        raw, number = lines[i], i + 1
        fence = FENCE.match(raw)
        if fence:
            marker, language = fence.group(1), fence.group(2).lower()
            close = next((j for j in range(i + 1, len(lines))
                          if CONTAINER.sub("", lines[j]).startswith(marker[0] * len(marker))
                          and not CONTAINER.sub("", lines[j]).strip().strip(marker[0])), len(lines))
            if language == "mermaid":
                body = [CONTAINER.sub("", ln) for ln in lines[i + 1:close]]
                after = [ln for ln in lines[close + 1:close + 3] if ln.strip()][:1]
                post.diagrams.append({"line": number,
                                      "accessible": any(MERMAID_A11Y.match(ln) for ln in body),
                                      "caption": bool(after and ITALIC_CAPTION.match(after[0]))})
            current, i = None, close + 1
            continue
        heading = HEADING.match(raw)
        if not raw.strip() or RULE.match(raw):
            current = None
        elif heading:
            post.blocks.append(Block("heading", [(number, clean(heading.group(2), number, post))]))
            current = None
        elif raw.lstrip().startswith("|"):
            if not TABLE_SEPARATOR.match(raw):
                if current is None or current.kind != "table":
                    current = Block("table")
                    post.blocks.append(current)
                current.parts.append((number, clean(raw.replace("|", " "), number, post)))
        elif LIST_ITEM.match(raw):
            current = Block("item", [(number, clean(LIST_ITEM.match(raw).group(1), number, post))])
            post.blocks.append(current)
        elif QUOTE.match(raw):
            if current is None or current.kind != "quote":
                current = Block("quote")
                post.blocks.append(current)
            current.parts.append((number, clean(QUOTE.match(raw).group(1), number, post)))
        else:
            if current is None or current.kind not in ("paragraph", "item", "quote"):
                current = Block("paragraph")
                post.blocks.append(current)
            current.parts.append((number, clean(raw, number, post)))
        i += 1
    post.blocks = [b for b in post.blocks if WORD.search(b.text)]
    return post


def sentences(block: Block) -> list[tuple[int, str]]:
    """(line, sentence) pairs of a prose block."""
    text, result, start = block.text, [], 0
    for match in [*SENTENCE_BREAK.finditer(text), None]:
        piece = text[start:match.start() if match else len(text)]
        if WORD.search(piece):
            result.append((block.line_at(start), piece.strip()))
        if match:
            start = match.end()
    return result


def allowance(words: int, per_1000: float, floor: int) -> int:
    return max(floor, math.floor(words * per_1000 / 1000))


def is_emoji(char: str) -> bool:
    code = ord(char)
    return code not in EMOJI_MODIFIERS and any(lo <= code <= hi for lo, hi in EMOJI_RANGES)


def decorative_offsets(text: str) -> list[int]:
    """Offsets of decorative characters in `text`, skipping arrows in menu paths."""
    menu = {m.start() + i for m in MENU_PATH_ARROW.finditer(text) for i, c in enumerate(m.group(0)) if c in ARROWS}
    return [i for i, char in enumerate(text) if char in DECORATIVE and i not in menu]


def check_reading_time(post: Post, settings: dict) -> tuple[str, list[dict]]:
    minutes = post.words / settings["wpm"]
    low, high = settings["min_minutes"], settings["max_minutes"]
    summary = f"{post.words} prose words is {minutes:.1f} minutes at {settings['wpm']:g} wpm (target {low:g}-{high:g})"
    if minutes < low:
        return summary, [finding(None, f"too short: add about {math.ceil(low * settings['wpm']) - post.words} words "
                                       "or reconsider whether the idea needs a post")]
    if minutes > high:
        return summary, [finding(None, f"too long: cut about {post.words - math.floor(high * settings['wpm'])} words "
                                       "or split the post into a series")]
    return summary, []


def check_ai_punctuation(post: Post, settings: dict) -> tuple[str, list[dict]]:
    findings, emoji = [], []
    for block in post.blocks:
        text = block.text
        for match in re.finditer(EM_DASH + r"|(?<=\s)--(?=\s)", text):
            findings.append(finding(block.line_at(match.start()), "em dash; use a comma, colon, parentheses or "
                                                                  "a new sentence"))
        for match in re.finditer(EN_DASH, text):
            if not re.search(r"\d\s?$", text[:match.start()]) or not re.match(r"\s?\d", text[match.end():]):
                findings.append(finding(block.line_at(match.start()), "en dash outside a numeric range"))
        decorative = set(decorative_offsets(text))
        for offset, char in enumerate(text):
            if offset in decorative:
                findings.append(finding(block.line_at(offset), f"decorative character U+{ord(char):04X} {char!r}"))
            elif is_emoji(char) and char not in DECORATIVE:
                emoji.append(block.line_at(offset))
                if block.kind == "heading":
                    findings.append(finding(block.line_at(offset), "emoji in a heading"))
        if block.kind == "heading":
            rest = [w.strip(".,:;!?\"'()\u2019\u201c\u201d") for w in text.split()[1:]]
            capitalized = [w for w in rest if w.lower() not in SMALL_WORDS and re.fullmatch(r"[A-Z][a-z]+", w)]
            lower = [w for w in rest if w.lower() not in SMALL_WORDS and re.fullmatch(r"[a-z]+", w)]
            if len(capitalized) >= TITLE_CASE_MIN_CAPITALIZED and not lower:
                findings.append(finding(block.parts[0][0], f"title-case heading {text!r}; use sentence case"))
    if len(emoji) > MAX_EMOJIS:
        findings.append(finding(emoji[0], f"{len(emoji)} emoji (maximum {MAX_EMOJIS}) on lines "
                                          f"{sorted(set(emoji))}"))
    bold_allowed = allowance(post.words, MAX_BOLD_PER_1000_WORDS, MIN_BOLD_ALLOWED)
    if len(post.bold) > bold_allowed:
        findings.append(finding(post.bold[0], f"{len(post.bold)} bold spans (maximum {bold_allowed} for "
                                              f"{post.words} words) on lines {sorted(set(post.bold))}"))
    return f"{len(findings)} punctuation or formatting tells; {len(emoji)} emoji", findings


def check_ai_phrases(post: Post, settings: dict) -> tuple[str, list[dict]]:
    findings, hedges, triads = [], [], []
    for block in post.blocks:
        text = block.text
        for label, pattern, source in COMPILED_PHRASES:
            for match in pattern.finditer(text):
                findings.append(finding(block.line_at(match.start()),
                                        f"{label}: {match.group(0)!r} (source: {source})"))
        hedges += [(block.line_at(m.start()), m.group(0)) for m in HEDGES.finditer(text)]
        triads += [(block.line_at(m.start()), m.group(0)) for m in TRIAD.finditer(text)]
    hedge_allowed = allowance(post.words, MAX_HEDGES_PER_1000_WORDS, MIN_HEDGES_ALLOWED)
    if len(hedges) > hedge_allowed:
        findings.append(finding(hedges[0][0], f"{len(hedges)} hedges (maximum {hedge_allowed}): "
                                              + ", ".join(f"line {n} {h!r}" for n, h in hedges)))
    triad_allowed = allowance(post.words, MAX_TRIADS_PER_1000_WORDS, MIN_TRIADS_ALLOWED)
    if len(triads) > triad_allowed:
        findings.append(finding(triads[0][0], f"{len(triads)} three-item lists (maximum {triad_allowed}), "
                                              "a rule-of-three habit: "
                                              + ", ".join(f"line {n} {t!r}" for n, t in triads)))
    return f"{len(findings)} AI-tell phrases or patterns", findings


def check_text_walls(post: Post, settings: dict) -> tuple[str, list[dict]]:
    findings = []
    for block in post.prose:
        count, words = len(sentences(block)), len(WORD.findall(block.text))
        if count > MAX_PARAGRAPH_SENTENCES or words > MAX_PARAGRAPH_WORDS:
            findings.append(finding(block.parts[0][0], f"text wall: {count} sentences, {words} words (limits "
                                                       f"{MAX_PARAGRAPH_SENTENCES} sentences, "
                                                       f"{MAX_PARAGRAPH_WORDS} words)"))
    return f"{len(post.prose)} paragraphs, {len(findings)} over the limits", findings


def check_visuals(post: Post, settings: dict) -> tuple[str, list[dict]]:
    findings = []
    count = len(post.images) + len(post.diagrams)
    required = max(MIN_VISUALS, post.words // WORDS_PER_VISUAL)
    if count < required:
        findings.append(finding(None, f"{count} visuals for {post.words} words; add at least {required - count} "
                                      f"(one image or diagram per {WORDS_PER_VISUAL} words, minimum {MIN_VISUALS})"))
    for image in post.images:
        if not image["alt"]:
            findings.append(finding(image["line"], "image without alt text"))
        if not image["src"]:
            findings.append(finding(image["line"], "image without a source"))
    for diagram in post.diagrams:
        if not (diagram["accessible"] or diagram["caption"]):
            findings.append(finding(diagram["line"], "mermaid diagram without accTitle/accDescr or an italic "
                                                     "caption right after it"))
    return f"{len(post.images)} images, {len(post.diagrams)} diagrams; {required} required", findings


def check_sentence_rhythm(post: Post, settings: dict) -> tuple[str, list[dict]]:
    found = [(line, s) for block in post.prose if block.kind != "item" for line, s in sentences(block)]
    lengths = [len(WORD.findall(s)) for _, s in found]
    if len(lengths) < MIN_RHYTHM_SENTENCES:
        return (f"{len(lengths)} prose sentences",
                [finding(None, f"needs at least {MIN_RHYTHM_SENTENCES} prose sentences to judge rhythm")])
    mean, spread = statistics.mean(lengths), statistics.pstdev(lengths)
    findings = []
    if not MIN_AVG_SENTENCE_WORDS <= mean <= MAX_AVG_SENTENCE_WORDS:
        findings.append(finding(None, f"average sentence is {mean:.1f} words (target "
                                      f"{MIN_AVG_SENTENCE_WORDS}-{MAX_AVG_SENTENCE_WORDS})"))
    if spread < MIN_SENTENCE_STDEV:
        findings.append(finding(None, f"monotone rhythm: sentence length varies by {spread:.1f} words "
                                      f"(standard deviation; minimum {MIN_SENTENCE_STDEV:g}); mix short and "
                                      "longer sentences"))
    for (line, sentence), length in zip(found, lengths):
        if length > MAX_SENTENCE_WORDS:
            findings.append(finding(line, f"{length}-word sentence (maximum {MAX_SENTENCE_WORDS}): "
                                          f"{sentence[:80]!r}"))
    return (f"{len(lengths)} sentences, average {mean:.1f} words, standard deviation {spread:.1f}, "
            f"longest {max(lengths)}"), findings


def syllables(word: str) -> int:
    """Vowel-group estimate of English syllables, dropping a silent final e."""
    word = word.lower()
    count = len(VOWEL_GROUP.findall(word))
    if word.endswith("e") and not word.endswith(("le", "ee", "ye")) and count > 1:
        count -= 1
    return max(1, count)


def interpolate(anchors: tuple[tuple[float, float], ...], value: float) -> float:
    """Piecewise-linear share 0-1 at `value` through (value, share) anchors sorted by value; clamped."""
    if value <= anchors[0][0]:
        return anchors[0][1]
    for (x0, y0), (x1, y1) in zip(anchors, anchors[1:]):
        if value <= x1:
            return y0 + (y1 - y0) * (value - x0) / (x1 - x0)
    return anchors[-1][1]


def human_likeness(values: dict) -> dict | None:
    """Share of human-typical style signals, 0-100, with each signal's share; None when too short."""
    parts = {}
    for name, (weight, anchors) in HUMAN_SIGNALS.items():
        if values[name] is None:
            return None
        parts[name] = round(100 * interpolate(anchors, values[name]), 1)
    total = sum(weight for weight, _ in HUMAN_SIGNALS.values())
    human = round(sum(HUMAN_SIGNALS[n][0] * share for n, share in parts.items()) / total, 1)
    return {"human_percent": human, "ai_percent": round(100 - human, 1), "signals": parts}


def measure(post: Post) -> dict:
    """Every metric's value with the counts behind it; a metric is None when the post is too short to score."""
    prose = [b for b in post.prose if b.kind != "item"]
    found = [s for block in prose for _, s in sentences(block)]
    lengths = [len(WORD.findall(s)) for s in found]
    # Readability counts list items as sentences, since its word count includes them.
    read_sentences = sum(len(sentences(block)) for block in post.prose)
    words = [w for block in post.prose for w in WORD.findall(block.text)]
    text = "\n".join(block.text for block in post.blocks)
    emoji = [block for block in post.blocks for char in block.text if is_emoji(char) and char not in DECORATIVE]
    counts = {
        "ai_phrases": sum(len(p.findall(text)) for _, p, _ in COMPILED_PHRASES),
        "marker_words": len(MARKER_WORDS.findall(text)),
        "em_dashes": len(re.findall(EM_DASH + r"|(?<=\s)--(?=\s)", text)),
        "decorative_symbols": sum(len(decorative_offsets(block.text)) for block in post.blocks),
        # beyond the post's allowance, plus every emoji in a heading
        "excess_emoji": max(0, len(emoji) - MAX_EMOJIS) + sum(1 for block in emoji if block.kind == "heading"),
        "nominalizations": sum(min(n, NOMINALIZATION_CAP) for n in collections.Counter(
            w.lower() for w in NOMINALIZATION.findall(text)).values()),
    }
    enough = len(words) >= MIN_METRIC_WORDS and len(lengths) >= MIN_METRIC_SENTENCES
    per_1000 = (lambda n: round(n * 1000 / len(words), 2)) if enough else (lambda n: None)
    mean = statistics.mean(lengths) if lengths else 0
    excess_dashes = (max(0.0, counts["em_dashes"] - EM_DASH_ALLOWANCE_PER_1000 * len(words) / 1000)
                     if words else 0.0)
    values = {
        "ai-pattern-density": per_1000(counts["ai_phrases"] + counts["marker_words"] + excess_dashes
                                       + counts["decorative_symbols"] + counts["excess_emoji"]),
        "sentence-variation": round(statistics.pstdev(lengths) / mean, 3) if enough and mean else None,
        "nominalization-rate": per_1000(counts["nominalizations"]),
        "readability": (round(206.835 - 1.015 * len(words) / read_sentences
                              - 84.6 * sum(syllables(w) for w in words) / len(words), 1)
                        if len(words) >= MIN_METRIC_WORDS and read_sentences >= MIN_METRIC_SENTENCES else None),
    }
    likeness = human_likeness(values)
    values["human-likeness"] = likeness["human_percent"] if likeness else None
    return {"values": values, "counts": counts, "words": len(words), "sentences": len(lengths),
            "human_likeness": likeness}


def check_readability(post: Post, settings: dict) -> tuple[str, list[dict]]:
    value = measure(post)["values"]["readability"]
    floor = settings["min_readability"]
    if value is None:
        return "too short to measure", [finding(None, f"needs {MIN_METRIC_WORDS}+ prose words and "
                                                      f"{MIN_METRIC_SENTENCES}+ sentences to score readability")]
    summary = f"Flesch reading ease {value:g} (must be above {floor:g})"
    if value <= floor:
        return summary, [finding(None, "hard to read: use shorter sentences and plainer words, and split "
                                       "sentences joined by a comma")]
    return summary, []


RUNNERS = {"reading-time": check_reading_time, "ai-punctuation": check_ai_punctuation,
           "ai-phrases": check_ai_phrases, "text-walls": check_text_walls, "visuals": check_visuals,
           "sentence-rhythm": check_sentence_rhythm, "readability": check_readability}


def check_text(markdown: str, checks: list[str] | None = None, *, wpm: float = DEFAULT_WPM,
               min_minutes: float = DEFAULT_MIN_MINUTES, max_minutes: float = DEFAULT_MAX_MINUTES,
               min_readability: float = DEFAULT_MIN_READABILITY) -> dict:
    """Run the selected checks (all by default) and return the report."""
    post = parse(markdown)
    settings = {"wpm": wpm, "min_minutes": min_minutes, "max_minutes": max_minutes,
                "min_readability": min_readability}
    results = []
    for name in [c for c in CHECKS if c in (checks or CHECKS)]:
        summary, findings = RUNNERS[name](post, settings)
        results.append({"name": name, "passed": not findings, "summary": summary, "findings": findings})
    return {"passed": all(r["passed"] for r in results), "settings": settings, "words": post.words,
            "checks": results}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic checks for a Markdown blog post.")
    parser.add_argument("post", help="path to the Markdown post")
    parser.add_argument("--check", action="extend", nargs="+", choices=CHECKS, metavar="NAME",
                        help=f"run only these checks: {', '.join(CHECKS)}")
    parser.add_argument("--min-minutes", type=float, default=DEFAULT_MIN_MINUTES)
    parser.add_argument("--max-minutes", type=float, default=DEFAULT_MAX_MINUTES)
    parser.add_argument("--wpm", type=float, default=DEFAULT_WPM, help="reading rate in words per minute")
    parser.add_argument("--min-readability", type=float, default=DEFAULT_MIN_READABILITY,
                        help="readability passes only above this Flesch reading ease")
    parser.add_argument("--metric", choices=METRICS,
                        help="print this metric's counts, then its value alone on the last line (exit 1 if the "
                             "post is too short to measure)")
    args = parser.parse_args(argv)
    if args.wpm <= 0 or args.min_minutes < 0 or args.max_minutes < args.min_minutes:
        parser.error("need --wpm > 0 and 0 <= --min-minutes <= --max-minutes")
    if args.metric and args.check:
        parser.error("use --metric or --check, not both")
    try:
        markdown = Path(args.post).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        parser.error(f"cannot read {args.post}: {exc}")
    if args.metric:
        measured = measure(parse(markdown))
        value = measured["values"][args.metric]
        print(json.dumps({"file": str(args.post), "metric": args.metric, **measured}))
        if value is None:
            print(f"too short to measure: needs {MIN_METRIC_WORDS}+ prose words and {MIN_METRIC_SENTENCES}+ "
                  "sentences")
            return 1
        if args.metric == "human-likeness":
            print(f"{value}% human-typical style, {measured['human_likeness']['ai_percent']}% AI-typical")
        print(value)
        return 0
    report = {"file": str(args.post), **check_text(markdown, args.check, wpm=args.wpm,
                                                   min_minutes=args.min_minutes, max_minutes=args.max_minutes,
                                                   min_readability=args.min_readability)}
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
