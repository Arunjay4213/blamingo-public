"""Text in a pull request or issue body that nobody wrote as part of the request: what a review or summary tool put
there after the change existed, attribution lines, and the lines of the repo's own pull request template.
A deterministic rule on text, no model call, no network.

Every rule matches a marker the tool itself writes, or a line of the template, so a body with neither is returned as
it is, byte for byte.
"""

import re
from enum import StrEnum


class RemovedKind(StrEnum):
    # Between the start and the end marker a tool writes around its own text.
    BOT_BLOCK = "BotBlock"
    # From a heading a tool always writes, to the next heading of that level or above, or the end of the text.
    BOT_SECTION = "BotSection"
    # A whole line that only says which tool or co-author wrote the text.
    ATTRIBUTION_LINE = "AttributionLine"
    # A piece of the repo's own pull request template: a comment, checklist items, a heading whose section is empty.
    TEMPLATE_TEXT = "TemplateText"


def _comment(inner: str) -> re.Pattern:
    return re.compile(r"<!--\s*" + re.escape(inner) + r"\s*-->")


# (rule, start marker, end marker). Each pair was read in real pull request bodies: Greptile in 124 stored MadHacks
# bodies, the others in public pull requests found by a search for the marker on 2026-11-17.
BLOCKS = [
    ("GreptileComment", _comment("greptile_comment"), _comment("/greptile_comment")),
    ("CodeRabbitSummary", _comment("This is an auto-generated comment: release notes by coderabbit.ai"),
     _comment("end of auto-generated comment: release notes by coderabbit.ai")),
    ("CursorSummary", _comment("CURSOR_SUMMARY"), _comment("/CURSOR_SUMMARY")),
    ("EllipsisSummary", _comment("ELLIPSIS_HIDDEN"), _comment("ELLIPSIS_HIDDEN")),
    ("CubicDescription", _comment("This is an auto-generated description by cubic."),
     _comment("End of auto-generated description by cubic.")),
]
# (rule, heading line). Sourcery writes no end marker; its summary uses bold labels and lists, never a heading.
SECTIONS = [("SourcerySummary", re.compile(r"^(#{1,6}) Summary by Sourcery\s*$"))]
# (rule, whole line). A sentence that mentions a tool is the author's own text and stays.
LINES = [
    ("GeneratedWith", re.compile(r"^(?:\N{ROBOT FACE}\s*)?Generated with \[[^\]]+\]\([^)]+\)\.?$")),
    ("CoAuthoredBy", re.compile(r"^Co-authored-by:\s*\S.*$", re.IGNORECASE)),
    ("AssistedBy", re.compile(r"^Assisted-by:\s*\S.*$", re.IGNORECASE)),
]
HEADING = re.compile(r"^(#{1,6})\s")
FENCE = re.compile(r"^\s*(```|~~~)")
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
# A checklist item, with any list sign and any state of the box. Group 1 is the item's text.
CHECKBOX = re.compile(r"^[-*+] \[[ xX]\] ?(.*)$")
# How a body writes a template's checklist item: with a box, in a numbered list, or with a check mark for the box.
TICKED = re.compile(r"^(?:[-*+]|\d{1,3}[.)])\s+(?:\[[ xX]\]|[✅✔☑✓❌⬜]️?)\s*(.*)$")
# The same item with its box taken out, as a plain list item: xarray 11477 kept `- Tests added`.
BULLET = re.compile(r"^(?:[-*+]|\d{1,3}[.)])\s+(.*)$")


def _block_spans(text: str) -> list[tuple[int, int, str, RemovedKind]]:
    spans = []
    for rule, start, end in BLOCKS:
        position = 0
        while opened := start.search(text, position):
            closed = end.search(text, opened.end())
            # A start marker with no end marker removes nothing: the end of the tool's text is not known.
            if not closed:
                break
            spans.append((opened.start(), closed.end(), rule, RemovedKind.BOT_BLOCK))
            position = closed.end()
    return spans


def _line_spans(text: str) -> list[tuple[int, int, str, RemovedKind]]:
    """Sections and attribution lines, read line by line. A line inside a code fence is quoted text and never a marker."""
    spans = []
    offset = 0
    in_fence = False
    section = None
    for line in text.splitlines(keepends=True):
        start, offset = offset, offset + len(line)
        bare = line.strip()
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        heading = HEADING.match(bare)
        if section and heading and len(heading[1]) <= section[2]:
            spans.append((section[0], start, section[1], RemovedKind.BOT_SECTION))
            section = None
        if section:
            continue
        for rule, pattern in SECTIONS:
            if m := pattern.match(bare):
                section = (start, rule, len(m[1]))
        for rule, pattern in LINES:
            if pattern.match(bare):
                spans.append((start, offset, rule, RemovedKind.ATTRIBUTION_LINE))
    if section:
        spans.append((section[0], len(text), section[1], RemovedKind.BOT_SECTION))
    return spans


def _flat(line: str) -> str:
    return " ".join(line.split())


# A reworded checklist item is the template's when this share of its words, and at least MIN_ITEM_WORDS of them, are
# words of one template item: tox 4167's "added a news fragment" for "added news fragment in `docs/changelog` folder".
ITEM_WORD_SHARE = 0.75
MIN_ITEM_WORDS = 2
# An item that starts with the first words of a template item is that item with the author's note put in: tox 3988's
# "ran the linter (ruff v0.15.21, check + format --check) — clean" for "ran the linter to address style issues".
MIN_PREFIX_WORDS = 3
STOP_WORDS = frozenset("a an and are for in is of on or the there to with".split())


