# Kubernetes Documentation CLI

A lightweight terminal browser and reference tool for the official Kubernetes
documentation at [kubernetes.io/docs](https://kubernetes.io/docs/).

## Purpose

The goal is to make Kubernetes documentation practical to use during everyday
terminal work. Instead of repeatedly opening a browser to look up a guide, a
command, or a manifest example, you can search for the relevant documentation
and read it from the command line.

The workflow is inspired by the convenience of `ansible-doc`: find reference
material quickly, inspect the details, and keep the terminal as your main
workspace. This script is a documentation browser, not an official Kubernetes
project and not a replacement for `kubectl`, `kubeadm`, or cluster
administration tools.

## What it can do

- Search Kubernetes documentation titles and paths.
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

## Everyday examples

### Find a guide

Search documentation titles and paths, then use a matching result to open the
page:

```bash
python3 k8s-doc.py --find kubelet
python3 k8s-doc.py --find "network plugin" --number 20
python3 k8s-doc.py /docs/concepts/workloads/controllers/deployment/
```

If a topic matches several pages, use `--find` to locate the page you want and
open its exact `/docs/.../` path. A full Kubernetes documentation URL can also
be supplied as the topic.

### Find commands and YAML to reference

Search first, then extract examples from the page:

```bash
python3 k8s-doc.py --find deployment
python3 k8s-doc.py --commands /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/
python3 k8s-doc.py --raw-yaml /docs/concepts/workloads/controllers/deployment/
```

Use `--commands` to show recognized command examples and `--raw-yaml` to print
fenced YAML examples. The script includes nearby descriptive text when it can
identify it. Not every page contains YAML or command examples.

Other useful page-reference options:

```bash
python3 k8s-doc.py --yaml deployment
python3 k8s-doc.py --sections pods
python3 k8s-doc.py --section scheduling /docs/concepts/workloads/pods/
```

The script displays documentation examples for reference; it does not execute
commands or apply YAML to a cluster.

### Browse a documentation area or subtree

```bash
python3 k8s-doc.py --area tasks --list
python3 k8s-doc.py --category networking
python3 k8s-doc.py --under /docs/tasks/administer-cluster/ --list
python3 k8s-doc.py --under /docs/tasks/administer-cluster/ --list --number 0
```

The default maximum for search and list results is 100. Set `--number` to a
different limit, or use `--number 0` to show all matching results.

### Browse interactively

```bash
python3 k8s-doc.py --interactive
```

Use **Up/Down** or **j/k** to move, **Enter** to open a page, and **PgUp/PgDn**
to scroll. The browser has tabs for Documentation, Concepts, Tasks, Tutorials,
and Reference. Useful keys include:

| Key | Action |
| --- | --- |
| `/` | Search or filter the visible list or current page |
| `c` | Choose a documentation category |
| `a` | Show all documentation again |
| `s` | Browse headings in the current document |
| `e` | Choose YAML or command examples |
| `y` / `x` | Show YAML / command examples for the current page |
| `n` / `N` | Move to the next / previous search match |
| `l` | Browse links to other Kubernetes documentation pages |
| `Esc` / `Backspace` | Clear a search or return to the previous screen |
| `q` | Return to the previous screen or quit |

You can start the browser at a particular page:

```bash
python3 k8s-doc.py --interactive /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/
```

## Command-line options

Run `python3 k8s-doc.py --help` for the concise, current option list, or
`python3 k8s-doc.py --guide` for the full built-in guide. Common options:

| Option | Purpose |
| --- | --- |
| `TOPIC` | Read a topic, slug, `/docs/` path, or Kubernetes documentation URL |
| `--find QUERY` | Search documentation titles and paths |
| `--list [QUERY]` | List documentation paths, optionally filtered |
| `--area AREA` | Filter by documentation area, such as `tasks` or `reference` |
| `--category CATEGORY` | Browse a category, optionally combined with `--find` |
| `--under PATH` | Limit results to a documentation subtree |
| `--interactive` | Open the keyboard-driven browser |
| `--sections` / `--section NAME` | List headings or display a matching section |
| `--yaml` / `--raw-yaml` | Display YAML examples or print only YAML blocks |
| `--commands` | Print recognized command examples |
| `--number COUNT` | Set the maximum number of search/list results; `0` means unlimited |
| `--refresh` | Refresh the sitemap and fetch visited pages from the website |
| `--no-page-cache` | Fetch pages without reading or writing their page cache |
| `--cache-info` | Show local cache size and cached page count |
| `--clear-cache` | Remove the local sitemap and cached documentation pages |
| `--no-intro` | Omit the first paragraph from article text |

## Caching and connectivity

The script caches the English Kubernetes documentation sitemap for 24 hours.
Visited documentation pages are gzip-compressed and cached for up to seven
days, with a maximum page-cache size of 64 MiB. Older cached pages are removed
when the size limit is reached.

The cache is stored under:

```text
~/.cache/k8s-doc/
├── sitemap.json
└── pages/
```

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

This script is an independent utility for navigating Kubernetes
documentation. Kubernetes documentation is maintained by the Kubernetes
project and is available at [kubernetes.io/docs](https://kubernetes.io/docs/).
