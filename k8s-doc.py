#!/usr/bin/env python3
"""Terminal browser for Kubernetes documentation.

Author: nyanhtetkyaw
Repository: https://github.com/nyanhtetkyaw/Kubernetes-Documentation-CLI/

Quick start:
    python3 k8s-doc.py --guide
    python3 k8s-doc.py --interactive

The --guide option prints the complete usage guide without contacting the
Kubernetes website. Use --help for a concise list of command-line options.
"""

import argparse
import curses
import gzip
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen


BASE_URL = "https://kubernetes.io"
SITEMAP_URL = BASE_URL + "/sitemap.xml"
AUTHOR = "nyanhtetkyaw"
REPOSITORY_URL = "https://github.com/nyanhtetkyaw/Kubernetes-Documentation-CLI/"
USER_AGENT = "k8s-doc/2.0"
CACHE_DIR = os.path.join(os.path.expanduser("~"), ".cache", "k8s-doc")
CACHE_FILE = os.path.join(CACHE_DIR, "sitemap.json")
CACHE_SECONDS = 24 * 60 * 60
PAGE_CACHE_DIR = os.path.join(CACHE_DIR, "pages")
PAGE_CACHE_TTL = 7 * 24 * 60 * 60
PAGE_CACHE_MAX_BYTES = 64 * 1024 * 1024
CONTENT_INDEX_TTL = 7 * 24 * 60 * 60
PAGE_CACHE_BYPASS = False
PAGE_CACHE_REFRESH = False

USER_GUIDE = """\
k8s-doc user guide
==================

OVERVIEW
--------
Search and read Kubernetes documentation from a terminal. The tool retrieves
the English Kubernetes documentation sitemap and caches it for 24 hours.
Visited documentation pages are gzip-compressed in a local cache for up to
seven days, with a 64 MiB maximum. An internet connection is required for
initial downloads; a cached page can be shown if a later request fails.

QUICK START
-----------
Start the keyboard browser (also the default when run without arguments):
  k8s-doc

Show this guide:
  k8s-doc --guide

Show concise command help:
  k8s-doc --help

Browse the documentation interactively:
  k8s-doc --interactive

Read a page by topic or slug:
  k8s-doc deployment
  k8s-doc pods

SEARCH AND LIST DOCUMENTS
-------------------------
Search documentation titles and paths:
  k8s-doc --find kubelet
  k8s-doc -f deployment

Search words inside documentation pages (first search downloads pages):
  k8s-doc --find "node network" --full-text
  k8s-doc --area tasks --find "static pod" --full-text

The first full-text search downloads pages in the selected scope and saves a
compressed index for seven days. Later searches in the same scope use that
index. Use --area or --under to search a smaller part of the docs.

Show the first 20 results:
  k8s-doc --find deployment --number 20

List all indexed documentation paths (0 disables the default result limit):
  k8s-doc --list --number 0

List only paths matching a query:
  k8s-doc --list concepts

List every page below a documentation path, grouped by section:
  k8s-doc --under /docs/tasks/administer-cluster/ --list
  k8s-doc --under /docs/tasks/administer-cluster/ --list --number 0
  k8s-doc --under /docs/reference/ --list

Browse specific documentation areas:
  k8s-doc --area concepts --list
  k8s-doc --area tasks --list
  k8s-doc --area tutorials --list
  k8s-doc --area reference --list
  k8s-doc --category components
  k8s-doc --category modules
  k8s-doc --category commands
  k8s-doc --category plugins
  k8s-doc --category addons
  k8s-doc --category services
  k8s-doc --category networking
  k8s-doc --category storage
  k8s-doc --category security
  k8s-doc --category scheduling
  k8s-doc --category tools
  k8s-doc --category settings

For quick access, these also have shortcuts:
  k8s-doc --modules
  k8s-doc --plugins
  k8s-doc --services
  k8s-doc --addons

Combine a category with a search:
  k8s-doc --category plugins --find "network plugin"
  k8s-doc --category services --find service

You can also read a document by its exact /docs/ path or full URL. If a
short topic matches several pages, use --find and copy the exact path.

READ A COMPLETE DOCUMENT
------------------------
Read a page by topic:
  k8s-doc deployment

Read by exact path:
  k8s-doc /docs/concepts/workloads/controllers/deployment/

Open a page directly in the keyboard browser to follow its documentation links:
  k8s-doc /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/
  k8s-doc --interactive /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/

Read by URL:
  k8s-doc https://kubernetes.io/docs/concepts/workloads/controllers/deployment/

In an interactive terminal, a page opens in the keyboard browser. Press `l`
to browse its internal documentation links, use Up/Down and Enter to follow
one, and press `q` to return to the previous page. When output is redirected
or piped, the document is printed directly.

YAML EXAMPLES
-------------
Search for the topic first:
  k8s-doc --find deployment

Copy the exact documentation path from the results and print only its YAML:
  k8s-doc --raw-yaml /docs/concepts/workloads/controllers/deployment/

The topic may also be used if it resolves unambiguously:
  k8s-doc --raw-yaml deployment

Use --yaml to display only YAML examples in the document viewer:
  k8s-doc --yaml deployment

Each YAML example displays its description and YAML in separate, clearly
labeled sections. Descriptions are wrapped for easier reading. Inline YAML
fragments are excluded. If the page doesn't describe a block nearby, the tool
says so instead of inventing a description. A page may contain no YAML
examples; for example, the kubeadm Linux-node guide contains shell commands
but no YAML manifests.

`--raw-yaml` prints described YAML blocks directly; `--yaml` uses the normal
document display. Both options accept an exact documentation path:
  k8s-doc --yaml /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/

Not every page has YAML examples. If none are found, the tool reports that
instead of displaying unrelated content.

OTHER CONTENT OPTIONS
---------------------
List document headings:
  k8s-doc --sections pods

Show a section whose heading contains the given text:
  k8s-doc --section scheduling /docs/concepts/workloads/pods/

Show command examples:
  k8s-doc --commands deployment

Filter command examples from a specific page:
  k8s-doc --commands /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/

Command examples are collected only from preformatted command blocks. Inline
code, YAML manifests, command output, and duplicate commands are excluded;
continued shell commands are joined into a single readable command. Each
command has a wrapped DESCRIPTION section followed by its command on a
`Command:` line. Explicit command-line flags found in the same page are listed
after the examples; this is a page-level reference, not a complete list of
options supported by every command.
The interactive `e` menu shows how many command examples and option references
were found on the page.
Supported tools include kubectl, kubeadm, kubelet, crictl, etcdctl, helm,
container runtimes, and common shell utilities.

Omit the first line of extracted article text:
  k8s-doc --no-intro deployment

INTERACTIVE BROWSER
-------------------
Start it with:
  k8s-doc --interactive
or simply run:
  k8s-doc

Use Up/Down (or j/k) to select items, Enter to open, and PgUp/PgDn to scroll.
The top row has tabs for Documentation, Concepts, Tasks, Tutorials, and
Reference. Use Left/Right or keys 1-5 to switch tabs.
  /               Search/filter the visible document list or current page.
  c               Choose a documentation category (commands, modules,
                  plugins, services, settings, and more).
  a               Show all documentation again.
  m or Home       Return to the main documentation list from any screen.
  o               Open a menu of available search and browsing actions.
  s               From a document, browse and open its headings/sections.
  e               Choose YAML or command examples on the current page.
  y               From a document, show its YAML examples.
  x               From a document, show command examples.
  n / N           Find the next / previous highlighted match after searching with /.
  Esc or Backspace Clear a search or return to the previous screen.
  q               Return to the previous screen, or quit from the main list.
  Q               Quit the browser immediately from any screen.
  l               From a document, browse and open its internal documentation links.

When viewing a page, y displays only YAML examples and x displays only
recognized command examples. YAML fields such as `kind: Service` are not
commands, and multi-line shell commands are shown as one complete command.
From any open page, press `l` to browse its internal documentation links.
Select a link with Up/Down and press Enter to open it. Press `q` to return to
the previous page. This is useful for following nested links under pages such
as `/docs/tasks/administer-cluster/`.

CACHE AND TROUBLESHOOTING
-------------------------
Refresh the cached sitemap:
  k8s-doc --refresh --find deployment

Show cache size and entry count:
  k8s-doc --cache-info

Remove the sitemap and cached pages:
  k8s-doc --clear-cache

Fetch pages without using or writing the page cache:
  k8s-doc --no-page-cache deployment

Refresh the sitemap and fetch visited pages from the website again:
  k8s-doc --refresh deployment

The cache is stored at:
  ~/.cache/k8s-doc/sitemap.json
  ~/.cache/k8s-doc/pages/

Visited pages are compressed and the oldest cached pages are removed when
the 64 MiB limit is reached. The actual space used depends on which pages you
visit; it grows gradually rather than downloading the whole Kubernetes site.

If a topic is not found, try a broader phrase with --find. If several pages
match, use the exact /docs/.../ path printed in search results. If a page
cannot be fetched, check internet access and try again. A command or service
name is not always a page slug; search it first (for example,
`k8s-doc --find etcd`) and then use the matching documentation path.

COMMON EXAMPLES
---------------
  k8s-doc --find kubelet --number 15
  k8s-doc --category plugins --find "network plugin"
  k8s-doc --category settings
  k8s-doc --category commands --find kubelet
  k8s-doc --category services --number 30
  k8s-doc --area reference --find "debug cluster"
  k8s-doc --area reference --find "flow control"
  k8s-doc --area tasks --find service
  k8s-doc --under /docs/tasks/administer-cluster/ --list
  k8s-doc --under /docs/tasks/administer-cluster/ --list --number 0
  k8s-doc --area tutorials --list
  k8s-doc --area reference --list
  k8s-doc --area tutorials --find deployment
  k8s-doc --sections pods
  k8s-doc --raw-yaml deployment
  k8s-doc --commands deployment
  k8s-doc --list reference
  k8s-doc --interactive
"""

CATEGORY_PATHS = {
    "components": ("/docs/concepts/architecture/", "/docs/reference/command-line-tools-reference/"),
    "plugins": ("/docs/concepts/cluster-administration/addons/", "/docs/concepts/extend-kubernetes/"),
    "addons": ("/docs/concepts/cluster-administration/addons/",),
    "services": ("/docs/concepts/services-networking/", "/docs/tasks/access-application-cluster/"),
    "networking": ("/docs/concepts/services-networking/", "/docs/tasks/administer-cluster/networking/"),
    "storage": ("/docs/concepts/storage/", "/docs/tasks/administer-cluster/storage/"),
    "security": ("/docs/concepts/security/", "/docs/tasks/administer-cluster/securing-a-cluster/"),
    "scheduling": ("/docs/concepts/scheduling-eviction/",),
    "tools": ("/docs/reference/command-line-tools-reference/",),
    "commands": (
        "/docs/reference/command-line-tools-reference/",
        "/docs/reference/kubectl/",
        "/docs/tasks/administer-cluster/",
    ),
    "settings": (
        "/docs/reference/config-api/",
        "/docs/tasks/administer-cluster/kubelet-config-file/",
        "/docs/tasks/administer-cluster/configure-upgrade-etcd/",
    ),
}

