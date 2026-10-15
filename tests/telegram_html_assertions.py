"""Transport assertions for the HTML subset emitted by presentation code."""
from html import unescape
from html.parser import HTMLParser


def assert_telegram_message(text: str, *, limit: int = 4096, parse_mode=None,
                            reply_markup=None, **kwargs) -> None:
    if parse_mode == 'HTML':
        assert_telegram_html(text, limit=limit)
    else:
        assert len(text.encode('utf-16-le')) // 2 <= limit
    if reply_markup:
        for row in reply_markup.inline_keyboard:
            for button in row:
                assert len(button.callback_data.encode('utf-8')) <= 64


def assert_telegram_html(text: str, *, limit: int = 4096) -> str:
    assert len(text.encode("utf-16-le")) // 2 <= limit

    class Parser(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=False)
            self.stack = []
            self.visible = []

        def handle_starttag(self, tag, attrs):
            assert tag in {"b", "i", "a", "code", "pre"}, tag
            if tag == "a":
                assert len(attrs) == 1 and attrs[0][0] == "href" and attrs[0][1]
            else:
                assert not attrs
            assert not any(parent in {"code", "pre"} for parent in self.stack)
            self.stack.append(tag)

        def handle_endtag(self, tag):
            assert self.stack and self.stack.pop() == tag, tag

        def handle_startendtag(self, tag, attrs):
            raise AssertionError(f"Unexpected self-closing tag: {tag}")

        def handle_data(self, data):
            assert not any(character in data for character in "<>&"), data
            self.visible.append(data)

        def handle_entityref(self, name):
            assert name in {"amp", "lt", "gt", "quot"}, name
            self.visible.append(unescape(f"&{name};"))

        def handle_charref(self, name):
            int(name[1:], 16) if name.lower().startswith("x") else int(name)
            self.visible.append(unescape(f"&#{name};"))

        def handle_comment(self, data):
            raise AssertionError("HTML comment leaked into Telegram output")

    parser = Parser()
    parser.feed(text)
    parser.close()
    assert not parser.stack, parser.stack
    return "".join(parser.visible)