def _item_key(item: str) -> tuple[str, ...]:
    """A checklist item's words: lower case, without markup, a trailing parenthesis and punctuation, each word cut to
    its stem by a few English endings, so that `tests` and `test(s)`, `validate` and `validating` are one word."""
    text = re.sub(r"\s*\([^()]*\)\s*$", "", item.lower())
    words = re.findall(r"[a-z0-9]+", text)
    return tuple(re.sub(r"(ing|ed|es|s|e)$", "", w) if len(w) > 4 else w for w in words)


def _is_template_item(item: str, template_keys: set[tuple[str, ...]], reworded: bool = True) -> bool:
    """Whether a checklist item of a body is one of the template's in substance: the template's words, alone or
    followed by the author's note (`ran tests on Python 3.11 and 3.15: ran on 3.13 only`), and with `reworded` also
    its first MIN_PREFIX_WORDS words, or a rewording whose words are mostly the template item's (ITEM_WORD_SHARE).
    A plain list item of the author's is read without `reworded`, since nothing but its words marks it."""
    own = _item_key(item)
    content = [w for w in own if w not in STOP_WORDS]
    for key in template_keys:
        if key and own[:len(key)] == key:
            return True
        if not reworded:
            continue
        if len(key) >= MIN_PREFIX_WORDS and own[:MIN_PREFIX_WORDS] == key[:MIN_PREFIX_WORDS]:
            return True
        inside = sum(1 for w in content if w in key)
        if inside >= MIN_ITEM_WORDS and inside >= ITEM_WORD_SHARE * len(content):
            return True
    return False


def _template_spans(text: str, templates: list[str]) -> list[tuple[int, int, str, RemovedKind]]:
    """What a body holds of the repo's pull request templates: the template's comments, its checklist items whatever
    their checkbox says and in substance (`_is_template_item`), any other line that is a line of the template word for
    word, and a template heading when its section holds nothing but such lines.

    A template is the repo's text, not the author's request, and its checklist states what the repo asks of a change
    (a release note, docs, lint), which is the knowledge of the repo that a run measures. Text the author wrote
    stays, also under a template heading. A line inside a code fence is quoted text and never a template line.
    """
    comments = {_flat(c) for template in templates for c in COMMENT.findall(template)}
    items, headings, others = set(), set(), set()
    for template in templates:
        for line in COMMENT.sub("", template).splitlines():
            flat = _flat(line)
            if box := CHECKBOX.match(flat):
                items.add(_item_key(box[1]))
            elif HEADING.match(flat):
                headings.add(flat)
            elif flat:
                others.add(flat)
    if not (comments or items or headings or others):
        return []
    cut = [(m.start(), m.end()) for m in COMMENT.finditer(text) if _flat(m[0]) in comments]

    def in_comment(start: int, end: int) -> bool:
        return any(a <= start and end <= b for a, b in cut)

    # Each line as (start, end, what): Item, Heading with its level, Template, Own, or Blank.
    lines, offset, in_fence = [], 0, False
    for line in text.splitlines(keepends=True):
        start, offset = offset, offset + len(line)
        flat = _flat(line)
        fence = bool(FENCE.match(line))
        in_fence = in_fence != fence
        box = TICKED.match(flat)
        bullet = None if box else BULLET.match(flat)
        if in_fence or fence:
            what = ("Own", 0)
        elif not flat or in_comment(start, start + len(line.rstrip("\r\n"))):
            what = ("Blank", 0)
        elif box and _is_template_item(box[1], items):
            what = ("Item", 0)
        elif bullet and _is_template_item(bullet[1], items, reworded=False):
            what = ("Item", 0)
        elif flat in headings:
            what = ("Heading", len(HEADING.match(flat)[1]))
        elif flat in others:
            what = ("Template", 0)
        else:
            what = ("Own", len(HEADING.match(flat)[1]) if HEADING.match(flat) else 0)
        lines.append((start, offset, what))
    for i, (start, end, (what, level)) in enumerate(lines):
        if what in ("Item", "Template"):
            cut.append((start, end))
        elif what == "Heading":
            # The section runs to the next heading of this level or above, by the author or the template.
            section = []
            for _, _, (inner, inner_level) in lines[i + 1:]:
                if inner_level and inner_level <= level:
                    break
                section.append(inner)
            if "Own" not in section and "Heading" not in section:
                cut.append((start, end))
    # Neighbouring pieces with nothing but white space between them are one piece of the body.
    merged: list[list[int]] = []
    for start, end in sorted(cut):
        if merged and not text[merged[-1][1]:start].strip():
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(start, end, "PullRequestTemplate", RemovedKind.TEMPLATE_TEXT) for start, end in merged]


def strip_added_text(text: str, templates: list[str] | None = None) -> tuple[str, list[dict]]:
    """The text without what the rules match, and one entry per removed piece: `rule`, `kind`, `chars`, `text`.

    `templates` are the texts of the repo's pull request templates, for a pull request body.
    A piece inside an already removed piece is not listed again. Where a piece is cut out, the text before and after
    it is joined by one blank line; nothing else in the text changes.
    """
    spans = sorted(_block_spans(text) + _line_spans(text) + _template_spans(text, templates or []))
    kept, removed, position = [], [], 0
    for start, end, rule, kind in spans:
        if start < position:
            continue
        kept.append(text[position:start])
        removed.append({"rule": rule, "kind": kind, "chars": end - start, "text": text[start:end]})
        position = end
    if not removed:
        return text, []
    kept.append(text[position:])
    pieces = [piece.strip("\r\n") for piece in kept]
    return "\n\n".join(piece.rstrip() for piece in pieces if piece.strip()), removed
