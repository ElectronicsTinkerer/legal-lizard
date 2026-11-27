import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from legal_lizard.config import domain_from_key, load_config
from legal_lizard.format import sentence_per_line
from legal_lizard.parse import (
    detect_legaltxt_version,
    html_to_text,
    looks_like_html,
    parse_legaltxt_v2,
    split_legaltxt,
)
from legal_lizard.writer import write_if_changed

SAMPLE_HTML = """
<html><head><style>body { color: red; }</style></head>
<body><h1>Terms</h1>
<p>We may update these terms. You agree to them.</p>
<script>track()</script>
</body></html>
"""

SAMPLE_LEGALTXT = """################################
# TERMS OF SERVICE
# Covers: *.example.org
################################
Last updated: 2026-01-01

1. You agree to these terms. We may change them at any time.

################################
# PRIVACY POLICY
# Covers: *.example.org
################################
We collect basic request data. We protect it.
"""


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


def test_looks_like_html():
    assert looks_like_html("<html><body>x</body></html>")
    assert not looks_like_html("plain text, no markup")
    assert not looks_like_html("plain", content_type="text/plain; charset=utf-8")


def test_split_legaltxt_maps_sections():
    sections = split_legaltxt(SAMPLE_LEGALTXT)
    assert set(sections) == {"tos", "pp"}
    assert "You agree to these terms." in sections["tos"]
    assert "We collect basic request data." in sections["pp"]
    assert "Covers" not in sections["tos"]


SAMPLE_LEGALTXT_V2 = (
    "== doc: legal-txt ==\r\n"
    "title: legal.txt\r\n"
    "standard: 1.0.0 (20261127)\r\n"
    "--\r\n"
    "\r\n"
    "== doc: tos ==\r\n"
    "title: Terms of Service\r\n"
    "covers: *.example.org\r\n"
    "updated: 2026-01-01\r\n"
    "--\r\n"
    "You agree to these terms. We may change them.\r\n"
    "\r\n"
    "== doc: tos-corporate ==\r\n"
    "title: Corporate Terms of Service\r\n"
    "--\r\n"
    "Corporate users agree to more.\r\n"
    "\r\n"
    "== doc: pp ==\r\n"
    "title: Privacy Policy\r\n"
    "updated: 2023-07-08\r\n"
    "--\r\n"
    "We collect basic request data. We protect it.\r\n"
)


def test_detect_legaltxt_version():
    assert detect_legaltxt_version(SAMPLE_LEGALTXT_V2) == 2
    assert detect_legaltxt_version(SAMPLE_LEGALTXT) == 1


def test_parse_legaltxt_v2_metadata_and_standard():
    lt = parse_legaltxt_v2(SAMPLE_LEGALTXT_V2)
    assert lt.version == "1.0.0"
    assert lt.standard_date == "20261127"
    assert "legal-txt" not in lt.docs
    tos = lt.docs["tos"]
    assert tos.metadata["title"] == "Terms of Service"
    assert tos.metadata["covers"] == "*.example.org"
    assert "You agree to these terms." in tos.body
    assert "\r" not in tos.body  # CRLF normalized


def test_parse_legaltxt_v2_variant_keys():
    lt = parse_legaltxt_v2(SAMPLE_LEGALTXT_V2)
    assert set(lt.docs) == {"tos", "tos-corporate", "pp"}
    assert "Corporate users agree to more." in lt.docs["tos-corporate"].body


def test_split_legaltxt_dispatches_v2():
    sections = split_legaltxt(SAMPLE_LEGALTXT_V2)
    assert set(sections) == {"tos", "tos-corporate", "pp"}
    assert "We collect basic request data." in sections["pp"]


def test_write_if_changed(tmp_path):
    p = tmp_path / "sub" / "doc.txt"
    assert write_if_changed(p, "hello\n") is True
    assert write_if_changed(p, "hello\n") is False
    assert write_if_changed(p, "hello world\n") is True
    assert p.read_text(encoding="utf-8") == "hello world\n"
