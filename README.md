# Kubernetes Documentation CLI

**A no-AI command-line browser for searching and reading Kubernetes
documentation, examples, and reference pages.**

`k8s-doc` is an independent Python command-line tool for finding and reading
the official Kubernetes documentation from a terminal. Search titles and paths
or opt in to full-text search, browse related pages, and review documented
command and YAML examples without switching workflows.

The tool is documentation-only: it does not connect to clusters, execute
commands, apply manifests, or generate AI answers. It complements the official
Kubernetes documentation; it does not replace it or tools such as `kubectl` and
`kubeadm`.

This project is independently maintained and is not affiliated with, endorsed
by, or sponsored by Kubernetes or the Cloud Native Computing Foundation
(CNCF). See [License and attribution](#license-and-attribution).

## What it can do

- Search Kubernetes documentation titles and paths.
- Search inside page content when title/path search is not enough.
- Browse documentation interactively with keyboard navigation.
- Read a page by topic, documentation path, or URL.
- Browse pages by documentation area, category, or path subtree.
- Follow headings and links to related Kubernetes documentation.
- Extract YAML and recognized shell-command examples from a page.
- Show page sections and individual sections.
- Cache the documentation index and visited pages to reduce repeat downloads.
- Work without an AI service, model, or third-party Python package.

## Requirements

- Python 3.
- An internet connection for the initial documentation index and any pages
  that are not already cached.
- A terminal for interactive browsing. Non-interactive output modes can also
  be used in scripts and pipelines.

The script uses Python's standard library. There is no package installation
step.

## Quick start

From the directory containing `k8s-doc.py`:

```bash
python3 k8s-doc.py --guide
python3 k8s-doc.py --help
python3 k8s-doc.py --interactive
```

Running it with no arguments also starts the interactive browser when attached
to a terminal:

```bash
python3 k8s-doc.py
```

To run it directly as a command:

```bash
chmod +x k8s-doc.py
./k8s-doc.py --interactive
```

To install it as `/usr/local/bin/k8s-doc` so you can run it from any
directory:

```bash
sudo install -m 755 k8s-doc.py /usr/local/bin/k8s-doc
k8s-doc --find deployment
```

Run the install command from the directory containing `k8s-doc.py`. It may
prompt for your password because `/usr/local/bin` is a system-wide location.
After installing, start the interactive browser with:

```bash
k8s-doc
```

If `/usr/local/bin` is not in your `PATH`, add it to your shell's `PATH` or use
the script directly with `python3 /path/to/k8s-doc.py`.

## Using the commands

The examples below use `k8s-doc`, assuming you installed it in
`/usr/local/bin`. If you have not installed it, run the same commands from the
script's directory with `python3 k8s-doc.py` instead.

If you do not want to remember commands, run `k8s-doc` to open the browser and
press `o` to see the available search, browsing, section, YAML, and command
actions.

### The usual workflow: find a page, then open it

**1. Search for a word or phrase.** Search looks at documentation page titles
and paths:

```bash
k8s-doc --find "network plugin"
```

For keywords that may only appear inside a page, add `--full-text`:

```bash
k8s-doc --find "node network" --full-text
```

Full-text search downloads pages in the selected scope on its first run,
searches their contents, and prints a matching text excerpt with each result.
It saves a compressed index for seven days, so later searches in the same
scope can reuse it without downloading those pages again. Narrow the initial
indexing work with `--area` or `--under`:

```bash
k8s-doc --area tasks --find "static pod" --full-text
k8s-doc --under /docs/concepts/ --find "network policy" --full-text
```

The scope is part of the index, so searching a different area or subtree
creates or reuses a separate index. `--refresh` rebuilds the index; `--clear-cache`
removes it. The full-text index is separate from the page cache, so
`--no-page-cache` does not disable reuse of a saved full-text index. In the
interactive browser, press `o` and choose the content-search action instead.
Do not combine `--interactive` with `--full-text`; use either the command-line
search or the browser action.

**2. Choose a result.** If the search returns too many results, limit the
number shown:

```bash
k8s-doc --find deployment --number 20
```

**3. Open the page using its exact path from the results:**

```bash
k8s-doc /docs/concepts/workloads/controllers/deployment/
```

For a quick try, you can open a topic directly, for example `k8s-doc pods`.
If more than one page matches, search first and copy the exact `/docs/.../`
path. A full Kubernetes documentation URL also works.

### Find command or YAML examples

To find a page with the example you need, search first:

```bash
k8s-doc --find kubeadm
```

Copy a matching page path from the results, then ask for its command examples:

```bash
k8s-doc --commands /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/
```

Each extracted command includes a nearby description when one is available.
After the command examples, the tool lists command-line flags and their
surrounding text when those flags are explicitly mentioned elsewhere on the
same documentation page. This is a page-level reference: flags may not apply
to every command shown, and the list is not guaranteed to include every option
the command supports. If the page does not mention any flags, the tool says so
rather than guessing. Commands are shown for reference only; the script does
not execute them.

In the interactive browser, open a page and press `e`. The Command examples
entry shows both the number of command examples and how many flag references
were found on that page.

To display YAML examples, search for the relevant page and use `--raw-yaml`:

```bash
k8s-doc --find deployment
k8s-doc --raw-yaml /docs/concepts/workloads/controllers/deployment/
```

Use `--yaml` if you want to view YAML examples in the regular document viewer:

```bash
k8s-doc --yaml /docs/concepts/workloads/controllers/deployment/
```

Some pages do not contain command or YAML examples. The script does not apply
manifests to your cluster.

### Find a heading or read one section

Show all headings in a page:

```bash
k8s-doc --sections pods
```

Show only the section whose heading contains `scheduling`:

```bash
k8s-doc --section scheduling /docs/concepts/workloads/pods/
```

### Browse an area or a group of pages

Use `--area` to list pages in a major part of the docs, or `--category` to
browse a subject:

```bash
k8s-doc --area tasks --list
k8s-doc --category networking
```

Use `--under` to show pages inside a particular docs path:

```bash
k8s-doc --under /docs/tasks/administer-cluster/ --list
```

By default, searches and lists show up to 100 results. Use `--number` to set a
different limit, or `--number 0` to show every match:

```bash
k8s-doc --under /docs/tasks/administer-cluster/ --list --number 0
```

### Browse interactively

```bash
python3 k8s-doc.py --interactive
```

Use **Up/Down** or **j/k** to move, **Enter** to open a page, and **PgUp/PgDn**
to scroll. The browser has tabs for Documentation, Concepts, Tasks, Tutorials,
and Reference. Useful keys include:

Press **`o`** on any screen to open an actions menu. Choose search, a
documentation area or category, or—when viewing a page—search within it,
browse its headings and links, or display its YAML and command examples.
This is the easiest way to discover options without memorizing commands.
Navigate the menu with **Up/Down** and select an action with **Enter**.

| Key | Action |
| --- | --- |
| `/` | Search or filter the visible list or current page |
| `o` | Open the context-sensitive actions menu |
| `c` | Choose a documentation category |
| `a` | Show all documentation again |
| `s` | Browse headings in the current document |
| `e` | Choose YAML or command examples |
| `y` / `x` | Show YAML / command examples for the current page |
| `n` / `N` | Move to the next / previous search match |
| `l` | Browse links to other Kubernetes documentation pages |
| `Esc` / `Backspace` | Clear a search or return to the previous screen |
| `q` | Return to the previous screen; quit from the main list |
| `m` / `Home` | Jump directly to the full documentation list from any screen |
| `Q` | Quit the interactive browser immediately from any screen |

You can start the browser at a particular page:

```bash
python3 k8s-doc.py --interactive /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/
```

## Command options at a glance

Run `k8s-doc --help` for a short reference, or `k8s-doc --guide` for the full
guide built into the script. Most commands follow this pattern:

```text
k8s-doc [OPTION] [TOPIC-OR-DOCUMENT-PATH]
```

For example, `k8s-doc --commands deployment` asks for command examples from a
page matching `deployment`. If that topic could match multiple pages, run
`k8s-doc --find deployment` first, then use the exact page path from the
results.

| Option | What it means |
| --- | --- |
| `TOPIC` | Open a page by short topic, exact `/docs/.../` path, or full URL |
| `--find WORDS` | Search documentation page titles and paths |
| `--full-text` | Search page contents with `--find`; first search indexes the selected scope |
| `--list [WORDS]` | List documentation paths, optionally filtered by words |
| `--area AREA` | Browse a major area such as `tasks` or `reference` |
| `--category CATEGORY` | Browse a subject such as `networking` or `storage` |
| `--under PATH` | Limit results to pages beneath a documentation path |
| `--interactive` | Start the keyboard-driven browser |
| `--sections` | List the headings in a page |
| `--section NAME` | Show a single matching section |
| `--commands` | Show recognized command examples from a page |
| `--yaml` | View YAML examples in the regular document viewer |
| `--raw-yaml` | Print only YAML examples and their descriptions |
| `--number COUNT` | Set the maximum results; `0` means show all |
| `--refresh` | Refresh the docs index and fetch visited pages from the website |
| `--no-page-cache` | Fetch a page without reading or updating its local cache |
| `--cache-info` | Show how much local cache is being used |
| `--clear-cache` | Delete the locally cached index and pages |
| `--no-intro` | Hide the first paragraph when displaying an article |

## Caching and connectivity

The script caches the English Kubernetes documentation sitemap for 24 hours.
Visited documentation pages are gzip-compressed and cached for up to seven
days, with a maximum page-cache size of 64 MiB. Older cached pages are removed
when the size limit is reached.

The cache is stored under:

```text
~/.cache/k8s-doc/
├── sitemap.json
├── content-index-*.json.gz
└── pages/
```

Full-text indexes are scoped to the selected page set and expire after seven
days. `--cache-info` includes their size, and `--clear-cache` removes them
along with the sitemap and cached pages. `--no-page-cache` applies to cached
individual pages; it does not bypass a previously saved full-text index.

The cache is not a complete offline copy of Kubernetes documentation. The
script needs internet access to obtain the initial sitemap and to read pages
that are not cached. A previously cached page may still be available if a
later request cannot reach the website.

Cache commands:

```bash
python3 k8s-doc.py --cache-info
python3 k8s-doc.py --refresh --find deployment
python3 k8s-doc.py --clear-cache
```

## Scope and limitations

- This is a terminal interface to the official Kubernetes documentation, not a
  full local mirror.
- It retrieves documentation from `kubernetes.io`; cached content can become
  stale until refreshed or until its cache expires.
- Example extraction depends on how examples are formatted in each page.
  Some pages have no YAML examples or recognized command blocks.
- The tool helps you find and reference guidance. Review commands and manifests
  for your cluster and environment before using them.
- Interactive browsing requires a terminal that supports Python's `curses`
  interface.

## License and attribution

This is an independent utility for navigating Kubernetes documentation. It is
not an official Kubernetes project and is not affiliated with, endorsed by, or
sponsored by the Kubernetes project or the Cloud Native Computing Foundation
(CNCF).

The original source code in this repository is made available under the MIT
License; see [LICENSE](./LICENSE). This license does not apply to Kubernetes
documentation retrieved from [kubernetes.io/docs](https://kubernetes.io/docs/),
which is maintained by the Kubernetes project and remains subject to its own
terms.

For the project's purpose, development background, and a LinkedIn post draft,
see [note.md](./note.md).
