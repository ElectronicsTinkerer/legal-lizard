# Legal Lizard

Legal Lizard is an attempt to put companies' terms of service (TOS), privacy policies, cookie policies, and other related legal terms that you generally have to agree to when using any service online into a "proper" version-controlled system so that when a company says, "hey, we're updating our terms, you should re-read EVERYTHING to make sure you still agree," you can see exactly what has changed.

The directory structure is as follows:

* `domains` mirrors the structure of `domains.toml`: each org key like `com.duckduckgo` becomes `domains/com/duckduckgo/`, containing one markdown file per tracked legal document (e.g. `tos.md`, `pp.md`) plus a `legal.txt` — fetched from the site when `has_legaltxt = true`, otherwise generated from the scraped documents.
* `scripts` contains the system for scraping and parsing the online documents and formatting them into the text files contained in each org's directory under `domains`.

The plan is to have a script run once a day and pull down a copy of the terms for every company listed in `domains.toml`. To make viewing git diffs easier, every period '.' character will be converted to a period followed by a newline.

## Running the scraper

Requires **Python >= 3.13** (the writer uses `Path.read_text/newline=`, added in 3.13).

```sh
pip install -r scripts/requirements.txt
python3 scripts/scrape.py                 # scrape all orgs in domains.toml
python3 scripts/scrape.py --org com.duckduckgo   # one org only
python3 scripts/scrape.py --dry-run       # report without writing
```

### Scheduled runs (systemd)

`scripts/auto_update.py` runs the scraper on a clock, creates **one commit per org**
whose files under `domains/` changed (message: `Detected updates to <org>` plus a
`Sections` list of the changed documents), and then pushes once to the remote:

```sh
python3 scripts/auto_update.py                  # pull, scrape, commit per org, push
python3 scripts/auto_update.py --dry-run        # report only, no pull/commits/push
python3 scripts/auto_update.py --no-pull        # skip the pre-scrape pull
python3 scripts/auto_update.py --no-push        # commit locally, skip the push
python3 scripts/auto_update.py --branch weekly  # use a different runner branch
```

Scheduled runs work on a dedicated runner branch — `nightly-runner` by default,
created from `origin/main` on first use — so automated commits never land directly
on the branch you work on interactively. Pass `--branch` (or `--branch` to
`install.sh`) to use a different one. Before scraping, the runner does a
`git pull --ff-only` of that branch so it always starts from the newest remote
state; if the pull fails for any reason (offline, auth, non-fast-forward), the
pull is aborted and scraping continues with the local checkout instead of
failing the run.

If the push fails, the commits are left in the local repository and the exit code is
non-zero, so the failed run is visible (e.g. via `systemctl status legal-lizard`).

To install this as a systemd service + timer running under a dedicated service
account (the account must already exist, and needs an SSH key authorized for
`git@github.com` so the push works):

```sh
sudo useradd --system --home-dir /opt/legal-lizard --shell /usr/sbin/nologin legal-lizard
sudo deploy/install.sh --user legal-lizard --repo /opt/legal-lizard [--branch nightly-runner]
# daily at 06:00 local time (Persistent=true); remove with: sudo deploy/uninstall.sh
```

`install.sh` fails if the given account does not exist, writes repo-local git
identity (`user.name`/`user.email`), substitutes the unit placeholders, warns if the
account cannot SSH to GitHub, and enables `legal-lizard.timer`. Use `--user-units` to
install into `~/.config/systemd/user` without root.

Alternatively, to run once a day via cron, add e.g.:

```
0 6 * * * cd /path/to/legal-lizard && python3 scripts/scrape.py >> scrape.log 2>&1
```

Files are only rewritten when their content changes, so `git diff` shows exactly what a company changed.

### Output format

Per-document files use the `.md` extension and keep markdown formatting from the source
page (headings, lists, links, emphasis, tables) so they stay readable; HTML boilerplate
(nav menus, headers, footers) is stripped before conversion. Within text blocks, every
sentence-ending `.` still becomes `.`+newline for diff-friendly output. Each org directory
also contains a `legal.txt` (v1, CRLF, see spec below): fetched directly from the site when
`has_legaltxt = true`, otherwise generated from the scraped `.md` documents. `legal.txt`
files are pinned to CRLF in git via `.gitattributes`.

### Extraction of legal text from HTML pages

HTML pages are not stored raw. The `scripts/legal_lizard/extract.py` script first removes site boilerplate (e.g., nav menus, headers, footers, cookie banners, hidden elements, etc.) and keeps the most likely main-content container, so we're just tracking the stuff we care about. Per-org customization is possible two ways:

* Declarative, in `domains.toml`, using CSS selectors:

  ```toml
  [com.example]
  tos = "https://example.com/terms"
  extract = { keep = "article", drop = "header, footer, .promo" }
  ```

  `keep` restricts output to the first matching element; `drop` removes matching elements before the generic extraction runs.
* Programmatic, for complex cases. A function in `scripts/legal_lizard/extractors/` is registered with `@register_extractor("com.example")` that takes a `BeautifulSoup` and returns the element or text to keep.

### robots.txt overrides

The scraper normally refuses to fetch any URL disallowed by the site's `robots.txt`. Some sites (e.g. x.com, which sets `User-agent: *` → `Disallow: /`) block all crawlers even though their legal documents are public. For those orgs, set `robots_override = true` in `domains.toml`:

```toml
[com.x]
robots_override = true
tos = "https://x.com/en/tos"
```

Be respectful with this flag and only use this for public legal documents. You can keep the request rate low with `--delay`.

Sites without any override get the generic extraction; if that yields too little text, the scraper falls back to the previous whole-page behavior. Plain-text and legal.txt documents are never run through the HTML extractor.

## A plea for legal.txt

This task would be so much easier and consumer-friendly if terms of service, privacy policies, and other documents were placed in a easy to find location. Here I propose a `legal.txt` file, similar to `robots.txt` and `security.txt`. `legal.txt` is a file that is placed at common location (e.g. `example.com/legal.txt`). It includes ALL legal agreements that pertain to users and systems interacting with the services provided by the website or company. See [zrcn.org's](https://zrcn.org/legal.txt) for a live example.

Besides, wouldn't it be nice if all the agents scraping your website knew where to look, rather than using up the web server's bandwidth as they search around to figure out what they're allowed to do? ;)

### legal.txt format

Below is the v1.0.0/20261127 specification for `legal.txt`.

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
* A `legal-txt` document section identifies the standard itself: its `standard:` metadata is `<semver>/<YYYYMMDD>`, e.g. `standard: 1.0.0/20261127` — the semver of the spec and the ISO-ordered date of that revision.
* Metadata lines are `key: value` and appear only between the `== doc: ==` header and the `--` separator; everything after `--` is body text.
* Body content should be formatted using markdown (headings, lists, emphasis, links) so the plain-text file stays readable and diff-friendly. This is a recommendation and consumers must accept plain unformatted text as well.
* Additional keys not defined above may be added but do not expect universal parser support.

## LICENSE

All content within this repository is governed by the license in the `LICENSE` file, with the exception of any and all content within the `domains` directory, which is under copyright of its respective owners.

## AI Attribution

This project follows the [AI-Assisted Development Attribution convention v1.0.0](https://zrcn.org/conventions/ai-coding-attribution.html).

