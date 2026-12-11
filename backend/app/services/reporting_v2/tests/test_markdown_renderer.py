from app.services.reporting_v2.contracts.report_blocks import MarkdownBlock
from app.services.reporting_v2.components.markdown.renderer import render_markdown


def test_markdown_renders_headings_inline_emphasis_lists_and_safe_links():
    block = MarkdownBlock(
        block_id="markdown-test",
        content="# Heading\n\n**Important** and *qualified*.\n\n- First\n- Second\n\n[TTL](https://example.com/ttl)",
    )
    html = render_markdown(block)
    assert "<h3" in html and "Heading</h3>" in html
    assert "<strong>Important</strong>" in html
    assert "<em>qualified</em>" in html
    assert "<ul" in html and "<li>First</li>" in html
    assert 'href="https://example.com/ttl"' in html


def test_markdown_escapes_raw_html_and_does_not_allow_script_links():
    block = MarkdownBlock(
        block_id="markdown-safe",
        content='<img src=x onerror="alert(1)">\n\n[bad](javascript:alert(1))',
    )
    html = render_markdown(block)
    assert "<img" not in html
    assert "&lt;img" in html
    assert 'href="javascript:' not in html
    assert "javascript:alert(1)" in html


def test_markdown_source_reference_token_creates_internal_lineage_link():
    block = MarkdownBlock(
        block_id="markdown-source-ref",
        content="The decision record is supported by [[source:iis-source-000-abc123]].",
    )
    html = render_markdown(block)
    assert 'href="#source-iis-source-000-abc123"' in html
    assert 'class="source-inline-reference"' in html
    assert "iis-source-000-abc123" in html
    assert "class=\"markdown-heading markdown-heading-5\"" not in html



def test_ordered_markdown_list_preserves_one_sequence_across_blank_lines():
    items = [f"{index}. Acceptance check {index}" for index in range(1, 13)]
    block = MarkdownBlock(block_id="ordered-list-pagination", content="\n\n".join(items))

    html = render_markdown(block)

    # One native ordered list lets Chromium continue the numbering naturally
    # across whitespace and any subsequent PDF page boundary.
    assert html.count('<ol class="markdown-list">') == 1
    assert html.count("</ol>") == 1
    assert html.count("<li>") == 12
    assert "Acceptance check 1" in html
    assert "Acceptance check 12" in html


def test_blank_line_followed_by_paragraph_closes_ordered_markdown_list():
    block = MarkdownBlock(
        block_id="ordered-list-followed-by-paragraph",
        content="1. First item\n\n2. Second item\n\nA separate paragraph.",
    )

    html = render_markdown(block)

    assert html.count('<ol class="markdown-list">') == 1
    assert "</ol><p class=\"markdown-paragraph\">A separate paragraph.</p>" in html
