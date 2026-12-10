"""轻量 HTML 可读文本提取，不执行脚本，不宣称完整阅读器排版。"""

from html.parser import HTMLParser
import re

IGNORED = {"script", "style", "noscript", "svg", "nav", "footer", "form", "template"}
BLOCKS = {"p", "div", "section", "article", "main", "br", "li", "tr", "h1", "h2", "h3", "pre"}


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.title = [], []
        self.ignored = []
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if self.ignored:
            if tag == self.ignored[-1]:
                self.ignored.append(tag)
            return
        if tag in IGNORED:
            self.ignored.append(tag)
        elif tag == "title":
            self.in_title = True
        elif tag in BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.ignored:
            if tag == self.ignored[-1]:
                self.ignored.pop()
            return
        if tag == "title":
            self.in_title = False
        elif tag in BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.ignored:
            (self.title if self.in_title else self.parts).append(data)


def extract_html(text):
    parser = TextExtractor()
    parser.feed(text)
    title = " ".join("".join(parser.title).split())[:500]
    lines = [re.sub(r"\s+", " ", line).strip() for line in "".join(parser.parts).splitlines()]
    return title, "\n".join(line for line in lines if line)
