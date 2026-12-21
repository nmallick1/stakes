"""Deterministic checks for a Markdown blog post, used by the shipped "Blog writer" rubric.

Usage:
    python blog_check.py <post.md> [--check NAME ...] [--min-minutes 5] [--max-minutes 8] [--wpm 238]

Checks (all run unless --check selects some):
    reading-time     prose words fit the target reading time
    ai-punctuation   no em dashes, en dashes only in numeric ranges, few emoji, no decorative
                     characters, sentence-case headings, bold used sparingly
    ai-phrases       no researched AI-tell words or phrases; hedges and word triads kept rare
    text-walls       no paragraph longer than the sentence or word limit
    visuals          enough images or diagrams for the length, each with a text alternative
    sentence-rhythm  sentence length averages in range, varies, and has no very long sentence

Prints a JSON report. Exit code 0 when every selected check passes, 1 when any fails, 2 on usage
errors. These checks catch surface tells only; whether a post reads as human, holds one idea and
tells the truth is left to independent review.
"""
from __future__ import annotations

import argparse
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

CHECKS = ("reading-time", "ai-punctuation", "ai-phrases", "text-walls", "visuals", "sentence-rhythm")

EM_DASH = "\u2014"
EN_DASH = "\u2013"
DECORATIVE = set("\u2192\u2190\u2191\u2193\u2194\u21d2\u21d0\u21d4\u27f6\u27f5\u2794\u279c\u27a1"
                 "\u25b6\u25ba\u25c0\u25c4\u2022\u25e6\u25aa\u25ab\u25a0\u25a1\u25cf\u25cb\u25c6\u25c7"
                 "\u2605\u2606\u2713\u2714\u2717\u2718\u2726\u2727\u2728\u2756\u203b\u2705\u274c\u2b50")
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
        for offset, char in enumerate(text):
            if char in DECORATIVE:
                findings.append(finding(block.line_at(offset), f"decorative character U+{ord(char):04X} {char!r}"))
            elif is_emoji(char):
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
    compiled = [(label, re.compile(pattern, 0 if label == "sentence-initial Additionally" else re.IGNORECASE),
                 source) for label, pattern, source in AI_PHRASES]
    for block in post.blocks:
        text = block.text
        for label, pattern, source in compiled:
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


RUNNERS = {"reading-time": check_reading_time, "ai-punctuation": check_ai_punctuation,
           "ai-phrases": check_ai_phrases, "text-walls": check_text_walls, "visuals": check_visuals,
           "sentence-rhythm": check_sentence_rhythm}


def check_text(markdown: str, checks: list[str] | None = None, *, wpm: float = DEFAULT_WPM,
               min_minutes: float = DEFAULT_MIN_MINUTES, max_minutes: float = DEFAULT_MAX_MINUTES) -> dict:
    """Run the selected checks (all by default) and return the report."""
    post = parse(markdown)
    settings = {"wpm": wpm, "min_minutes": min_minutes, "max_minutes": max_minutes}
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
    args = parser.parse_args(argv)
    if args.wpm <= 0 or args.min_minutes < 0 or args.max_minutes < args.min_minutes:
        parser.error("need --wpm > 0 and 0 <= --min-minutes <= --max-minutes")
    try:
        markdown = Path(args.post).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        parser.error(f"cannot read {args.post}: {exc}")
    report = {"file": str(args.post), **check_text(markdown, args.check, wpm=args.wpm,
                                                   min_minutes=args.min_minutes, max_minutes=args.max_minutes)}
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
