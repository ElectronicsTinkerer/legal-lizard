import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from legal_lizard.config import domain_from_key, load_config
from legal_lizard.extract import extract_main_content, extract_main_soup, register_extractor
from legal_lizard.fetch import _detect_charset, PoliteFetcher
from legal_lizard.format import sentence_per_line
from legal_lizard.legaltxt_build import build_legaltxt
from legal_lizard.markdown import html_to_markdown
from legal_lizard.parse import html_to_text, looks_like_html, parse_legaltxt, split_legaltxt
from legal_lizard.writer import write_if_changed

SAMPLE_HTML = """
<html><head><style>body { color: red; }</style></head>
<body><h1>Terms</h1>
<p>We may update these terms. You agree to them.</p>
<script>track()</script>
</body></html>
"""

SAMPLE_LEGALTXT = (
    "== doc: legal-txt ==\r\n"
    "title: legal.txt\r\n"
    "standard: 1.0.0/20261127\r\n"
    "--\r\n"
    "\r\n"
    "== doc: tos ==\r\n"
    "title: Terms of Service\r\n"
    "covers: *.example.org\r\n"
    "updated: 2026-01-01\r\n"
    "--\r\n"
    "1. You agree to these terms. We may change them at any time.\r\n"
    "\r\n"
    "== doc: pp ==\r\n"
    "title: Privacy Policy\r\n"
    "covers: *.example.org\r\n"
    "--\r\n"
    "We collect basic request data. We protect it.\r\n"
)


def test_domain_from_key():
    assert domain_from_key("com.duckduckgo") == "duckduckgo.com"
    assert domain_from_key("org.zrcn") == "zrcn.org"


def test_load_config(tmp_path):
    cfg = tmp_path / "domains.toml"
    cfg.write_text(
        "[org.example]\nhas_legaltxt = true\n\n"
        "[com.example]\nhas_legaltxt = false\n"
        'tos = "https://example.com/terms"\n'
        'pp = "https://example.com/privacy"\n'
    )
    orgs = {o.key: o for o in load_config(cfg)}
    assert orgs["org.example"].has_legaltxt is True
    assert orgs["org.example"].legaltxt_url == "https://example.org/legal.txt"
    assert orgs["org.example"].docs == {}
    assert orgs["org.example"].out_dir == "org/example"
    assert orgs["com.example"].has_legaltxt is False
    assert orgs["com.example"].out_dir == "com/example"
    assert orgs["com.example"].docs == {
        "tos": "https://example.com/terms",
        "pp": "https://example.com/privacy",
    }


def test_load_config_real_file():
    repo_cfg = Path(__file__).resolve().parent.parent.parent / "domains.toml"
    orgs = {o.key: o for o in load_config(repo_cfg)}
    assert orgs["org.zrcn"].out_dir == "org/zrcn"
    assert orgs["com.duckduckgo"].out_dir == "com/duckduckgo"


def test_sentence_per_line_splits_sentences():
    out = sentence_per_line("One sentence. Another one! Done.")
    assert "One sentence.\nAnother one!" in out
    assert out.endswith("Done.\n")


def test_sentence_per_line_preserves_domains_and_numbers():
    out = sentence_per_line("See zrcn.org and 1.5 percent.")
    assert "zrcn.org and 1.5 percent.\n" in out


def test_sentence_per_line_preserves_abbreviations():
    out = sentence_per_line(
        "The type of request (e.g. GET, POST) matters. "
        "Use i.e. and etc. sparingly, as J. Smith said. Done."
    )
    assert "(e.g. GET, POST) matters.\n" in out
    assert "i.e. and etc. sparingly, as J. Smith said.\n" in out
    assert out.endswith("Done.\n")


def test_html_to_text_strips_scripts_and_styles():
    text = html_to_text(SAMPLE_HTML)
    assert "track()" not in text
    assert "color" not in text
    assert "You agree to them." in text


