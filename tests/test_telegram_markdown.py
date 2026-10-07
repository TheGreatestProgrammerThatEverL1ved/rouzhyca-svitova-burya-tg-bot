"""Markdown Extra and pagination must not leak browser HTML into Telegram."""
import pytest

from bot.presentation import paginate_html, paginate_markdown_html, render_markdown_html
from bot.telegram.common import _render_stored_text
from telegram_html_assertions import assert_telegram_html


def test_ordinary_markdown_keeps_supported_formatting():
    rendered = render_markdown_html(
        "# Heading\n\n**Bold** and *italic* with `x < y & z`.\n\n"
        "- First\n- Second\n\n1. Ordered\n2. Next\n\n"
        '[Link](https://example.com/?a=1&b=2 "title")\n\n'
        "```python\nx < y\n\n\nz & w\n```"
    )
    visible = assert_telegram_html(rendered)
    for snippet in ("<b>Heading</b>", "<b>Bold</b>", "<i>italic</i>",
                    "<code>x &lt; y &amp; z</code>", "• First", "• Second", "• Ordered", "• Next",
                    '<a href="https://example.com/?a=1&amp;b=2">Link</a>',
                    "<pre>x &lt; y\n\n\nz &amp; w\n</pre>"):
        assert snippet in rendered
    assert "Heading" in visible and "x < y" in visible


@pytest.mark.parametrize("source, expected", [
    ("> Quoted **text**\n\nAfter", ("Quoted text", "After")),
    ("Term\n: Definition with *emphasis*", ("Term", "Definition with emphasis")),
    ("HTML is useful.\n\n*[HTML]: Hyper Text Markup Language", ("HTML is useful.",)),
    ("Note[^1]\n\n[^1]: Full **footnote**", ("Note[1]", "Full footnote")),
    ("![Image <caption>](https://example.com/image.png)", ("Image <caption>",)),
    ("# Title {#id .class}\n\n**Value**{onclick=evil}", ("Title", "Value")),
    ("Before\n\n---\n\nAfter", ("Before", "After")),
    ("[Unsafe](javascript:alert) [Relative](#fragment)", ("Unsafe", "Relative")),
    ("[Malformed](http://[bad)", ("Malformed",)),
    ("&copy; &nbsp; &unknown; &#x1F1EB;", ("©", "\xa0", "&unknown;", "🇫")),
])
def test_extra_and_other_markdown_constructs_keep_visible_text(source, expected):
    visible = assert_telegram_html(render_markdown_html(source))
    for value in expected:
        assert value in visible


@pytest.mark.parametrize("source", [
    '<table><tr><td>Loan</td></tr></table>',
    '<script>alert("hello")</script>',
    '<b onclick="evil">literal bold</b>',
    '<div markdown="1">literal block</div>',
    "<?xml version='1.0'?>", "<!-- comment -->", "<!DOCTYPE html>",
    'x & <tag> <img src="bad">',
])
def test_raw_html_is_literal_text(source):
    assert assert_telegram_html(render_markdown_html(source)) == source
    assert assert_telegram_html(_render_stored_text(source, allow_markdown=True)) == source
    assert "<b>supported</b>" in render_markdown_html(source + "\n\n**supported**")


def test_legacy_html_stored_text_keeps_non_markdown_behavior():
    assert _render_stored_text("<b>Goal</b>") == "<b>Goal</b>"
    assert _render_stored_text("plain <goal>") == "plain <goal>"


def test_table_retains_headers_cells_and_inline_formatting():
    rendered = render_markdown_html(
        "| Loan | Repayment | Bonus |\n|---|---|---|\n"
        "| **100** | 150 | +50 |\n| 200 | `275` | *+100* |\n"
    )
    assert "• Loan: <b>100</b>\nRepayment: 150\nBonus: +50" in rendered
    assert "• Loan: 200\nRepayment: <code>275</code>\nBonus: <i>+100</i>" in rendered
    assert_telegram_html(rendered)


@pytest.mark.parametrize("source", [
    "**" + "🇫🇷 & <cell> " * 1200 + "**",
    "| Heading | Code |\n|---|---|\n| " + "*🇫🇷 & <cell>* " * 1200 + " | `last` |",
    "```python\n" + "🇫🇷 & <code>\n\n\n" * 1200 + "```",
])
def test_long_markdown_pages_preserve_every_visible_character(source):
    rendered = render_markdown_html(source)
    expected = assert_telegram_html(rendered, limit=100000)
    pages = paginate_markdown_html(source)
    assert len(pages) > 1
    assert "".join(assert_telegram_html(page, limit=1800) for page in pages) == expected


@pytest.mark.parametrize("limit", [64, 90, 1800, 3500, 4096])
@pytest.mark.parametrize("rendered", [
    "<b><i>" + "🇫🇷 &amp; &lt;x&gt; " * 400 + "</i></b>",
    '<a href="https://example.com/' + "x" * 5000 + '">🇫🇷 &amp; all visible text</a>',
    "<b>" * 20 + "🇫🇷 &amp; nested" + "</b>" * 20,
])
def test_pagination_accounts_for_entities_astral_text_and_tag_overhead(rendered, limit):
    expected = assert_telegram_html(rendered, limit=100000)
    pages = paginate_html(rendered, limit=limit)
    assert "".join(assert_telegram_html(page, limit=limit) for page in pages) == expected


def test_empty_rendering_and_pagination():
    assert render_markdown_html("") == ""
    assert paginate_markdown_html("") == [""]
    assert paginate_html("") == [""]
