import markdown
from bs4 import BeautifulSoup


def safe_markup(content):
    soup = BeautifulSoup(markdown.markdown(content), "html.parser")
    for tag in soup.find_all(True):
        if tag.name in {
            "h1",
            "h2",
            "h3",
            "h4",
            "p",
            "ul",
            "ol",
            "li",
            "strong",
            "em",
            "blockquote",
            "code",
            "pre",
            "br",
            "hr",
        }:
            tag.attrs.clear()
        else:
            tag.unwrap()
    return str(soup)