# This sample (C) DuckDuckGo. Pulled from "https://duckduckgo.com/privacy" on 2026-11-27.
INLINE_LINKS_HTML = """
<html><body><p>DuckDuckGo has been independent since 2008. While we started as a search engine,<!-- -->
<a href="https://example.com/app">our apps and extensions</a> now offer protection, including when<!-- -->
<a href="https://example.com/web">browsing the web</a>,<!-- -->
<a href="https://example.com/email">reading email</a>, and even<!-- -->
<a href="https://example.com/apps">using other apps</a>.</p>
<p>Second paragraph. It stays separate.</p></body></html>
"""


def test_html_to_text_keeps_inline_links_on_one_line():
    text = html_to_text(INLINE_LINKS_HTML)
    assert ("since 2008. While we started as a search engine, our apps and extensions "
            "now offer protection, including when browsing the web, reading email, "
            "and even using other apps.\n") in text
    assert "Second paragraph. It stays separate.\n" in text


def test_looks_like_html():
    assert looks_like_html("<html><body>x</body></html>")
    # Grubhub serves pages with no <!doctype>/<html> wrapper, starting at <head>.
    assert looks_like_html('<head><meta charset="utf-8"><title>t</title></head><body>x</body>')
    assert not looks_like_html("plain text, no markup")
    assert not looks_like_html("== doc: tos ==\r\ntitle: Terms\r\n")
    assert not looks_like_html('{"json": "api response"}')
    assert not looks_like_html("plain", content_type="text/plain; charset=utf-8")


def test_split_legaltxt_maps_sections():
    sections = split_legaltxt(SAMPLE_LEGALTXT)
    assert set(sections) == {"tos", "pp"}
    assert "You agree to these terms." in sections["tos"]
    assert "We collect basic request data." in sections["pp"]
    assert "Covers" not in sections["tos"]


SAMPLE_LEGALTXT_VARIANTS = (
    "== doc: tos ==\r\n"
    "title: Terms of Service\r\n"
    "--\r\n"
    "General terms.\r\n"
    "== doc: tos-corporate ==\r\n"
    "title: Corporate Terms of Service\r\n"
    "--\r\n"
    "Corporate users agree to more.\r\n"
)


def test_parse_legaltxt_metadata_and_standard():
    lt = parse_legaltxt(SAMPLE_LEGALTXT)
    assert lt.version == "1.0.0"
    assert lt.standard_date == "20261127"
    assert "legal-txt" not in lt.docs
    tos = lt.docs["tos"]
    assert tos.metadata["title"] == "Terms of Service"
    assert tos.metadata["covers"] == "*.example.org"
    assert "You agree to these terms." in tos.body
    assert "\r" not in tos.body  # CRLF normalized


def test_parse_legaltxt_variant_keys():
    lt = parse_legaltxt(SAMPLE_LEGALTXT_VARIANTS)
    assert set(lt.docs) == {"tos", "tos-corporate"}
    assert "Corporate users agree to more." in lt.docs["tos-corporate"].body


def test_split_legaltxt_variant_keys():
    sections = split_legaltxt(SAMPLE_LEGALTXT_VARIANTS)
    assert set(sections) == {"tos", "tos-corporate"}
    assert "Corporate users agree to more." in sections["tos-corporate"]


NAV_PAGE = """
<html><body>
<header><nav><a href="/">Home</a><a href="/products">Products</a>
<button aria-hidden="true">Main navigation menu closed</button></nav></header>
<main><article>
<h1>Terms of Service</h1>
<p>These Terms govern your use of the service. We may update them at any time.</p>
<p>By using the service you agree to these Terms. Please read them carefully.</p>
</article></main>
<footer><a href="/privacy">Privacy Statement</a><p>(c) 2026 Example Corp.</p></footer>
</body></html>
"""