DOC_AREAS = ("documentation", "concepts", "tasks", "tutorials", "reference")

COMMAND_NAMES = (
    "kubectl|kubeadm|kubelet|kube-proxy|kube-apiserver|kube-controller-manager|"
    "kube-scheduler|crictl|etcdctl|helm|kops|kind|minikube|k3d|docker|containerd|"
    "ctr|nerdctl|systemctl|journalctl|iptables|ipvsadm|curl|wget|openssl|cfssl"
)


class HTMLTextParser(HTMLParser):
    """Convert the main HTML document into readable terminal text."""

    IGNORED = {"script", "style", "nav", "header", "footer", "aside", "form", "svg"}
    IGNORED_IDS = {"pre-footer"}
    IGNORED_CLASSES = {"feedback--prompt", "feedback--response", "td-page-meta__lastmod"}

    def __init__(self, show_link_targets=False):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignored_root = None
        self.show_link_targets = show_link_targets
        self.active_link = None
        self.pre_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self.ignored_root is not None:
            root_tag, depth = self.ignored_root
            if tag == root_tag:
                self.ignored_root = (root_tag, depth + 1)
            return

        classes = set(attrs.get("class", "").split())
        if tag in self.IGNORED or attrs.get("id") in self.IGNORED_IDS or classes & self.IGNORED_CLASSES:
            self.ignored_root = (tag, 1)
            return
        if self.show_link_targets and tag == "a":
            self.active_link = {"href": attrs.get("href", ""), "text": []}
        if tag in {"main", "article", "section", "div", "p", "br"}:
            self.parts.append("\n")
        elif tag in {"h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "dt", "dd"}:
            self.parts.append("\n")
        elif tag in {"pre", "code"}:
            self.pre_depth += 1
            if tag == "pre":
                self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.ignored_root is not None:
            root_tag, depth = self.ignored_root
            if tag == root_tag:
                self.ignored_root = (root_tag, depth - 1) if depth > 1 else None
            return
        if self.show_link_targets and tag == "a" and self.active_link is not None:
            href = self.active_link["href"]
            if href.startswith("/docs/"):
                self.parts.append(" ({})".format(href))
            self.active_link = None
        if tag in {"main", "article", "section", "div", "p", "li", "tr", "dt", "dd", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append("\n")
        elif tag in {"pre", "code"}:
            if tag == "pre":
                self.parts.append("\n")
            if self.pre_depth:
                self.pre_depth -= 1

    def handle_data(self, data):
        if self.ignored_root is not None:
            return
        self.parts.append(data)
        if self.active_link is not None:
            self.active_link["text"].append(data)

    def get_text(self):
        text = "".join(self.parts)
        text = html.unescape(text)
        text = re.sub(r"[\t\f\v ]+", " ", text)
        text = re.sub(r" *\n *", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


class DocumentationLinkParser(HTMLParser):
    """Collect unique internal documentation links from an article fragment."""

    IGNORED = HTMLTextParser.IGNORED
    IGNORED_IDS = HTMLTextParser.IGNORED_IDS
    IGNORED_CLASSES = HTMLTextParser.IGNORED_CLASSES

    def __init__(self, base_url):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.links = []
        self.seen = set()
        self.ignored_root = None
        self.active_link = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self.ignored_root is not None:
            root_tag, depth = self.ignored_root
            if tag == root_tag:
                self.ignored_root = (root_tag, depth + 1)
            return

        classes = set(attrs.get("class", "").split())
        if tag in self.IGNORED or attrs.get("id") in self.IGNORED_IDS or classes & self.IGNORED_CLASSES:
            self.ignored_root = (tag, 1)
            return
        if tag == "a":
            href = attrs.get("href", "")
            target = urljoin(self.base_url, href)
            parsed = urlparse(target)
            base = urlparse(BASE_URL)
            path = parsed.path
            if (
                parsed.scheme in {"http", "https"}
                and parsed.netloc == base.netloc
                and path.startswith("/docs/")
            ):
                path = path.split("#", 1)[0].split("?", 1)[0]
                if path not in self.seen:
                    self.seen.add(path)
                    self.active_link = {
                        "path": path,
                        "url": BASE_URL + path,
                        "text": [],
                    }

    def handle_endtag(self, tag):
        if self.ignored_root is not None:
            root_tag, depth = self.ignored_root
            if tag == root_tag:
                self.ignored_root = (root_tag, depth - 1) if depth > 1 else None
            return
        if tag == "a" and self.active_link is not None:
            label = html.unescape(" ".join(" ".join(self.active_link["text"]).split()))
            self.active_link["title"] = label or prettify_path(self.active_link["path"])
            self.links.append(self.active_link)
            self.active_link = None

    def handle_data(self, data):
        if self.ignored_root is None and self.active_link is not None:
            self.active_link["text"].append(data)


def page_cache_path(url):
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return os.path.join(PAGE_CACHE_DIR, digest + ".html.gz")


def is_documentation_page(url):
    parsed = urlparse(url)
    return parsed.netloc == urlparse(BASE_URL).netloc and parsed.path.startswith("/docs/")


def read_cached_page(path, allow_stale=False):
    try:
        age = time.time() - os.path.getmtime(path)
        if not allow_stale and age > PAGE_CACHE_TTL:
            return None
        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as handle:
            content = handle.read()
        if not allow_stale:
            os.utime(path, None)
        return content
    except (OSError, EOFError):
        return None


def prune_page_cache():
    if not os.path.isdir(PAGE_CACHE_DIR):
        return
    now = time.time()
    files = []
    total_size = 0
    for name in os.listdir(PAGE_CACHE_DIR):
        path = os.path.join(PAGE_CACHE_DIR, name)
        if not name.endswith(".html.gz") or not os.path.isfile(path):
            continue
        try:
            stat = os.stat(path)
        except OSError:
            continue
        if now - stat.st_mtime > PAGE_CACHE_TTL:
            try:
                os.remove(path)
                continue
            except OSError:
                pass
        total_size += stat.st_size
        files.append((stat.st_mtime, stat.st_size, path))

    for _, size, path in sorted(files):
        if total_size <= PAGE_CACHE_MAX_BYTES:
            break
        try:
            os.remove(path)
            total_size -= size
        except OSError:
            continue


def write_cached_page(path, content):
    os.makedirs(PAGE_CACHE_DIR, exist_ok=True)
    temp_path = "{}.{}.tmp".format(path, os.getpid())
    try:
        with gzip.open(temp_path, "wt", encoding="utf-8") as handle:
            handle.write(content)
        if os.path.getsize(temp_path) > PAGE_CACHE_MAX_BYTES:
            os.remove(temp_path)
            return
        os.replace(temp_path, path)
        prune_page_cache()
    except OSError:
        try:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        except OSError:
            pass


def format_bytes(size):
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return "{:.1f} {}".format(value, unit)
        value /= 1024


def page_cache_stats():
    total_size = 0
    page_count = 0
    if os.path.isdir(PAGE_CACHE_DIR):
        for name in os.listdir(PAGE_CACHE_DIR):
            path = os.path.join(PAGE_CACHE_DIR, name)
            if name.endswith(".html.gz") and os.path.isfile(path):
                try:
                    total_size += os.path.getsize(path)
                    page_count += 1
                except OSError:
                    continue
    sitemap_size = 0
    if os.path.isfile(CACHE_FILE):
        try:
            sitemap_size = os.path.getsize(CACHE_FILE)
        except OSError:
            pass
    content_index_size = 0
    if os.path.isdir(CACHE_DIR):
        for name in os.listdir(CACHE_DIR):
            path = os.path.join(CACHE_DIR, name)
            if name.startswith("content-index-") and name.endswith(".json.gz") and os.path.isfile(path):
                try:
                    content_index_size += os.path.getsize(path)
                except OSError:
                    continue
    return page_count, total_size, sitemap_size, content_index_size


def clear_cache():
    if os.path.isfile(CACHE_FILE):
        os.remove(CACHE_FILE)
    if os.path.isdir(PAGE_CACHE_DIR):
        for name in os.listdir(PAGE_CACHE_DIR):
            path = os.path.join(PAGE_CACHE_DIR, name)
            if name.endswith(".html.gz") and os.path.isfile(path):
                os.remove(path)
    if os.path.isdir(PAGE_CACHE_DIR) and not os.listdir(PAGE_CACHE_DIR):
        os.rmdir(PAGE_CACHE_DIR)
    if os.path.isdir(CACHE_DIR):
        for name in os.listdir(CACHE_DIR):
            path = os.path.join(CACHE_DIR, name)
            if name.startswith("content-index-") and name.endswith(".json.gz") and os.path.isfile(path):
                os.remove(path)


def content_index_path(entries):
    scope = "\n".join(entry["path"] for entry in entries)
    digest = hashlib.sha256(scope.encode("utf-8")).hexdigest()[:16]
    return os.path.join(CACHE_DIR, "content-index-v2-{}.json.gz".format(digest))


def load_content_index(path):
    try:
        age = time.time() - os.path.getmtime(path)
        if age > CONTENT_INDEX_TTL:
            return None
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, list):
            return data
    except (OSError, EOFError, json.JSONDecodeError):
        return None
    return None


def build_content_index(entries, refresh=False, progress=None):
    index_path = content_index_path(entries)
    if not refresh:
        cached_index = load_content_index(index_path)
        if cached_index is not None:
            return cached_index, True, 0

    documents = []
    failures = 0
    total = len(entries)
    for number, entry in enumerate(entries, start=1):
        if progress:
            progress(number, total, entry)
        try:
            page = fetch(entry["url"])
        except (HTTPError, URLError, TimeoutError):
            failures += 1
            continue
        documents.append({
            "path": entry["path"],
            "url": entry["url"],
            "title": entry["title"],
            "text": extract_article(page),
        })

    if failures == 0:
        os.makedirs(CACHE_DIR, exist_ok=True)
        temp_path = "{}.{}.tmp".format(index_path, os.getpid())
        try:
            with gzip.open(temp_path, "wt", encoding="utf-8") as handle:
                json.dump(documents, handle, ensure_ascii=False)
            os.replace(temp_path, index_path)
        except OSError:
            if os.path.exists(temp_path):
                os.remove(temp_path)
            raise

    return documents, False, failures


def search_document_content(entries, query, refresh=False, progress=None):
    terms = re.findall(r"[\w-]+", query.casefold())
    if not terms:
        return [], 0, 0, False

    documents, reused_index, failures = build_content_index(entries, refresh, progress)
    phrase = " ".join(terms)
    results = []
    for document in documents:
        title_path = "{} {}".format(document["title"], document["path"]).casefold()
        text = document["text"]
        normalized_text = text.casefold()
        haystack = "{} {}".format(title_path, normalized_text)
        if not all(term in haystack for term in terms):
            continue

        score = sum(title_path.count(term) * 10 + min(normalized_text.count(term), 20) for term in terms)
        if phrase in title_path:
            score += 100
        elif phrase in normalized_text:
            score += 50

        positions = [
            match.start()
            for term in terms
            for match in [re.search(re.escape(term), text, re.IGNORECASE)]
            if match
        ]
        first_position = min(positions, default=0)
        start = max(0, first_position - 80)
        end = min(len(text), first_position + 160)
        snippet = " ".join(text[start:end].split())
        if start:
            snippet = "...{}".format(snippet)
        if end < len(text):
            snippet = "{}...".format(snippet)
        result = dict(document)
        result["match_snippet"] = snippet
        result["match_score"] = score
        results.append(result)

    results.sort(key=lambda item: (-item["match_score"], item["path"]))
    return results, len(documents), failures, reused_index


def fetch(url, use_cache=True, refresh=False):
    cacheable = (
        use_cache
        and not PAGE_CACHE_BYPASS
        and is_documentation_page(url)
    )
    cached_path = page_cache_path(url) if cacheable else None
    stale_content = None

    if cached_path and not (refresh or PAGE_CACHE_REFRESH):
        stale_content = read_cached_page(cached_path, allow_stale=True)
        fresh_content = read_cached_page(cached_path)
        if fresh_content is not None:
            return fresh_content

    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with urlopen(request, timeout=30) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            content = response.read().decode(charset, errors="replace")
            if cached_path:
                write_cached_page(cached_path, content)
            return content
    except (HTTPError, URLError, TimeoutError) as exc:
        if stale_content is not None:
            print(
                "Warning: using cached copy of {} after network error: {}".format(url, exc),
                file=sys.stderr,
            )
            return stale_content
        print("Error fetching {}: {}".format(url, exc), file=sys.stderr)
        raise


def url_path(url):
    path = urlparse(url).path
    if not path:
        return "/"
    return path


def prettify_path(path):
    slug = path.strip("/").split("/")[-1]
    slug = slug.replace("-", " ").replace("_", " ").strip()
    return slug.title() if slug else "Kubernetes Documentation"


def load_sitemap(refresh=False):
    if not refresh and os.path.isfile(CACHE_FILE):
        try:
            age = time.time() - os.path.getmtime(CACHE_FILE)
            if age < CACHE_SECONDS:
                with open(CACHE_FILE, "r", encoding="utf-8") as handle:
                    entries = json.load(handle)
                if entries:
                    return entries
        except (OSError, json.JSONDecodeError):
            pass

    xml_text = fetch(SITEMAP_URL)
    root = ET.fromstring(xml_text)

    # The public sitemap is an index. Load the English documentation sitemap.
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] == "loc":
            loc = (element.text or "").strip()
            if loc.rstrip("/").endswith("/en/sitemap.xml"):
                root = ET.fromstring(fetch(loc))
                break

    entries = []
    seen = set()

    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] != "url":
            continue
        loc = None
        for child in element:
            if child.tag.rsplit("}", 1)[-1] == "loc":
                loc = (child.text or "").strip()
                break
        if not loc:
            continue
        path = url_path(loc)
        if not path.startswith("/docs/") or path in seen:
            continue
        seen.add(path)
        entries.append({"path": path, "url": BASE_URL + path, "title": prettify_path(path)})

    entries.sort(key=lambda item: item["path"])
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(CACHE_FILE, "w", encoding="utf-8") as handle:
        json.dump(entries, handle, ensure_ascii=False)
    return entries


