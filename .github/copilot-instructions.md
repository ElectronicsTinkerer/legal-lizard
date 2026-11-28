# Legal Lizard — Copilot Instructions

## What this project is

Legal Lizard tracks companies' public legal documents (terms of service, privacy
policies, acceptable-use policies, cookie policies) in git, so that when a company
updates its terms, `git diff` shows exactly what changed. It also proposes and
implements the **legal.txt standard** (v1.0.0/20261127), a `robots.txt`-style
plain-text file at a site's root listing all its legal agreements — see zrcn.org's
live example at https://zrcn.org/legal.txt.

## Repository layout

- `domains.toml` — watched organizations. Keys are dotted org keys (`com.duckduckgo`,
  `org.zrcn`); each table has `has_legaltxt = true/false` plus one `key = "URL"` entry
  per document (`tos`, `aup`, `pp`, `cp`, …). Doc keys may carry a variant suffix
  (e.g. `tos-corporate`). An optional inline `extract = { keep = "...", drop = "..." }`
  table gives CSS selectors for HTML extraction (see `extract.py`).
- `domains/<specifier>/<name>/` — scraped output, mirroring the TOML key:
  `com.duckduckgo` → `domains/com/duckduckgo/tos.md`. One **markdown** file per
  document, plus `legal.txt`: fetched whole when `has_legaltxt` is true, otherwise
  **generated** from the scraped docs (CRLF, pinned via `.gitattributes`).
  Content in `domains/` is copyrighted by its respective owners; everything else
  is under `LICENSE`.
- `scripts/` — the Python scraping system (see below).
- `README.MD` — project overview and the full **legal.txt v1 specification**.

## The scraper (`scripts/`)

Run from the repo root (deps in `scripts/requirements.txt`):

```sh
pip install -r scripts/requirements.txt
python3 scripts/scrape.py                          # all orgs
python3 scripts/scrape.py --org com.duckduckgo     # one org
python3 scripts/scrape.py --dry-run                # no writes
python3 -m pytest scripts/tests/                   # tests
```

Pipeline (`scripts/legal_lizard/`):

1. `config.py` — loads `domains.toml` with `tomllib`; **TOML dotted keys parse as
   nested tables**, so `_flatten()` reconstructs keys like `com.duckduckgo` (the
   inline `extract` table stays attached to its org). `OrgConfig.out_dir` maps the
   key to `com/duckduckgo`.
2. `fetch.py` — `PoliteFetcher`: checks `robots.txt` per domain
   (`urllib.robotparser`), sends an identifying `User-Agent`, and sleeps
   `--delay` seconds (default 1.0) between requests. Failures raise `FetchError`
   and never abort the whole run.
3. `extract.py` + `extractors/` — HTML boilerplate removal: strips nav/header/footer/
   aside, hidden and chrome-marked elements, keeps the best-scoring content container
   (`article`/`main`/text-density heuristic), with per-org overrides (Python registry
   via `@register_extractor`, or `keep`/`drop` selectors from `domains.toml`).
   `extract_main_soup()` returns the cleaned soup; `extract_main_content()` is the
   text-returning wrapper. Falls back to whole-page when too little survives.
4. `markdown.py` — `html_to_markdown()`: converts the cleaned soup to markdown
   (headings, nested lists, `[text](href)` links, emphasis, pipe tables, code fences,
   blockquotes). Per-doc outputs are `.md`.
5. `parse.py` — `html_to_text()` (BeautifulSoup) for HTML pages: breaks lines only at
   block-level tags so inline links/`<!-- -->` comments never split a paragraph, and
   collapses whitespace like a browser (except in `<pre>`). `parse_legaltxt()` for
   legal.txt v1 files (CRLF normalized, `== doc: <key> ==` sections, `key: value`
   metadata, `--` body separator; the `legal-txt` doc's `standard:` field gives
   `<semver>/<YYYYMMDD>`; keys allow `-` and `_`). `split_legaltxt()` returns
   `{doc_key: body}`.
6. `legaltxt_build.py` — `build_legaltxt()`: assembles a spec-conformant legal.txt
   (CRLF, `legal-txt` standard section, one section per doc; doc keys already use
   hyphens in domains.toml, e.g. `tos-corporate`, so no conversion is needed).
7. `format.py` — `sentence_per_line()`: every sentence-ending `.` becomes `.`+newline
   for diff-friendly output. It must NOT split after known abbreviations (`e.g.`,
   `i.e.`, `etc.`, `vs.`, titles, months, …) or single uppercase initials (`J.`),
   nor inside domains (`zrcn.org`) or decimals (`1.5`), nor on markdown structural
   lines (headings, list items, table rows, code fences).
8. `writer.py` — `write_if_changed()`: only writes when content differs, so git
   history records real changes only.
9. `cli.py` / `scrape.py` — orchestration; HTML pages go extract → markdown →
   sentence-per-line into `<doc>.md`; every org also gets a `legal.txt` (fetched if
   `has_legaltxt`, else generated); prints a written/unchanged/failed summary;
   exit code is non-zero only if every fetch failed.

## legal.txt v1.0.0/20261127 — key points

- Served over HTTPS as `text/plain; charset=utf-8`, CRLF (`\r\n`) line endings.
- Located at `/.well-known/legal.txt` (RFC8615) and/or the site root (both must be identical).
- A sequence of `== doc: <key> ==` sections: metadata lines (`title:`, `covers:`,
  `updated:`) then a `--` line, then the body. Body content **should** use markdown
  (SHOULD, not SHALL — plain text must remain acceptable).
- `== doc: legal-txt ==` section carries `standard: 1.0.0/20261127` to identify
  the spec revision.
- Doc keys: `tos`, `pp`, `aup`, `cp`, …, with optional `-variant` suffixes
  (`tos-corporate`). **There is no legacy format — v1 is the first and only version.**

## Conventions to follow

- Keep scraped files sentence-per-line (inside text blocks) and byte-stable: never
  reformat a file unless the source document changed (the writer enforces this).
  Per-doc files are `.md`; `legal.txt` stays `.txt` with CRLF (see `.gitattributes`).
- Be polite when scraping: honor robots.txt, identify with the LegalLizard
  User-Agent, and rate-limit.
- Tests live in `scripts/tests/test_legal_lizard.py`; add fixtures for any new
  parsing/formatting behavior.
- Don't commit secrets; `domains/` content is third-party copyright — only ever
  commit scraped output, not credentials.