def test_extract_main_content_drops_nav_and_footer():
    text = extract_main_content(NAV_PAGE)
    assert "These Terms govern your use" in text
    assert "agree to these Terms" in text
    assert "Home" not in text
    assert "Privacy Statement" not in text
    assert "Main navigation menu closed" not in text
    assert "Example Corp" not in text


def test_extract_main_content_keep_selector():
    text = extract_main_content(NAV_PAGE, keep="article")
    assert "These Terms govern your use" in text
    assert "Home" not in text


def test_extract_main_content_drop_selector():
    page = "<html><body><div id='content'><p>Legal body text here.</p>" \
           "<div class='promo'>Buy now!</div></div></body></html>"
    text = extract_main_content(page, drop=".promo")
    assert "Legal body text here." in text
    assert "Buy now!" not in text


def test_extract_main_content_registry_override():
    @register_extractor("com.test")
    def _extract(raw):
        from bs4 import BeautifulSoup
        return BeautifulSoup(raw, "html.parser").select_one("article")
    try:
        text = extract_main_content(NAV_PAGE, org_key="com.test")
        assert "These Terms govern your use" in text
        assert "Home" not in text
    finally:
        from legal_lizard import extract as _ex
        _ex._REGISTRY.pop("com.test", None)


def test_mastodon_extractor_unwraps_api_json():
    import legal_lizard.extractors  # noqa: F401  (loads mastodon.py)
    api = '{"updated_at": "2022-10-07", "content": "<p>Policy text.</p>"}'
    text = extract_main_content(api, org_key="social.mastodon")
    assert "Policy text." in text
    # Plain HTML still flows through the generic path.
    html = "<html><body><article><p>Regular page.</p></article></body></html>"
    assert "Regular page." in extract_main_content(html, org_key="social.mastodon")


def test_extract_main_content_falls_back_when_empty():
    tiny = "<html><body><p>Hi.</p></body></html>"
    text = extract_main_content(tiny)
    assert "Hi." in text


def test_extract_main_content_keeps_page_wrapped_in_header_class():
    # Steam wraps the whole page in body class "v6 ... v7menu responsive_page"
    # and a "responsive_page_frame with_header" div; neither root elements nor
    # layout wrappers named *header* may be treated as chrome.
    page = (
        "<html><body class='v6 widestore v7menu responsive_page'>"
        "<div class='responsive_page_frame with_header'>"
        "<div class='responsive_page_menu_ctn mainmenu'><a href='/'>Store</a></div>"
        "<div class='responsive_page_content'><div class='main_content'>"
        "<div id='ssa_box'>"
        "<h1>Privacy Policy Agreement</h1>"
        "<p>Valve respects the privacy of its visitors and customers.</p>"
        "<p>We process personal data only as described in this policy.</p>"
        "</div></div></div></div>"
        "</body></html>"
    )
    text = extract_main_content(page)
    assert "Valve respects the privacy" in text
    assert "ssa_box" not in text
    assert ">Store<" not in text and "Store" not in text


def test_extract_main_content_keeps_cookie_policy_page():
    # itch.io wraps legal articles in a class like "name_cookie-policy";
    # "cookie" must not be treated as a chrome (consent banner) marker there.
    page = (
        "<html><body>"
        "<div class='knowledge_base_article_page name_cookie-policy'>"
        "<div class='content_column'><div class='text_content'>"
        "<h1>Cookie Policy</h1>"
        "<p>We use cookies to remember your preferences and keep you signed in.</p>"
        "<p>You can restrict cookies in your browser settings at any time.</p>"
        "</div></div></div>"
        "<div class='cookie_banner'><a href='/accept'>Accept cookies</a></div>"
        "</body></html>"
    )
    text = extract_main_content(page)
    assert "We use cookies to remember your preferences" in text
    assert "Accept cookies" not in text


