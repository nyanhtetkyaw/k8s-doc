# Kubernetes Documentation CLI

**A command-line browser for searching and reading Kubernetes documentation,
examples, and reference pages.**

`k8s-doc` is an independent Python command-line tool for finding and reading
the official Kubernetes documentation from a terminal. Search titles and paths
or opt in to full-text search, browse related pages, and review documented
command and YAML examples without switching workflows.

The tool does not execute example commands, apply manifests, or connect to a
cluster. It complements the official Kubernetes documentation; it does not
replace it or tools such as `kubectl` and `kubeadm`.

This project is independently maintained and is not affiliated with, endorsed
by, or sponsored by Kubernetes or the Cloud Native Computing Foundation
(CNCF). See [License and attribution](#license-and-attribution).

## Demonstration

Watch [k8s-doc: Find Kubernetes Docs and Examples from Your Terminal](https://youtu.be/YsZCPNMAung)
on YouTube.

If k8s-doc is useful to you, consider giving the
[repository a star](https://github.com/nyanhtetkyaw/k8s-doc). Your support
motivates me to keep improving this tool and creating more projects. Thank you!

## What it can do

- Search Kubernetes documentation titles and paths.
- Search inside page content when title/path search is not enough.
- Browse documentation interactively with keyboard navigation.
- Read a page by topic, documentation path, or URL.
- Browse pages by documentation area, category, or path subtree.
- Follow headings and links to related Kubernetes documentation.
- Extract YAML and recognized shell-command examples from a page.
- Search code examples across pages, filter by type and scope, and copy or export them.
- Select an available archived version of the official Kubernetes documentation.
- Download documentation for offline use and revisit browsing history.
- Show page sections and individual sections.
- Cache the documentation index and visited pages to reduce repeat downloads.
- Use Python's standard library without installing third-party packages.

## Requirements

- Python 3.
- An internet connection for the initial documentation index and any pages
  that are not already cached.
- A terminal for interactive browsing. Non-interactive output modes can also
  be used in scripts and pipelines.

The script uses Python's standard library. Keep `k8s-doc.py` and
`k8s_doc_config.py` together to use configurable keybindings. There is no
third-party package installation step.

## Quick start

From the directory containing `k8s-doc.py`:

```bash
python3 k8s-doc.py --guide
python3 k8s-doc.py --help
python3 k8s-doc.py
```

Running it with no arguments starts the interactive browser when attached
to a terminal.

To run it directly as a command:

```bash
chmod +x k8s-doc.py
./k8s-doc.py
```

To install it as `/usr/local/bin/k8s-doc` so you can run it from any
directory:

```bash
sudo install -m 755 k8s-doc.py /usr/local/bin/k8s-doc
sudo install -m 644 k8s_doc_config.py /usr/local/bin/k8s_doc_config.py
k8s-doc --find deployment
```

Run the install commands from the directory containing both files. They may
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
using up to eight concurrent fetches, searches their contents, and prints a
matching text excerpt with each result.
It saves a compressed index for seven days by default, so later searches in the same
scope can reuse it without downloading those pages again. Narrow the initial
indexing work with `--area` or `--under`:

```bash
k8s-doc --area tasks --find "static pod" --full-text
k8s-doc --under /docs/concepts/ --find "network policy" --full-text
```

The scope is part of the index, so searching a different area or subtree
creates or reuses a separate index. `--refresh` rebuilds the index; `--clear-cache`
removes it. The full-text index is separate from the page cache, so
`--no-page-cache` does not disable reuse of a saved full-text index. On the
first search, `-n` limits displayed results, not the pages that must be indexed.
In the interactive browser, press `/` from the document list to search page contents
in the selected area, category, and subtree. Enter a keyword or sentence; pages
must contain all search words, in their titles, paths, or contents. Results
group matches by page and show a count and excerpt rather than repeating the
page for each occurrence. Press `d` to hide or show excerpts. A phrase such as `kube proxy` also matches
`kube-proxy`. Select a page and press Enter to open its first match; use `n`
and `N` in the page to navigate matches. Press `q` to return to the results, then `q` again to return to
the document list, including when there are no matches. Use `o` for the
title-and-path-only search.

On the search-results screen, press `y` for YAML or `x` for command examples
from all matching pages. Each example includes its description and source;
press Enter for details and `/` to filter the examples further. Press `q` to
return to the search results. The examples come from matching pages and may
not themselves contain the original search words.

The first interactive content search may download many pages. Press `q` or
Esc during indexing to cancel; the current page request may take up to 30
seconds to finish. A partial index is not saved. Failed pages are reported,
and results can be incomplete. Individual page-loading progress is not shown.
Use either the command-line full-text search or the browser action.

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

Each extracted command includes its nearby description, documented synopsis or
usage, and flags mentioned on the same page. These are **page-level
references**: they may not apply to every example, and may not list every
supported option. If the page does not document any flags, the tool says so
rather than guessing. Commands are shown for reference only; the script does
not execute them.

In the interactive browser, open a page and press `e` to choose command, script,
or YAML examples. Press `/` to filter, and Enter to inspect an example with its
page's usage and options. Press `q` to return to the filtered list. You can
also press `x` for commands or `z` for scripts. A separate page-wide option
reference remains available in the list.

Search for YAML examples across documentation by keyword or phrase:

```bash
k8s-doc --yaml kube-proxy
k8s-doc --yaml replicaset
k8s-doc --yaml "kube config"
k8s-doc --yaml api config
k8s-doc --yaml deployment --area concepts --number 20
```

The search examines page titles, paths, and complete article text, and shows
the YAML blocks from matching pages with their source URLs and headings. Direct
example matches appear first; a result marked `MATCH: page text` may be only
indirectly related. All matches are shown by default; `--number` limits them.
The first search indexes every page in the selected scope and can take a long
time and substantial network traffic. Use `--area`, `--category`, or `--under`
to narrow it. Pages are fetched concurrently, and later searches reuse the
index for seven days by default. If pages fail, successful results are cached with an
incomplete warning and only failed pages are retried on the next search.
Press Ctrl-C to cancel indexing; an interrupted index update is not saved.

In a terminal, these results open in a viewer. Press `e` to list the current
results with descriptions, `/` to filter that list, and Enter to open an
example. Press `q` to return to the filtered list; further `q` presses undo
list filters before returning to the viewer. Press `a` for all example types,
`x` for commands and scripts, `y` for YAML, or `z` for scripts only.
Press `u` to show examples with documented usage or options. Type switches collect
matching examples across the original search scope, including pages without
YAML matches. They can be used even if the initial search found no YAML.
Descriptions, source URLs, and page-level usage and options are included.
Each view shows its example total, counting each block once even if its types
overlap. The Commands total includes scripts. The list filter searches type,
description, source, and content; submit an empty filter to clear it. The list
shows the total before the `--number` limit and applies the limit after filtering.
Descriptions start as brief, rule-based previews, not AI summaries; press `d`
to toggle full descriptions. The list filter searches the full descriptions
even when previews are shown.
The first filter may need to load those pages. Individual fetch errors are
hidden, but an incomplete-results warning remains visible.
Press `/` to find and highlight text in the displayed examples; `n`/`p` move
between individual matches, including multiple matches on one line. Submit an
empty search to clear the highlights. Press `q` to undo the most recent
search, usage filter, description toggle, or type switch; `q` from the original
view exits. `m` opens the main documentation list, and `Q` quits directly.
`--number` also limits each filtered view. Piped output remains plain YAML
search results.

Use an exact path or URL to view YAML from just that page, as before:

```bash
k8s-doc --yaml /docs/concepts/workloads/controllers/deployment/
k8s-doc --raw-yaml /docs/concepts/workloads/controllers/deployment/
```

In a terminal, `--raw-yaml` also searches YAML across pages by keyword. When
redirected, it prints unique YAML blocks from one page without descriptions,
separated by `---`. Recognized YAML heredoc contents are included without
executing shell commands or expanding variables. If none are found, it reports
an error on stderr. Mixed shell/YAML blocks that cannot be separated are skipped
with a warning.

Redirect or pipe a keyword search to save or copy results with their source
information. Shell redirection with `>` can overwrite an existing file.
YAML detection depends on page markup and may miss untagged
examples. The script does not apply manifests to your cluster.

Search command examples by keyword or sentence in the same way:

```bash
k8s-doc --commands etcdctl
k8s-doc --commands "static pod"
k8s-doc --commands kubelet proxy --area tasks
k8s-doc --commands cordon
```

This searches the selected documentation scope, including page text, and
displays commands from matching pages with descriptions, sources, and
page-level usage and options. A page-text match can be indirect. The viewer
keeps the original search in its banner; `y`, `x`, and `z` switch between YAML,
commands with scripts, and scripts from the original search scope; `a` shows all
matching example types, and `e` opens the filterable list. `q` steps back
through changes, `m` opens the main list, and `Q` exits. Loading is
shown during searches; the first search may take a long time. Use an exact
path or URL to extract commands from one page instead. `--number` works with
command keyword searches too.

Command keyword searches include scripts as well as command examples.
Kubeadm phase lists are labeled as references, not complete commands. A
leading `/` in the source identifies a subphase of the preceding phase; the
display shows the parent and subphase together.
The `u` filter uses usage or options documented on the source page; it does
not guarantee that every listed item is a complete executable command.
Command detection includes recognized tools and shell-labeled blocks, which
may include scripts or output. It depends on documentation markup and cannot
guarantee every command is found. Check spelling if there are no matches;
download failures are still reported. An empty keyword search is a normal
result; with redirected output it prints a message and exits successfully.
Failed downloads are reported; if they leave no results, the command exits
unsuccessfully.

### Search examples across pages

```bash
k8s-doc --search "kubectl pods" -type commands --area tasks
k8s-doc --search "kind Pod" -type yaml --number 0
k8s-doc --search "deployment" > examples.txt
k8s-doc --search "deployment" | pbcopy  # macOS
k8s-doc --modules --search "kubelet" -type commands
```

Each result shows its page, heading, type, and full code block. Command and
script results also include usage and option references from their page.
In color-capable terminals, recognized YAML, command, and script blocks are
highlighted in results, sections, and example details. Script colors distinguish
common keywords, flags, strings, variables, and comments; detection is
heuristic, not a full language parser. YAML within a shell here-document is
highlighted as YAML, and a mixed block can match multiple types. Long lines
wrap visually without removing content. Use `--no-color` to disable terminal
colors. Classification depends on documentation markup and heuristics.
Keywords match the page title, path, heading, nearby description, block
contents, or page-level usage and options for command and script results.
Direct matches in an example appear before page-title or page-level matches;
ties follow the documentation scope order.
The updated example index is rebuilt on the first search after upgrading.
`-type` accepts `all`, `commands`, `yaml`, `scripts`, or `other` (default
`all`). The older `--search-examples` and `--example-type` names still work;
classification is heuristic. Combine with `--area`, `--category`, or `--under`
to limit the search. The first search downloads and indexes its scope, which
may take considerable time and network traffic. The index is cached for seven
days by default. Partial indexes retain successful pages and retry failures on the next
search; warnings remain visible while results are incomplete.

In a terminal, `--search` opens a selectable result list. Press `/`
to filter by description, source, or content, Enter to view an example, and
`q` to return to the filtered list. The header shows the search and scope;
failed pages remain visible as an incomplete-results warning. `-n` limits
displayed results after filtering; `-n 0` shows all. Piped output remains
non-interactive.

In the interactive actions menu (`o`), choose **Search examples across
documentation**, enter keywords and a type, then use `/` to further filter the
results. Example descriptions use nearby section text and identifiable content
such as resource kinds and names or commands. Generic output labels are
identified where possible; descriptions are heuristic and may be incomplete.
Enter opens the full example and description. Redirected and piped results
include source information.

### Find a heading or read one section

Show all headings in a page:

```bash
k8s-doc --sections pods
```

Start with a keyword or phrase filter on a specific page:

```bash
k8s-doc --sections scheduling /docs/concepts/workloads/pods/
k8s-doc --sections "suitable node" /docs/concepts/workloads/pods/
```

The filter searches headings and their directly associated prose and examples,
case-insensitively. A phrase can span line breaks. In the interactive list,
`/` changes the filter, Esc clears it, and Enter opens the full section or
example. Redirected output lists matching headings. To print the full text of
the first matching section instead, use `--section` (singular) with the same
arguments; heading matches take precedence over content matches. Direct
documentation URLs also work in place of paths.

The same browser works for any resolved topic or documentation path, for
example `k8s-doc --sections deployments` or
`k8s-doc --sections /docs/concepts/configuration/configmap/`. Multi-word topics
also work: `k8s-doc --sections "static pod"`. If several pages match in a
terminal, choose one and press Enter; `q` returns to the matching pages.
For redirected output, use an exact path when a topic matches multiple pages.

In a terminal, this opens an interactive list of headings and compact example
previews. Use Up/Down (or `j` / `k`) to select a heading or example; Enter
opens the section or the complete example. Press `e` to see page totals by
type; choose a type and press Enter to browse its descriptive example list.
Use `/` to filter the example list by description or content, and Enter to
open an example. Press `q` to return through the list and type menu to
headings. In headings, `/` filters and `t` cycles types, including other
examples not shown in the type menu. Counts cover the whole page, and types can
overlap. Flag counts are unique references mentioned elsewhere on the page,
not flags counted inside examples. `?` shows shortcuts.
Example types are heuristic and can overlap. Standalone Note, Caution, and
Warning labels without code are omitted from the unfiltered list, but can
appear when their text matches a filter. Redirected output remains a plain
heading list.

Show headings containing YAML in all pages matching a topic:

```bash
k8s-doc -s "static pod" -type yaml
```

The filter checks code blocks directly under each heading, not its subheadings.
Use `commands`, `scripts`, `yaml`, `other`, or `all` (any code block); an exact
documentation path restricts the search to that page. Results open as a list in
a terminal and are printed when redirected. The terminal list groups headings
by page; open a heading to see its complete source URL and section contents.
In a selected section, `s` opens the source page's headings; `q` returns to the
section and then to the results.

Show the first section matching `scheduling` in its heading or content:

```bash
k8s-doc --section scheduling /docs/concepts/workloads/pods/
```

Search headings across pages by omitting the topic:

```bash
k8s-doc --section "kubelet proxy"
k8s-doc --modules --section kubelet -n 0
```

All query words must occur in the heading. Scope the search with `--area`,
`--category` or `--under`; it may take time to fetch uncached pages. Failed
pages are reported. In a terminal, select a heading with Enter, filter with
`/`, and return with `q`. Redirected output is text.

In the interactive browser, press `s` on a page to see the same headings and
example previews. Use `/` to filter, `t` to choose an example type, and Enter
to open a section or complete example. Press `q` to return to the filtered
list; Esc clears the keyword filter.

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

By default, searches and lists show up to 100 results, except YAML and command
keyword searches, which show all matches. Use `--number` to set a
different limit, or `--number 0` to show every match:

```bash
k8s-doc --under /docs/tasks/administer-cluster/ --list --number 0
```

### Browse interactively

Browse any category directly, optionally limiting its initial page list:

```bash
k8s-doc --services -l -n 10
k8s-doc --networking -l -n 20
k8s-doc --plugins -l -n 0
```

The same applies to the other category shortcuts, `--category`, `--area`, and
`--under`. A terminal opens the browser; redirected output remains text.
Use `-n 0` for all pages. Returning from a page preserves the current list.

```bash
python3 k8s-doc.py
```

Use **Up/Down** or **j (up) / k (down)** to move, **Enter** to open a page, and **PgUp/PgDn**
to scroll. The browser has tabs for Documentation, Concepts, Tasks, Tutorials,
and Reference. Useful keys include:

Press **`o`** on any screen to open an actions menu. Choose search, a
documentation area or category, or—when viewing a page—search within it,
browse its headings and links, or display its YAML and command examples.
This is the easiest way to discover options without memorizing commands.
Navigate the menu with **Up/Down** and select an action with **Enter**.

| Key | Action |
| --- | --- |
| `/` | Search page contents from the document list, or filter/search the current view |
| `o` | Open the context-sensitive actions menu |
| `c` | Choose a documentation category |
| `a` | Show all documentation again |
| `s` | Browse and filter headings and their code blocks |
| `e` | Choose YAML or command examples |
| `y` / `x` | Show YAML / command examples for the current page |
| `z` | Show script examples for the current page |
| `PgUp` / `PgDn` | Move through example lists a page at a time |
| `g` / `G` | Jump to the beginning / end when reading a page, section, or keyword-example results |
| `n` / `N` | Move to the next / previous search match |
| `l` | Browse links to other Kubernetes documentation pages |
| `?` / `h` | Open keyboard help; `q` returns to the current screen |
| `Esc` / `Backspace` | Clear a search or return to the previous screen |
| `q` | Return to the previous screen; quit from the main list |
| `m` / `Home` | Jump directly to the full documentation list from any screen |
| `Q` | Quit the interactive browser immediately from any screen |

You can start the browser at a particular page:

```bash
python3 k8s-doc.py /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/
```

## Command options at a glance

Run `k8s-doc --help` for a short reference, or `k8s-doc --guide` for the full
guide built into the script. Most commands follow this pattern:

```text
k8s-doc [OPTION] [TOPIC-OR-DOCUMENT-PATH]
```

For example, `k8s-doc --commands deployment` searches for command examples
across matching pages. Use an exact page path for a single-page extraction.

| Option | What it means |
| --- | --- |
| `TOPIC` | Open a page by short topic, exact `/docs/.../` path, or full URL |
| `--find WORDS` | Search documentation page titles and paths |
| `--full-text` | Search page contents with `--find`; first search indexes the selected scope |
| `--list [WORDS]` | List documentation paths, optionally filtered by words |
| `--area AREA` | Browse a major area such as `tasks` or `reference` |
| `--category CATEGORY` | Browse a subject such as `networking` or `storage` |
| `--under PATH` | Limit results to pages beneath a documentation path |
| `--sections` | List headings in a page, or filter headings across matching pages with `-type` |
| `--section NAME` | Find headings globally, or show a section in the given page |
| `--commands` | Find command examples by keyword, or show examples from an exact page path |
| `--yaml` | Find YAML across pages by keyword, or view YAML from an exact page path |
| `--raw-yaml` | Browse YAML in a terminal; print single-page YAML when redirected |
| `--number COUNT` | Set the maximum results; `0` means show all |
| `--refresh` | Refresh the docs index and fetch visited pages from the website |
| `--no-page-cache` | Fetch a page without reading or updating its local cache |
| `--cache-info` | Show how much local cache is being used |
| `--cache-days DAYS` | Set normal cache expiry, or use `default` to restore defaults |
| `--clear-cache` | Delete the locally cached index and pages |
| `--search QUERY` | Search example blocks across pages |
| `-type TYPE` | Limit example searches or section headings by example type |
| `--doc-version VERSION` | Select an archived official Kubernetes documentation version, such as `1.34` |
| `--download-all` | Download documentation pages for offline use |
| `--offline` | Browse available downloaded pages without network access |
| `--history` | Browse recently visited pages |
| `--no-color` | Disable terminal colors |

## Interactive Browsing: Keybindings

The main browser supports configurable keybindings. Keyword-example results
and external pagers use their own shortcuts.

### Quick Reference

The following keys work in all modes:

- **Navigation**: ↑ or j for up; ↓ or k for down (and other mode-specific keys)
- **Select**: Enter
- **Back**: Escape or Backspace
- **Quit**: q
- **Help**: ? or h
- **Main Menu**: m or Home
- **Actions Menu**: o
- **Search Content**: /
- **Sections**: s
- **Examples**: e
- **Links**: l

### Available Keybinding Modes

k8s-doc supports four keybinding modes to match your editing style:

1. **Normal Mode** (default): Arrow keys + j/k
2. **Vim Mode**: j/k navigation + arrow keys as backup
3. **Vim Right-Hand Mode**: j/k and l for navigation
4. **Emacs Mode**: Ctrl+p / Ctrl+n for up / down

### Configuration

To change your keybinding mode, edit `~/.k8s-doc/config.ini`:

```ini
[keybindings]
mode = vim_righthand
```

Supported modes: `normal`, `vim`, `vim_righthand`, `emacs`

In every mode, `j` moves up and `k` moves down, including when custom
bindings are configured. This is the reverse of traditional Vim navigation.
Mode-specific keys apply to the main browser, not the keyword-example results
viewer. In right-hand mode, `l` moves down in lists but opens links on a page;
`o` opens the actions menu.
For direct views opened in `less`, the `lesskey` utility is needed to apply
the same directions; otherwise the pager warns that its keys may differ.

For complete keybinding details, see [KEYBINDINGS.md](KEYBINDINGS.md).

## Documentation versions, offline browsing, and saved pages

`--version` shows the k8s-doc application version. `--doc-version` instead
selects an available archived version of the official Kubernetes documentation
and requires a Kubernetes version argument, such as `1.34`:

```bash
k8s-doc --version
k8s-doc --doc-version 1.34 --find pods
```

Omit `--doc-version` to use the current documentation.

For the current Kubernetes documentation, download once while online, then
browse offline:

```bash
k8s-doc --download-all
k8s-doc --offline
```

For an archived version, use the same version for both commands:

```bash
k8s-doc --doc-version 1.34 --download-all
k8s-doc --doc-version 1.34 --offline
```

An entire download may take substantial time and disk space. The final summary
shows up to three failed requests and their reasons; repeat `--download-all` to
resume. Available pages can be browsed
offline after a partial download; offline browsing does not repeat the warning,
and results remain incomplete.
Details are saved in `offline/.../download-errors.log`.
`--offline` reads the saved sitemap and pages without network access; missing
pages produce errors.
To transfer a download, copy `~/.cache/k8s-doc/offline/` to the same location
on the target machine and select the same documentation version when browsing.
The offline download is
separate from the normal cache and is not removed by `--clear-cache`.
In a terminal, a single progress bar shows the percentage of pages processed,
including pages already downloaded and failures; consult the final summary.

Use the actions menu to browse history, or run `--history`. In a terminal,
Enter opens a page and `q` returns to the list; piped output remains plain
text. History keeps the last 100 distinct pages in
`~/.local/share/k8s-doc/state.json` and is not deleted by `--clear-cache`.

## Caching and connectivity

By default, the script caches the English Kubernetes documentation sitemap for
24 hours and pages and search indexes for seven days. `--cache-days 365` sets
all normal cache expiry periods to 365 days; `--cache-days default` restores
the defaults. The setting persists across runs and `--clear-cache`.

Page expiry is measured from last use; indexes expire from creation. Expired
data is refreshed when needed rather than cleaned on a schedule. The page
cache has a 64 MiB limit, so pages may be evicted sooner. Offline downloads
are separate and never expire due to this setting.

The cache is stored under:

```text
~/.cache/k8s-doc/
├── sitemap.json
├── content-index-*.json.gz
└── pages/
```

Full-text indexes are scoped to the selected page set. `--cache-info` includes
their size and current expiry periods, and `--clear-cache` removes them
along with the sitemap and cached pages. `--no-page-cache` applies to cached
individual pages; it does not bypass a previously saved full-text index.

The normal cache is not a complete offline copy of Kubernetes documentation.
Use `--download-all` and `--offline` for that. Without an offline download,
the script needs internet access for the initial sitemap and uncached pages.
A previously cached page may still be available if a later request fails.

Cache commands:

```bash
python3 k8s-doc.py --cache-info
python3 k8s-doc.py --cache-days 365
python3 k8s-doc.py --cache-days default
python3 k8s-doc.py init
python3 k8s-doc.py --refresh --find deployment
python3 k8s-doc.py --clear-cache
```

Initialization is optional. It warms the normal 64 MiB page cache, so older
pages may be evicted; it does not create an offline download or search index.
The terminal shows one progress bar counting processed pages, including failures.
Failed page details are appended to `~/.cache/k8s-doc/init-errors.log`, and
initialization exits with a non-zero status if any pages fail.

## Scope and limitations

- This is a terminal interface to the official Kubernetes documentation; full
  offline downloads are explicit and may require significant storage.
- It retrieves documentation from `kubernetes.io`; cached content can become
  stale until refreshed or until its cache expires.
- Example extraction depends on how examples are formatted in each page.
  Some pages have no YAML examples or recognized command blocks.
- The tool helps you find and reference guidance. Review commands and manifests
  for your cluster and environment before using them.
- Interactive browsing requires a terminal that supports Python's `curses`
  interface.

## Contributing

See [CONTRIBUTING.md](./CONTRIBUTING.md) for setup, tests, and contribution
guidelines.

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
