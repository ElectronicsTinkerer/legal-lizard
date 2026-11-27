# Legal Lizard

Legal Lizard is an attempt to put companies' terms of service (TOS), privacy policies, cookie policies, and other related legal terms that you generally have to agree to when using any service online into a "proper" version-controlled system so that when a company says, "hey, we're updating our terms, you should re-read EVERYTHING to make sure you still agree," you can see exactly what has changed.

The directory structure is as follows:

* `companies` contains a subdirectory for each company which is under watch. Within a company's directory are individual text files for each legal document being tracked.
* `scripts` contains the system for scraping and parsing the online documents and formatting them into the text files contained in each company's directory.

The plan is to have a script run once a day and pull down a copy of the terms for every company listed in `companies.toml`. To make viewing git diffs easier, every period '.' character will be converted to a period followed by a newline. For lists, each list level includes two spaces at the start of the line to maintain the visual distinction of list items. Formatting and lists are modified to use markdown for inline formatting. For example, a bold and underline section would be formatted like `<u>**this**</u>`.


## A plea for legal.txt

This task would be so much easier and consumer-friendly if terms of service, privacy policies, and other documents were placed in a easy to find location. Here I propose a `legal.txt` file, similar to `robots.txt` and `security.txt`. `legal.txt` is a file that is placed at the root URL of a domain (e.g. `example.com/legal.txt`). It includes ALL legal agreements that pertain to users and systems interacting with the services provided by the website or company. See [zrcn.org's](https://zrcn.org/legal.txt) for an example.

## LICENSE

All content within this repository is governed by the license in the `LICENSE` file, with the exception of any and all content within the `companies` directory, which is under copyright of its respective owners.