def test_load_config_extract_table(tmp_path):
    cfg = tmp_path / "domains.toml"
    cfg.write_text(
        '[com.example]\n'
        'tos = "https://example.com/terms"\n'
        'extract = { keep = "article", drop = "header, footer" }\n'
    )
    (org,) = load_config(cfg)
    assert org.extract == {"keep": "article", "drop": "header, footer"}
    assert org.docs == {"tos": "https://example.com/terms"}
    assert org.robots_override is False


def test_load_config_robots_override(tmp_path):
    cfg = tmp_path / "domains.toml"
    cfg.write_text(
        '[com.example]\n'
        'has_legaltxt = false\n'
        'robots_override = true\n'
        'tos = "https://example.com/terms"\n'
    )
    (org,) = load_config(cfg)
    assert org.robots_override is True
    assert org.docs == {"tos": "https://example.com/terms"}  # not treated as a doc URL


def test_fetch_respects_and_ignores_robots():
    class FakeResp:
        content = b"ok"
        text = "ok"
        headers = {"Content-Type": "text/plain"}
        def raise_for_status(self):
            pass

    class FakeSession:
        headers = {}
        def get(self, url, timeout=None):
            return FakeResp()

    import urllib.robotparser
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(["User-agent: *", "Disallow: /"])

    fetcher = PoliteFetcher(delay=0, session=FakeSession())
    fetcher._robots["example.com"] = rp
    from legal_lizard.fetch import FetchError
    try:
        fetcher.fetch("https://example.com/terms")
        assert False, "should have raised"
    except FetchError:
        pass
    assert fetcher.fetch("https://example.com/terms", ignore_robots=True) == "ok"


def test_disallow_reason_reports_matching_rule():
    import urllib.robotparser
    from legal_lizard.fetch import FetchError

    fetcher = PoliteFetcher(delay=0)
    rp = urllib.robotparser.RobotFileParser()
    rp.parse([
        "User-agent: *",
        "Disallow: /private/",
        "Allow: /private/ok",
        "User-agent: LegalLizard",
        "Disallow: /terms",
    ])
    fetcher._robots["example.com"] = rp

    # No rule matches / -> allowed, no reason.
    assert fetcher.disallow_reason("https://example.com/") is None
    # Specific UA entry wins over *.
    assert "Disallow: /terms" in (fetcher.disallow_reason("https://example.com/terms") or "")

    # With only a * group: longest match wins, so /private/ok is allowed again.
    rp_star = urllib.robotparser.RobotFileParser()
    rp_star.parse(["User-agent: *", "Disallow: /private/", "Allow: /private/ok"])
    fetcher._robots["example.com"] = rp_star
    assert fetcher.disallow_reason("https://example.com/private/ok") is None
    assert "Disallow: /private/" in (fetcher.disallow_reason("https://example.com/private/x") or "")
    # A specific UA entry shadows the * group for URLs it does not cover.
    fetcher._robots["example.com"] = rp
    assert fetcher.disallow_reason("https://example.com/private/x") is None

    try:
        fetcher.fetch("https://example.com/terms")
        assert False, "should have raised"
    except FetchError as e:
        assert "Disallow: /terms" in str(e)


def test_disallow_reason_reports_disallow_all():
    import urllib.robotparser

    fetcher = PoliteFetcher(delay=0)
    rp = urllib.robotparser.RobotFileParser()
    rp.disallow_all = True
    rp.last_checked = 1
    fetcher._robots["example.com"] = rp
    reason = fetcher.disallow_reason("https://example.com/terms")
    assert reason is not None and "401/403" in reason


def test_sentence_per_line_leaves_markdown_structure_alone():
    md = "# Terms of Service\nSee [the policy](https://x.com/p) for details. More.\n- item one. Two.\n1. first. second.\n| A | B |\n"
    out = sentence_per_line(md)
    assert out.startswith("# Terms of Service\n")
    assert "[the policy](https://x.com/p) for details.\nMore.\n" in out
    assert "- item one.\nTwo.\n" in out or "- item one. Two.\n" in out
    assert "| A | B |\n" in out


