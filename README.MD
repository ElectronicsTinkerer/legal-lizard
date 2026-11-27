# Legal Lizard

Legal Lizard is an attempt to put companies' terms of service (TOS), privacy policies, cookie policies, and other related legal terms that you generally have to agree to when using any service online into a "proper" version-controlled system so that when a company says, "hey, we're updating our terms, you should re-read EVERYTHING to make sure you still agree," you can see exactly what has changed.

The directory structure is as follows:

* `domains` mirrors the structure of `domains.toml`: each org key like `com.duckduckgo` becomes `domains/com/duckduckgo/`, containing one text file per tracked legal document (e.g. `tos.txt`, `pp.txt`, `legal.txt`).
* `scripts` contains the system for scraping and parsing the online documents and formatting them into the text files contained in each org's directory under `domains`.

## Running the scraper

```sh
pip install -r scripts/requirements.txt
python3 scripts/scrape.py                 # scrape all orgs in domains.toml
python3 scripts/scrape.py --org com.duckduckgo   # one org only
python3 scripts/scrape.py --dry-run       # report without writing
```

To run once a day via cron, add e.g.:

```
0 6 * * * cd /path/to/legal-lizard && python3 scripts/scrape.py >> scrape.log 2>&1
```

Files are only rewritten when their content changes, so `git diff` shows exactly what a company changed.

The plan is to have a script run once a day and pull down a copy of the terms for every company listed in `domains.toml`. To make viewing git diffs easier, every period '.' character will be converted to a period followed by a newline. For lists, each list level includes two spaces at the start of the line to maintain the visual distinction of list items. Formatting and lists are modified to use markdown for inline formatting. For example, a bold and underline section would be formatted like `<u>**this**</u>`.


## A plea for legal.txt

This task would be so much easier and consumer-friendly if terms of service, privacy policies, and other documents were placed in a easy to find location. Here I propose a `legal.txt` file, similar to `robots.txt` and `security.txt`. `legal.txt` is a file that is placed at common location (e.g. `example.com/legal.txt`). It includes ALL legal agreements that pertain to users and systems interacting with the services provided by the website or company. See [zrcn.org's](https://zrcn.org/legal.txt) for a live example.

### legal.txt format

Below is the v1.0.0 (20261127) specification for `legal.txt`.

* Must be served over HTTPS and as `text/plain` in UTF-8, with CRLF (`\r\n`) line endings per RFC2616.
* Should be placed under the `/.well-known/` path (see RFC8615) but may also be placed at the website root. Both locations may contain a `legal.txt` file (which shall be the same!)
* The file is a sequence of document sections:

```
== doc: <key> ==
title: <human-readable title>
covers: <glob, optional>
updated: <YYYY-MM-DD, optional>
--
<body text>
```

* `<key>` is the document type (`tos`, `pp`, `aup`, `cp`, …). When a site offers multiple variants of one type (e.g. GitHub's general vs. corporate terms), the key carries a suffix: `tos-corporate`.
* A `legal-txt` document section identifies the standard itself: its `standard:` metadata is `<semver> (<YYYYMMDD>)`, e.g. `standard: 1.0.0 (20261127)` — the semver of the spec and the ISO-ordered date of that revision.
* Metadata lines are `key: value` and appear only between the `== doc: ==` header and the `--` separator; everything after `--` is body text.
* Additional keys not defined above may be added but do not expect universal parser support.

## LICENSE

All content within this repository is governed by the license in the `LICENSE` file, with the exception of any and all content within the `domains` directory, which is under copyright of its respective owners.

