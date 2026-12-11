"""Safe, intentionally small Markdown renderer for authored report narratives.

Raw HTML is always escaped. Only the supported structural and inline constructs
are converted into HTML; unsupported syntax remains ordinary visible text.
"""
from __future__ import annotations

import re
from html import escape

from ...contracts.report_blocks import MarkdownBlock

_HEADING = re.compile(r"^\s{0,3}(#{1,4})\s+(.+?)\s*#*\s*$")
_UNORDERED = re.compile(r"^\s{0,3}[-*+]\s+(.+?)\s*$")
_ORDERED = re.compile(r"^\s{0,3}\d+[.)]\s+(.+?)\s*$")
_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_RULE = re.compile(r"^\s{0,3}(?:-{3,}|_{3,}|\*{3,})\s*$")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+|mailto:[^\s)]+)\)")
_INLINE_TOKEN = re.compile(r"(\*\*[^*]+\*\*|__[^_]+__|`[^`]+`|\*[^*]+\*|_[^_]+_)")


def _inline(value: str) -> str:
    """Escape text first, then selectively render safe links and source citations.

    ``[[source:<canonical-reference-id>]]`` creates an internal link to the
    matching exact source-register entry. It does not invent or resolve a source.
    """
    token = re.compile(
        r"\[\[source:([A-Za-z0-9][A-Za-z0-9._:-]{2,159})\]\]"
        r"|\[([^\]]+)\]\((https?://[^\s)]+|mailto:[^\s)]+)\)"
    )
    parts: list[str] = []
    cursor = 0
    for match in token.finditer(value):
        parts.append(_inline_without_links(value[cursor:match.start()]))
        if match.group(1):
            source_ref = match.group(1)
            href = escape(f"#source-{source_ref}", quote=True)
            label = escape(source_ref, quote=True)
            parts.append(f'<a class="source-inline-reference" href="{href}" aria-label="Open source reference {label}">{label}</a>')
        else:
            label = escape(match.group(2), quote=True)
            href = escape(match.group(3), quote=True)
            parts.append(f'<a href="{href}" rel="noopener noreferrer">{label}</a>')
        cursor = match.end()
    parts.append(_inline_without_links(value[cursor:]))
    return "".join(parts)


def _inline_without_links(value: str) -> str:
    parts: list[str] = []
    cursor = 0
    for match in _INLINE_TOKEN.finditer(value):
        parts.append(escape(value[cursor:match.start()], quote=True))
        token = match.group(0)
        if token.startswith(("**", "__")) and token.endswith(token[:2]):
            parts.append(f"<strong>{escape(token[2:-2], quote=True)}</strong>")
        elif token.startswith("`") and token.endswith("`"):
            parts.append(f"<code>{escape(token[1:-1], quote=True)}</code>")
        else:
            parts.append(f"<em>{escape(token[1:-1], quote=True)}</em>")
        cursor = match.end()
    parts.append(escape(value[cursor:], quote=True))
    return "".join(parts)


def render_markdown(block: MarkdownBlock) -> str:
    lines = block.content.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    output: list[str] = []
    paragraph: list[str] = []
    list_items: list[str] = []
    list_tag: str | None = None
    quote_lines: list[str] = []

    def flush_paragraph() -> None:
        if paragraph:
            output.append('<p class="markdown-paragraph">' + _inline(" ".join(part.strip() for part in paragraph)) + "</p>")
            paragraph.clear()

    def flush_list() -> None:
        nonlocal list_tag
        if list_tag and list_items:
            output.append(f'<{list_tag} class="markdown-list">' + "".join(f"<li>{item}</li>" for item in list_items) + f"</{list_tag}>")
        list_items.clear()
        list_tag = None

    def flush_quote() -> None:
        if quote_lines:
            output.append('<blockquote class="markdown-quote"><p>' + _inline(" ".join(quote_lines)) + "</p></blockquote>")
            quote_lines.clear()

    for raw_line in lines:
        line = raw_line.rstrip()
        if not line.strip():
            # A blank line separates paragraphs but does not necessarily end a
            # Markdown list. Keep the current list open until the next nonblank
            # block identifies whether the list continues or a different block
            # begins. This preserves one native <ol> across loose list items,
            # including lists that later paginate across PDF pages.
            flush_paragraph()
            flush_quote()
            continue

        heading = _HEADING.match(line)
        if heading:
            flush_paragraph(); flush_list(); flush_quote()
            level = min(6, len(heading.group(1)) + 2)
            text = _inline(heading.group(2))
            output.append(f'<h{level} class="markdown-heading markdown-heading-{level}">{text}</h{level}>')
            continue

        if _RULE.match(line):
            flush_paragraph(); flush_list(); flush_quote()
            output.append('<hr class="markdown-divider"/>')
            continue

        quote = _QUOTE.match(line)
        if quote:
            flush_paragraph(); flush_list()
            quote_lines.append(quote.group(1).strip())
            continue
        flush_quote()

        unordered = _UNORDERED.match(line)
        ordered = _ORDERED.match(line)
        if unordered or ordered:
            flush_paragraph()
            target_tag = "ul" if unordered else "ol"
            if list_tag and list_tag != target_tag:
                flush_list()
            list_tag = target_tag
            item_text = (unordered or ordered).group(1)
            list_items.append(_inline(item_text))
            continue

        flush_list()
        paragraph.append(line)

    flush_paragraph(); flush_list(); flush_quote()
    return '<div class="markdown-content">' + "".join(output) + "</div>"


__all__ = ["render_markdown"]