def test_html_to_markdown_headings_lists_links_table():
    html = (
        "<h1>Terms</h1>"
        "<p>Hello <a href=\"https://x.com\">link</a> and <strong>bold</strong>.</p>"
        "<ul><li>one</li><li>two<ul><li>nested</li></ul></li></ul>"
        "<ol><li>first</li><li>second</li></ol>"
        "<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>"
    )
    md = html_to_markdown(html)
    assert md.startswith("# Terms\n")
    assert "Hello [link](https://x.com) and **bold**." in md
    assert "- one\n" in md and "- two\n" in md and "  - nested\n" in md
    assert "1. first\n" in md and "2. second\n" in md
    assert "| A | B |\n| --- | --- |\n| 1 | 2 |" in md


def test_html_to_markdown_ignores_html_comments():
    html = "<p>Visible text.</p><!--/* Button text-->\n<p>More.</p>"
    md = html_to_markdown(html)
    assert "Visible text." in md and "More." in md
    assert "Button text" not in md


def test_extract_main_soup_returns_soup():
    soup = extract_main_soup(NAV_PAGE)
    assert soup.find("article") is not None
    assert soup.find("nav") is None


def test_build_legaltxt_roundtrip():
    docs = {"tos": "# Terms of Service\nYou agree to these terms. We may change them.\n",
            "pp": "# Privacy Policy\nWe collect data. We protect it.\n"}
    lt = build_legaltxt(docs)
    assert "\r\n" in lt
    # Spec: the whole file is CRLF — no bare LF may remain inside bodies.
    assert not re.search(r"(?<!\r)\n", lt)
    parsed = parse_legaltxt(lt)
    assert parsed.version == "1.0.0"
    assert parsed.standard_date == "20261127"
    assert set(parsed.docs) == {"tos", "pp"}
    assert parsed.docs["tos"].metadata["title"] == "Terms of Service"
    assert "You agree to these terms." in parsed.docs["tos"].body


def test_detect_charset_prefers_header_meta_and_bom():
    body = '<html><head><meta charset="utf-8"></head><body>hi</body></html>'.encode()
    # No charset in header -> meta tag wins (Avigilon-style text/html).
    assert _detect_charset(body, "text/html") == "utf-8"
    # Explicit header charset wins over meta.
    assert _detect_charset(body, "text/html; charset=iso-8859-1") == "iso-8859-1"
    # BOM beats everything.
    assert _detect_charset(b"\xef\xbb\xbfhi", None) == "utf-8-sig"
    # http-equiv content-type meta also works.
    http_equiv = b'<meta http-equiv="Content-Type" content="text/html; charset=UTF-8">'
    assert _detect_charset(http_equiv, "text/html") == "UTF-8"
    # Nothing declared -> None (caller falls back to requests' guess).
    assert _detect_charset(b"plain ascii", "text/plain") is None


def test_fetch_decodes_utf8_body_without_header_charset():
    html = '<html><head><meta charset="utf-8"></head><body><p>“quoted”</p></body></html>'
    body = html.encode("utf-8")

    class FakeResp:
        content = body
        headers = {"Content-Type": "text/html"}  # no charset, like avigilon.com
        def raise_for_status(self):
            pass

    class FakeSession:
        headers = {}
        def get(self, url, timeout=None):
            return FakeResp()

    fetcher = PoliteFetcher(delay=0, session=FakeSession())
    fetcher._robots["example.com"] = None  # skip robots.txt lookup
    text = fetcher.fetch("https://example.com/terms")
    assert "“quoted”" in text  # not mojibake 'â\x80\x9cquotedâ\x80\x9d'


def test_write_if_changed(tmp_path):
    p = tmp_path / "sub" / "doc.txt"
    assert write_if_changed(p, "hello\n") is True
    assert write_if_changed(p, "hello\n") is False
    assert write_if_changed(p, "hello world\n") is True
    assert p.read_text(encoding="utf-8") == "hello world\n"