def find_documents(entries, query):
    query = query.strip().lower().strip("/")
    if not query:
        return []

    matches = []
    for entry in entries:
        path = entry["path"].strip("/").lower()
        title = entry["title"].lower()
        path_name = path.rsplit("/", 1)[-1]
        score = 0
        if path_name == query:
            score = 100
        elif query in path_name:
            score = 80
        elif query in path:
            score = 60
        elif query in title:
            score = 40
        elif all(word in (path + " " + title) for word in query.split()):
            score = 20
        if score:
            matches.append((score, entry))

    matches.sort(key=lambda item: (-item[0], item[1]["path"]))
    return [entry for _, entry in matches]


def resolve_document(entries, query):
    if query.startswith("http://") or query.startswith("https://"):
        path = url_path(query)
        return {"path": path, "url": BASE_URL + path, "title": prettify_path(path)}

    if query.startswith("/docs/"):
        path = query.split("#", 1)[0].split("?", 1)[0]
        if not path.endswith("/"):
            path += "/"
        for entry in entries:
            if entry["path"] == path or entry["path"].rstrip("/") == path.rstrip("/"):
                return entry
        return {"path": path, "url": BASE_URL + path, "title": prettify_path(path)}

    query = query.strip().strip("/")
    matches = find_documents(entries, query)
    exact = [entry for entry in matches if entry["path"].rstrip("/").rsplit("/", 1)[-1] == query.lower()]
    if exact:
        return exact[0]
    if len(matches) == 1:
        return matches[0]
    return None


def strip_tags(fragment):
    parser = HTMLTextParser()
    parser.feed(fragment)
    return parser.get_text()


def extract_article(page):
    parser = HTMLTextParser(show_link_targets=True)
    parser.feed(article_fragment(page))
    return parser.get_text()


def extract_document_links(page, base_url):
    parser = DocumentationLinkParser(base_url)
    parser.feed(article_fragment(page))
    return parser.links


def article_fragment(page):
    match = re.search(r"<(?P<tag>main|article)\b[^>]*>(?P<body>.*)</(?P=tag)>", page, re.I | re.S)
    return match.group("body") if match else page


def extract_sections(page):
    pattern = re.compile(r"<h([1-6])\b[^>]*>(.*?)</h\1>", re.I | re.S)
    sections = []
    for level, heading_html in pattern.findall(article_fragment(page)):
        heading = re.sub(r"<[^>]+>", "", heading_html)
        heading = html.unescape(" ".join(heading.split()))
        if heading:
            sections.append((int(level), heading))
    return sections


def extract_section(page, query):
    pattern = re.compile(r"<h([1-6])\b[^>]*>(.*?)</h\1>", re.I | re.S)
    fragment = article_fragment(page)
    matches = list(pattern.finditer(fragment))
    query = query.casefold()
    for index, match in enumerate(matches):
        level_match, heading_html = match.groups()
        heading = re.sub(r"<[^>]+>", "", heading_html)
        heading = html.unescape(" ".join(heading.split()))
        if query in heading.casefold():
            end = len(fragment)
            level = int(level_match)
            for next_match in matches[index + 1:]:
                if int(next_match.group(1)) <= level:
                    end = next_match.start()
                    break
            body_text = strip_tags(fragment[match.end():end])
            return "{} {}\n{}".format("#" * int(level_match), heading, body_text)
    return None


def extract_code_blocks(page, kind=None):
    parser = CodeBlockParser()
    parser.feed(page)
    if kind == "commands":
        return extract_commands(parser.blocks)

    blocks = []
    seen = set()
    for block, class_name, is_pre, context in parser.blocks:
        block = block.strip()
        if not block or not is_pre:
            continue
        if kind == "yaml":
            tagged_yaml = re.search(r"(?:language-|lang-)?ya?ml", class_name, re.I)
            looks_like_manifest = "apiVersion:" in block or re.search(r"(?m)^kind:\s*\w+", block)
            if not (tagged_yaml or looks_like_manifest):
                continue
        key = normalize_code(block)
        if key not in seen:
            seen.add(key)
            description = code_description(context)
            blocks.append(format_example(description, "YAML", block) if kind == "yaml" else block)
    return blocks


