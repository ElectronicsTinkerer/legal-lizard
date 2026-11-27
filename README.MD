# Legal Lizard

Legal Lizard is an attempt to put companies' terms of service (TOS), privacy policies, cookie policies, and other related legal terms that you generally have to agree to when using any service online into a "proper" version-controlled system so that when a company says, "hey, we're updating our terms, you should re-read EVERYTHING to make sure you still agree," you can see exactly what has changed.

The directory structure is as follows:

* `domains` mirrors the structure of `companies.toml`: each org key like `com.duckduckgo` becomes `domains/com/duckduckgo/`, containing one text file per tracked legal document (e.g. `tos.txt`, `pp.txt`, `legal.txt`).
* `scripts` contains the system for scraping and parsing the online documents and formatting them into the text files contained in each org's directory under `domains`.

## Running the scraper

```sh
pip install -r scripts/requirements.txt
python3 scripts/scrape.py                 # scrape all orgs in companies.toml
python3 scripts/scrape.py --org com.duckduckgo   # one org only
python3 scripts/scrape.py --dry-run       # report without writing
```

To run once a day via cron, add e.g.:

```
0 6 * * * cd /path/to/legal-lizard && python3 scripts/scrape.py >> scrape.log 2>&1
```

Files are only rewritten when their content changes, so `git diff` shows exactly what a company changed.

The plan is to have a script run once a day and pull down a copy of the terms for every company listed in `companies.toml`. To make viewing git diffs easier, every period '.' character will be converted to a period followed by a newline. For lists, each list level includes two spaces at the start of the line to maintain the visual distinction of list items. Formatting and lists are modified to use markdown for inline formatting. For example, a bold and underline section would be formatted like `<u>**this**</u>`.


## A plea for legal.txt

This task would be so much easier and consumer-friendly if terms of service, privacy policies, and other documents were placed in a easy to find location. Here I propose a `legal.txt` file, similar to `robots.txt` and `security.txt`. `legal.txt` is a file that is placed at the root URL of a domain (e.g. `example.com/legal.txt`). It includes ALL legal agreements that pertain to users and systems interacting with the services provided by the website or company. See [zrcn.org's](https://zrcn.org/legal.txt) for an example.

## LICENSE

All content within this repository is governed by the license in the `LICENSE` file, with the exception of any and all content within the `companies` directory, which is under copyright of its respective owners.