class CodeBlockParser(HTMLParser):
    """Collect code examples once, including nested pre/code markup."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.current = None
        self.tag_stack = []
        self.context_tag = None
        self.context_parts = []
        self.context_history = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "pre" and self.current is None:
            self.current = {
                "tag": "pre",
                "depth": 1,
                "parts": [],
                "class": attrs.get("class", ""),
                "is_pre": True,
                "context": self.recent_context(),
            }
            self.tag_stack.append("pre")
        elif tag == "code" and self.current is None:
            self.current = {
                "tag": "code",
                "depth": 1,
                "parts": [],
                "class": attrs.get("class", ""),
                "is_pre": False,
                "context": self.recent_context(),
            }
            self.tag_stack.append("code")
        elif self.current is not None and tag in {"pre", "code"}:
            self.current["depth"] += 1
            self.tag_stack.append(tag)
        elif self.current is not None and tag == "br":
            self.current["parts"].append("\n")
        elif self.current is None and self.context_tag is None and tag in {
            "h1", "h2", "h3", "h4", "h5", "h6", "p", "li"
        }:
            self.context_tag = tag
            self.context_parts = []

    def handle_endtag(self, tag):
        if self.current is not None and tag in {"pre", "code"}:
            if tag in self.tag_stack:
                self.tag_stack.remove(tag)
                self.current["depth"] -= 1
            if self.current["depth"] <= 0:
                text = html.unescape("".join(self.current["parts"])).strip()
                context = " ".join(" ".join(self.current["context"].split()).split())
                self.blocks.append((
                    text,
                    self.current["class"],
                    self.current["is_pre"],
                    context,
                ))
                if not self.current["is_pre"] and self.context_tag:
                    self.context_parts.append(text)
                self.current = None
                self.tag_stack = []
            return

        if self.context_tag == tag:
            context = html.unescape(" ".join("".join(self.context_parts).split()))
            if context:
                self.context_history.append((tag, context))
                self.context_history = self.context_history[-4:]
            self.context_tag = None
            self.context_parts = []

    def handle_data(self, data):
        if self.current is not None:
            self.current["parts"].append(data)
        elif self.context_tag:
            self.context_parts.append(data)

    def recent_context(self):
        if not self.context_history:
            return ""
        tag, text = self.context_history[-1]
        if tag in {"p", "li"}:
            return text
        if len(self.context_history) > 1:
            return " ".join(item[1] for item in self.context_history[-2:])
        return text


def code_description(context):
    description = " ".join(context.split()).strip(" \t\r\n:;.")
    if not description:
        return "No description is provided next to this example in the documentation."
    return description


def format_description(description):
    return textwrap.fill(
        description,
        width=76,
        initial_indent="  ",
        subsequent_indent="  ",
        break_long_words=False,
        break_on_hyphens=False,
    )


def format_example(description, label, content):
    description_lines = format_description(description)
    content_lines = textwrap.indent(content.strip(), "  ")
    return (
        "DESCRIPTION\n"
        "-----------\n"
        "{}\n\n"
        "{}\n"
        "{}\n"
        "{}"
    ).format(description_lines, label.upper(), "-" * len(label), content_lines)


def format_command_example(description, command):
    return "DESCRIPTION\n-----------\n{}\n\n  Command:  {}".format(
        format_description(description),
        command,
    )


def command_description(command, context):
    context = " ".join(context.split())
    return code_description(context)


def normalize_code(text):
    return "\n".join(" ".join(line.split()) for line in text.splitlines()).strip()


def extract_commands(blocks):
    command_pattern = re.compile(r"^(?:[$#]\s*)?(?:sudo\s+)?(" + COMMAND_NAMES + r")\b", re.I)
    yaml_pattern = re.compile(
        r"(?m)^\s*(?:apiVersion|kind|metadata|spec|data|items|selector|labels|annotations):"
    )
    commands = []
    seen = set()
    for block, _, is_pre, context in blocks:
        if not is_pre or yaml_pattern.search(block):
            continue

        pending = None
        for line in block.splitlines():
            line = line.strip()
            if not line:
                continue

            if pending is not None:
                command = "{} {}".format(pending.rstrip("\\").rstrip(), line)
            else:
                command = line

            match = command_pattern.match(command)
            if pending is None and not match:
                continue

            if command.endswith("\\"):
                pending = command
                continue

            pending = None
            match = command_pattern.match(command)
            if not match:
                continue
            command = re.sub(r"^(?:[$#]\s*)", "", command)
            if not command[match.end():].strip():
                continue
            key = " ".join(command.split())
            if key.lower() not in seen:
                seen.add(key.lower())
                description = command_description(command, context)
                commands.append(format_command_example(description, command))

        if pending:
            command = pending.rstrip("\\").rstrip()
            match = command_pattern.match(command)
            if match and command[match.end():].strip():
                key = " ".join(command.split())
                if key.lower() not in seen:
                    seen.add(key.lower())
                    description = command_description(command, context)
                    commands.append(format_command_example(description, command))
    return commands


class OptionReferenceParser(HTMLParser):
    """Collect prose blocks and inline code used to describe command options."""

    BLOCK_TAGS = {"p", "li", "dt", "dd", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.block_tag = None
        self.block_parts = []
        self.code_depth = 0
        self.code_parts = []
        self.code_values = []
        self.pre_depth = 0

    def handle_starttag(self, tag, _attrs):
        if tag == "pre":
            self.pre_depth += 1
            return
        if self.pre_depth:
            return
        if self.block_tag is None and tag in self.BLOCK_TAGS:
            self.block_tag = tag
            self.block_parts = []
            self.code_values = []
        elif self.block_tag is not None and tag == "code":
            if self.code_depth == 0:
                self.code_parts = []
            self.code_depth += 1
        elif self.block_tag is not None and tag in {"td", "th"}:
            self.block_parts.append(" ")
        elif self.block_tag is not None and tag == "br":
            self.block_parts.append(" ")
            if self.code_depth:
                self.code_parts.append(" ")

    def handle_endtag(self, tag):
        if tag == "pre" and self.pre_depth:
            self.pre_depth -= 1
            return
        if self.pre_depth or self.block_tag is None:
            return
        if tag == "code" and self.code_depth:
            self.code_depth -= 1
            if self.code_depth == 0:
                code_value = " ".join("".join(self.code_parts).split())
                if code_value:
                    self.code_values.append(code_value)
        elif tag in {"td", "th"}:
            self.block_parts.append(" ")
        elif tag == self.block_tag:
            text = " ".join("".join(self.block_parts).split())
            if text:
                self.blocks.append((self.block_tag, text, self.code_values))
            self.block_tag = None
            self.block_parts = []
            self.code_values = []

    def handle_data(self, data):
        if self.block_tag is not None and not self.pre_depth:
            self.block_parts.append(data)
            if self.code_depth:
                self.code_parts.append(data)


def extract_command_options(page):
    parser = OptionReferenceParser()
    parser.feed(article_fragment(page))
    long_option = re.compile(r"(?<![\w-])--[a-zA-Z][\w-]*")
    short_option = re.compile(r"(?<![\w-])-[a-zA-Z](?![\w-])")
    references = {}

    for index, (tag, text, code_values) in enumerate(parser.blocks):
        options = [match.group(0) for match in long_option.finditer(text)]
        for code_value in code_values:
            options.extend(match.group(0) for match in short_option.finditer(code_value))
        options = list(dict.fromkeys(options))
        if not options:
            continue

        description = text
        if tag == "dt" and re.fullmatch(r"(?:--[\w-]+|-[A-Za-z])(?:\s*,\s*(?:--[\w-]+|-[A-Za-z]))*", text):
            if index + 1 < len(parser.blocks) and parser.blocks[index + 1][0] == "dd":
                description = parser.blocks[index + 1][1]

        for option in options:
            option_description = description
            if option_description.startswith(option):
                option_description = option_description[len(option):].lstrip(" \t:,-—")
            if option not in references or len(option_description) > len(references[option]):
                references[option] = option_description or description

    return list(references.items())


def format_command_options(page):
    references = extract_command_options(page)
    if not references:
        return (
            "OPTIONS MENTIONED IN THIS DOCUMENT\n"
            "-----------------------------------\n"
            "  No command options are explicitly documented on this page."
        )

    lines = [
        "OPTIONS MENTIONED IN THIS DOCUMENT",
        "-----------------------------------",
        "  These references come from this page and may not apply to every example.",
    ]
    for option, description in references:
        wrapped_description = textwrap.fill(
            description,
            width=76,
            initial_indent="    ",
            subsequent_indent="    ",
            break_long_words=False,
            break_on_hyphens=False,
        )
        lines.extend(["  {}".format(option), wrapped_description])
    return "\n".join(lines)


def format_command_output(page, examples):
    output = "\n\n".join(examples) if examples else "No command examples found."
    return "{}\n\n{}".format(output, format_command_options(page))


def find_category(entries, category):
    if category == "modules":
        category = "components"
    prefixes = CATEGORY_PATHS[category]
    return [entry for entry in entries if entry["path"].startswith(prefixes)]


def find_area(entries, area):
    if area == "documentation":
        return entries
    prefix = "/docs/{}/".format(area)
    return [entry for entry in entries if entry["path"].startswith(prefix)]


def find_under(entries, path):
    normalized = path.strip()
    parsed = urlparse(normalized)
    if parsed.scheme:
        normalized = parsed.path
    normalized = normalized.split("#", 1)[0].split("?", 1)[0]
    if not normalized.startswith("/docs/"):
        raise ValueError("documentation path must start with /docs/")
    normalized = normalized.rstrip("/") + "/"
    return [entry for entry in entries if entry["path"].startswith(normalized)]


def view_in_less(text):
    text = text.rstrip()
    if not text:
        print("No content found.")
        return
    if not sys.stdout.isatty():
        print(text)
        return

    less = shutil.which("less")
    if less:
        env = os.environ.copy()
        env["LESS"] = "-R"
        subprocess.run([less, "-R"], input=text, text=True, env=env)
    else:
        print(text)


def colorize(text, ansi="1;37"):
    return "\033[{}m{}\033[0m".format(ansi, text) if sys.stdout.isatty() else text


def print_document_list(entries, limit=100, start=0, numbered=False):
    shown = entries[start:] if limit == 0 else entries[start:start + limit]
    if not shown:
        print("No documentation pages to show.")
        return

    if limit == 0 or start + len(shown) >= len(entries):
        print("DOCUMENTATION PAGES — showing {} of {}".format(len(shown), len(entries)))
    else:
        print(
            "DOCUMENTATION PAGES — showing {} of {} (use --number 0 to show all)".format(
                len(shown), len(entries)
            )
        )
    previous_group = None
    for offset, entry in enumerate(shown, start=start + 1):
        path_parts = entry["path"].strip("/").split("/")
        group_parts = path_parts[1:-1]
        if not group_parts:
            group_parts = path_parts[1:]
        group = " / ".join(part.replace("-", " ").replace("_", " ").title() for part in group_parts)
        if group != previous_group:
            print("\n== {} ==".format(group or "Documentation"))
            previous_group = group
        prefix = "{:>3}. ".format(offset) if numbered else ""
        print("{}{}  {}".format(prefix, entry["path"], entry["title"]))
        if entry.get("match_snippet"):
            print(
                textwrap.fill(
                    "MATCH: {}".format(entry["match_snippet"]),
                    width=100,
                    initial_indent="     ",
                    subsequent_indent="            ",
                    break_long_words=False,
                    break_on_hyphens=False,
                )
            )


def wrap_for_terminal(text, width):
    width = max(20, width)
    lines = []
    for line in text.splitlines():
        if not line:
            lines.append("")
        else:
            lines.extend(
                textwrap.wrap(
                    line,
                    width=width,
                    replace_whitespace=False,
                    drop_whitespace=False,
                    break_long_words=False,
                    break_on_hyphens=False,
                )
                or [""]
            )
    return lines


def keyboard_browser(
    stdscr,
    entries,
    initial_category=None,
    initial_area="documentation",
    initial_under=None,
    initial_document=None,
):
    curses.curs_set(0)
    stdscr.keypad(True)
    try:
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_CYAN, -1)
        curses.init_pair(2, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)
        curses.init_pair(4, curses.COLOR_RED, -1)
        curses.init_pair(5, curses.COLOR_BLACK, curses.COLOR_YELLOW)
    except curses.error:
        pass

    all_entries = entries
    category = initial_category
    area = initial_area
    under_path = initial_under
    documents = find_area(all_entries, area)
    if under_path:
        documents = find_under(documents, under_path)
    if category:
        documents = find_category(documents, category)
    screen = "list"
    selected = 0
    list_offset = 0
    query = ""
    status = "Use Up/Down and Enter. Press ? for help."
    current_page = ""
    current_document = None
    current_title = ""
    content_lines = []
    content_scroll = 0
    sections = []
    section_filter = ""
    section_selected = 0
    content_stack = []
    document_stack = []
    search = ""
    example_selected = 0
    document_links = []
    link_selected = 0
    link_offset = 0
    search_matches = []
    current_match = -1
    actions_return_screen = "list"
    action_selected = 0

    def safe_addstr(y, x, text, attr=0, width=None):
        try:
            if width is None:
                stdscr.addstr(y, x, text, attr)
            else:
                stdscr.addnstr(y, x, text, max(0, width), attr)
        except curses.error:
            pass

    def read_prompt(prompt):
        try:
            curses.curs_set(1)
        except curses.error:
            pass
        value = []
        while True:
            height, width = stdscr.getmaxyx()
            stdscr.move(height - 1, 0)
            stdscr.clrtoeol()
            safe_addstr(height - 1, 0, prompt + "".join(value), curses.color_pair(3), width - 1)
            stdscr.refresh()
            key = stdscr.get_wch()
            if key in ("\n", "\r", curses.KEY_ENTER):
                break
            if key in ("\x1b",):
                value = []
                break
            if key in ("\b", "\x7f", curses.KEY_BACKSPACE):
                if value:
                    value.pop()
                continue
            if key == curses.KEY_RESIZE:
                continue
            if isinstance(key, str) and key.isprintable():
                value.append(key)
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        return "".join(value)

    def visible_documents():
        if not query:
            return documents
        needle = query.casefold()
        return [
            item for item in documents
            if needle in item["title"].casefold() or needle in item["path"].casefold()
        ]

    def visible_sections():
        if not section_filter:
            return sections
        needle = section_filter.casefold()
        return [
            section for section in sections
            if needle in section[1].casefold()
        ]

    def find_search_matches(term):
        pattern = re.compile(re.escape(term), re.IGNORECASE)
        return [
            (line_number, match.start(), match.end())
            for line_number, line in enumerate(content_lines)
            for match in pattern.finditer(line)
        ]

    def focus_match(match_number):
        nonlocal current_match, content_scroll, status
        current_match = match_number
        line_number = search_matches[match_number][0]
        content_scroll = line_number
        status = "Found '{}' ({}/{}). n next, N previous; search wraps.".format(
            search, match_number + 1, len(search_matches)
        )

    def set_content(title, text, content_screen="content"):
        nonlocal screen, current_title, content_lines, content_scroll
        nonlocal search, search_matches, current_match
        content_stack.append(
            (
                screen,
                current_title,
                content_lines,
                content_scroll,
                search,
                search_matches,
                current_match,
            )
        )
        current_title = title
        content_lines = wrap_for_terminal(text, stdscr.getmaxyx()[1] - 2)
        content_scroll = 0
        search = ""
        search_matches = []
        current_match = -1
        screen = content_screen

    def fetch_document(document):
        nonlocal current_page, current_document, current_title, content_lines
        nonlocal content_scroll, sections, screen, status, document_links, link_selected
        nonlocal search, search_matches, current_match
        status = "Loading {} ...".format(document["title"])
        draw()
        try:
            current_page = fetch(document["url"])
        except (HTTPError, URLError, TimeoutError) as exc:
            status = "Could not load page: {}".format(exc)
            return
        current_document = document
        current_title = document["title"]
        content_lines = wrap_for_terminal(extract_article(current_page), stdscr.getmaxyx()[1] - 2)
        content_scroll = 0
        sections = extract_sections(current_page)
        document_links = extract_document_links(current_page, document["url"])
        link_selected = 0
        search = ""
        search_matches = []
        current_match = -1
        screen = "article"
        status = "Press l for page links, s for headings, e for examples; q returns."

    def open_link(document):
        document_stack.append(
            (
                current_document,
                current_page,
                current_title,
                content_lines,
                content_scroll,
                sections,
                document_links,
                search,
                search_matches,
                current_match,
            )
        )
        fetch_document(document)
        if current_document is None or current_document["url"] != document["url"]:
            document_stack.pop()

    def draw_list():
        nonlocal list_offset
        height, width = stdscr.getmaxyx()
        rows = max(1, height - 5)
        matches = visible_documents()
        safe_addstr(
            0,
            0,
            " k8s-doc | Kubernetes docs | @{} | {} | {} results".format(
                AUTHOR, area.title(), len(matches)
            ),
            curses.color_pair(1) | curses.A_BOLD,
            width - 1,
        )
        x = 0
        for index, name in enumerate(DOC_AREAS):
            label = " {} ".format(name.title())
            attr = curses.color_pair(2) if name == area else curses.A_DIM
            safe_addstr(1, x, label, attr, max(0, width - x - 1))
            x += len(label) + 1
        safe_addstr(2, 0, " Category: {} | Filter: {}".format(category or "all", query or "(none)"), curses.color_pair(3), width - 1)
        if selected >= len(matches):
            selection = max(0, len(matches) - 1)
        else:
            selection = selected
        if selection < list_offset:
            list_offset = selection
        elif selection >= list_offset + rows:
            list_offset = selection - rows + 1
        for row in range(rows):
            index = list_offset + row
            y = row + 3
            if index >= len(matches):
                break
            item = matches[index]
            label = "{}  {}".format(item["title"], item["path"])
            if item.get("match_snippet"):
                label += "  [TEXT] {}".format(item["match_snippet"])
            attr = curses.color_pair(2) if index == selection else 0
            safe_addstr(y, 0, label, attr, width - 1)
        safe_addstr(height - 2, 0, status, curses.color_pair(3), width - 1)
        safe_addstr(height - 1, 0, "←/→ tabs  1-5 area  ↑/↓ select  Enter open  o options  m main  q back  Q quit", curses.A_DIM, width - 1)

    def draw_content():
        nonlocal content_scroll
        height, width = stdscr.getmaxyx()
        rows = max(1, height - 4)
        safe_addstr(0, 0, " {}".format(current_title), curses.color_pair(1) | curses.A_BOLD, width - 1)
        safe_addstr(1, 0, " {}  |  {} lines".format(
            current_document["url"] if current_document else "Selected section",
            len(content_lines),
        ), curses.A_DIM, width - 1)
        max_scroll = max(0, len(content_lines) - rows)
        content_scroll = max(0, min(content_scroll, max_scroll))
        for row in range(rows):
            index = content_scroll + row
            if index >= len(content_lines):
                break
            line = content_lines[index]
            line_matches = [
                (start, end, match_number)
                for match_number, (line_number, start, end) in enumerate(search_matches)
                if line_number == index
            ]
            if not line_matches:
                safe_addstr(row + 2, 0, line, 0, width - 1)
                continue

            x = 0
            position = 0
            for start, end, match_number in line_matches:
                if start > position:
                    prefix = line[position:start]
                    safe_addstr(row + 2, x, prefix, 0, width - 1 - x)
                    x += len(prefix)
                matched_text = line[start:end]
                attr = curses.color_pair(5) | curses.A_BOLD if match_number == current_match else curses.color_pair(4) | curses.A_BOLD
                safe_addstr(row + 2, x, matched_text, attr, width - 1 - x)
                x += len(matched_text)
                position = end
            if position < len(line):
                safe_addstr(row + 2, x, line[position:], 0, width - 1 - x)
        safe_addstr(height - 2, 0, status, curses.color_pair(3), width - 1)
        safe_addstr(height - 1, 0, "↑/↓ scroll  PgUp/PgDn page  / search  s headings  l links  e examples  o options  m main  q back  Q quit", curses.A_DIM, width - 1)

    def draw_sections():
        height, width = stdscr.getmaxyx()
        rows = max(1, height - 4)
        matches = visible_sections()
        safe_addstr(0, 0, " Headings in {}".format(current_document["title"]), curses.color_pair(1) | curses.A_BOLD, width - 1)
        safe_addstr(1, 0, " Filter: {}".format(section_filter or "(none)"), curses.color_pair(3), width - 1)
        selection = min(section_selected, max(0, len(matches) - 1))
        for row, (level, heading) in enumerate(matches[:rows]):
            attr = curses.color_pair(2) if row == selection else 0
            safe_addstr(row + 2, 0, "{}{}".format("  " * (level - 1), heading), attr, width - 1)
        safe_addstr(height - 2, 0, status, curses.color_pair(3), width - 1)
        safe_addstr(height - 1, 0, "↑/↓ select heading  Enter read section  / filter headings  o options  m main  q back  Q quit", curses.A_DIM, width - 1)

    def draw_links():
        nonlocal link_offset
        height, width = stdscr.getmaxyx()
        rows = max(1, height - 4)
        safe_addstr(
            0,
            0,
            " Documentation links in {}".format(current_document["title"]),
            curses.color_pair(1) | curses.A_BOLD,
            width - 1,
        )
        safe_addstr(1, 0, " {} internal documentation links".format(len(document_links)), curses.A_DIM, width - 1)
        if not document_links:
            safe_addstr(2, 0, "No internal documentation links found in this page.", 0, width - 1)
        if link_selected < link_offset:
            link_offset = link_selected
        elif link_selected >= link_offset + rows:
            link_offset = link_selected - rows + 1
        for row in range(rows):
            index = link_offset + row
            if index >= len(document_links):
                break
            item = document_links[index]
            attr = curses.color_pair(2) if index == link_selected else 0
            safe_addstr(
                row + 2,
                0,
                "{}  {}".format(item["title"], item["path"]),
                attr,
                width - 1,
            )
        safe_addstr(height - 2, 0, status, curses.color_pair(3), width - 1)
        safe_addstr(height - 1, 0, "↑/↓ select link  Enter open  o options  m main  q back  Q quit", curses.A_DIM, width - 1)

    def draw_examples():
        height, width = stdscr.getmaxyx()
        options = [
            ("yaml", "YAML examples"),
            ("commands", "Command examples"),
        ]
        safe_addstr(
            0,
            0,
            " Examples in {}".format(current_document["title"]),
            curses.color_pair(1) | curses.A_BOLD,
            width - 1,
        )
        for row, (kind, label) in enumerate(options):
            examples = extract_code_blocks(current_page, kind)
            if kind == "commands":
                option_count = len(extract_command_options(current_page))
                detail = "{} found; {} flags mentioned".format(
                    len(examples),
                    option_count,
                )
            else:
                detail = "{} found".format(len(examples)) if examples else "none found"
            attr = curses.color_pair(2) if row == example_selected else 0
            safe_addstr(row + 2, 0, "{}  ({})".format(label, detail), attr, width - 1)
        safe_addstr(height - 2, 0, "Choose an example type to view.", curses.color_pair(3), width - 1)
        safe_addstr(height - 1, 0, "↑/↓ select  Enter view  o options  m main  Esc/q back  Q quit", curses.A_DIM, width - 1)

    def draw_categories():
        height, width = stdscr.getmaxyx()
        options = [("all", "All documentation")]
        options.extend((name, name.title()) for name in sorted(CATEGORY_PATHS))
        options.append(("modules", "Modules (Kubernetes components)"))
        safe_addstr(0, 0, " Choose documentation category", curses.color_pair(1) | curses.A_BOLD, width - 1)
        for row, (key, label) in enumerate(options[:max(1, height - 3)]):
            area_entries = find_area(all_entries, area)
            if under_path:
                area_entries = find_under(area_entries, under_path)
            count = len(area_entries) if key == "all" else len(find_category(area_entries, key))
            attr = curses.color_pair(2) if row == selected else 0
            safe_addstr(row + 1, 0, "{}  ({} pages)".format(label, count), attr, width - 1)
        safe_addstr(height - 1, 0, "↑/↓ choose  Enter apply  o options  m main  Esc cancel  Q quit", curses.A_DIM, width - 1)

    def available_actions():
        actions = [
            ("search_docs", "Search documentation titles and paths"),
            ("search_content", "Search words inside documentation page content"),
            ("category", "Browse documentation categories"),
        ]
        actions.extend(
            ("area:{}".format(name), "Browse {} documentation".format(name.title()))
            for name in DOC_AREAS
        )
        if current_document:
            actions.extend([
                ("search_page", "Search within the current document"),
                ("sections", "Browse headings and sections"),
                ("links", "Browse internal page links"),
                ("yaml", "Show YAML examples"),
                ("commands", "Show command examples"),
            ])
        actions.extend([
            ("main", "Return to the full documentation list"),
            ("quit", "Quit the browser"),
        ])
        return actions

    def draw_actions():
        height, width = stdscr.getmaxyx()
        actions = available_actions()
        safe_addstr(0, 0, " Available actions", curses.color_pair(1) | curses.A_BOLD, width - 1)
        safe_addstr(1, 0, " Choose an action with Up/Down and Enter.", curses.A_DIM, width - 1)
        rows = max(1, height - 5)
        for index, (_, label) in enumerate(actions[:rows]):
            attr = curses.color_pair(2) if index == action_selected else 0
            safe_addstr(index + 3, 0, label, attr, width - 1)
        safe_addstr(height - 2, 0, status, curses.color_pair(3), width - 1)
        safe_addstr(height - 1, 0, "↑/↓ select  Enter choose  o/Esc/q back  m main  Q quit", curses.A_DIM, width - 1)

    def draw_help():
        height, width = stdscr.getmaxyx()
        help_lines = [
            "Keyboard guide",
            "",
            "Document list:",
            "  Up/Down or j/k  Select a document",
            "  Enter           Open the selected document",
            "  Left/Right      Switch Documentation, Concepts, Tasks, Tutorials, Reference tabs",
            "  1-5             Select a top-level documentation tab",
            "  /               Search titles and paths",
            "  o               Open full-text search and other actions",
            "  c               Choose commands, modules, services, settings, etc.",
            "  a               Return to all documents",
            "  m or Home       Jump to the full documentation list from any screen",
            "",
            "Document reader:",
            "  Up/Down         Scroll one line",
            "  PgUp/PgDn       Scroll one page",
            "  s               Select a heading, then Enter to read that section",
            "  / then text     Search this page; matching text is highlighted",
            "  n / N           Move to the next / previous match; search wraps",
            "  y               Show YAML examples",
            "  x               Show command examples",
            "  e               Choose YAML or command examples; command count includes documented flag count",
            "  l               Browse internal documentation links on the current page",
            "  q or Esc        Go back",
            "  Q               Quit the browser immediately from any screen",
            "",
            "Press any key to return.",
        ]
        for row, line in enumerate(help_lines[:height - 1]):
            safe_addstr(row, 0, line, curses.color_pair(1) if row == 0 else 0, width - 1)

    def draw():
        stdscr.erase()
        if screen == "list":
            draw_list()
        elif screen == "article" or screen == "content":
            draw_content()
        elif screen == "sections":
            draw_sections()
        elif screen == "links":
            draw_links()
        elif screen == "examples":
            draw_examples()
        elif screen == "categories":
            draw_categories()
        elif screen == "help":
            draw_help()
        elif screen == "actions":
            draw_actions()
        stdscr.refresh()

    if initial_document:
        fetch_document(initial_document)

    while True:
        stdscr.erase()
        if screen == "list":
            draw_list()
        elif screen in {"article", "content"}:
            draw_content()
        elif screen == "sections":
            draw_sections()
        elif screen == "links":
            draw_links()
        elif screen == "examples":
            draw_examples()
        elif screen == "categories":
            draw_categories()
        elif screen == "help":
            draw_help()
        elif screen == "actions":
            draw_actions()
        stdscr.refresh()
        key = stdscr.get_wch()

        if key in ("Q", "\x03"):
            return

        if key == "m" or key == curses.KEY_HOME:
            area = "documentation"
            category = None
            under_path = None
            documents = all_entries
            query = ""
            selected = 0
            list_offset = 0
            screen = "list"
            current_document = None
            content_stack.clear()
            document_stack.clear()
            section_filter = ""
            search = ""
            search_matches = []
            current_match = -1
            status = "Back to the main documentation list."
            continue

        if key == "o" and screen != "actions":
            actions_return_screen = screen
            action_selected = 0
            screen = "actions"
            continue

        if screen == "actions":
            actions = available_actions()
            if key in ("\x1b", "q", curses.KEY_BACKSPACE, "\b", "\x7f", "o"):
                screen = actions_return_screen
            elif key == curses.KEY_UP or key == "k":
                action_selected = max(0, action_selected - 1)
            elif key == curses.KEY_DOWN or key == "j":
                action_selected = min(len(actions) - 1, action_selected + 1)
            elif key == curses.KEY_HOME:
                action_selected = 0
            elif key == curses.KEY_END:
                action_selected = len(actions) - 1
            elif key in ("\n", "\r") or key == curses.KEY_ENTER:
                action, _ = actions[action_selected]
                if action == "quit":
                    return
                if action == "main":
                    area = "documentation"
                    category = None
                    under_path = None
                    documents = all_entries
                    query = ""
                    selected = 0
                    list_offset = 0
                    screen = "list"
                    current_document = None
                    content_stack.clear()
                    document_stack.clear()
                    section_filter = ""
                    search = ""
                    search_matches = []
                    current_match = -1
                    status = "Back to the main documentation list."
                elif action.startswith("area:"):
                    area = action.split(":", 1)[1]
                    category = None
                    under_path = None
                    documents = find_area(all_entries, area)
                    query = ""
                    selected = 0
                    list_offset = 0
                    screen = "list"
                    status = "Showing {} pages in {}.".format(len(documents), area.title())
                elif action == "category":
                    selected = 0
                    screen = "categories"
                elif action == "search_docs":
                    screen = "list"
                    query = read_prompt("Search documents: ").strip()
                    selected = 0
                    list_offset = 0
                    status = "{} matching documents.".format(len(visible_documents()))
                elif action == "search_content":
                    search_query = read_prompt("Search all words in page content: ").strip()
                    if not search_query:
                        screen = actions_return_screen
                        continue

                    scope_entries = find_area(all_entries, area)
                    if under_path:
                        scope_entries = find_under(scope_entries, under_path)
                    if category:
                        scope_entries = find_category(scope_entries, category)

                    def show_index_progress(number, total, entry):
                        nonlocal status
                        if number == 1 or number % 10 == 0 or number == total:
                            status = "Indexing pages {}/{}: {}".format(number, total, entry["title"])
                            draw()

                    try:
                        matches, indexed_count, failures, reused = search_document_content(
                            scope_entries,
                            search_query,
                            refresh=PAGE_CACHE_REFRESH,
                            progress=show_index_progress,
                        )
                    except OSError as exc:
                        status = "Unable to save the full-text index: {}".format(exc)
                        screen = actions_return_screen
                        continue

                    documents = matches
                    area = "documentation"
                    category = None
                    under_path = None
                    query = ""
                    selected = 0
                    list_offset = 0
                    screen = "list"
                    if not matches:
                        status = "No pages matched '{}'.".format(search_query)
                    elif failures:
                        status = "Searched {} pages; {} pages could not be fetched.".format(
                            indexed_count, failures
                        )
                    elif reused:
                        status = "Full-text search used cached index ({} pages).".format(indexed_count)
                    else:
                        status = "Full-text search indexed {} pages and saved the index.".format(indexed_count)
                elif action == "search_page" and current_document:
                    screen = "article"
                    content_lines = wrap_for_terminal(extract_article(current_page), stdscr.getmaxyx()[1] - 2)
                    content_scroll = 0
                    search = read_prompt("Search this document: ").strip()
                    search_matches = find_search_matches(search) if search else []
                    current_match = -1
                    if search_matches:
                        focus_match(0)
                    elif search:
                        status = "No match for '{}'.".format(search)
                elif action == "sections" and current_document:
                    section_filter = ""
                    section_selected = 0
                    screen = "sections"
                elif action == "links" and current_document:
                    link_selected = 0
                    link_offset = 0
                    screen = "links"
                elif action in {"yaml", "commands"} and current_document:
                    screen = "article"
                    examples = extract_code_blocks(current_page, action)
                    title = "YAML" if action == "yaml" else "Command"
                    content = (
                        format_command_output(current_page, examples)
                        if action == "commands"
                        else "\n\n".join(examples) if examples
                        else "No {} examples found.".format(action)
                    )
                    set_content(
                        "{} examples: {}".format(title, current_document["title"]),
                        content,
                    )
                    status = "Press q to return to the document."
            continue

        if screen == "help":
            screen = "list"
            continue

        if screen == "categories":
            options = [("all", "All documentation")]
            options.extend((name, name.title()) for name in sorted(CATEGORY_PATHS))
            options.append(("modules", "Modules (Kubernetes components)"))
            if key in ("q", "\x1b") or key == curses.KEY_BACKSPACE:
                screen = "list"
            elif key in ("j",) or key == curses.KEY_DOWN:
                selected = min(selected + 1, len(options) - 1)
            elif key in ("k",) or key == curses.KEY_UP:
                selected = max(0, selected - 1)
            elif key in ("\n", "\r") or key == curses.KEY_ENTER:
                chosen_category, chosen_label = options[selected]
                category = chosen_category
                area_entries = find_area(all_entries, area)
                if under_path:
                    area_entries = find_under(area_entries, under_path)
                documents = area_entries if category == "all" else find_category(area_entries, category)
                query = ""
                selected = 0
                list_offset = 0
                screen = "list"
                status = "Showing {} pages in {}.".format(len(documents), chosen_label)
            continue

        if screen == "list":
            matches = visible_documents()
            if key in ("\n", "\r") or key == curses.KEY_ENTER:
                if matches:
                    selected = max(0, min(selected, len(matches) - 1))
                    fetch_document(matches[selected])
            elif key == curses.KEY_LEFT or key in ("1", "2", "3", "4", "5"):
                new_index = DOC_AREAS.index(area)
                if key == curses.KEY_LEFT:
                    new_index = max(0, new_index - 1)
                else:
                    new_index = int(key) - 1
                area = DOC_AREAS[new_index]
                category = None
                under_path = None
                documents = find_area(all_entries, area)
                selected = 0
                list_offset = 0
                query = ""
                status = "Showing {} pages in {}.".format(len(documents), area.title())
            elif key == curses.KEY_RIGHT:
                new_index = min(len(DOC_AREAS) - 1, DOC_AREAS.index(area) + 1)
                area = DOC_AREAS[new_index]
                category = None
                under_path = None
                documents = find_area(all_entries, area)
                selected = 0
                list_offset = 0
                query = ""
                status = "Showing {} pages in {}.".format(len(documents), area.title())
            elif key == curses.KEY_UP or key == "k":
                selected = max(0, selected - 1)
            elif key == curses.KEY_DOWN or key == "j":
                selected = min(max(0, len(matches) - 1), selected + 1)
            elif key == curses.KEY_PPAGE:
                selected = max(0, selected - max(1, stdscr.getmaxyx()[0] - 4))
            elif key == curses.KEY_NPAGE:
                selected = min(max(0, len(matches) - 1), selected + max(1, stdscr.getmaxyx()[0] - 4))
            elif key == "/":
                new_query = read_prompt("Search documents: ")
                query = new_query.strip()
                selected = 0
                list_offset = 0
                status = "{} matching documents.".format(len(visible_documents()))
            elif key == "c":
                selected = 0
                screen = "categories"
            elif key == "a":
                area = "documentation"
                category = None
                under_path = None
                documents = find_area(all_entries, area)
                query = ""
                selected = 0
                list_offset = 0
                status = "Showing all documentation."
            elif key == "?" or key == "h":
                screen = "help"
            elif key in ("\x1b", curses.KEY_BACKSPACE, "\b", "\x7f"):
                if query:
                    query = ""
                    selected = 0
                    status = "Search cleared."
                elif category:
                    category = None
                    documents = all_entries
                    selected = 0
            elif key in ("q",):
                return
            elif key in ("x", "y"):
                if matches:
                    try:
                        page = fetch(matches[selected]["url"])
                        kind = "commands" if key == "x" else "yaml"
                        examples = extract_code_blocks(page, kind)
                        content = (
                            format_command_output(page, examples)
                            if kind == "commands"
                            else "\n\n".join(examples) if examples
                            else "No {} examples found.".format(kind)
                        )
                        set_content(
                            "{} examples: {}".format("Command" if key == "x" else "YAML", matches[selected]["title"]),
                            content,
                        )
                    except (HTTPError, URLError, TimeoutError) as exc:
                        status = "Could not load examples: {}".format(exc)
            continue

        if screen == "sections":
            matches = visible_sections()
            if key in ("\n", "\r") or key == curses.KEY_ENTER:
                if matches:
                    level, heading = matches[min(section_selected, len(matches) - 1)]
                    section_text = extract_section(current_page, heading)
                    if section_text:
                        set_content(heading, section_text, "content")
                        status = "Section from {}. Press q to return to headings.".format(current_document["title"])
            elif key == curses.KEY_UP or key == "k":
                section_selected = max(0, section_selected - 1)
            elif key == curses.KEY_DOWN or key == "j":
                section_selected = min(max(0, len(matches) - 1), section_selected + 1)
            elif key == "/":
                section_filter = read_prompt("Filter headings: ").strip()
                section_selected = 0
            elif key in ("\x1b", curses.KEY_BACKSPACE, "\b", "\x7f"):
                if section_filter:
                    section_filter = ""
                    section_selected = 0
                else:
                    screen = "article"
            elif key == "q":
                screen = "article"
            continue

        if screen == "links":
            if key in ("\n", "\r") or key == curses.KEY_ENTER:
                if document_links:
                    open_link(document_links[min(link_selected, len(document_links) - 1)])
            elif key == curses.KEY_UP or key == "k":
                link_selected = max(0, link_selected - 1)
            elif key == curses.KEY_DOWN or key == "j":
                link_selected = min(max(0, len(document_links) - 1), link_selected + 1)
            elif key == curses.KEY_PPAGE:
                link_selected = max(0, link_selected - max(1, stdscr.getmaxyx()[0] - 4))
            elif key == curses.KEY_NPAGE:
                link_selected = min(max(0, len(document_links) - 1), link_selected + max(1, stdscr.getmaxyx()[0] - 4))
            elif key in ("\x1b", "q", curses.KEY_BACKSPACE, "\b", "\x7f"):
                screen = "article"
            continue

        if screen == "examples":
            if key in ("\x1b", "q", curses.KEY_BACKSPACE, "\b", "\x7f"):
                screen = "article"
            elif key == curses.KEY_UP or key == "k":
                example_selected = max(0, example_selected - 1)
            elif key == curses.KEY_DOWN or key == "j":
                example_selected = min(1, example_selected + 1)
            elif key in ("\n", "\r") or key == curses.KEY_ENTER:
                kind = ("yaml", "commands")[example_selected]
                examples = extract_code_blocks(current_page, kind)
                title = "YAML examples" if kind == "yaml" else "Command examples"
                content = (
                    format_command_output(current_page, examples)
                    if kind == "commands"
                    else "\n\n".join(examples) if examples
                    else "No {} found on this page.".format(title.lower())
                )
                set_content(
                    "{}: {}".format(title, current_document["title"]),
                    content,
                )
                status = "Press q to return to the examples menu."
            continue

        if screen in {"article", "content"}:
            height = stdscr.getmaxyx()[0]
            page_size = max(1, height - 4)
            if key == curses.KEY_UP or key == "k":
                content_scroll = max(0, content_scroll - 1)
            elif key == curses.KEY_DOWN or key == "j":
                content_scroll += 1
            elif key == curses.KEY_PPAGE:
                content_scroll = max(0, content_scroll - page_size)
            elif key == curses.KEY_NPAGE or key == " ":
                content_scroll += page_size
            elif key == "g":
                content_scroll = 0
            elif key == "G":
                content_scroll = max(0, len(content_lines) - page_size)
            elif key == "s" and screen == "article":
                section_filter = ""
                section_selected = 0
                screen = "sections"
            elif key == "e" and screen == "article":
                example_selected = 0
                screen = "examples"
            elif key == "l" and screen == "article":
                link_selected = 0
                link_offset = 0
                screen = "links"
            elif key == "/":
                new_search = read_prompt("Search this document: ").strip()
                if new_search:
                    search = new_search
                    search_matches = find_search_matches(search)
                    if not search_matches:
                        current_match = -1
                        status = "No match for '{}'.".format(search)
                    else:
                        focus_match(0)
            elif key == "n":
                if search_matches:
                    focus_match((current_match + 1) % len(search_matches))
                elif search:
                    status = "No match for '{}'.".format(search)
            elif key == "N":
                if search_matches:
                    focus_match((current_match - 1) % len(search_matches))
                elif search:
                    status = "No match for '{}'.".format(search)
            elif key in {"x", "y"} and screen == "article":
                kind = "commands" if key == "x" else "yaml"
                examples = extract_code_blocks(current_page, kind)
                content = (
                    format_command_output(current_page, examples)
                    if kind == "commands"
                    else "\n\n".join(examples) if examples
                    else "No {} examples found.".format(kind)
                )
                set_content(
                    "{} examples: {}".format("Command" if key == "x" else "YAML", current_document["title"]),
                    content,
                )
                status = "Press q to return to the document."
            elif key in ("\x1b", "q", curses.KEY_BACKSPACE, "\b", "\x7f"):
                if screen == "content" and content_stack:
                    (
                        screen,
                        current_title,
                        content_lines,
                        content_scroll,
                        search,
                        search_matches,
                        current_match,
                    ) = content_stack.pop()
                    if screen == "examples":
                        status = "Choose YAML or command examples."
                    elif screen == "article":
                        status = "Enter headings with s; press e for examples; q returns to results."
                elif screen == "article":
                    if document_stack:
                        (
                            current_document,
                            current_page,
                            current_title,
                            content_lines,
                            content_scroll,
                            sections,
                            document_links,
                            search,
                            search_matches,
                            current_match,
                        ) = document_stack.pop()
                        screen = "article"
                        status = "Press l for page links, s for headings, e for examples; q returns."
                    else:
                        screen = "list"
                        current_document = None
            elif key == "?":
                screen = "help"


def run_keyboard_browser(entries, category=None, area="documentation", under=None, document=None):
    try:
        curses.wrapper(keyboard_browser, entries, category, area, under, document)
    except curses.error as exc:
        print("Unable to start the keyboard browser: {}. Try running in a terminal.".format(exc), file=sys.stderr)


def read_document(entries, query, args):
    document = resolve_document(entries, query)
    if document is None:
        matches = find_documents(entries, query)
        if matches:
            print("Multiple topics match '{}'. Try one of these exact paths:".format(query))
            print_document_list(matches[:30])
        else:
            print("Topic '{}' not found. Run 'k8s-doc --find {}' to search.".format(query, query), file=sys.stderr)
        raise SystemExit(1)

    try:
        page = fetch(document["url"])
    except (HTTPError, URLError, TimeoutError):
        raise SystemExit(1)

    if getattr(args, "sections", False):
        sections = extract_sections(page)
        header = "SECTIONS IN: {}\nSOURCE: {}\n{}\n".format(document["title"], document["url"], "-" * 60)
        view_in_less(header + "\n".join("{} {}".format("#" * level, title) for level, title in sections))
        return

    section_query = getattr(args, "section", None)
    if section_query:
        section = extract_section(page, section_query)
        if not section:
            print("Section '{}' not found in {}.".format(section_query, document["path"]), file=sys.stderr)
            raise SystemExit(1)
        view_in_less(section)
        return

    if getattr(args, "raw_yaml", False):
        blocks = extract_code_blocks(page, "yaml")
        print("\n\n".join(blocks) if blocks else "No YAML examples found.")
        return

    if getattr(args, "commands", False):
        blocks = extract_code_blocks(page, "commands")
        print(format_command_output(page, blocks))
        return

    body = extract_article(page)
    if getattr(args, "yaml", False):
        blocks = extract_code_blocks(page, "yaml")
        body = "\n\n".join(blocks) if blocks else "No YAML examples found."
    elif getattr(args, "no_intro", False):
        body = re.sub(r"^.*?\n", "", body, count=1)

    header = "{} {}\n{} {}\n{} '/' to search | 'n' next match | 'q' quit\n{}\n".format(
        colorize("DOCUMENT:"),
        document["title"],
        colorize("SOURCE:"),
        document["url"],
        colorize("CONTROLS:"),
        "-" * 60,
    )
    view_in_less(header + body)


def build_parser():
    parser = argparse.ArgumentParser(
        description="Read Kubernetes documentation from the terminal.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(
            """\
            For the full user guide, run: k8s-doc --guide

            Examples:
              k8s-doc pods
              k8s-doc /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/
              k8s-doc --interactive /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/
              k8s-doc --find kubelet
              k8s-doc --list concepts
              k8s-doc --under /docs/tasks/administer-cluster/ --list --number 0
              k8s-doc --number 20 --find deployment
              k8s-doc --raw-yaml deployment
              k8s-doc --yaml /docs/concepts/workloads/controllers/deployment/
              k8s-doc --yaml /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/
              k8s-doc --sections /docs/concepts/workloads/pods/
              k8s-doc --section spec /docs/concepts/workloads/pods/
              k8s-doc --commands kubectl apply
              k8s-doc --commands /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/
              k8s-doc --interactive
              k8s-doc --category settings
              k8s-doc --area reference --list
              k8s-doc --area tutorials --find deployment

            YAML workflow:
              1. Search for a topic: k8s-doc --find deployment
              2. Copy the exact /docs/.../ path from the results.
              3. Print only that page's YAML examples:
                 k8s-doc --raw-yaml /docs/concepts/workloads/controllers/deployment/

            Filter a specific page:
              k8s-doc --yaml /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/
              k8s-doc --commands /docs/tasks/administer-cluster/kubeadm/adding-linux-nodes/

            In a terminal, running k8s-doc without arguments opens the interactive
            browser. Opening a page by path also starts the browser on that page.
            Use Up/Down and Enter to navigate, / to filter, c to choose
            commands/modules/services/settings, s to browse headings, and l to open
            internal page links. Use --yaml or --commands with a path to print only
            those examples instead.

            Author: {author}
            Repository: {repository}
            """
        ).format(author=AUTHOR, repository=REPOSITORY_URL),
    )
    parser.add_argument("topic", nargs="?", help="topic name, slug, /docs/ path, or URL")
    parser.add_argument("--guide", action="store_true", help="print the complete user guide and exit")
    parser.add_argument(
        "-f",
        "--find",
        metavar="QUERY",
        help="search documentation titles and paths (or page text with --full-text)",
    )
    parser.add_argument(
        "--full-text",
        action="store_true",
        help="search inside documentation pages; requires --find and indexes the selected scope",
    )
    parser.add_argument("-l", "--list", nargs="?", const="", metavar="QUERY", help="list documents, optionally filtered")
    parser.add_argument(
        "--area",
        choices=DOC_AREAS,
        help="filter by top-level docs tab: documentation, concepts, tasks, tutorials, or reference",
    )
    parser.add_argument(
        "--under",
        metavar="PATH",
        help="filter to a documentation subtree such as /docs/tasks/administer-cluster/",
    )
    category_options = parser.add_mutually_exclusive_group()
    category_options.add_argument(
        "--category",
        choices=sorted(set(CATEGORY_PATHS) | {"modules"}),
        help="browse a documentation area, optionally combined with --find",
    )
    for category in sorted(CATEGORY_PATHS):
        if category == "commands":
            continue
        category_options.add_argument(
            "--{}".format(category),
            dest="category",
            action="store_const",
            const=category,
            help="shortcut for --category {}".format(category),
        )
    category_options.add_argument(
        "--modules",
        dest="category",
        action="store_const",
        const="modules",
        help="shortcut for --category modules (Kubernetes components)",
    )
    parser.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        help="open the interactive browser, optionally starting at TOPIC",
    )
    parser.add_argument("-s", "--sections", action="store_true", help="list headings in the document")
    parser.add_argument("--section", metavar="NAME", help="show only the section matching NAME")
    parser.add_argument("-r", "--raw-yaml", action="store_true", help="print only fenced YAML examples")
    parser.add_argument("-y", "--yaml", action="store_true", help="include only YAML examples in the display")
    parser.add_argument(
        "-c",
        "--commands",
        action="store_true",
        help="print command examples and options mentioned on the page",
    )
    parser.add_argument(
        "-n",
        "--number",
        type=int,
        default=100,
        metavar="COUNT",
        help="maximum number of search/list results (use 0 to show all)",
    )
    parser.add_argument("--refresh", action="store_true", help="refresh sitemap and page cache from the website")
    parser.add_argument("--no-page-cache", action="store_true", help="fetch documentation pages without reading or writing the local page cache")
    parser.add_argument("--cache-info", action="store_true", help="show local cache size and cached page count, then exit")
    parser.add_argument("--clear-cache", action="store_true", help="remove the sitemap and cached documentation pages, then exit")
    parser.add_argument("--no-intro", action="store_true", help="omit the first paragraph from article text")
    return parser


def main():
    global PAGE_CACHE_BYPASS, PAGE_CACHE_REFRESH
    parser = build_parser()
    args = parser.parse_args()

    if args.guide:
        print(USER_GUIDE)
        return

    if args.clear_cache:
        try:
            clear_cache()
        except OSError as exc:
            print("Unable to clear the local cache: {}".format(exc), file=sys.stderr)
            raise SystemExit(1)
        print("Local documentation and sitemap cache cleared.")
        return

    if args.cache_info:
        pages, page_bytes, sitemap_bytes, content_index_bytes = page_cache_stats()
        print("Cache directory: {}".format(CACHE_DIR))
        print("Cached documentation pages: {}".format(pages))
        print("Compressed page cache: {} / {}".format(
            format_bytes(page_bytes),
            format_bytes(PAGE_CACHE_MAX_BYTES),
        ))
        print("Sitemap cache: {}".format(format_bytes(sitemap_bytes)))
        print("Full-text index cache: {}".format(format_bytes(content_index_bytes)))
        print("Total cache size: {}".format(format_bytes(page_bytes + sitemap_bytes + content_index_bytes)))
        print("Page cache expiry: {} days".format(PAGE_CACHE_TTL // (24 * 60 * 60)))
        return

    if args.number < 0:
        parser.error("--number must be 0 or greater")
    if args.full_text and not args.find:
        parser.error("--full-text requires --find QUERY")
    if args.interactive and args.full_text:
        parser.error(
            "--full-text is a command-line search option; use the interactive browser's "
            "actions menu to search page content"
        )

    PAGE_CACHE_BYPASS = args.no_page_cache
    PAGE_CACHE_REFRESH = args.refresh

    try:
        entries = load_sitemap(refresh=args.refresh)
    except (HTTPError, URLError, TimeoutError, ET.ParseError) as exc:
        print("Unable to load the Kubernetes documentation index: {}".format(exc), file=sys.stderr)
        raise SystemExit(1)

    all_entries = entries
    if args.under:
        try:
            find_under(entries, args.under)
        except ValueError as exc:
            parser.error(str(exc))

    if args.interactive:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            print("The keyboard browser needs an interactive terminal.", file=sys.stderr)
            raise SystemExit(2)
        initial_document = resolve_document(all_entries, args.topic) if args.topic else None
        if args.topic and initial_document is None:
            read_document(all_entries, args.topic, args)
            return
        run_keyboard_browser(
            all_entries,
            args.category,
            args.area or "documentation",
            args.under,
            initial_document,
        )
        return

    if args.area:
        entries = find_area(entries, args.area)

    if args.under:
        try:
            entries = find_under(entries, args.under)
        except ValueError as exc:
            parser.error(str(exc))

    if args.category:
        entries = find_category(entries, args.category)
        if not entries:
            print("No documentation pages found in category '{}'.".format(args.category), file=sys.stderr)
            raise SystemExit(1)

        if not args.find and args.list is None and not args.topic:
            print("{} documentation pages in category '{}':".format(len(entries), args.category))
            print_document_list(entries, args.number)
            return

    if args.under and not entries:
        print(
            "No documentation pages found under '{}'.".format(args.under),
            file=sys.stderr,
        )
        raise SystemExit(1)

    if args.under and not args.find and args.list is None and not args.topic:
        scope = args.under.rstrip("/").rsplit("/", 1)[-1].replace("-", " ").title()
        print("{} documentation pages in '{}':".format(len(entries), scope))
        print_document_list(entries, args.number)
        return

    if args.area and not args.find and args.list is None and not args.topic:
        if sys.stdin.isatty() and sys.stdout.isatty():
            run_keyboard_browser(all_entries, args.category, args.area or "documentation")
        else:
            print("{} documentation pages in '{}':".format(len(entries), args.area.title()))
            print_document_list(entries, args.number)
        return

    if args.find:
        if args.full_text:
            def report_index_progress(number, total, entry):
                if number == 1 or number % 10 == 0 or number == total:
                    print(
                        "\rIndexing Kubernetes docs: {}/{} ({})".format(
                            number, total, entry["title"]
                        ),
                        end="\n" if number == total else "",
                        file=sys.stderr,
                        flush=True,
                    )

            try:
                matches, indexed_count, failures, reused = search_document_content(
                    entries,
                    args.find,
                    refresh=args.refresh,
                    progress=report_index_progress,
                )
            except OSError as exc:
                print("Unable to save the full-text search index: {}".format(exc), file=sys.stderr)
                raise SystemExit(1)

            if reused:
                print(
                    "Using cached full-text index for {} pages.".format(indexed_count),
                    file=sys.stderr,
                )
            elif failures:
                print(
                    "Full-text search checked {} pages; {} pages could not be fetched. "
                    "Results may be incomplete, and the partial index was not saved.".format(
                        indexed_count, failures
                    ),
                    file=sys.stderr,
                )
            else:
                print(
                    "Full-text index saved for {} pages.".format(indexed_count),
                    file=sys.stderr,
                )
        else:
            matches = find_documents(entries, args.find)
        if not matches:
            print("No topics found for '{}'.".format(args.find), file=sys.stderr)
            raise SystemExit(1)
        print_document_list(matches, args.number)
        return

    if args.list is not None:
        matches = find_documents(entries, args.list) if args.list else entries
        if not matches:
            print("No topics found for '{}'.".format(args.list), file=sys.stderr)
            raise SystemExit(1)
        print_document_list(matches, args.number)
        return

    if not args.topic:
        if sys.stdin.isatty() and sys.stdout.isatty():
            run_keyboard_browser(all_entries, args.category, args.area or "documentation")
        else:
            parser.print_help()
        return

    content_filter_requested = any(
        (args.sections, args.section, args.raw_yaml, args.yaml, args.commands)
    )
    if not content_filter_requested and sys.stdin.isatty() and sys.stdout.isatty():
        initial_document = resolve_document(entries, args.topic)
        if initial_document is not None:
            run_keyboard_browser(
                all_entries,
                args.category,
                args.area or "documentation",
                args.under,
                initial_document,
            )
            return

    read_document(entries, args.topic, args)


if __name__ == "__main__":
    main()
