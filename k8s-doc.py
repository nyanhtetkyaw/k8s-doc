#!/usr/bin/env python3
"""Terminal browser for Kubernetes documentation.

Author: nyanhtetkyaw
Repository: https://github.com/nyanhtetkyaw/k8s-doc

Quick start:
    python3 k8s-doc.py --guide
    python3 k8s-doc.py

The --guide option prints the complete usage guide without contacting the
Kubernetes website. Use --help for a concise list of command-line options.
"""

import argparse
import concurrent.futures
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
import tempfile
import textwrap
import threading
import time
import xml.etree.ElementTree as ET
from contextlib import closing
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

# Import configuration manager for keybindings
try:
    from k8s_doc_config import get_keybinding_manager
except ImportError:
    # Fallback if config module not available
    def get_keybinding_manager():
        class FallbackKeybindingManager:
            def __init__(self):
                self.mode = 'normal'
            def is_action_key(self, key, action):
                # Fallback to default bindings
                if action == 'up':
                    return key in (curses.KEY_UP, 'j')
                elif action == 'down':
                    return key in (curses.KEY_DOWN, 'k')
                return False
        return FallbackKeybindingManager()

BASE_URL = "https://kubernetes.io"
SITEMAP_URL = BASE_URL + "/sitemap.xml"
AUTHOR = "nyanhtetkyaw"
VERSION = "2.0.1"
REPOSITORY_URL = "https://github.com/nyanhtetkyaw/k8s-doc"
USER_AGENT = f"k8s-doc/{VERSION}"
CACHE_DIR = os.path.join(os.path.expanduser("~"), ".cache", "k8s-doc")
CACHE_FILE = os.path.join(CACHE_DIR, "sitemap.json")
DEFAULT_CACHE_SECONDS = 24 * 60 * 60
CACHE_SECONDS = DEFAULT_CACHE_SECONDS
PAGE_CACHE_DIR = os.path.join(CACHE_DIR, "pages")
DEFAULT_PAGE_CACHE_TTL = 7 * 24 * 60 * 60
PAGE_CACHE_TTL = DEFAULT_PAGE_CACHE_TTL
PAGE_CACHE_MAX_BYTES = 64 * 1024 * 1024
DEFAULT_CONTENT_INDEX_TTL = 7 * 24 * 60 * 60
CONTENT_INDEX_TTL = DEFAULT_CONTENT_INDEX_TTL
EXAMPLE_FETCH_WORKERS = 8
PAGE_CACHE_LOCK = threading.RLock()
PAGE_CACHE_BYPASS = False
PAGE_CACHE_REFRESH = False
OFFLINE = False
NO_COLOR = False
STATE_FILE = os.path.join(os.path.expanduser("~"), ".local", "share", "k8s-doc", "state.json")

# ============================================================================
# PERFORMANCE OPTIMIZATIONS v2.0.4
# ============================================================================
# Pre-compiled regex patterns for search operations (cached for reuse)
_TERM_EXTRACT_PATTERN = re.compile(r"[\w-]+")
"""Global caches with size limits to prevent memory exhaustion"""
from functools import lru_cache

@lru_cache(maxsize=128)
def get_compiled_regex(pattern, flags=0):
    """Get cached compiled regex or compile and cache it.
    
    Uses LRU cache with max 128 patterns to prevent unbounded memory growth.
    """
    return re.compile(pattern, flags)

@lru_cache(maxsize=256)
def get_casefold(text):
    """Get cached case-folded version of text.
    
    Uses LRU cache with max 256 strings to prevent unbounded memory growth.
    """
    return text.casefold() if text else ""

# ============================================================================

USER_GUIDE = r"""k8s-doc user guide
==================

GET STARTED
-----------
k8s-doc searches and reads Kubernetes documentation. An internet connection
is needed for the initial sitemap and uncached pages. Initialization is
optional; the sitemap and visited pages are cached automatically.

The examples use the installed command k8s-doc. If it is not installed, replace
k8s-doc with python3 k8s-doc.py while in the script's directory.

  k8s-doc                         # Open the browser in a terminal
  k8s-doc --find pod              # Find pages by title or path
  k8s-doc --yaml deployment       # Find YAML examples
  k8s-doc --commands kubeadm      # Find command and script examples
  k8s-doc --help                  # List all command-line options

FIND DOCUMENTATION
------------------
  k8s-doc -f pod                    # Search page titles and paths
  k8s-doc -f "pod scheduling" --full-text  # Search page content
  k8s-doc -l                        # List documentation pages
  k8s-doc -l networking             # List pages matching a keyword
  k8s-doc deployment                # Open an unambiguous topic
  k8s-doc /docs/concepts/workloads/pods/   # Open an exact path

In a terminal, page lists and searches open a selectable browser. When piped
or redirected, results are printed as text. If a topic is ambiguous, use -f
to find its exact path. Full-text searches build a scope-specific index; the
first search can take time and later searches can reuse it.
Up to eight pages are fetched concurrently. Narrow the scope to reduce the
initial work; -n limits displayed results, not pages indexed.

NARROW A SEARCH
---------------
  k8s-doc --services -l -n 10      # First 10 service-related pages
  k8s-doc --networking -l -n 0     # All networking pages
  k8s-doc --plugins -l             # Browse plugin-related pages
  k8s-doc --modules -l             # Browse component-related pages
  k8s-doc --area tasks -f deployment
  k8s-doc --under /docs/tasks/administer-cluster/ -l
  k8s-doc --category networking -f policy

Areas: documentation, concepts, tasks, tutorials, reference.
Categories: addons, commands, components, modules, networking, plugins,
scheduling, security, services, settings, storage, tools. Use --category NAME
or the named shortcut shown in --help. --modules is an alias for components;
use --category commands for that category (--commands searches examples).

Use -n COUNT to limit results; -n 0 shows all. The default is 100 for page
lists and --search, but all results for -y or -c keyword searches.

FIND YAML, COMMANDS, AND SCRIPTS
--------------------------------
  k8s-doc -y cni                   # Search YAML examples by keyword
  k8s-doc -c kubeadm               # Search commands and scripts
  k8s-doc --search kubeadm -type commands
  k8s-doc --modules --search kubelet -type commands
  k8s-doc --search deploy -type scripts
  k8s-doc --search "kind Pod" -type yaml -n 0
  k8s-doc -y /docs/concepts/workloads/controllers/deployment/  # YAML from one page
  k8s-doc --raw-yaml deployment    # Browse YAML examples in a terminal

Example types are all, commands, yaml, scripts, and other. Search can be
limited with --area, --category, or --under. The first example search indexes
its scope and can take time. Failed pages produce an incomplete-results
warning. Descriptions and example types are inferred from page content;
page-level matches can be indirectly related.
The older --search-examples and --example-type names still work.
Recognized YAML, command, and script blocks are colored in terminal result
and detail views, including sections. Script highlighting is heuristic;
mixed shell/YAML blocks can match multiple types. Long lines wrap visually.
Use --no-color to disable terminal colors.
Kubeadm phase lists are labeled as references, not complete commands.
The / in a source phase list marks a subphase; the display shows its parent.

  k8s-doc -y deployment > examples.txt
  k8s-doc --search kubectl | pbcopy  # macOS

Redirected or piped output is non-interactive. Shell redirection with > can
overwrite an existing file; pbcopy requires macOS. Examples are not applied
to your cluster. Redirected --raw-yaml prints unique YAML blocks from one
page, separated by ---. Recognized YAML heredocs are included without executing
commands or expanding variables. Unseparable mixed blocks are skipped with a
warning; no matches are reported on stderr.

KEYBOARD: DOCUMENT LIST AND PAGE
--------------------------------
  Up / j, Down / k   Move up / down or scroll
  Enter              Open the selected item
  /                  Search or filter, depending on the screen
  ?                  Show the keyboard guide
  q / Esc            Go back; q on the main list exits
  m                  Return to the main document list
  Q                  Quit immediately

On the document list: Left/Right or 1-5 change area; c chooses a category;
o opens more actions. On a page: s lists headings, l lists internal links,
e chooses example types, and y/x/z open YAML/commands/scripts. Page text
search uses n / N for next / previous match. While reading a page or section,
g jumps to the beginning and G jumps to the end.

KEYBOARD: KEYWORD EXAMPLE RESULTS
---------------------------------
For -y KEYWORDS and -c KEYWORDS in a terminal:
  e                  List the current examples with descriptions
  a / x / y / z      Show all / commands and scripts / YAML / scripts
  u                  Toggle examples with documented usage or options
  d                  Toggle short / full descriptions
  g / G              Jump to the beginning / end of the displayed results
  /, n, p            Find text; move to next / previous match
  ?                  Show result-viewer shortcuts
  q / Esc            Undo the last view change, then leave the viewer
  m                  Main document list
  Q                  Quit immediately

Usage filtering uses information from the source page; it does not mean every
item is a complete executable command.

In any example list, / filters, Enter opens an item, and q returns to the
list. Further q presses undo list filters before leaving the list. The filter
searches full descriptions and contents, even when previews are shortened.
--search opens a list directly in a terminal.

DOCUMENT OPTIONS
----------------
  k8s-doc --section "kubelet proxy"  # Search headings across pages
  k8s-doc --modules --section kubelet -n 0  # Narrow heading search
  k8s-doc --sections pods           # List one page's headings
  k8s-doc --sections "static pod"   # Choose a matching page's headings
  k8s-doc --sections "suitable node" /docs/concepts/workloads/pods/ # Search page sections
  k8s-doc -s "static pod" -type yaml # Headings with YAML in matching pages
  k8s-doc --section scheduling /docs/concepts/workloads/pods/
  k8s-doc --no-color -y deployment  # Disable terminal colors
  k8s-doc --history                 # Reopen recently visited pages

In the interactive --sections list, e opens example types and page totals.
Choose YAML, commands, or scripts and press Enter; / filters the list.
q returns to the previous screen. In headings, / filters, t cycles types
including other, and ? shows shortcuts. Types may overlap; flag counts
are unique page references outside examples. With --sections QUERY PATH, the
filter searches headings and their own prose and examples, ignoring case and
line breaks. Enter opens the full section; redirected output lists matching
headings. --section QUERY PATH shows the first matching section's text, with
heading matches preferred. Direct documentation URLs also work.

Without a topic, --section finds headings containing all query words across
the selected pages. The first search can take time; use --area, --category,
or --under to narrow it. It reports failed pages and uses cached pages where
available. In a terminal, Enter opens a section, / filters, and q goes back;
headings are grouped by page, and the full source is shown when opened.
From a selected section, s opens the source page's headings; q returns to the
section and then to the results.
Redirected output is plain text. With a topic, --section shows the first
matching section in that page.

With -s TOPIC -type TYPE, headings are listed from all matching pages only
when their own content contains that example type. Use all, yaml, commands,
scripts, or other; an exact path limits the search to that page.

--history opens a selectable list in a terminal; Enter opens a page and q
returns to the list. Redirected output is plain text. History is stored in
~/.local/share/k8s-doc/state.json. Give a topic to open it in the keyboard
browser when using a terminal.

DOCUMENTATION VERSIONS AND OFFLINE USE
--------------------------------------
  k8s-doc --version                 # Show the k8s-doc application version
  k8s-doc --doc-version 1.34 -f pods  # Search official Kubernetes 1.34 docs
  k8s-doc --download-all            # Download current documentation
  k8s-doc --offline                 # Browse available downloaded pages
  k8s-doc --doc-version 1.34 --download-all
  k8s-doc --doc-version 1.34 --offline

--doc-version selects an available archived version of the official Kubernetes
documentation, not the k8s-doc application version shown by --version.
It requires a Kubernetes version such as 1.34; omit it for current docs.

For offline use, download the documentation first. To transfer it, copy
~/.cache/k8s-doc/offline/ to the same location on the target machine.
Use the same --doc-version when downloading and browsing, including on the
target machine; omit it in both commands for current docs.
Offline mode does not fetch missing pages. The terminal progress bar counts
processed pages, including skipped and failed pages; the final summary shows up
to three failures and their reasons. Available pages can be used
offline after partial failures; results are incomplete. Repeat --download-all
to resume. Offline browsing does not repeat the warning. Failure details are
in the offline download-errors.log.

CACHE AND TROUBLESHOOTING
-------------------------
  k8s-doc --cache-info              # Show cache usage
  k8s-doc --cache-days 365          # Keep normal caches valid for 365 days
  k8s-doc --cache-days default      # Restore the default expiry periods
  k8s-doc init                      # Optionally warm the normal page cache
  k8s-doc --refresh -f pod          # Refresh the sitemap
  k8s-doc --no-page-cache -f pod --full-text
  k8s-doc --clear-cache             # Remove normal cached pages and indexes

--cache-days sets the expiry for the sitemap, page cache, and search indexes.
The default is one day for the sitemap and seven days for pages and indexes.
Page expiry is measured from last use; indexes expire from creation. Expired
data is refreshed when needed, not cleaned on a schedule. The page cache is
limited to 64 MiB, so pages may be evicted sooner. Offline downloads are not
affected. --cache-info shows the current expiry periods.
Initialization displays one progress bar in a terminal; it counts processed
pages, including failures. Failed pages are recorded in
~/.cache/k8s-doc/init-errors.log, and initialization exits with a non-zero
status if any pages fail. It is not a complete offline download. Full-text
and example indexes are separate. --no-page-cache
does not bypass an existing search index. --clear-cache does not remove offline
downloads or history. Use --refresh to rebuild a search index.

If a page cannot be found, try -f with a broader word or browse its category.
If a search is incomplete, check connectivity and retry. Press Ctrl-C to
cancel indexing. For all flags and restrictions, run k8s-doc --help.

Repository: https://github.com/nyanhtetkyaw/k8s-doc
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
    "kube-scheduler|crictl|etcd|etcdctl|etcdutl|helm|kops|kind|minikube|k3d|docker|containerd|"
    "ctr|nerdctl|systemctl|journalctl|iptables|ipvsadm|curl|wget|openssl|cfssl|"
    "ssh|mkdir|rm|cp|mv|cat"
)


class HTMLTextParser(HTMLParser):
    """Convert the main HTML document into readable terminal text."""

    IGNORED = {"script", "style", "nav", "header", "footer", "aside", "form", "svg"}
    IGNORED_IDS = {"pre-footer"}
    IGNORED_CLASSES = {"feedback--prompt", "feedback--response", "td-page-meta__lastmod"}

    def __init__(self, show_link_targets=False, preserve_pre=False):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignored_root = None
        self.show_link_targets = show_link_targets
        self.active_link = None
        self.pre_depth = 0
        self.preserve_pre = preserve_pre
        self.pre_start = None
        self.pre_class = ""
        self.pre_ranges = []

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
                if self.preserve_pre and self.pre_start is None:
                    self.pre_start = len(self.parts)
                    self.pre_class = attrs.get("class", "")
            elif self.pre_start is not None:
                self.pre_class += " " + attrs.get("class", "")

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
                if self.pre_start is not None:
                    self.pre_ranges.append((self.pre_start, len(self.parts), self.pre_class))
                    self.pre_start = None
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
        if self.preserve_pre and self.pre_ranges:
            parts = []
            offset = 0
            for start, end, _ in self.pre_ranges:
                parts.append(self.normalize_text("".join(self.parts[offset:start])))
                parts.append(html.unescape("".join(self.parts[start:end])))
                offset = end
            parts.append(self.normalize_text("".join(self.parts[offset:])))
            return "".join(parts).strip()
        return self.normalize_text("".join(self.parts)).strip()

    def get_text_with_code_spans(self):
        pieces, spans = [], []
        offset = position = 0
        for start, end, class_name in self.pre_ranges:
            plain = strip_ansi(self.normalize_text("".join(self.parts[offset:start])))
            code = strip_ansi(html.unescape("".join(self.parts[start:end])))
            pieces.extend((plain, code))
            position += len(plain)
            if code.strip():
                example = classify_example(code.strip(), class_name)
                kind = "scripts" if example["kind"] == "commands" and example["is_script"] else example["kind"]
                spans.extend((position + start, position + end, code_kind)
                             for start, end, code_kind in example_code_spans(code, kind))
            position += len(code)
            offset = end
        pieces.append(strip_ansi(self.normalize_text("".join(self.parts[offset:]))))
        text = "".join(pieces)
        leading = len(text) - len(text.lstrip())
        text = text.strip()
        return text, [
            (max(0, start - leading), min(len(text), end - leading), kind)
            for start, end, kind in spans if end > leading and start - leading < len(text)
        ]

    @staticmethod
    def normalize_text(text):
        text = html.unescape(text)
        text = re.sub(r"[\t\f\v ]+", " ", text)
        text = re.sub(r" *\n *", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text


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
                and parsed.netloc in {base.netloc, "kubernetes.io"}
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


def write_cached_page(path, content, strict=False):
    """Write a cached page to disk.
    
    Args:
        path: Path where to cache the page
        content: HTML content to cache
    """
    with PAGE_CACHE_LOCK:
        os.makedirs(PAGE_CACHE_DIR, exist_ok=True)
        temp_path = "{}.{}.tmp".format(path, os.getpid())
        try:
            with gzip.open(temp_path, "wt", encoding="utf-8") as handle:
                handle.write(content)
            if os.path.getsize(temp_path) > PAGE_CACHE_MAX_BYTES:
                os.remove(temp_path)
                if strict:
                    raise ValueError("page exceeds the page cache size limit")
                return
            os.replace(temp_path, path)
            prune_page_cache()
        except OSError:
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except OSError:
                pass
            if strict:
                raise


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
            if name.startswith(("content-index-", "examples-index-")) and name.endswith(".json.gz") and os.path.isfile(path):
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
            if (
                (name.startswith(("content-index-", "examples-index-")) and name.endswith(".json.gz")
                 or name.startswith("sitemap-v1-") and name.endswith(".json"))
                and os.path.isfile(path)
            ):
                os.remove(path)


def content_index_path(entries):
    scope = "\n".join(entry["url"] for entry in entries)
    if OFFLINE:
        scope += "\noffline:" + str(os.path.getmtime(os.path.join(offline_directory(), "sitemap.json")))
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


def fetch_pages_concurrently(entries, progress=None):
    if not entries:
        return
    if progress:
        progress(1, len(entries), entries[0])
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=min(EXAMPLE_FETCH_WORKERS, len(entries)))
    pending = iter(enumerate(entries))
    active = {}
    completed = 0

    def submit_next():
        item = next(pending, None)
        if item is not None:
            index, entry = item
            active[executor.submit(fetch, entry["url"])] = (index, entry)

    try:
        for _ in range(min(EXAMPLE_FETCH_WORKERS, len(entries))):
            submit_next()
        while active:
            if progress:
                progress(completed + 1, len(entries), next(iter(active.values()))[1])
            done, _ = concurrent.futures.wait(
                active, timeout=0.1, return_when=concurrent.futures.FIRST_COMPLETED,
            )
            for future in done:
                index, entry = active.pop(future)
                completed += 1
                try:
                    page = future.result()
                except (HTTPError, URLError, TimeoutError) as exc:
                    page, error = None, exc
                else:
                    error = None
                submit_next()
                yield index, entry, page, error
    finally:
        for future in active:
            future.cancel()
        executor.shutdown(wait=True)


def build_content_index(entries, refresh=False, progress=None):
    index_path = content_index_path(entries)
    if not refresh:
        cached_index = load_content_index(index_path)
        if cached_index is not None:
            return cached_index, True, 0

    indexed_documents = []
    failures = 0
    with closing(fetch_pages_concurrently(entries, progress)) as pages:
        for index, entry, page, error in pages:
            if error is not None:
                failures += 1
                continue
            indexed_documents.append((index, {
                "path": entry["path"],
                "url": entry["url"],
                "title": entry["title"],
                "text": extract_article(page),
            }))
    documents = [document for _, document in sorted(indexed_documents)]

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
    # OPTIMIZATION: Use pre-compiled pattern for term extraction
    terms = _TERM_EXTRACT_PATTERN.findall(query.casefold())
    if not terms:
        return [], 0, 0, False

    documents, reused_index, failures = build_content_index(entries, refresh, progress)
    
    # OPTIMIZATION: Pre-compile phrase pattern once
    phrase = get_compiled_regex(r"[\s_-]+".join(re.escape(term) for term in terms))
    results = []
    
    # OPTIMIZATION: Create compiled regex patterns for all terms at once
    term_patterns = {term: re.compile(re.escape(term), re.IGNORECASE) for term in terms}
    
    for document in documents:
        title_path = "{} {}".format(document["title"], document["path"]).casefold()
        text = document["text"]
        normalized_text = text.casefold()
        haystack = "{} {}".format(title_path, normalized_text)
        
        # OPTIMIZATION: Early termination if not all terms match
        if not all(term in haystack for term in terms):
            continue

        # OPTIMIZATION: Use cached patterns and count more efficiently
        score = 0
        for term in terms:
            title_count = title_path.count(term)
            text_count = min(normalized_text.count(term), 20)
            score += title_count * 10 + text_count

        if phrase.search(title_path):
            score += 100
        elif phrase.search(normalized_text):
            score += 50

        # OPTIMIZATION: Find first position more efficiently
        first_position = 0
        for term in terms:
            match = term_patterns[term].search(text)
            if match:
                first_position = match.start()
                break
        
        # Generate snippet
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


def content_search_pages(documents, query):
    # OPTIMIZATION: Use pre-compiled pattern for term extraction
    terms = _TERM_EXTRACT_PATTERN.findall(query.casefold())
    if not terms:
        return []
    
    # OPTIMIZATION: Pre-compile both phrase and keyword patterns
    phrase = get_compiled_regex(r"[\s_-]+".join(re.escape(term) for term in terms), re.IGNORECASE)
    keywords = get_compiled_regex("|".join(
        re.escape(term) for term in sorted(set(terms), key=len, reverse=True)
    ), re.IGNORECASE)
    
    results = []
    for document in documents:
        text = document.get("text", "")
        # OPTIMIZATION: Try phrase search first, only search again if needed
        first = phrase.search(text)
        pattern = phrase if first else keywords
        if first is None:
            first = pattern.search(text)
        
        item = {"title": document["title"], "path": document["path"], "url": document["url"]}
        if first:
            start = max(0, first.start() - 30)
            end = min(len(text), first.end() + 100)
            snippet = " ".join(text[start:end].split())
            if start:
                snippet = "..." + snippet
            if end < len(text):
                snippet += "..."
            # OPTIMIZATION: Use iterator instead of creating full list for count
            item.update({
                "match_snippet": snippet,
                "match_term": first.group(),
                "match_count": sum(1 for _ in pattern.finditer(text)),
                "match_kind": "phrase" if pattern is phrase and len(terms) > 1 else "keyword",
            })
        else:
            item["match_snippet"] = "Match in title or path"
        results.append(item)
    return results


def fetch(url, use_cache=True, refresh=False):
    if OFFLINE:
        path = offline_page_path(url)
        content = read_cached_page(path, allow_stale=True)
        if content is None:
            raise URLError("Page not available in the offline download: {}".format(url))
        return content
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
        raise


def report_terminal_progress(label, number, total):
    percent = number * 100 // total
    filled = percent * 20 // 100
    sys.stderr.write("\r{} [{}{}] {:3d}% ({}/{})".format(
        label, "#" * filled, "-" * (20 - filled), percent, number, total,
    ))
    sys.stderr.flush()


def initialize_page_cache(entries, refresh=False, workers=4, progress=None):
    if not entries:
        raise ValueError("the documentation sitemap contains no pages")

    def cache_entry(entry):
        url = entry["url"]
        if not is_documentation_page(url):
            raise ValueError("not a documentation page")
        path = page_cache_path(url)
        if not refresh and read_cached_page(path) is not None:
            return False
        page = fetch(url, use_cache=False)
        with PAGE_CACHE_LOCK:
            write_cached_page(path, page, strict=True)
            if read_cached_page(path) is None:
                raise OSError("page could not be retained in the page cache")
        return True

    fetched = skipped = 0
    failures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(cache_entry, entry): entry for entry in entries}
        for number, future in enumerate(concurrent.futures.as_completed(futures), 1):
            entry = futures[future]
            try:
                if future.result():
                    fetched += 1
                else:
                    skipped += 1
            except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
                failures.append((entry["url"], str(exc)))
            if progress:
                progress(number, len(entries), entry)
    return fetched, skipped, failures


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
    if OFFLINE:
        path = os.path.join(offline_directory(), "sitemap.json")
        try:
            with open(path, "r", encoding="utf-8") as handle:
                manifest = json.load(handle)
            if isinstance(manifest, dict):
                entries = manifest.get("entries")
                total = manifest.get("total_pages")
                failures = manifest.get("download_failures")
                if (not isinstance(entries, list) or not entries
                        or type(total) is not int or total < len(entries)
                        or type(failures) is not int or not 0 <= failures <= total):
                    raise ValueError("offline sitemap is empty or invalid")
            else:
                entries = manifest
            if not isinstance(entries, list) or not entries:
                raise ValueError("offline sitemap is empty or invalid")
            return entries
        except FileNotFoundError as exc:
            host = urlparse(BASE_URL).netloc
            match = re.fullmatch(r"v(\d+)-(\d+)\.docs\.kubernetes\.io", host)
            version = " --doc-version {}.{}".format(*match.groups()) if match else ""
            raise URLError(
                "Offline documentation is not available for {}. "
                "Run 'k8s-doc{} --download-all' while online, then retry with --offline. "
                "If a download failed, repeat it to resume.".format(host, version)
            ) from exc
        except (OSError, ValueError) as exc:
            raise URLError("Offline documentation is not available: {}".format(exc)) from exc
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
                root = ET.fromstring(fetch(BASE_URL + url_path(loc)))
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


def offline_directory():
    return os.path.join(CACHE_DIR, "offline", urlparse(BASE_URL).netloc)


def offline_page_path(url):
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return os.path.join(offline_directory(), "pages", digest + ".html.gz")


def write_json_atomic(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp_path = "{}.{}.tmp".format(path, os.getpid())
    try:
        with open(temp_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


def cache_settings_path():
    return os.path.join(os.path.dirname(STATE_FILE), "cache-settings.json")


def load_cache_days():
    try:
        with open(cache_settings_path(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return None
    if not isinstance(data, dict) or "days" not in data:
        raise ValueError("invalid cache settings")
    days = data["days"]
    if days is not None and (type(days) is not int or not 1 <= days <= sys.maxsize // 86400):
        raise ValueError("cache days must be a positive whole number")
    return days


def cache_days_argument(value):
    if value == "default":
        return value
    try:
        days = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("use a positive whole number of days or 'default'") from exc
    if not 1 <= days <= sys.maxsize // 86400:
        raise argparse.ArgumentTypeError("use a positive whole number of days or 'default'")
    return days


def download_offline_docs(entries, refresh=False, progress=None):
    if not entries:
        raise ValueError("the documentation sitemap contains no pages")
    failures = []
    available = []
    for number, entry in enumerate(entries, 1):
        path = offline_page_path(entry["url"])
        cached = read_cached_page(path, allow_stale=True)
        if refresh or cached is None:
            try:
                page = fetch(entry["url"], use_cache=False)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                temp_path = "{}.{}.tmp".format(path, os.getpid())
                try:
                    with gzip.open(temp_path, "wt", encoding="utf-8") as handle:
                        handle.write(page)
                    os.replace(temp_path, path)
                    cached = page
                finally:
                    if os.path.exists(temp_path):
                        os.remove(temp_path)
            except (HTTPError, URLError, TimeoutError, OSError) as exc:
                failures.append((entry["url"], str(exc)))
        if cached is not None:
            available.append(entry)
        if progress:
            progress(number, len(entries), entry)
    manifest_path = os.path.join(offline_directory(), "sitemap.json")
    if available:
        write_json_atomic(manifest_path, {
            "entries": available,
            "total_pages": len(entries),
            "download_failures": len(failures),
        })
    elif os.path.exists(manifest_path):
        os.remove(manifest_path)
    return failures, len(available)


def documentation_version(version):
    match = re.fullmatch(r"v?(1)\.(\d+)(?:\.\d+)?(?:[-+][0-9A-Za-z.+-]+)?", version)
    if not match:
        raise ValueError("expected a Kubernetes version such as 1.34 or v1.34.2")
    return "v{}-{}".format(match.group(1), int(match.group(2)))


def load_saved_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as handle:
            state = json.load(handle)
    except FileNotFoundError:
        return {"history": []}
    except json.JSONDecodeError as exc:
        raise ValueError("invalid history file: {}".format(exc)) from exc
    
    if not isinstance(state, dict) or (
        not isinstance(state.get("history"), list)
        or any(not isinstance(item, dict) or not all(
            isinstance(item.get(field), str) for field in ("url", "path", "title")
        ) for item in state["history"])
    ):
        raise ValueError("invalid history file")
    return state


def save_visit(document):
    state = load_saved_state()
    record = {key: document[key] for key in ("url", "path", "title")}
    state["history"] = [record] + [
        item for item in state["history"] if item["url"] != document["url"]
    ][:99]
    write_json_atomic(STATE_FILE, state)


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


def strip_tags(fragment, preserve_pre=False):
    parser = HTMLTextParser(preserve_pre=preserve_pre)
    parser.feed(fragment)
    text = parser.get_text()
    # Strip any ANSI codes that might be in the HTML content
    return strip_ansi(text)


def extract_article(page):
    parser = HTMLTextParser(show_link_targets=True)
    parser.feed(article_fragment(page))
    text = parser.get_text()
    # Strip any ANSI codes that might be in the HTML content
    return strip_ansi(text)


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
        heading = strip_ansi(heading)
        if heading:
            sections.append((int(level), heading))
    return sections


def normalized_section_text(text):
    return " ".join(text.casefold().split())


def extract_section(page, query):
    pattern = re.compile(r"<h([1-6])\b[^>]*>(.*?)</h\1>", re.I | re.S)
    fragment = article_fragment(page)
    matches = list(pattern.finditer(fragment))
    needle = normalized_section_text(query)
    for search_heading in (True, False):
        for index, match in enumerate(matches):
            level_match, heading_html = match.groups()
            heading = re.sub(r"<[^>]+>", "", heading_html)
            heading = html.unescape(" ".join(heading.split()))
            heading = strip_ansi(heading)
            next_heading = matches[index + 1].start() if index + 1 < len(matches) else len(fragment)
            target = heading if search_heading else strip_tags(fragment[match.end():next_heading], preserve_pre=True)
            if needle not in normalized_section_text(target):
                continue
            end = len(fragment)
            level = int(level_match)
            for next_match in matches[index + 1:]:
                if int(next_match.group(1)) <= level:
                    end = next_match.start()
                    break
            body_text = strip_tags(fragment[match.end():end], preserve_pre=True)
            body_text = strip_ansi(body_text)
            return "{} {}\n{}".format("#" * int(level_match), heading, body_text)
    return None


def extract_heading_entries(page, kind=None, preserve_code=False, include_spans=False, include_search_text=False):
    fragment = article_fragment(page)
    pattern = re.compile(r"<h([1-6])\b[^>]*>(.*?)</h\1>", re.I | re.S)
    matches = list(pattern.finditer(fragment))
    if kind is not None:
        matches = [
            match for match in matches
            if html.unescape(" ".join(re.sub(r"<[^>]+>", "", match.group(2)).split()))
            .casefold().strip(": ") not in {"note", "caution", "warning", "feedback"}
        ]
    entries = []
    # Headings to skip (non-content sections)
    skip_headings = {'feedback', 'was this page helpful', 'help us improve this document'}
    for index, match in enumerate(matches):
        level = int(match.group(1))
        heading = html.unescape(" ".join(re.sub(r"<[^>]+>", "", match.group(2)).split()))
        if not heading:
            continue
        # Skip non-content headings
        if heading.lower() in skip_headings:
            continue
        next_heading = matches[index + 1].start() if index + 1 < len(matches) else len(fragment)
        end = next(
            (following.start() for following in matches[index + 1:]
             if int(following.group(1)) <= level),
            len(fragment),
        )
        parser = CodeBlockParser()
        parser.feed(fragment[match.end():next_heading])
        blocks = [
            dict(classify_example(block, class_name), content=block)
            for block, class_name, is_pre, _ in parser.blocks if is_pre and block.strip()
        ]
        if kind is not None and not any(
            matches_example_type(block, kind) for block in blocks
        ):
            continue
        prefix = "{} {}\n".format("#" * level, heading)
        if preserve_code:
            body_parser = HTMLTextParser(preserve_pre=True)
            body_parser.feed(fragment[match.end():end])
            body, spans = body_parser.get_text_with_code_spans()
            spans = [(start + len(prefix), stop + len(prefix), code_kind)
                     for start, stop, code_kind in spans]
        else:
            body = strip_tags(fragment[match.end():end], preserve_pre=kind is not None)
            spans = []
        entry = (level, heading, blocks, prefix + body)
        if include_spans:
            entry += (spans,)
        if include_search_text:
            own_text = strip_tags(fragment[match.end():next_heading], preserve_pre=True)
            entry += (normalized_section_text(own_text),)
        entries.append(entry)
    return entries


def search_headings(entries, query, kind=None, preserve_code=False):
    terms = query.casefold().split()

    def search_page(entry):
        try:
            page = fetch(entry["url"])
        except (HTTPError, URLError, TimeoutError) as exc:
            return [], (entry["url"], str(exc))
        matching = []
        if not any(all(term in heading.casefold() for term in terms)
                   for _, heading in extract_sections(page)):
            return matching, None
        for level, heading, _, content, code_spans in extract_heading_entries(
            page, kind, preserve_code=preserve_code or kind is not None, include_spans=True,
        ):
            if all(term in heading.casefold() for term in terms):
                matching.append(dict(entry, heading=heading, level=level, content=content,
                                     code_spans=code_spans))
        return matching, None

    matches, failures = [], []
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=EXAMPLE_FETCH_WORKERS)
    futures = [executor.submit(search_page, entry) for entry in entries]
    try:
        for future in futures:
            page_matches, failure = future.result()
            matches.extend(page_matches)
            if failure:
                failures.append(failure)
    finally:
        for future in futures:
            future.cancel()
        executor.shutdown(wait=True)
    return matches, failures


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
            if not matches_example_type(classify_example(block, class_name), "yaml"):
                continue
        key = normalize_code(block)
        if key not in seen:
            seen.add(key)
            description = code_description(context)
            blocks.append(format_example(description, "YAML", block) if kind == "yaml" else block)
    return blocks


def extract_raw_yaml(page):
    parser = CodeBlockParser()
    parser.feed(page)
    manifests = []
    seen = set()
    skipped = 0
    pattern = re.compile(
        r"""(?m)^[^\n]*<<(?P<strip>-?)[ \t]*['"]?(?P<delimiter>[A-Za-z_]\w*)['"]?[^\n]*\n"""
    )
    for block, class_name, is_pre, _ in parser.blocks:
        if not is_pre:
            continue
        classified = classify_example(block, class_name)
        if not matches_example_type(classified, "yaml"):
            continue
        first = next((line.strip() for line in block.splitlines()
                      if line.strip() and not line.lstrip().startswith("#") and line.strip() != "---"), "")
        tagged_yaml = re.search(r"(?:language-|lang-)?ya?ml", class_name, re.I)
        starts_with_command = re.match(
            r"^(?:[$#]\s*)?(?:sudo\s+)?(?:" + COMMAND_NAMES + r"|echo|sleep|printf|grep|sed|awk)\s+",
            first, re.I,
        )
        if classified["kind"] == "yaml" and (tagged_yaml or not starts_with_command):
            candidates = [block]
        else:
            candidates = []
            for match in pattern.finditer(block):
                end = re.search(r"(?m)^[ \t]*" + re.escape(match.group("delimiter")) + r"[ \t]*$",
                                block[match.end():])
                if end:
                    content = block[match.end():match.end() + end.start()]
                    if match.group("strip"):
                        content = "\n".join(line.lstrip("\t") for line in content.splitlines())
                    if classify_example(content, "")["kind"] == "yaml":
                        candidates.append(content)
            if not candidates:
                skipped += 1
        for candidate in candidates:
            manifest = candidate.strip()
            if manifest and manifest not in seen:
                manifests.append(manifest)
                seen.add(manifest)
    return manifests, skipped


class CodeBlockParser(HTMLParser):
    """Collect code examples once, including nested pre/code markup."""

    def __init__(self, heading=""):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.current = None
        self.tag_stack = []
        self.context_tag = None
        self.context_parts = []
        self.context_history = []
        self.headings = [(0, heading)] if heading else []
        self.output_spans = []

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
                "heading": self.headings[-1][1] if self.headings else "",
                "has_output": False,
                "has_non_output": False,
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
            self.current["class"] += " " + attrs.get("class", "")
            self.tag_stack.append(tag)
        elif self.current is not None and tag == "span":
            self.output_spans.append(
                "go" in attrs.get("class", "").split()
                or bool(self.output_spans and self.output_spans[-1])
            )
        elif self.current is not None and tag == "br":
            self.current["parts"].append("\n")
        elif self.current is None and self.context_tag is None and tag in {
            "h1", "h2", "h3", "h4", "h5", "h6", "p", "li"
        }:
            self.context_tag = tag
            self.context_parts = []

    def handle_endtag(self, tag):
        if self.current is not None and tag == "span" and self.output_spans:
            self.output_spans.pop()
        if self.current is not None and tag in {"pre", "code"}:
            if tag in self.tag_stack:
                self.tag_stack.remove(tag)
                self.current["depth"] -= 1
            if self.current["depth"] <= 0:
                text = html.unescape("".join(self.current["parts"])).strip()
                context = " ".join(" ".join(self.current["context"].split()).split())
                if self.current["is_pre"]:
                    output_context = (
                        re.match(r"^(?:where\s+|and\s+)?(?:the\s+)?output\b", context, re.I)
                        and not re.search(r"\b(?:run|running|execute|use)\b", context, re.I)
                        and not next(iter_commands(text, allow_yaml=True, include_shell=True), None)
                        and not shell_heredoc(text)
                    )
                    if ((self.current["has_output"] and not self.current["has_non_output"])
                            or output_context):
                        self.current["class"] += " k8s-doc-output-only"
                    context = example_description(
                        text, self.current["class"], context, self.current["heading"]
                    )
                    self.context_history.clear()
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
                self.output_spans = []
            return

        if self.context_tag == tag:
            context = html.unescape(" ".join("".join(self.context_parts).split()))
            if context:
                if re.fullmatch(r"h[1-6]", tag):
                    if context.casefold().strip(": ") not in {"note", "caution", "warning", "feedback"}:
                        level = int(tag[1])
                        self.headings = [(n, text) for n, text in self.headings if n < level]
                        self.headings.append((level, context))
                    self.context_history.clear()
                else:
                    self.context_history.append((tag, context))
                    self.context_history = self.context_history[-4:]
            self.context_tag = None
            self.context_parts = []

    def handle_data(self, data):
        if self.current is not None:
            self.current["parts"].append(data)
            if data.strip() and self.current["is_pre"]:
                if self.output_spans and self.output_spans[-1]:
                    self.current["has_output"] = True
                else:
                    self.current["has_non_output"] = True
        elif self.context_tag:
            self.context_parts.append(data)

    def recent_context(self):
        return self.context_history[-1][1] if self.context_history else ""


def example_description(block, class_name, context, heading):
    """Describe an example using its own content and nearby page text."""
    context = " ".join(context.split()).strip(" \t\r\n:;.")
    is_output = bool(re.match(
        r"^(?:where\s+|and\s+)?(?:the\s+)?output\b", context, re.I
    ))
    generic = is_output or bool(re.fullmatch(
        r"(?:for example[, ]*)?(?:the following|this|an?)\s+"
        r"(?:example|manifest|configuration|command|script)(?:\s+shows?)?",
        context, re.I,
    ))
    example_kind = classify_example(block, class_name)["kind"]
    is_yaml = example_kind == "yaml"
    if is_yaml:
        kind = re.search(r"""(?m)^kind:[ \t]*(['"]?)([A-Za-z][\w.-]*)\1[ \t]*(?:#.*)?$""", block)
        metadata = re.search(r"(?m)^metadata:\s*(?:#.*)?\n((?:[ \t]+.*\n?)*)", block)
        name = None
        if metadata:
            metadata_text = metadata.group(1)
            indentation = re.search(r"(?m)^([ \t]+)(?=[^ \t#\r\n])", metadata_text)
            if indentation:
                name = re.search(
                    r"(?m)^{}name:[ \t]*([^\s#]+)".format(re.escape(indentation.group(1))),
                    metadata_text,
                )
        identity = "YAML output" if is_output else "YAML"
        if kind:
            identity += ": " + kind.group(2)
            if name:
                identity += "/" + name.group(1).strip("'\"")
        else:
            first = next((line.strip() for line in block.splitlines()
                          if line.strip() and not line.lstrip().startswith("#")
                          and line.strip() != "---"), "")
            if first:
                identity += ": " + first[:80]
    else:
        first = next((line.strip() for line in block.splitlines()
                      if line.strip() and not line.lstrip().startswith("#")), "")
        if is_output:
            label = "Output"
        elif example_kind == "scripts":
            label = "Script"
        elif re.match(r"^(?:[$#]\s*)?(?:sudo\s+)?(?:" + COMMAND_NAMES + r")\b", first, re.I):
            label = "Command"
        else:
            label = "Example"
        preview = first[:45] + (" [...]" if len(first) > 45 else "")
        identity = label + (": " + preview if preview else "")

    parts = [identity]
    if heading and heading.casefold().strip(": ") not in {"note", "caution", "warning", "feedback"}:
        parts.append(heading)
    if context and not generic and context.casefold() != heading.casefold():
        parts.append(context)
    return " | ".join(parts)


def code_description(context):
    """Extract a concise description from context text."""
    description = " ".join(context.split()).strip(" \t\r\n:;.")
    
    # Skip if description is too short (single word or meaningless)
    words = description.split()
    if len(words) < 2:
        return "No description available."
    
    # Skip common meaningless single words, fragments, or conjunctions
    meaningless = {
        "or", "and", "in", "the", "a", "an", "for", "is", "as", "to", "of", 
        "by", "at", "on", "with", "from", "if", "but", "not", "be", "are", 
        "that", "this", "it", "can", "or", "will", "would", "could", "which",
        "also", "another", "then", "or,", "and,", "then,", ".", ",", ";", ":"
    }
    
    if description.lower() in meaningless:
        return "No description available."
    
    if not description:
        return "No description available."
    
    # Remove generic filler phrases that don't add value
    generic_phrases = [
        r"^\w+\s+example\b",
        r"^the\s+following",
        r"^below is",
        r"^an?\s+example\s+of",
        r"^this\s+example\s+shows",
        r"^the\s+output\s+is",
        r"^as\s+shown\s+in",
        r"^as\s+illustrated",
        r"^based\s+on",
        r"^view\s+the",
        r"^or\b",
        r"^and\b",
    ]
    
    for pattern in generic_phrases:
        if re.match(pattern, description, re.I):
            # Keep but try to find the main point
            words = description.split()
            if len(words) > 15:
                # Truncate verbose examples
                description = " ".join(words[:20]) + "..."
            break
    
    return description


def extract_yaml_keys(yaml_content):
    """Extract top-level and nested keys from YAML content."""
    keys = set()
    for line in yaml_content.split('\n'):
        # Match YAML keys (simple pattern for key: value)
        match = re.match(r'\s*([a-zA-Z][a-zA-Z0-9_-]*)\s*:', line)
        if match:
            key = match.group(1).lower()
            keys.add(key)
    return keys


def description_preview(description):
    """Create a brief description preview by removing filler and truncating."""
    description = " ".join(description.split())
    
    # Patterns to remove completely or trim from start
    patterns_to_remove = (
        r"^(?:please\s+)?note\s+that\s+on\s+\w+,\s+",
        r"^you\s+can\s+(?:acquire|obtain|get|retrieve|access|find)\s+(?:all\s+)?(?:this|these|it)\s+(?:from|via|through)\s+\S+\s+",
        r"^this\s+(?:requires|needs|example shows|example demonstrates)\s+",
        r"^each\s+\w+\s+has\s+access\s+to\s+(?:the\s+)?",
        r"^the\s+following\s+(?:shows|demonstrates|example)\s+",
        r"^below is\s+",
        r"^as\s+shown\s+(?:above|below)\s+",
        r"^an?\s+example\s+of\s+",
        r"^now,\s+",
    )
    
    for pattern in patterns_to_remove:
        description = re.sub(pattern, "", description, flags=re.I)
    
    description = description.lstrip()
    
    # Truncate at reasonable length, always use ... to indicate more content if original is long
    max_len = 120
    if len(description) > max_len:
        # Try to break at sentence boundary
        sentences = re.split(r'(?<=[.!?])\s+', description)
        if sentences:
            truncated = sentences[0]
            if len(truncated) < 60 and len(sentences) > 1:
                truncated = sentences[0] + " " + sentences[1]
            if len(truncated) > max_len:
                truncated = truncated[:max_len].rsplit(" ", 1)[0]
            return truncated + " ..." if truncated else description[:max_len] + " ..."
        return description[:max_len] + " ..."
    
    return description


def format_description(description):
    description = re.sub(r"^\s*(?:Command|YAML):\s*", "", description, count=1, flags=re.I)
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
    # Strip ANSI codes from content before displaying
    content = strip_ansi(content)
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
    command = strip_ansi(command)
    return "DESCRIPTION\n-----------\n{}\n\n  Command:  {}".format(
        format_description(description),
        command,
    )


def command_description(command, context):
    context = " ".join(context.split())
    if context.startswith("Command: "):
        context = context.partition(" | ")[2]
    preview = command[:45] + (" [...]" if len(command) > 45 else "")
    return code_description("Command: {}{}".format(preview, " | " + context if context else ""))


def normalize_code(text):
    return "\n".join(" ".join(line.split()) for line in text.splitlines()).strip()


def iter_commands(block, allow_yaml=False, include_shell=False):
    names = COMMAND_NAMES + ("|echo|sleep|printf|grep|sed|awk" if include_shell else "")
    command_pattern = re.compile(r"^(?:[$#]\s*)?(?:sudo\s+)?(" + names + r")\b", re.I)
    yaml_pattern = re.compile(
        r"(?m)^\s*(?:apiVersion|kind|metadata|spec|data|items|selector|labels|annotations):"
    )
    if not allow_yaml and yaml_pattern.search(block):
        return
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
        if command[match.end():].strip():
            yield re.sub(r"^(?:[$#]\s*)", "", command)

    if pending:
        command = pending.rstrip("\\").rstrip()
        match = command_pattern.match(command)
        if match and command[match.end():].strip():
            yield command


def shell_heredoc(block):
    match = re.search(r"(?m)^\s*(?:[$#]\s*)?[A-Za-z_./][\w./-]*[^\n]*<<-?\s*['\"]?([A-Za-z_]\w*)['\"]?", block)
    return bool(match and re.search(r"(?m)^\s*" + re.escape(match.group(1)) + r"\s*$", block))


def extract_commands(blocks):
    commands = []
    seen = set()
    for block, class_name, is_pre, context in blocks:
        if not is_pre or "k8s-doc-output-only" in class_name.split():
            continue
        classified = classify_example(block, class_name)
        if shell_heredoc(block) and classified["kind"] != "yaml":
            found = [block]
        else:
            found = iter_commands(
                block, include_shell=bool(re.search(r"(?:language-|lang-)(?:bash|sh|shell|console)\b",
                                                    class_name, re.I)),
            )
        for command in found:
            key = " ".join(command.split())
            if key.lower() not in seen:
                seen.add(key.lower())
                description = command_description(command, context)
                commands.append(format_command_example(description, command))
    return commands


def classify_example(block, class_name):
    yaml_pattern = re.compile(r"(?m)^\s*(?:apiVersion|kind|metadata|spec):")
    shell_block = re.search(r"(?:language-|lang-)(?:bash|sh|shell|console)\b", class_name, re.I)
    tagged_yaml = re.search(r"(?:language-|lang-)?ya?ml", class_name, re.I)
    tagged_script = re.search(
        r"(?:language-|lang-)(?:python|py|javascript|js|ruby|perl|powershell|ps1)\b",
        class_name, re.I,
    )
    manifest = yaml_pattern.search(block)
    output_only = "k8s-doc-output-only" in class_name.split()
    first_line = next((line.strip() for line in block.splitlines()
                       if line.strip() and not line.lstrip().startswith("#") and line.strip() != "---"), "")
    heredoc = (not tagged_yaml and (shell_block or not yaml_pattern.match(first_line))
               and shell_heredoc(block))
    shell_loop = (not tagged_yaml and not manifest
                  and re.search(r"(?m)^\s*for\b[^\n]*\b(?:in|do)\b", block)
                  and re.search(r"(?m)^\s*done(?:\s*(?:;|#.*))?\s*$", block))
    has_commands = next(iter_commands(block, allow_yaml=bool(shell_block or heredoc)), None) is not None
    if output_only and not tagged_yaml and not manifest:
        return {"kind": "other", "is_command": False, "is_script": False, "is_yaml": False}
    if tagged_yaml:
        kind = "yaml"
    elif tagged_script:
        kind = "scripts"
    elif manifest and (yaml_pattern.match(first_line) or not (shell_block or heredoc)):
        kind = "yaml"
    elif block.startswith("#!"):
        kind = "scripts"
    elif has_commands:
        kind = "commands"
    elif shell_loop or heredoc:
        kind = "scripts"
    elif shell_block:
        kind = "scripts"
    else:
        kind = "other"
    script_lines = [line for line in block.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    return {
        "kind": kind,
        "is_command": kind == "commands" or (kind == "scripts" and bool(has_commands or shell_block or shell_loop or heredoc)),
        "is_script": kind == "scripts" or (kind != "yaml" and bool(shell_block and len(script_lines) > 1)) or bool(shell_loop or heredoc),
        "is_yaml": kind == "yaml" or bool(manifest and kind != "yaml" and (shell_block or heredoc)),
    }


def matches_example_type(item, kind):
    return (
        kind == "all" or item["kind"] == kind
        or (kind == "yaml" and item.get("is_yaml"))
        or (kind == "scripts" and item.get("is_script"))
        or (kind == "commands" and item.get("is_command"))
        or (kind == "commands_scripts" and (
            item["kind"] in {"commands", "scripts"} or item.get("is_command") or item.get("is_script")
        ))
    )


def example_types(item):
    types = []
    if matches_example_type(item, "commands"):
        types.append("commands")
    if matches_example_type(item, "scripts"):
        types.append("scripts")
    if matches_example_type(item, "yaml"):
        types.append("yaml")
    return types or ["other"]


def extract_page_examples(page, document):
    fragment = article_fragment(page)
    pattern = re.compile(r"<h([1-6])\b[^>]*>(.*?)</h\1>", re.I | re.S)
    headings = list(pattern.finditer(fragment))
    ranges = [("", "", 0, headings[0].start() if headings else len(fragment))]
    heading_stack = []
    for index, match in enumerate(headings):
        heading = html.unescape(" ".join(re.sub(r"<[^>]+>", "", match.group(2)).split()))
        level = int(match.group(1))
        if heading.casefold().strip(": ") not in {"note", "caution", "warning", "feedback"}:
            heading_stack = [(n, text) for n, text in heading_stack if n < level]
            heading_stack.append((level, heading))
        descriptive_heading = heading_stack[-1][1] if heading_stack else ""
        end = headings[index + 1].start() if index + 1 < len(headings) else len(fragment)
        ranges.append((heading, descriptive_heading, match.end(), end))
    examples = []
    for heading, descriptive_heading, start, end in ranges:
        parser = CodeBlockParser(heading=descriptive_heading)
        parser.feed(fragment[start:end])
        for block, class_name, is_pre, context in parser.blocks:
            if not is_pre or not block.strip():
                continue
            examples.append({
                "title": document["title"],
                "path": document["path"],
                "url": document["url"],
                "heading": descriptive_heading or heading,
                **classify_example(block, class_name),
                "content": block,
                "description": code_description(context),
            })
    return examples


def search_examples(entries, query, kind="all", refresh=False, progress=None, include_page_text=False):
    scope = "\n".join(entry["url"] for entry in entries)
    scope_urls = {entry["url"] for entry in entries}
    if OFFLINE:
        manifest = os.path.join(offline_directory(), "sitemap.json")
        scope += "\noffline:" + str(os.path.getmtime(manifest))
    digest = hashlib.sha256(scope.encode("utf-8")).hexdigest()[:16]
    yaml_only = include_page_text and kind == "yaml"
    version = "v12-yaml" if yaml_only else ("v12-text" if include_page_text else "v12")
    path = os.path.join(CACHE_DIR, "examples-index-{}-{}.json.gz".format(version, digest))
    cached = None
    if not refresh:
        try:
            # OPTIMIZATION: Early termination - check file age first
            file_age = time.time() - os.path.getmtime(path)
            if file_age <= CONTENT_INDEX_TTL:
                with gzip.open(path, "rt", encoding="utf-8") as handle:
                    data = json.load(handle)
                
                # OPTIMIZATION: Fail fast on each validation check
                if not (isinstance(data, dict)):
                    raise ValueError("Invalid cache format")
                if not (isinstance(data.get("examples"), list)):
                    raise ValueError("Invalid examples")
                if not (isinstance(data.get("page_options"), dict)):
                    raise ValueError("Invalid page_options")
                if not (isinstance(data.get("page_usage"), dict)):
                    raise ValueError("Invalid page_usage")
                if not (isinstance(data.get("failed_urls"), list)):
                    raise ValueError("Invalid failed_urls")
                # Only check failed URLs if not too many
                failed_urls_data = data["failed_urls"]
                if len(failed_urls_data) > 0:
                    if not all(isinstance(url, str) and url in scope_urls for url in failed_urls_data):
                        raise ValueError("Invalid URL in failed_urls")
                if not (isinstance(data.get("built_at"), (int, float))):
                    raise ValueError("Invalid built_at")
                data_age = time.time() - data["built_at"]
                if not (0 <= data_age <= CONTENT_INDEX_TTL):
                    raise ValueError("Cache too old")
                if include_page_text and not (isinstance(data.get("page_texts"), dict)):
                    raise ValueError("Missing page_texts")
                
                cached = data
        except (OSError, EOFError, json.JSONDecodeError, ValueError):
            # Cache is invalid, ignore and rebuild
            pass
    reused = cached is not None
    examples = cached["examples"] if cached else []
    page_options = cached["page_options"] if cached else {}
    page_usage = cached["page_usage"] if cached else {}
    page_texts = cached.get("page_texts", {}) if cached else {}
    built_at = cached["built_at"] if cached else time.time()
    previous_failures = set(cached["failed_urls"]) if cached else set()
    pending_entries = [entry for entry in entries if cached is None or entry["url"] in previous_failures]
    failed_urls = []
    if pending_entries:
        with closing(fetch_pages_concurrently(pending_entries, progress)) as pages:
            for _, entry, page, error in pages:
                if error is not None:
                    failed_urls.append(entry["url"])
                    continue
                page_examples = extract_page_examples(page, entry)
                if yaml_only:
                    page_examples = [item for item in page_examples if matches_example_type(item, "yaml")]
                examples.extend(page_examples)
                if not yaml_only:
                    page_options[entry["url"]] = extract_command_options(page)
                    page_usage[entry["url"]] = extract_usage_references(page)
                if include_page_text and page_examples:
                    page_texts[entry["url"]] = extract_article(page)

        order = {entry["url"]: index for index, entry in enumerate(entries)}
        examples.sort(key=lambda item: order[item["url"]])
        if len(failed_urls) < len(entries):
            os.makedirs(CACHE_DIR, exist_ok=True)
            temp_path = "{}.{}.tmp".format(path, os.getpid())
            try:
                with gzip.open(temp_path, "wt", encoding="utf-8") as handle:
                    data = {
                        "examples": examples, "page_options": page_options,
                        "page_usage": page_usage, "failed_urls": failed_urls, "built_at": built_at,
                    }
                    if include_page_text:
                        data["page_texts"] = page_texts
                    json.dump(data, handle, ensure_ascii=False)
                os.replace(temp_path, path)
            finally:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
    failures = len(failed_urls)
    terms = query.casefold().split()
    matches = []
    page_fields = {}
    page_references = {}
    page_order = {entry["url"]: index for index, entry in enumerate(entries)}
    compact_query = re.sub(r"[\W_]+", "", query.casefold())

    def matches_query(text, compact_text=None):
        if all(term in text for term in terms):
            return True
        if include_page_text and compact_query:
            compact_text = compact_text if compact_text is not None else re.sub(r"[\W_]+", "", text)
            return compact_query in compact_text
        return False

    for item in examples:
        if not matches_example_type(item, kind):
            continue
        options = page_options.get(item["url"], []) if item["kind"] in {"commands", "scripts"} else []
        usage = page_usage.get(item["url"], []) if item["kind"] in {"commands", "scripts"} else []
        if item["kind"] in {"commands", "scripts"}:
            if item["url"] not in page_references:
                page_references[item["url"]] = "{} {}".format(
                    " ".join("{} {}".format(option, description) for option, description in options),
                    " ".join(usage),
                ).casefold()
            reference_field = page_references[item["url"]]
        else:
            reference_field = ""
        example_field = "{} {} {}".format(item["heading"], item["description"], item["content"]).casefold()
        title_field = "{} {}".format(item["title"], item["path"]).casefold()
        def matches_fields(extra=""):
            return all(term in title_field or term in example_field or term in reference_field or term in extra
                       for term in terms)
        score = 0
        if include_page_text:
            url = item["url"]
            if url not in page_fields:
                page_field = "{} {} {}".format(item["title"], item["path"], page_texts.get(url, "")).casefold()
                page_fields[url] = (page_field, re.sub(r"[\W_]+", "", page_field))
            page_field, compact_page = page_fields[url]
            if matches_query(example_field):
                matched = True
                score = 2
                match_scope = "example"
            elif matches_query(title_field):
                matched = True
                score = 1
                match_scope = "page title or path"
            else:
                matched = (
                    matches_fields(page_field)
                    or matches_query(page_field, compact_page)
                )
                match_scope = "page text"
        else:
            matched = matches_fields()
            if matches_query(example_field):
                score = 2
            elif matches_query(title_field):
                score = 1
        if matched:
            result = dict(item)
            if include_page_text:
                result["match_scope"] = match_scope
            if kind in {"commands", "scripts"}:
                result["kind"] = kind
            if item["kind"] in {"commands", "scripts"}:
                result["options"] = options
                result["usage"] = usage
            matches.append((score, result))
    matches.sort(key=lambda pair: (-pair[0], page_order.get(pair[1]["url"], len(page_order))))
    return [result for _, result in matches], failures, reused


def phase_reference_entries(item):
    description = item.get("description", "").casefold()
    if "phase" not in description and "/docs/reference/setup-tools/kubeadm/" not in item.get("path", ""):
        return None
    entries = []
    parent = None
    has_subphase = False
    for line in item["content"].splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"([ \t]*)(/?[a-zA-Z0-9][\w-]*)[ \t]{2,}(\S.*)", line.expandtabs())
        if not match:
            return None
        indent, name, detail = match.groups()
        if name.startswith("/"):
            if not indent or not parent:
                return None
            name = parent + name
            has_subphase = True
            entries.append((name, detail, True))
        else:
            if indent:
                return None
            parent = name
            entries.append((name, detail, False))
    if not entries or not (has_subphase or ("phase" in description and len(entries) > 1)):
        return None
    return entries


def format_phase_reference(entries):
    label_width = min(36, max(len(name) + (2 if child else 0) for name, _, child in entries))
    output = [
        "PHASE REFERENCE (these names are not complete commands)",
        "A leading / in the source marks a subphase of the preceding phase.",
        "",
    ]
    for name, detail, child in entries:
        label = ("  " if child else "") + name
        prefix = "  " + label.ljust(label_width) + "  "
        output.append(textwrap.fill(
            detail, width=78, initial_indent=prefix,
            subsequent_indent=" " * len(prefix),
            break_long_words=False, break_on_hyphens=False,
        ))
    return "\n".join(output)


def phase_reference_description(description):
    _, separator, context = description.partition(" | ")
    return "Phase reference" + (separator + context if separator else "")


def search_example_prefix(item):
    phases = phase_reference_entries(item)
    prefix = "{} | {} | {}\n{}\n\n".format(
        item["title"], item["heading"] or "(before first heading)",
        "phase reference" if phases else item["kind"],
        item["url"],
    )
    if item.get("description"):
        description = phase_reference_description(item["description"]) if phases else item["description"]
        prefix += "{}\n\n".format(format_description(description))
    return prefix, phases


def format_search_example(item, include_details=True):
    """Format a search result example, optionally including page references."""
    prefix, phases = search_example_prefix(item)
    result = prefix + (format_phase_reference(phases) if phases else item["content"])

    if include_details and item["kind"] in {"commands", "scripts"}:
        result = with_command_details(result, item.get("options", []), item.get("usage", []))
    return result


def example_code_spans(content, kind):
    if kind != "scripts":
        return [(0, len(content), kind)] if content else []
    spans = []
    position = 0
    pattern = re.compile(r"(?m)^[^\n]*<<-?\s*['\"]?([A-Za-z_]\w*)['\"]?[^\n]*\n")
    for opening in pattern.finditer(content):
        if opening.start() < position:
            continue
        closing = re.search(r"(?m)^\s*" + re.escape(opening.group(1)) + r"\s*$",
                            content[opening.end():])
        if not closing:
            continue
        body_end = opening.end() + closing.start()
        if not re.search(r"(?m)^\s*(?:apiVersion|kind|metadata|spec):", content[opening.end():body_end]):
            continue
        spans.append((position, opening.end(), kind))
        spans.append((opening.end(), body_end, "yaml"))
        position = body_end
    if position < len(content):
        spans.append((position, len(content), kind))
    return spans


def search_example_code_span(item):
    if item["kind"] not in {"yaml", "commands", "scripts"}:
        return []
    prefix, phases = search_example_prefix(item)
    if phases:
        return []
    code_kind = "scripts" if item["kind"] == "commands" and item.get("is_script") else item["kind"]
    return [(len(prefix) + start, len(prefix) + end, kind)
            for start, end, kind in example_code_spans(item["content"], code_kind)]


def example_list_label(item):
    description = item.get("description") or code_description("")
    if phase_reference_entries(item):
        return "PHASES | {} | {} | {}".format(
            description_preview(phase_reference_description(description)),
            item["path"], item["heading"] or "(no heading)",
        )
    description = re.sub(r"^(?:command|script|yaml):\s*", "", description, count=1, flags=re.I)
    if item["kind"] == "yaml":
        description = re.sub(r"^yaml\s+output:\s*", "Output: ", description, count=1, flags=re.I)
    return "{} | {} | {} | {}".format(
        "/".join(kind.upper() for kind in example_types(item)), description_preview(description),
        item["path"], item["heading"] or "(no heading)",
    )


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
    option_header = re.compile(
        r"^(?:--[\w-]+|-[A-Za-z])(?:\s*,\s*(?:--[\w-]+|-[A-Za-z]))*"
        r"(?:\s+[\w\[\]=]+)?(?:\s+Default:\s*.+)?$"
    )
    references = {}
    index = 0
    while index < len(parser.blocks):
        tag, text, code_values = parser.blocks[index]
        index += 1
        is_header = tag in {"dt", "tr"} and option_header.fullmatch(text)
        options = [match.group(0) for match in long_option.finditer(text)]
        for code_value in code_values:
            options.extend(match.group(0) for match in short_option.finditer(code_value))
        if is_header:
            options.extend(match.group(0) for match in short_option.finditer(text))
        options = list(dict.fromkeys(options))
        if not options:
            continue

        description = text
        if is_header and index < len(parser.blocks):
            next_tag, next_text, _ = parser.blocks[index]
            if (tag == "dt" and next_tag == "dd") or (
                tag == "tr" and next_tag == "tr" and not option_header.fullmatch(next_text)
            ):
                description = next_text
                index += 1

        for option in options:
            option_description = description
            if option_description.startswith(option):
                option_description = option_description[len(option):].lstrip(" \t:,-—")
            if option not in references or len(option_description) > len(references[option]):
                references[option] = option_description or description

    return list(references.items())


def format_option_references(references):
    if not references:
        return (
            "OPTIONS MENTIONED IN THIS DOCUMENT\n"
            "-----------------------------------\n"
            "  No option references were found outside the examples on this page."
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


def format_command_options(page):
    return format_option_references(extract_command_options(page))


def extract_usage_references(page):
    fragment = article_fragment(page)
    pattern = re.compile(r"<h([1-6])\b[^>]*>(.*?)</h\1>", re.I | re.S)
    headings = list(pattern.finditer(fragment))
    usage = []
    for index, match in enumerate(headings):
        heading = html.unescape(" ".join(re.sub(r"<[^>]+>", "", match.group(2)).split()))
        if not re.fullmatch(r"(?:synopsis|usage|syntax)(?:\s*[:\-].*)?", heading, re.I):
            continue
        end = headings[index + 1].start() if index + 1 < len(headings) else len(fragment)
        text = strip_tags(fragment[match.end():end])
        if text:
            usage.append("{}\n{}".format(heading, text))
    parser = OptionReferenceParser()
    parser.feed(fragment)
    for _, text, _ in parser.blocks:
        if re.match(r"^(?:usage|syntax)\s*:", text, re.I) and not any(text in item for item in usage):
            usage.append(text)
    return list(dict.fromkeys(usage))


def with_command_details(example, references, usage):
    """Add command/usage details if they're relevant to this example."""
    result = example

    if usage:
        result += (
            "\n\nUSAGE MENTIONED IN THIS DOCUMENT\n"
            "--------------------------------\n"
            "  These references come from this page and may not apply to every example.\n\n"
            + "\n\n".join(usage)
        )
    
    # Always include options as they might be useful context, but only if not empty list
    if references:
        result += "\n\n" + format_option_references(references)
    
    return result


def format_command_output(page, examples):
    references = extract_command_options(page)
    usage = extract_usage_references(page)
    if not examples:
        return with_command_details("No command examples found.", references, usage)
    return "\n\n".join(with_command_details(example, references, usage) for example in examples)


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
        # Preserve existing LESS options but ensure -R is included for ANSI rendering
        current_less = env.get("LESS", "")
        if "-R" not in current_less:
            env["LESS"] = ("-R " + current_less).strip()
        with tempfile.TemporaryDirectory(prefix="k8s-doc-less-") as directory:
            lesskey = shutil.which("lesskey")
            args = [less, "-R"]
            if lesskey:
                keyfile = os.path.join(directory, "keys")
                compiled = subprocess.run(
                    [lesskey, "-o", keyfile, "-"],
                    input="j back-line\nk forw-line\n", text=True, capture_output=True,
                )
                if compiled.returncode == 0:
                    args.extend(["-k", keyfile])
                else:
                    print("Warning: could not configure pager keys: {}".format(
                        compiled.stderr.strip() or "lesskey failed"
                    ), file=sys.stderr)
            else:
                print("Warning: lesskey not found; pager j/k keys may use different directions.",
                      file=sys.stderr)
            result = subprocess.run(args, input=text, text=True, env=env)
            if result.returncode != 0:
                print("Warning: less viewer exited with status {}.".format(result.returncode),
                      file=sys.stderr)
    else:
        print(text)


def strip_ansi(text):
    """Remove ANSI escape codes from text.
    
    This handles escape codes like ^[[36m (literal representation)
    and proper escape sequences like \033[36m.
    """
    if not text:
        return text
    
    # Remove ANSI escape sequences (proper format)
    text = re.sub(r'\033\[[0-9;]*m', '', text)
    text = re.sub(r'\x1b\[[0-9;]*m', '', text)
    
    # Remove literal escape code representations like ^[[36m
    text = re.sub(r'\^\[\[[0-9;]*m', '', text)
    
    return text


def colorize(text, ansi="1;37", stream=None):
    stream = sys.stdout if stream is None else stream
    return "\033[{}m{}\033[0m".format(ansi, text) if stream.isatty() and not NO_COLOR else text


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


def wrap_example_text(text, width, spans, break_long_words=True):
    lines, line_spans, source_lines = [], [], []
    offset = 0
    span_index = 0
    for source_with_end in text.splitlines(keepends=True):
        source = source_with_end.rstrip("\r\n")
        expanded = source.expandtabs()
        wrapped = textwrap.wrap(
            expanded, width=max(1, width), replace_whitespace=False,
            drop_whitespace=False, break_long_words=break_long_words,
            break_on_hyphens=False,
        ) or [""]
        source_lines.append((len(lines), expanded, [len(part) for part in wrapped]))
        ranges = []
        while span_index < len(spans) and spans[span_index][1] <= offset:
            span_index += 1
        current = span_index
        while current < len(spans) and spans[current][0] < offset + len(source):
            start, end, kind = spans[current]
            left = max(0, start - offset)
            right = min(len(source), end - offset)
            if left < right:
                ranges.append((len(source[:left].expandtabs()),
                               len(source[:right].expandtabs()), kind))
            current += 1
        styled_ranges = []
        for start, end, kind in ranges:
            position = start
            for segment, style in example_syntax_segments(expanded[start:end], kind):
                if segment:
                    styled_ranges.append((position, position + len(segment), style))
                position += len(segment)
        position = 0
        for part in wrapped:
            line_spans.append([
                (max(start, position) - position, min(end, position + len(part)) - position, style)
                for start, end, style in styled_ranges
                if start < position + len(part) and end > position
            ])
            lines.append(part)
            position += len(part)
        offset += len(source_with_end)
    return lines, line_spans, source_lines


SCRIPT_TOKENS = re.compile(
    r"""(?P<comment>(?<![\w/$])\#[^\n]*)|"""
    r"""(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|"""
    r"""(?P<variable>\$(?:\{[^}]*\}|[A-Za-z_][\w]*|[0-9@*?#$!]))|"""
    r"""(?P<flag>(?<![\w-])--?[A-Za-z][\w-]*)|(?P<word>\b[A-Za-z_]\w*\b)"""
)
SCRIPT_KEYWORDS = frozenset(
    "for in do done if then elif else fi case esac while until function select "
    "def class import from as try except finally raise with return lambda pass "
    "break continue True False None".split()
)


def example_syntax_segments(text, kind):
    try:
        command_style = curses.color_pair(6) | curses.A_BOLD
        key_style = curses.color_pair(7)
        value_style = curses.color_pair(10)
        punctuation_style = curses.color_pair(11)
        special_style = curses.color_pair(12)
        flag_style = curses.color_pair(9) | curses.A_BOLD
    except curses.error:
        command_style = key_style = value_style = punctuation_style = special_style = flag_style = 0
    if kind == "commands":
        return [(text, command_style)]
    if kind == "scripts":
        segments = []
        position = 0
        for token in SCRIPT_TOKENS.finditer(text):
            style = {
                "comment": curses.A_DIM,
                "string": value_style,
                "variable": key_style,
                "flag": flag_style,
            }.get(token.lastgroup)
            if token.lastgroup == "word":
                style = special_style if token.group() in SCRIPT_KEYWORDS else None
            if style is None:
                continue
            segments.append((text[position:token.start()], command_style))
            segments.append((token.group(), style))
            position = token.end()
        segments.append((text[position:], command_style))
        return segments
    if kind != "yaml":
        return [(text, 0)]
    match = re.match(r"^(\s*)(-\s+)?([^:#\s][^:]*)(:)(\s*)(.*)$", text)
    if not match:
        return [(text, value_style)]
    indent, bullet, key, colon, spacing, value = match.groups()
    value_color = special_style if value.casefold() in {"true", "false", "null", "~"} else value_style
    return [(indent, 0), (bullet or "", punctuation_style), (key, key_style),
            (colon, punctuation_style), (spacing, 0), (value, value_color)]


def draw_example_line(line, code_ranges, matches, write):
    styles = [0] * len(line)
    for start, end, style in code_ranges:
        styles[start:end] = [style] * (end - start)
    for start, end, style in matches:
        styles[start:end] = [style] * (end - start)
    start = 0
    while start < len(line):
        end = start + 1
        while end < len(line) and styles[end] == styles[start]:
            end += 1
        write(start, line[start:end], styles[start])
        start = end


def example_search_browser(stdscr, matches, query, limit, refresh, initial_failures, initial_kind="yaml", scope_entries=None):
    class SearchCancelled(Exception):
        pass

    pages = {}
    for item in matches:
        pages.setdefault(item["url"], {
            "title": item["title"], "path": item["path"], "url": item["url"],
        })
    kind = initial_kind
    results = matches
    failures = 0
    scroll = 0
    search = ""
    search_positions = []
    highlight_rows = {}
    search_index = -1
    example_filter = ""
    status = ""
    text = ""
    text_code_spans = []
    lines = []
    line_code_spans = []
    source_lines = []
    wrapped_width = None
    filtered_results = {}
    filter_index_refreshed = scope_entries is not None and initial_kind == "commands"
    header_height = 1
    type_summary = ""
    brief_descriptions = True
    view_history = []
    
    class ShowUsageOnlyObj:
        value = False
    show_usage_only_obj = ShowUsageOnlyObj()

    def find_matches():
        positions = []
        highlights = {}
        if not search:
            return positions, highlights
        pattern = re.compile(re.escape(search), re.IGNORECASE)
        for first_row, source, lengths in source_lines:
            for match in pattern.finditer(source):
                number = len(positions)
                offset = 0
                first_match_row = None
                for index, length in enumerate(lengths):
                    start = max(match.start(), offset)
                    end = min(match.end(), offset + length)
                    if start < end:
                        row = first_row + index
                        highlights.setdefault(row, []).append((start - offset, end - offset, number))
                        if first_match_row is None:
                            first_match_row = row
                    offset += length
                    if offset >= match.end():
                        break
                if first_match_row is not None:
                    positions.append(first_match_row)
        return positions, highlights

    def visible_results():
        terms = example_filter.casefold().split()
        def matches_filter(item):
            text = "{} {}".format(" ".join(example_types(item)), format_search_example(item)).casefold()
            return all(term in text for term in terms)
        def has_usage(item):
            return bool(item.get("usage") or item.get("options"))

        return [
            item for item in results
            if (not terms or matches_filter(item))
            and (not show_usage_only_obj.value or has_usage(item))
        ]

    def set_results(new_kind, new_results, new_failures, preserve_search=False):
        nonlocal kind, results, failures, scroll, search, search_positions, search_index, highlight_rows
        nonlocal text, text_code_spans, wrapped_width, status, type_summary
        kind, results, failures = new_kind, new_results, new_failures
        visible = visible_results()
        shown = visible if limit == 0 else visible[:limit]
        chunks = []
        text_code_spans = []
        offset = 0
        for item in shown:
            if chunks:
                offset += len("\n\n---\n\n")
            displayed = (dict(item, description=description_preview(item["description"]))
                         if brief_descriptions and item.get("description") else item)
            label = "TYPES: {}\n".format(", ".join(example_types(item))) if kind == "all" else ""
            chunk = label + format_search_example(displayed, include_details=False)
            text_code_spans.extend(
                (offset + len(label) + start, offset + len(label) + end, code_kind)
                for start, end, code_kind in search_example_code_span(displayed)
            )
            chunks.append(chunk)
            offset += len(chunk)
        text = "\n\n---\n\n".join(chunks)
        label = {"all": "Examples", "commands": "Command examples",
                 "yaml": "YAML examples", "scripts": "Script examples"}[kind]
        type_summary = "{}: {}".format(label, len(visible))
        # When showing "all" examples, add breakdown of types
        if kind == "all":
            # Calculate breakdown from results (not just visible) to show what was filtered
            type_counts = {}
            items_to_count = visible if len(visible) > 0 else results
            for item in items_to_count:
                for t in example_types(item):
                    type_counts[t] = type_counts.get(t, 0) + 1
            if type_counts:
                breakdown = " | ".join(["{}: {}".format(t, type_counts[t]) for t in sorted(type_counts.keys())])
                if len(visible) > 0:
                    type_summary += " | Types: " + breakdown
                else:
                    type_summary += " | Types available: " + breakdown
        if not text:
            if example_filter:
                text = "No examples match filter '{}'.".format(example_filter)
            elif show_usage_only_obj.value:
                text = "No examples with usage or option information found."
            else:
                label = {"commands": "command", "all": "matching"}.get(kind, kind)
                text = "No {} examples found {}.".format(
                    label, "for this search" if new_kind == initial_kind else "in the search scope",
                )
        if not preserve_search:
            scroll = 0
            search = ""
            search_positions = []
            highlight_rows = {}
            search_index = -1
        wrapped_width = None
        status = "Showing {} of {} examples".format(len(shown), len(visible))
        if example_filter:
            status += " ({} before filter)".format(len(results))
        status += "."

    def save_view():
        return (
            kind, results, failures, scroll, search, search_positions, highlight_rows,
            search_index, example_filter, status, text, text_code_spans, lines, line_code_spans, source_lines, wrapped_width,
            header_height, type_summary, brief_descriptions, show_usage_only_obj.value,
        )

    def restore_view(view):
        nonlocal kind, results, failures, scroll, search, search_positions, highlight_rows
        nonlocal search_index, example_filter, status, text, text_code_spans, lines, line_code_spans, source_lines, wrapped_width
        nonlocal header_height, type_summary, brief_descriptions
        (kind, results, failures, scroll, search, search_positions, highlight_rows,
         search_index, example_filter, status, text, text_code_spans, lines, line_code_spans, source_lines, wrapped_width,
         header_height, type_summary, brief_descriptions, usage_only) = view
        show_usage_only_obj.value = usage_only

    def change_results(new_kind, new_results, new_failures, previous):
        view_history.append(previous)
        set_results(new_kind, new_results, new_failures)

    def safe_addstr(y, text, attr=0, x=0):
        height, width = stdscr.getmaxyx()
        if 0 <= y < height and 0 <= x < width - 1:
            try:
                if NO_COLOR:
                    attr &= ~curses.A_COLOR
                stdscr.addnstr(y, x, text, width - 1 - x, attr)
            except curses.error:
                pass

    def draw():
        nonlocal lines, line_code_spans, source_lines, wrapped_width, search_positions, search_index, highlight_rows, header_height, scroll
        height, width = stdscr.getmaxyx()
        
        # Mode indicator showing active filters
        mode_indicator = "{}".format(kind.upper())
        if show_usage_only_obj.value:
            mode_indicator += " [usage only]"
        
        header = textwrap.wrap(
            " K8S DOC | {} | {} results for '{}'".format(mode_indicator, kind.upper(), query), width=max(1, width - 1),
            replace_whitespace=False, drop_whitespace=False,
        ) or [""]
        if type_summary:
            header += textwrap.wrap(" " + type_summary, width=max(1, width - 1))
        if example_filter:
            header += textwrap.wrap(" Filter: " + example_filter, width=max(1, width - 1))
        if height >= 8:
            header.append("-" * max(1, width - 1))
        header = header[:max(1, height - 4)]
        header_height = len(header)
        if width != wrapped_width:
            lines, line_code_spans, source_lines = wrap_example_text(
                text, max(1, width - 1), text_code_spans,
            )
            wrapped_width = width
            search_positions, highlight_rows = find_matches()
            if search_index >= 0:
                search_index = min(search_index, len(search_positions) - 1)
                if search_index >= 0:
                    scroll = search_positions[search_index]
        scroll = min(scroll, max(0, len(lines) - max(1, height - header_height - 3)))
        stdscr.erase()
        for row, line in enumerate(header):
            safe_addstr(row, line, header_style)
        for row, line in enumerate(lines[scroll:scroll + max(0, height - header_height - 3)], header_height):
            line_index = scroll + row - header_height
            spans = [
                (start, end, current_match_style if number == search_index else match_style)
                for start, end, number in highlight_rows.get(line_index, [])
            ]
            draw_example_line(
                line, line_code_spans[line_index], spans,
                lambda x, segment, attr: safe_addstr(row, segment, attr, x=x),
            )
        warning = "Incomplete ({} initial, {} filter page failures). ".format(
            initial_failures, failures,
        ) if initial_failures or failures else ""
        safe_addstr(height - 3, " " + warning + status, status_style)
        description_action = "Full descriptions" if brief_descriptions else "Brief descriptions"
        safe_addstr(height - 2, " [e] List  [a] All  [x] Commands  [y] YAML  [z] Scripts  [u] Usage  [/] Find  [d] " + description_action, controls_style)
        safe_addstr(height - 1, " [n] Next  [p] Previous  [?] Help  [m] Main  [q] Back  [Q] Quit", controls_style)
        stdscr.refresh()

    def check_cancel(_number, _total, _entry):
        try:
            key = stdscr.get_wch()
        except curses.error:
            return
        if key in ("q", "\x1b", "Q", "\x03", "m", curses.KEY_HOME):
            raise SearchCancelled(key)

    def prompt_search(prompt):
        value = []
        while True:
            height, _ = stdscr.getmaxyx()
            stdscr.move(height - 1, 0)
            stdscr.clrtoeol()
            safe_addstr(height - 1, prompt + "".join(value))
            stdscr.refresh()
            key = stdscr.get_wch()
            if key in ("\n", "\r", curses.KEY_ENTER):
                return "".join(value)
            if key == "\x1b":
                return None
            if key in ("\b", "\x7f", curses.KEY_BACKSPACE):
                if value:
                    value.pop()
            elif isinstance(key, str) and key.isprintable():
                value.append(key)

    def show_help():
        help_lines = [
            "Example results | Quick guide",
            "",
            "Move and find",
            "  j / Up       Scroll up",
            "  k / Down     Scroll down",
            "  g / G        Jump to beginning / end",
            "  e            Open example list",
            "  /            Find text in results",
            "  n / p        Next / previous match",
            "",
            "Choose what to show",
            "  a            All examples",
            "  x            Commands and scripts",
            "  y            YAML",
            "  z            Scripts",
            "  u            Toggle usage/options filter",
            "  d            Short / full descriptions",
            "",
            "Leave",
            "  q / Esc      Go back",
            "  m            Main list",
            "  Q            Quit",
            "",
            "Example list: / filter, Enter open, q back",
        ]
        offset = 0
        while True:
            height, width = stdscr.getmaxyx()
            wrapped = [
                part
                for line in help_lines
                for part in (textwrap.wrap(line, width=max(1, width - 1)) or [""])
            ]
            rows = max(1, height - 1)
            offset = min(offset, max(0, len(wrapped) - rows))
            stdscr.erase()
            for row, line in enumerate(wrapped[offset:offset + rows]):
                safe_addstr(row, line)
            safe_addstr(height - 1, " j/k scroll  q back  m main  Q quit", controls_style)
            stdscr.refresh()
            key = stdscr.get_wch()
            if key in ("q", "\x1b", "\n", "\r", curses.KEY_ENTER):
                return None
            if key in ("Q", "\x03"):
                return "quit"
            if key in ("m", curses.KEY_HOME):
                return "main"
            if key in (curses.KEY_UP, "j"):
                offset = max(0, offset - 1)
            elif key in (curses.KEY_DOWN, "k"):
                offset = min(max(0, len(wrapped) - rows), offset + 1)
            elif key == curses.KEY_PPAGE:
                offset = max(0, offset - rows)
            elif key in (curses.KEY_NPAGE, " "):
                offset = min(max(0, len(wrapped) - rows), offset + rows)

    header_style = curses.A_BOLD
    status_style = curses.A_DIM
    controls_style = curses.A_REVERSE
    match_style = curses.A_BOLD | curses.A_UNDERLINE
    current_match_style = curses.A_BOLD | curses.A_REVERSE
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    try:
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_CYAN, -1)
        curses.init_pair(2, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)
        curses.init_pair(4, curses.COLOR_RED, -1)
        curses.init_pair(5, curses.COLOR_BLACK, curses.COLOR_YELLOW)
        # New color pairs for syntax highlighting
        curses.init_pair(6, curses.COLOR_GREEN, -1)        # Commands (kubectl, curl, etc)
        curses.init_pair(7, curses.COLOR_CYAN, -1)         # YAML keys (Vim-like cyan)
        curses.init_pair(8, curses.COLOR_BLUE, -1)         # Usage/Options descriptions
        curses.init_pair(9, curses.COLOR_WHITE, -1)        # Flags and parameters
        # Additional YAML syntax colors (Vim-like)
        curses.init_pair(10, curses.COLOR_GREEN, -1)       # YAML string values
        curses.init_pair(11, curses.COLOR_YELLOW, -1)      # YAML punctuation (brackets, dash)
        curses.init_pair(12, curses.COLOR_MAGENTA, -1)     # YAML boolean/null values (true/false/null)
        header_style = curses.color_pair(1) | curses.A_BOLD
        controls_style = curses.color_pair(2)
        status_style = curses.color_pair(3)
        match_style = curses.color_pair(4) | curses.A_BOLD
        current_match_style = curses.color_pair(5) | curses.A_BOLD
        command_style = curses.color_pair(6) | curses.A_BOLD
        yaml_style = curses.color_pair(7)
        usage_style = curses.color_pair(8)
        flag_style = curses.color_pair(9) | curses.A_BOLD
    except curses.error:
        pass
    set_results(initial_kind, matches, 0)
    while True:
        draw()
        key = stdscr.get_wch()
        height, _ = stdscr.getmaxyx()
        page_size = max(1, height - header_height - 3)
        if key in ("Q", "\x03"):
            return
        if key in ("m", curses.KEY_HOME):
            return "main"
        if key in ("q", "\x1b"):
            if not view_history:
                return
            restore_view(view_history.pop())
        elif key == "e":
            action = keyboard_browser(
                stdscr, scope_entries if scope_entries is not None else list(pages.values()),
                initial_examples={
                    "matches": visible_results(),
                    "title": "{} examples: {}".format(kind.upper(), query),
                    "limit": limit,
                    "failures": initial_failures + failures,
                },
                return_to_example_viewer=True,
            )
            if action == "main":
                return "main"
            if action == "quit":
                return
        elif key in ("a", "x", "y", "z"):
            new_kind = {"a": "all", "x": "commands", "y": "yaml", "z": "scripts"}[key]
            if new_kind == kind:
                continue
            previous = save_view()
            if new_kind == initial_kind:
                change_results(initial_kind, matches, 0, previous)
                continue
            search_entries = scope_entries if scope_entries is not None else list(pages.values())
            if not search_entries:
                change_results(new_kind, [], 0, previous)
                continue
            if new_kind in filtered_results:
                change_results(new_kind, filtered_results[new_kind], 0, previous)
                continue
            if "all" in filtered_results:
                found = [
                    item for item in filtered_results["all"]
                    if (new_kind == "commands" and (
                        "commands" in example_types(item) or "scripts" in example_types(item)
                    )) or (new_kind == "yaml" and "yaml" in example_types(item))
                    or (new_kind == "scripts" and "scripts" in example_types(item))
                ]
                filtered_results[new_kind] = found
                change_results(new_kind, found, 0, previous)
                continue
            status = "Loading {} from matching pages... q/Esc cancels.".format(new_kind)
            draw()
            try:
                stdscr.timeout(0)
                found, failed, _ = search_examples(
                    search_entries, query if scope_entries is not None else "",
                    "commands_scripts" if new_kind == "commands" else new_kind,
                    refresh and not filter_index_refreshed, check_cancel,
                    **({"include_page_text": True} if scope_entries is not None else {}),
                )
            except SearchCancelled as exc:
                if exc.args[0] in ("m", curses.KEY_HOME):
                    return "main"
                if exc.args[0] in ("Q", "\x03"):
                    return
                status = "Filter cancelled; the current index was not saved."
                continue
            except OSError as exc:
                status = "Unable to save example index: {}".format(exc)
                continue
            finally:
                stdscr.timeout(-1)
            if not failed:
                filtered_results[new_kind] = found
                filter_index_refreshed = True
            change_results(new_kind, found, failed, previous)
        elif key in (curses.KEY_UP, "j"):
            scroll = max(0, scroll - 1)
        elif key in (curses.KEY_DOWN, "k"):
            scroll = min(max(0, len(lines) - page_size), scroll + 1)
        elif key == curses.KEY_PPAGE:
            scroll = max(0, scroll - page_size)
        elif key in (curses.KEY_NPAGE, " "):
            scroll = min(max(0, len(lines) - page_size), scroll + page_size)
        elif key == "g":
            scroll = 0
        elif key == "G":
            scroll = max(0, len(lines) - page_size)
        elif key == "/":
            new_search = prompt_search("Find: ")
            if new_search is not None:
                if new_search != search:
                    view_history.append(save_view())
                search = new_search
                search_positions, highlight_rows = find_matches()
                search_index = 0 if search_positions else -1
                if search_positions:
                    scroll = search_positions[0]
                    status = "Match 1 of {}. n next, p previous.".format(len(search_positions))
                else:
                    status = "No matches found." if search else "Search cleared."
        elif key == "u":
            view_history.append(save_view())
            show_usage_only = not getattr(show_usage_only_obj, 'value', False)
            setattr(show_usage_only_obj, 'value', show_usage_only)
            set_results(kind, results, failures)
            if show_usage_only:
                status = "Showing examples with documented usage/options only. Press 'u' again to show all."
            else:
                status = "Showing all examples. Press 'u' to show only examples with documented usage/options."
        elif key == "v":
            status = "Use [e] to list and filter examples, [a/x/y/z] to switch types, or [u] for usage."
        elif key == "?":
            action = show_help()
            if action == "quit":
                return
            if action == "main":
                return "main"
        elif key == "d":
            view_history.append(save_view())
            brief_descriptions = not brief_descriptions
            set_results(kind, results, failures, preserve_search=True)
            status = "Descriptions: {}".format("FULL" if not brief_descriptions else "SHORT (press 'd' for full)")
            if not brief_descriptions:
                status += " - Now showing complete descriptions"
        elif key in ("n", "p", "N") and search_positions:
            search_index = (search_index + (1 if key == "n" else -1)) % len(search_positions)
            scroll = search_positions[search_index]
            status = "Match {} of {}.".format(search_index + 1, len(search_positions))


def keyboard_browser(
    stdscr,
    entries,
    initial_category=None,
    initial_area="documentation",
    initial_under=None,
    initial_document=None,
    initial_examples=None,
    initial_status=None,
    initial_page_results=None,
    return_to_example_viewer=False,
    initial_saved_pages=False,
    initial_heading_results=None,
    initial_sections=False,
    initial_section_results=False,
    initial_section_filter="",
):
    curses.curs_set(0)
    stdscr.keypad(True)
    
    # Initialize keybinding manager
    kb_manager = get_keybinding_manager()
    
    try:
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_CYAN, -1)
        curses.init_pair(2, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)
        curses.init_pair(4, curses.COLOR_RED, -1)
        curses.init_pair(5, curses.COLOR_BLACK, curses.COLOR_YELLOW)
        # New color pairs for syntax highlighting
        curses.init_pair(6, curses.COLOR_GREEN, -1)        # Commands
        curses.init_pair(7, curses.COLOR_CYAN, -1)         # YAML keys (Vim-like cyan)
        curses.init_pair(8, curses.COLOR_BLUE, -1)         # Usage/Options
        curses.init_pair(9, curses.COLOR_WHITE, -1)        # Flags/Parameters
        # Additional YAML syntax colors (Vim-like)
        curses.init_pair(10, curses.COLOR_GREEN, -1)       # YAML string values
        curses.init_pair(11, curses.COLOR_YELLOW, -1)      # YAML punctuation (brackets, dash)
        curses.init_pair(12, curses.COLOR_MAGENTA, -1)     # YAML boolean/null values (true/false/null)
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
    if initial_page_results is not None:
        documents = initial_page_results
    screen = "list"
    selected = 0
    list_offset = 0
    query = ""
    result_query = ""
    result_filter = ""
    result_show_snippets = True
    content_results = []
    result_selected = 0
    result_offset = 0
    article_return_screen = "list"
    status = initial_status or "Use Up/Down and Enter. Press ? for help."
    current_page = ""
    current_document = None
    current_title = ""
    content_lines = []
    content_code_spans = []
    content_scroll = 0
    sections = []
    section_filter = initial_section_filter
    section_kind = "all"
    section_examples = None
    section_return_screen = "article"
    section_return_document_state = None
    section_return_example_state = None
    section_selected = 0
    section_offset = 0
    content_stack = []
    document_stack = []
    search = ""
    example_selected = 0
    examples_return_screen = "article"
    example_items = []
    example_item_selected = 0
    example_filter = ""
    example_filter_history = []
    example_return_screen = "article"
    example_list_title = ""
    example_list_is_sections = False
    example_limit = 0
    example_failures = 0
    example_detail_cache = {}
    example_string_spans = {}
    example_filter_text_cache = {}
    example_reference_cache = {}
    example_match_cache_items = None
    example_match_cache_needle = None
    example_match_cache_results = []
    if initial_examples is not None:
        screen = "example_items"
        example_return_screen = "list"
        example_limit = initial_examples["limit"]
        example_failures = initial_examples["failures"]
        example_list_title = initial_examples["title"]
        example_items = [
            (example_list_label(item), item)
            for item in initial_examples["matches"]
        ]
        status = "Enter opens an example; / filters; q returns to pages."
    if initial_heading_results is not None:
        screen = "example_items"
        example_list_is_sections = True
        example_return_screen = "list"
        example_limit = initial_heading_results["limit"]
        example_failures = initial_heading_results["failures"]
        example_list_title = initial_heading_results["title"]
        example_items = [
            (item["heading"], dict(item, kind="section"))
            for item in initial_heading_results["matches"]
        ]
        status = "Enter opens a section; / filters; q returns to pages."
    document_links = []
    link_filter = ""
    link_selected = 0
    link_offset = 0
    search_matches = []
    current_match = -1
    actions_return_screen = "list"
    action_selected = 0
    help_return_screen = "list"
    help_offset = 0

    def safe_addstr(y, x, text, attr=0, width=None):
        try:
            if NO_COLOR:
                attr &= ~curses.A_COLOR
            if width is None:
                stdscr.addstr(y, x, text, attr)
            else:
                stdscr.addnstr(y, x, text, max(0, width), attr)
        except curses.error:
            pass

    def is_action(key, action):
        """Check if key triggers an action using keybinding manager"""
        if key in ("j", "k"):
            return action == ("up" if key == "j" else "down")
        try:
            return kb_manager.is_action_key(key, action)
        except:
            # Fallback to default keybindings if keybinding manager fails
            if action == 'up':
                return key in (curses.KEY_UP, 'j')
            elif action == 'down':
                return key in (curses.KEY_DOWN, 'k')
            elif action == 'left':
                return key == curses.KEY_LEFT
            elif action == 'right':
                return key == curses.KEY_RIGHT
            elif action == 'page_up':
                return key == curses.KEY_PPAGE
            elif action == 'page_down':
                return key == curses.KEY_NPAGE
            elif action == 'home':
                return key == curses.KEY_HOME
            elif action == 'end':
                return key == curses.KEY_END
            return False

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

    class SearchCancelled(Exception):
        pass

    def check_search_cancel(_number, _total, _entry):
        try:
            key = stdscr.get_wch()
        except curses.error:
            return
        if key in ("q", "\x1b"):
            raise SearchCancelled()

    def perform_content_search(search_query):
        nonlocal screen, status, content_results, result_query, result_selected, result_offset, result_filter
        nonlocal result_show_snippets
        if not search_query:
            return
        scope_entries = find_area(all_entries, area)
        if under_path:
            scope_entries = find_under(scope_entries, under_path)
        if category and category != "all":
            scope_entries = find_category(scope_entries, category)

        status = "Searching documentation... q/Esc cancels."
        draw()
        try:
            stdscr.timeout(0)
            matches, indexed_count, failures, reused = search_document_content(
                scope_entries, search_query, refresh=PAGE_CACHE_REFRESH, progress=check_search_cancel,
            )
        except SearchCancelled:
            status = "Search cancelled; partial index was not saved."
            return
        except OSError as exc:
            status = "Unable to save the full-text index: {}".format(exc)
            return
        finally:
            stdscr.timeout(-1)
        content_results = content_search_pages(matches, search_query)
        result_query = search_query
        result_filter = ""
        result_show_snippets = True
        result_selected = 0
        result_offset = 0
        screen = "search_results"
        if failures:
            status = "Searched {} pages; {} pages could not be fetched; results may be incomplete.".format(
                indexed_count, failures
            )
        elif not matches:
            status = "No pages matched '{}'.".format(search_query)
        elif reused:
            status = "Full-text search used cached index ({} pages).".format(indexed_count)
        else:
            status = "Full-text search indexed {} pages and saved the index.".format(indexed_count)

    def get_filtered_results():
        """Filter search results based on the secondary filter."""
        if not result_filter:
            return content_results
        pattern = re.compile(re.escape(result_filter), re.IGNORECASE)
        return [item for item in content_results if pattern.search(item["title"]) or pattern.search(item["path"])]

    def get_result_position_text():
        """Generate position text for status bar in search results."""
        filtered_results = get_filtered_results()
        if not filtered_results:
            return "No results"
        pos = result_selected + 1
        total = len(filtered_results)
        if result_filter:
            return "Result {}/{} (filtered from {})".format(pos, total, len(content_results))
        return "Result {}/{}".format(pos, total)

    def open_matching_examples(scope_entries, example_query, kind, title, return_screen):
        nonlocal screen, status, example_items, example_item_selected, example_filter
        nonlocal example_return_screen, example_list_title, example_limit, example_failures, example_list_is_sections
        if not scope_entries:
            status = "No matching pages to filter."
            return
        status = "Finding examples... q/Esc cancels."
        draw()
        try:
            stdscr.timeout(0)
            results, failures, reused = search_examples(
                scope_entries, example_query, kind, PAGE_CACHE_REFRESH, check_search_cancel,
            )
        except SearchCancelled:
            status = "Example search cancelled; partial index was not saved."
            return
        except OSError as exc:
            status = "Could not save example index: {}".format(exc)
            return
        finally:
            stdscr.timeout(-1)
        example_items = [
            (example_list_label(item), item)
            for item in results
        ]
        example_detail_cache.clear()
        example_string_spans.clear()
        example_filter_text_cache.clear()
        example_reference_cache.clear()
        example_filter_history.clear()
        example_item_selected = 0
        example_filter = ""
        example_limit = 0
        example_failures = failures
        example_return_screen = return_screen
        example_list_title = title
        example_list_is_sections = False
        screen = "example_items"
        status = "{} results; {} pages could not be fetched; results may be incomplete.".format(
            len(results), failures
        ) if failures else "{} results{}.".format(len(results), " (cached index)" if reused else "")

    def section_example_type(block):
        labels = [block["kind"].upper()]
        if block["kind"] == "commands" and block["is_script"]:
            labels.append("SCRIPT")
        elif block["kind"] == "scripts" and block["is_command"]:
            labels.append("COMMAND")
        if block["kind"] != "yaml" and block.get("is_yaml"):
            labels.append("YAML")
        return "/".join(labels)

    def visible_sections():
        needle = normalized_section_text(section_filter)
        lines = []
        for level, heading, blocks, text, spans, search_text in sections:
            if not needle and heading.casefold().strip(": ") in {"note", "caution", "warning"} and not blocks:
                continue
            heading_matches = not needle or needle in normalized_section_text(heading)
            text_matches = bool(needle and needle in search_text)
            typed_blocks = [block for block in blocks if matches_example_type(block, section_kind)]
            matching_blocks = [
                block for block in typed_blocks
                if heading_matches or needle in normalized_section_text(block["content"])
            ]
            if section_kind != "all" and text_matches and not matching_blocks:
                matching_blocks = typed_blocks
            if ((section_kind != "all" and not matching_blocks)
                    or (not heading_matches and not matching_blocks and not text_matches)):
                continue
            lines.append(("{}▸ {}".format("  " * (level - 1), heading), heading, text, False, spans))
            for block in matching_blocks:
                code_lines = [line.strip() for line in block["content"].splitlines() if line.strip()]
                preview = next((line for line in code_lines if needle and needle in normalized_section_text(line)), code_lines[0])
                label = "{}  [{}] {}".format("  " * level, section_example_type(block), preview)
                prefix = "{}\n\nSource: {}\n\n".format(heading, current_document["url"])
                detail = prefix + block["content"]
                code_kind = "scripts" if block["kind"] == "commands" and block["is_script"] else block["kind"]
                spans = [(len(prefix) + start, len(prefix) + end, kind)
                         for start, end, kind in example_code_spans(block["content"], code_kind)]
                lines.append((label, heading, detail, True, spans))
        return lines

    def visible_links():
        needle = link_filter.casefold()
        return [
            item for item in document_links
            if not needle or needle in "{} {}".format(item["title"], item["path"]).casefold()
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

    def set_content(title, text, content_screen="content", code_spans=None):
        nonlocal screen, current_title, content_lines, content_code_spans, content_scroll
        nonlocal search, search_matches, current_match
        content_stack.append(
            (
                screen,
                current_title,
                content_lines,
                content_code_spans,
                content_scroll,
                search,
                search_matches,
                current_match,
            )
        )
        current_title = title
        if code_spans is not None:
            content_lines, content_code_spans, _ = wrap_example_text(
                text, max(1, stdscr.getmaxyx()[1] - 2), code_spans,
            )
        else:
            content_lines = wrap_for_terminal(text, stdscr.getmaxyx()[1] - 2)
            content_code_spans = []
        content_scroll = 0
        search = ""
        search_matches = []
        current_match = -1
        screen = content_screen

    def is_section_content():
        return bool(content_stack and (
            content_stack[-1][0] == "sections"
            or (content_stack[-1][0] == "example_items" and example_list_is_sections)
        ))

    def restore_content():
        nonlocal screen, current_title, content_lines, content_code_spans, content_scroll
        nonlocal search, search_matches, current_match, status
        (
            screen, current_title, content_lines, content_code_spans, content_scroll,
            search, search_matches, current_match,
        ) = content_stack.pop()
        if screen == "examples":
            status = "Choose YAML, command, or script examples."
        elif screen == "sections":
            status = "Enter opens a section or example; / searches; t changes type."
        elif screen == "example_items":
            status = "Press / to filter {}.".format(
                "sections" if example_list_is_sections else "examples",
            )
        elif screen == "article":
            status = "Enter headings with s; press e for examples; q returns to results."

    def leave_sections():
        nonlocal screen, status, current_document, current_page, sections, document_links
        nonlocal section_return_document_state, section_return_example_state
        nonlocal example_items, example_item_selected, example_filter, example_filter_history
        nonlocal example_return_screen, example_list_title, example_limit, example_failures
        nonlocal example_list_is_sections, examples_return_screen
        screen = section_return_screen
        if section_return_document_state is not None:
            current_document, current_page, sections, document_links = section_return_document_state
            section_return_document_state = None
        if section_return_example_state is not None:
            (example_items, example_item_selected, example_filter, example_filter_history,
             example_return_screen, example_list_title, example_limit, example_failures,
             example_list_is_sections, examples_return_screen) = section_return_example_state
            section_return_example_state = None
        if screen == "list":
            status = "Choose a page and press Enter to browse its sections."
        elif screen == "content":
            status = "Press q to return to the section list."

    def open_example_list(page, document_title, kind, return_screen):
        nonlocal example_items, example_item_selected, example_filter
        nonlocal example_return_screen, example_list_title, example_limit, example_failures, example_list_is_sections, screen, status
        if kind == "scripts":
            document = {"title": document_title, "path": "", "url": ""}
            scripts = [item for item in extract_page_examples(page, document) if item["is_script"]]
            examples = [format_example(item["description"], "SCRIPT", item["content"]) for item in scripts]
        else:
            examples = extract_code_blocks(page, kind)
        references = extract_command_options(page) if kind in {"commands", "scripts"} else []
        usage = extract_usage_references(page) if kind in {"commands", "scripts"} else []
        example_items = []
        example_detail_cache.clear()
        example_string_spans.clear()
        example_filter_text_cache.clear()
        example_reference_cache.clear()
        example_filter_history.clear()
        for index, content in enumerate(examples, 1):
            description = content.split("\n\n", 1)[0].splitlines()[2:]
            summary = description_preview(" ".join(line.strip() for line in description))
            label = {"commands": "Command", "yaml": "YAML", "scripts": "Script"}[kind]
            if kind in {"commands", "scripts"}:
                content = with_command_details(content, references, usage)
            marker = {"commands": "\n\n  Command:  ", "yaml": "\n\nYAML\n----\n",
                      "scripts": "\n\nSCRIPT\n------\n"}[kind]
            start = content.find(marker)
            if start >= 0:
                start += len(marker)
                end = len(examples[index - 1])
                code_kind = "scripts" if kind == "commands" and "\n" in content[start:end] else kind
                example_string_spans[id(content)] = (content, [
                    (start + left, start + right, span_kind)
                    for left, right, span_kind in example_code_spans(content[start:end], code_kind)
                ])
            example_items.append((
                summary or "Example",
                content,
            ))
        if kind in {"commands", "scripts"} and references:
            options = format_option_references(references)
            example_items.append(("Command options mentioned on this page", options))
        example_item_selected = 0
        example_filter = ""
        example_limit = 0
        example_failures = 0
        example_return_screen = return_screen
        example_list_is_sections = False
        example_list_title = "{} examples: {}".format(
            {"commands": "Command", "yaml": "YAML", "scripts": "Script"}[kind], document_title,
        )
        screen = "example_items"
        status = "{} example(s).".format(len(examples))

    def open_section_example_list(kind):
        nonlocal example_items, example_item_selected, example_filter
        nonlocal example_return_screen, example_list_title, example_limit, example_failures, example_list_is_sections, screen, status
        references = extract_command_options(current_page)
        usage = extract_usage_references(current_page)
        example_items = []
        example_detail_cache.clear()
        example_string_spans.clear()
        example_filter_text_cache.clear()
        example_reference_cache.clear()
        example_filter_history.clear()
        for item in section_examples:
            if not matches_example_type(item, kind):
                continue
            example = dict(item)
            if example["kind"] in {"commands", "scripts"}:
                example["options"] = references
                example["usage"] = usage
            description = re.sub(r"^(?:command|script|yaml):\s*", "", example["description"], flags=re.I)
            example_items.append((description_preview(description), example))
        example_item_selected = 0
        example_filter = ""
        example_limit = 0
        example_failures = 0
        example_return_screen = "examples"
        example_list_is_sections = False
        example_list_title = "{} examples: {}".format(
            {"yaml": "YAML", "commands": "Command", "scripts": "Script"}[kind], current_document["title"])
        screen = "example_items"
        status = "Enter opens an example; / filters; q returns to types."

    def example_item_content(content):
        if isinstance(content, dict):
            if content["kind"] == "section":
                source = textwrap.fill(
                    "SOURCE: " + content["url"], width=max(20, stdscr.getmaxyx()[1] - 2),
                    subsequent_indent="        ", break_on_hyphens=False,
                )
                return "{}\n\n{}".format(source, content["content"])
            key = id(content)
            if key not in example_detail_cache:
                example_detail_cache[key] = (content, format_search_example(content))
            return example_detail_cache[key][1]
        return content

    def matching_example_items():
        nonlocal example_match_cache_items, example_match_cache_needle, example_match_cache_results
        needle = example_filter.casefold()
        if not needle:
            return example_items
        if example_match_cache_items is example_items and example_match_cache_needle == needle:
            return example_match_cache_results

        def matches(item):
            title, content = item
            if needle in title.casefold():
                return True
            if not isinstance(content, dict):
                return needle in content.casefold()
            if content["kind"] == "section":
                return needle in "{} {} {} {}".format(
                    content["title"], content["path"], content["url"], content["content"],
                ).casefold()
            key = id(content)
            if key not in example_filter_text_cache:
                example_filter_text_cache[key] = (
                    content, format_search_example(content, include_details=False).casefold()
                )
            if needle in example_filter_text_cache[key][1]:
                return True
            if content["kind"] not in {"commands", "scripts"}:
                return False
            references = content.get("options", ())
            usage = content.get("usage", ())
            reference_key = (id(references), id(usage))
            if reference_key not in example_reference_cache:
                example_reference_cache[reference_key] = (
                    references, usage, with_command_details("", references, usage).casefold()
                )
            return needle in example_reference_cache[reference_key][2]

        example_match_cache_items = example_items
        example_match_cache_needle = needle
        example_match_cache_results = [item for item in example_items if matches(item)]
        return example_match_cache_results

    def visible_example_items():
        matches = matching_example_items()
        return matches[:example_limit] if example_limit else matches

    def fetch_document(document):
        nonlocal current_page, current_document, current_title, content_lines, content_code_spans
        nonlocal content_scroll, sections, screen, status, document_links, link_selected, link_filter
        nonlocal search, search_matches, current_match, initial_sections
        if current_document is not None:
            initial_sections = False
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
        content_code_spans = []
        content_scroll = 0
        sections = extract_heading_entries(current_page, preserve_code=True, include_spans=True,
                                           include_search_text=True)
        document_links = extract_document_links(current_page, document["url"])
        link_selected = 0
        link_filter = ""
        search = ""
        search_matches = []
        current_match = -1
        screen = "article"
        status = "Press l for page links, s for headings, e for examples; q returns."
        try:
            save_visit(document)
        except (OSError, ValueError) as exc:
            status = "Could not save browsing history: {}".format(exc)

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
        rows = max(1, height - 6)
        matches = visible_documents()
        
        # Header: Title with result count
        header = " k8s-doc  |  {} result{}".format(len(matches), "" if len(matches) == 1 else "s")
        safe_addstr(0, 0, header, curses.color_pair(1) | curses.A_BOLD, width - 1)
        repo_x = width - 1 - len(REPOSITORY_URL)
        if repo_x > len(header):
            safe_addstr(0, repo_x, REPOSITORY_URL, curses.color_pair(1) | curses.A_BOLD, len(REPOSITORY_URL))
        
        # Area tabs
        x = 0
        for index, name in enumerate(DOC_AREAS):
            label = " {} ".format(name.title())
            attr = curses.color_pair(2) if name == area else curses.A_DIM
            safe_addstr(1, x, label, attr, max(0, width - x - 1))
            x += len(label) + 1
        
        # Filter info line
        filter_line = " Category: {} | Filter: {}".format(category or "all", query or "(none)")
        if initial_page_results is not None and documents is initial_page_results and initial_status:
            filter_line += " | " + initial_status
        safe_addstr(2, 0, filter_line, curses.color_pair(3), width - 1)
        
        # Selection management
        if selected >= len(matches):
            selection = max(0, len(matches) - 1)
        else:
            selection = selected
        if selection < list_offset:
            list_offset = selection
        elif selection >= list_offset + rows:
            list_offset = selection - rows + 1
        
        # Draw items with improved formatting
        for row in range(rows):
            index = list_offset + row
            y = row + 3
            if index >= len(matches):
                break
            
            item = matches[index]
            is_selected = index == selection
            
            # Build title with selection indicator
            selector = "▶ " if is_selected else "  "
            title = item["title"]
            path = item["path"]
            
            # Truncate if needed to fit width
            available_width = max(20, width - 4)
            path_max = max(10, available_width // 3)
            
            if len(title) + len(path) + 4 > available_width:
                if len(title) > available_width - path_max - 4:
                    title = title[:max(10, available_width - path_max - 7)] + "..."
                if len(path) > path_max:
                    path = "..." + path[-(path_max - 3):]
            
            # Format: "▶ Title                /path/to/page"
            label = "{}{:<{}}{}".format(
                selector,
                title,
                max(20, available_width - len(path) - 2),
                path
            )
            
            attr = curses.color_pair(2) if is_selected else 0
            safe_addstr(y, 0, label, attr, width - 1)
        
        safe_addstr(height - 2, 0, status, curses.color_pair(3), width - 1)
        safe_addstr(height - 1, 0, "←/→ tabs  ↑/↓ select  Enter open  / search pages  o options  m main  q back  Q quit", curses.A_DIM, width - 1)

    def draw_search_results():
        nonlocal result_offset
        height, width = stdscr.getmaxyx()
        rows = max(1, (height - 4) // 2)
        filtered_results = get_filtered_results()
        
        # Build title with result counts
        title = " Search  |  {} matching page{}".format(
            len(filtered_results), "" if len(filtered_results) == 1 else "s",
        )
        if result_filter and len(content_results) != len(filtered_results):
            title += " (filtered from {})".format(len(content_results))
        safe_addstr(0, 0, title, curses.color_pair(1) | curses.A_BOLD, width - 1)
        
        filter_info = " {} | {}".format(area.title(), result_query)
        if result_filter:
            filter_info += " | Filter: {}".format(result_filter)
        safe_addstr(1, 0, filter_info, curses.color_pair(3), width - 1)
        
        if result_selected < result_offset:
            result_offset = result_selected
        elif result_selected >= result_offset + rows:
            result_offset = result_selected - rows + 1
        
        for row, item in enumerate(filtered_results[result_offset:result_offset + rows]):
            is_selected = result_offset + row == result_selected
            y = 2 + row * 2
            
            # Selection indicator
            selector = "▶ " if is_selected else "  "
            
            # Title line - compact and clean
            title_text = item["title"]
            # Truncate title if too long (keep it reasonable)
            if len(title_text) > width - 5:
                title_text = title_text[:max(15, width - 20)] + "..."
            
            count = item.get("match_count")
            suffix = " ({} match{})".format(count, "" if count == 1 else "es") if count else ""
            line1 = "{}{}{}".format(selector, title_text, suffix)
            attr = curses.color_pair(2) if is_selected else 0
            safe_addstr(y, 0, line1, attr, width - 1)
            
            # Leave room for the excerpt when details are visible.
            path_text = item["path"]
            show_snippet = result_show_snippets and item.get("match_snippet")
            path_limit = max(1, (width - 7) // 2 if show_snippet else width - 6)
            if len(path_text) > path_limit:
                path_text = (path_text[:path_limit - 3] + "...") if path_limit > 3 else path_text[:path_limit]
            
            line2 = "  → {}".format(path_text)
            if show_snippet:
                line2 += " | " + item["match_snippet"]
            safe_addstr(y + 1, 0, line2, curses.A_DIM, width - 1)
        
        safe_addstr(height - 2, 0, status, curses.color_pair(3), width - 1)
        safe_addstr(height - 1, 0, "y YAML  x commands  d details  ↑/↓ select  Enter open  / filter  q back  Q quit", curses.A_DIM, width - 1)

    def detect_line_type(line):
        """Detect if line is command, YAML, or usage based on content."""
        stripped = line.lstrip()
        
        # Mark dashed separator lines (---) as usage FIRST (before yaml check)
        # This prevents "---" from being marked as YAML
        if line.strip() and all(c == '-' for c in line.strip()):
            return "usage"
        
        # Command detection: MUST start with command keyword OR have "Command:" prefix
        if any(stripped.startswith(cmd) for cmd in ["kubectl", "curl", "docker", "git", "npm", "pip", "helm"]):
            cmd_word = stripped.split()[0] if stripped.split() else ""
            if cmd_word in ["kubectl", "curl", "docker", "git", "npm", "pip", "helm"]:
                return "command"
        
        # Also check for lines with "Command:" prefix followed by actual command
        if stripped.startswith("Command:"):
            # Extract text after "Command:"
            after_prefix = stripped[8:].lstrip()
            if any(after_prefix.startswith(cmd) for cmd in ["kubectl", "curl", "docker", "git", "npm", "pip", "helm"]):
                return "command"
        
        # YAML/Script detection: starts with YAML keywords
        if any(stripped.startswith(kw) for kw in ["apiVersion:", "kind:", "metadata:", "spec:", "name:", "image:", "port", "env:", "args:", "---", "version:"]):
            return "yaml"
        
        # Usage detection: ONLY header lines, not descriptive content
        if line.strip().startswith("Usage:") or line.strip().startswith("Options:") or line.strip().startswith("Flags:"):
            return "usage"
        # Mark only if it's exactly a header keyword (not text containing it)
        if line.strip() in ["DESCRIPTION", "SYNOPSIS", "EXAMPLE", "USAGE", "OPTIONS", "FLAGS"]:
            return "usage"
        
        return "normal"

    def colorize_line(line, width):
        """Return line segments with color attributes for syntax highlighting."""
        line_type = detect_line_type(line)
        segments = []  # List of (text, style) tuples
        
        # Define color pairs (these will be set during curses initialization)
        try:
            command_style_local = curses.color_pair(6) | curses.A_BOLD
            yaml_key_style = curses.color_pair(7)              # YAML keys (cyan)
            yaml_value_style = curses.color_pair(10)           # YAML string values (green)
            yaml_punct_style = curses.color_pair(11)           # YAML punctuation (yellow)
            yaml_special_style = curses.color_pair(12)         # YAML bool/null (magenta)
            usage_style_local = curses.color_pair(8)
            flag_style_local = curses.color_pair(9) | curses.A_BOLD
        except (curses.error, AttributeError):
            # Fallback if colors not initialized
            command_style_local = 0
            yaml_key_style = 0
            yaml_value_style = 0
            yaml_punct_style = 0
            yaml_special_style = 0
            usage_style_local = 0
            flag_style_local = 0
        
        if line_type == "command":
            # Highlight the ENTIRE command line with special style
            stripped = line.lstrip()
            indent = len(line) - len(stripped)
            
            segments.append((line[:indent], 0))  # Indent
            
            # Handle "Command:" prefix
            if stripped.startswith("Command:"):
                # Highlight "Command:" label
                prefix_end = 8
                prefix = stripped[:prefix_end]
                after_prefix = stripped[prefix_end:]
                
                # Find actual command after prefix
                after_stripped = after_prefix.lstrip()
                prefix_spaces = after_prefix[:len(after_prefix) - len(after_stripped)]
                
                segments.append((prefix, 0))  # "Command:" in normal color (no highlighting)
                segments.append((prefix_spaces, 0))  # Spaces in normal
                
                # Highlight the ENTIRE command line (not just first word)
                if after_stripped:
                    segments.append((after_stripped, command_style_local))  # Entire command highlighted
            else:
                # Normal command line (starts directly with command)
                # Highlight the ENTIRE line with command style
                if stripped:
                    segments.append((stripped, command_style_local))  # Entire command highlighted
        elif line_type == "yaml":
            # Vim-like YAML syntax highlighting with different colors for keys, values, and punctuation
            stripped = line.lstrip()
            indent = line[:len(line) - len(stripped)]
            segments.append((indent, 0))
            
            # Check for list item (starts with -)
            if stripped.startswith("- "):
                segments.append(("-", yaml_punct_style))  # Dash in yellow
                segments.append((" ", 0))  # Space in normal
                stripped = stripped[2:]
            
            # Find key: value pattern
            if ":" in stripped:
                key_part, value_part = stripped.split(":", 1)
                # Key in cyan (Vim-like)
                segments.append((key_part, yaml_key_style))
                # Colon in yellow (punctuation)
                segments.append((":", yaml_punct_style))
                
                # Highlight values based on type
                value_stripped = value_part.lstrip()
                spaces_before = value_part[:len(value_part) - len(value_stripped)]
                segments.append((spaces_before, 0))  # Spaces in normal
                
                if value_stripped:
                    # Check for special YAML values
                    if value_stripped[0] in ["[", "{", "|", ">"]:
                        # Punctuation in yellow
                        segments.append((value_stripped[0], yaml_punct_style))
                        rest = value_stripped[1:]
                        segments.append((rest, 0))
                    elif value_stripped.lower() in ["true", "false", "null", "~"]:
                        # Boolean/null values in magenta
                        segments.append((value_stripped, yaml_special_style))
                    elif value_stripped[0] in ['"', "'"]:
                        # Quoted strings in green
                        segments.append((value_stripped, yaml_value_style))
                    elif value_stripped[0].isdigit() or (value_stripped[0] == '-' and len(value_stripped) > 1 and value_stripped[1].isdigit()):
                        # Numbers in blue
                        segments.append((value_stripped, usage_style_local))
                    else:
                        # Regular strings in green
                        segments.append((value_stripped, yaml_value_style))
            else:
                # No colon, just highlight the whole line normally
                segments.append((stripped, 0))
        elif line_type == "usage":
            # Highlight ONLY header keywords, not description content
            if line.strip() in ["DESCRIPTION", "SYNOPSIS", "EXAMPLE", "USAGE", "OPTIONS", "FLAGS"]:
                # Header lines: NO highlighting, just normal white color
                stripped = line.lstrip()
                indent = line[:len(line) - len(stripped)]
                segments.append((indent, 0))
                segments.append((stripped, 0))  # No color highlighting for headers
            elif "--" in line or " -" in line:
                # Highlight flags in usage descriptions
                parts = re.split(r'(--[\w-]+|-[a-zA-Z])', line)
                for part in parts:
                    if part and (part.startswith("--") or (part.startswith("-") and len(part) == 2)):
                        segments.append((part, flag_style_local))
                    else:
                        segments.append((part, 0))  # Normal color, not highlighted
            else:
                # Description text: no highlighting, just normal color
                segments.append((line, 0))
        else:
            # Normal line
            segments.append((line, 0))
        
        return segments

    def draw_content():

        nonlocal content_scroll
        height, width = stdscr.getmaxyx()
        rows = max(1, height - 4)
        safe_addstr(0, 0, " {}".format(current_title), curses.color_pair(1) | curses.A_BOLD, width - 1)
        if (screen == "content" and content_stack and content_stack[-1][0] == "example_items"
                and (example_return_screen == "search_results"
                     or example_list_title.startswith("Cross-page examples:"))):
            subtitle = " {} lines  |  Source shown below".format(len(content_lines))
        elif screen == "content":
            subtitle = " {} lines  |  {}".format(
                len(content_lines), current_document["url"] if current_document else "Selected section",
            )
        else:
            subtitle = " {} lines  |  {} internal links  |  {}".format(
                len(content_lines),
                len(document_links),
                current_document["url"] if current_document else "Selected section",
            )
        safe_addstr(1, 0, subtitle, curses.A_DIM, width - 1)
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
            if index < len(content_code_spans):
                matches = [
                    (start, end, curses.color_pair(5 if number == current_match else 4) | curses.A_BOLD)
                    for start, end, number in line_matches
                ]
                draw_example_line(
                    line, content_code_spans[index], matches,
                    lambda x, segment, attr: safe_addstr(row + 2, x, segment, attr, width - 1 - x),
                )
                continue
            if not line_matches:
                is_example_detail = (screen == "content" and content_stack
                                     and content_stack[-1][0] == "example_items"
                                     and not example_list_is_sections)
                segments = [(line, 0)] if is_example_detail else colorize_line(line, width - 1)
                x = 0
                for segment_text, segment_attr in segments:
                    if x < width - 1:
                        display_text = segment_text[:max(0, width - 1 - x)]
                        safe_addstr(row + 2, x, display_text, segment_attr, width - 1 - x)
                        x += len(display_text)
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
        if screen == "article":
            footer = "↑/↓ scroll  / search  s headings  l links  e examples  o options  m main  q back  Q quit"
        elif is_section_content():
            footer = "↑/↓ scroll  / search  s headings  o options  m main  q back  Q quit"
        else:
            footer = "↑/↓ scroll  / search  o options  m main  q back  Q quit"
        safe_addstr(height - 1, 0, footer, curses.A_DIM, width - 1)

    def section_list_start():
        return 2

    def draw_sections():
        nonlocal section_offset
        height, width = stdscr.getmaxyx()
        list_start = section_list_start()
        rows = max(1, height - 2 - list_start)
        matches = visible_sections()
        title = "Headings in {}".format(current_document["title"])
        safe_addstr(0, 0, " " + title, curses.color_pair(1) | curses.A_BOLD, width - 1)
        safe_addstr(1, 0, " Type: {} | Filter: {}".format(section_kind, section_filter or "(none)"), curses.color_pair(3), width - 1)
        selection = min(section_selected, max(0, len(matches) - 1))
        section_offset = min(section_offset, max(0, len(matches) - rows))
        if selection < section_offset:
            section_offset = selection
        elif selection >= section_offset + rows:
            section_offset = selection - rows + 1
        start = section_offset
        if not matches:
            safe_addstr(list_start, 0, "No matching headings or examples. Use / or t to change filters.", 0, width - 1)
        for row, (line, _, _, _, _) in enumerate(matches[start:start + rows]):
            attr = curses.color_pair(2) if start + row == selection else 0
            safe_addstr(row + list_start, 0, line, attr, width - 1)
        safe_addstr(height - 2, 0, status, curses.color_pair(3), width - 1)
        safe_addstr(height - 1, 0, "↑/↓ select  Enter open  / search  e examples  t type  ? help  q back  Q quit", curses.A_DIM, width - 1)

    def draw_links():
        nonlocal link_offset
        height, width = stdscr.getmaxyx()
        rows = max(1, height - 4)
        matches = visible_links()
        safe_addstr(
            0,
            0,
            " Documentation links in {}".format(current_document["title"]),
            curses.color_pair(1) | curses.A_BOLD,
            width - 1,
        )
        safe_addstr(1, 0, " {} links | Filter: {}".format(len(matches), link_filter or "(none)"), curses.A_DIM, width - 1)
        if not matches:
            safe_addstr(2, 0, "No matching links; press / to change the filter.", 0, width - 1)
        if link_selected < link_offset:
            link_offset = link_selected
        elif link_selected >= link_offset + rows:
            link_offset = link_selected - rows + 1
        for row in range(rows):
            index = link_offset + row
            if index >= len(matches):
                break
            item = matches[index]
            attr = curses.color_pair(2) if index == link_selected else 0
            safe_addstr(
                row + 2,
                0,
                "{}  {}".format(item["title"], item["path"]),
                attr,
                width - 1,
            )
        safe_addstr(height - 2, 0, status, curses.color_pair(3), width - 1)
        safe_addstr(height - 1, 0, "↑/↓ select  Enter open  / filter  o options  m main  q back  Q quit", curses.A_DIM, width - 1)

    def example_menu_options():
        return [("yaml", "YAML examples"), ("commands", "Command examples"),
                ("scripts", "Script examples")]

    def draw_examples():
        height, width = stdscr.getmaxyx()
        options = example_menu_options()
        safe_addstr(
            0,
            0,
            " Examples in {}".format(current_document["title"]),
            curses.color_pair(1) | curses.A_BOLD,
            width - 1,
        )
        rows = max(1, height - 4)
        start = max(0, example_selected - rows + 1)
        flag_count = len(extract_command_options(current_page))
        for row, (kind, label) in enumerate(options[start:start + rows]):
            if examples_return_screen == "sections":
                examples = [item for item in section_examples if matches_example_type(item, kind)]
            elif kind == "scripts":
                examples = [item for item in extract_page_examples(current_page, current_document)
                            if item["is_script"]]
            else:
                examples = extract_code_blocks(current_page, kind)
            if kind in {"commands", "scripts"}:
                detail = "{} found; {} flags mentioned".format(
                    len(examples),
                    flag_count,
                )
            else:
                detail = "{} found".format(len(examples)) if examples else "none found"
            attr = curses.color_pair(2) if row + start == example_selected else 0
            safe_addstr(row + 2, 0, "{}  ({})".format(label, detail), attr, width - 1)
        safe_addstr(height - 2, 0, "Choose an example type to view.", curses.color_pair(3), width - 1)
        safe_addstr(height - 1, 0, "↑/↓ select  Enter view  o options  m main  Esc/q back  Q quit", curses.A_DIM, width - 1)

    def draw_example_items():
        height, width = stdscr.getmaxyx()
        rows = max(1, height - (5 if example_list_is_sections else 4))
        matches = visible_example_items()
        total = len(matching_example_items())
        selection = min(example_item_selected, max(0, len(matches) - 1))
        safe_addstr(0, 0, example_list_title, curses.color_pair(1) | curses.A_BOLD, width - 1)
        count = "{} of {}".format(len(matches), total) if len(matches) < total else str(total)
        summary = "Filter: {} | {} results".format(example_filter or "(none)", count)
        safe_addstr(1, 0, summary, curses.A_DIM, width - 1)
        if not matches:
            noun = "sections" if example_list_is_sections else "examples"
            safe_addstr(2, 0, "No matching {}; press / to change the filter.".format(noun), curses.A_DIM, width - 1)
        if example_list_is_sections:
            if matches:
                safe_addstr(2, 0, "Page: {}".format(matches[selection][1]["title"]), curses.A_DIM, width - 1)
            lines = []
            previous_url = None
            selected_line = 0
            for index, (heading, item) in enumerate(matches):
                if item["url"] != previous_url:
                    lines.append((None, "{}  |  {}".format(item["title"], item["path"])))
                    previous_url = item["url"]
                if index == selection:
                    selected_line = len(lines)
                lines.append((index, "  {} {}".format(">" if index == selection else " ", heading)))
            start = max(0, selected_line - rows + 1)
            for row, (index, text) in enumerate(lines[start:start + rows]):
                if index is None and len(text) > width - 1 and width > 4:
                    text = text[:width - 4] + "..."
                attr = curses.A_BOLD if index is None else (curses.color_pair(2) if index == selection else 0)
                safe_addstr(row + 3, 0, text, attr, width - 1)
        else:
            start = max(0, selection - rows + 1)
            for row, (title, _) in enumerate(matches[start:start + rows]):
                attr = curses.color_pair(2) if start + row == selection else 0
                safe_addstr(row + 2, 0, title, attr, width - 1)
        warning = "Incomplete: {} pages failed. ".format(example_failures) if example_failures else ""
        safe_addstr(height - 2, 0, warning + status, curses.color_pair(3), width - 1)
        safe_addstr(height - 1, 0, "↑/↓ select  Enter view  / filter  m main  q back  Q quit", curses.A_DIM, width - 1)

    def draw_categories():
        height, width = stdscr.getmaxyx()
        options = [("all", "All documentation")]
        options.extend((name, name.title()) for name in sorted(CATEGORY_PATHS))
        options.append(("modules", "Modules (Kubernetes components)"))
        safe_addstr(0, 0, " Choose documentation category", curses.color_pair(1) | curses.A_BOLD, width - 1)
        rows = max(1, height - 3)
        start = max(0, selected - rows + 1)
        for row, (key, label) in enumerate(options[start:start + rows]):
            area_entries = find_area(all_entries, area)
            if under_path:
                area_entries = find_under(area_entries, under_path)
            count = len(area_entries) if key == "all" else len(find_category(area_entries, key))
            attr = curses.color_pair(2) if start + row == selected else 0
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
            ("search_examples", "Search examples across documentation"),
            ("history", "Browse browsing history"),
        ])
        if current_document:
            actions.append(("scripts", "Show script examples"))
        return actions

    def draw_actions():
        height, width = stdscr.getmaxyx()
        actions = available_actions()
        safe_addstr(0, 0, " Available actions", curses.color_pair(1) | curses.A_BOLD, width - 1)
        safe_addstr(1, 0, " Choose an action with Up/Down and Enter.", curses.A_DIM, width - 1)
        rows = max(1, height - 5)
        start = max(0, action_selected - rows + 1)
        for row, (_, label) in enumerate(actions[start:start + rows]):
            attr = curses.color_pair(2) if start + row == action_selected else 0
            safe_addstr(row + 3, 0, label, attr, width - 1)
        safe_addstr(height - 2, 0, status, curses.color_pair(3), width - 1)
        safe_addstr(height - 1, 0, "↑/↓ select  Enter choose  o/Esc/q back  m main  Q quit", curses.A_DIM, width - 1)

    def help_lines():
        if help_return_screen == "content":
            lines = [
                "Selected content help",
                "",
                "Up/j, Down/k    Scroll",
                "g / G           Jump to the beginning / end",
                "/               Search this content",
                "n / N           Move between search matches",
            ]
            if is_section_content():
                lines.append("s               Browse the source page's headings")
            return lines + [
                "o               Open actions",
                "m               Return to the main list",
                "q               Return to the previous screen",
                "Q               Quit the browser",
            ]
        if help_return_screen == "sections":
            return [
                "Headings and examples help",
                "",
                "Up/j, Down/k    Select a heading or example preview",
                "PgUp/PgDn       Move a page at a time",
                "Enter           Open the selected section or full example",
                "/               Filter headings and section contents",
                "e               Choose example type and view page totals",
                "t               Cycle all, YAML, commands, scripts, other",
                "Esc             Clear the keyword filter, or go back",
                "q               Go back or exit the sections list",
                "Q               Quit the browser",
                "",
                "Example totals cover the whole page, even when filtered.",
                "Types are detected heuristically and may overlap.",
                "Flag counts are unique page references outside examples.",
                "q, Esc, or Enter returns to the list.",
            ]
        if help_return_screen in {"examples", "example_items"} and examples_return_screen == "sections":
            return [
                "Page examples help",
                "",
                "Up/j, Down/k    Select a type or example",
                "Enter           Open a type or example",
                "/               Filter examples by description or content",
                "q or Esc        Return to the previous screen",
                "Q               Quit the browser",
                "",
                "Type totals cover the whole page; types can overlap.",
                "Flag counts are references outside examples on the page.",
                "q, Esc, or Enter returns.",
            ]
        return [
            "Keyboard guide",
            "",
            "Document list:",
            "  Up/j, Down/k    Select a document",
            "  Enter           Open the selected document",
            "  Left/Right      Switch Documentation, Concepts, Tasks, Tutorials, Reference tabs",
            "  1-5             Select a top-level documentation tab",
            "  /               Search page contents in the current area",
            "  Results: y/x    Show YAML/commands from matching pages with descriptions",
            "  o               Open full-text search and other actions",
            "  c               Choose commands, modules, services, settings, etc.",
            "  a               Return to all documents",
            "  m or Home       Jump to the full documentation list from any screen",
            "",
            "Document reader:",
            "  Up/j, Down/k    Scroll one line",
            "  g / G           Jump to the beginning / end",
            "  s               Browse sections; / filters content, Enter reads the section",
            "  / then text     Search this page; matching text is highlighted",
            "  n / N           Move to the next / previous match; search wraps",
            "  y               Show YAML examples",
            "  x               Show command examples",
            "  z               Show script examples",
            "  e               Choose YAML, command, or script examples",
            "  l               Browse internal documentation links on the current page",
            "  o               Search examples across pages or browse history",
            "  q or Esc        Go back",
            "  Q               Quit the browser immediately from any screen",
            "",
            "Up/j and Down/k scroll; q, Esc, or Enter returns.",
        ]
    def draw_help():
        height, width = stdscr.getmaxyx()
        lines = help_lines()
        rows = max(1, height - 1)
        for row, line in enumerate(lines[help_offset:help_offset + rows]):
            safe_addstr(row, 0, line, curses.color_pair(1) if row + help_offset == 0 else 0, width - 1)
        safe_addstr(height - 1, 0, "↑/↓ scroll  q/Esc/Enter back  Q quit", curses.A_DIM, width - 1)

    def draw():
        stdscr.erase()
        if screen == "list":
            draw_list()
        elif screen == "search_results":
            draw_search_results()
        elif screen == "article" or screen == "content":
            draw_content()
        elif screen == "sections":
            draw_sections()
        elif screen == "links":
            draw_links()
        elif screen == "examples":
            draw_examples()
        elif screen == "example_items":
            draw_example_items()
        elif screen == "categories":
            draw_categories()
        elif screen == "help":
            draw_help()
        elif screen == "actions":
            draw_actions()
        stdscr.refresh()

    if initial_document:
        fetch_document(initial_document)
        if initial_sections and current_document is not None:
            screen = "sections"
            status = "Enter opens the full section or example; / filters headings and content."

    while True:
        stdscr.erase()
        if screen == "list":
            draw_list()
        elif screen == "search_results":
            draw_search_results()
        elif screen in {"article", "content"}:
            draw_content()
        elif screen == "sections":
            draw_sections()
        elif screen == "links":
            draw_links()
        elif screen == "examples":
            draw_examples()
        elif screen == "example_items":
            draw_example_items()
        elif screen == "categories":
            draw_categories()
        elif screen == "help":
            draw_help()
        elif screen == "actions":
            draw_actions()
        stdscr.refresh()
        key = stdscr.get_wch()

        if key in ("Q", "\x03"):
            return "quit" if return_to_example_viewer else None

        if screen == "help":
            max_help_offset = max(0, len(help_lines()) - max(1, stdscr.getmaxyx()[0] - 1))
            if is_action(key, 'up'):
                help_offset = max(0, help_offset - 1)
            elif is_action(key, 'down'):
                help_offset = min(max_help_offset, help_offset + 1)
            elif is_action(key, 'page_down') or key == " ":
                help_offset = min(max_help_offset, help_offset + max(1, stdscr.getmaxyx()[0] - 1))
            elif is_action(key, 'page_up') or key == curses.KEY_PPAGE:
                help_offset = max(0, help_offset - max(1, stdscr.getmaxyx()[0] - 1))
            elif key in ("q", "\x1b", "\n", "\r", curses.KEY_ENTER):
                screen = help_return_screen
            continue

        if key in ("?", "h"):
            help_return_screen = screen
            help_offset = 0
            screen = "help"
            continue

        if key == "m" or key == curses.KEY_HOME:
            if return_to_example_viewer:
                return "main"
            if initial_saved_pages:
                try:
                    all_entries = load_sitemap()
                except (HTTPError, URLError, TimeoutError, ET.ParseError, OSError) as exc:
                    status = "Could not load the main documentation list: {}".format(exc)
                    continue
                initial_saved_pages = False
            area = "documentation"
            initial_sections = False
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
            section_return_document_state = None
            section_return_example_state = None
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
            elif is_action(key, 'up'):
                action_selected = max(0, action_selected - 1)
            elif is_action(key, 'down'):
                action_selected = min(len(actions) - 1, action_selected + 1)
            elif key == curses.KEY_HOME or is_action(key, 'home'):
                action_selected = 0
            elif key == curses.KEY_END or is_action(key, 'end'):
                action_selected = len(actions) - 1
            elif key in ("\n", "\r") or key == curses.KEY_ENTER:
                action, _ = actions[action_selected]
                if action != "sections":
                    initial_sections = False
                if action == "quit":
                    return
                if action == "main":
                    if initial_saved_pages:
                        try:
                            all_entries = load_sitemap()
                        except (HTTPError, URLError, TimeoutError, ET.ParseError, OSError) as exc:
                            screen = actions_return_screen
                            status = "Could not load the main documentation list: {}".format(exc)
                            continue
                        initial_saved_pages = False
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
                    screen = actions_return_screen
                    perform_content_search(search_query)
                elif action == "search_examples":
                    example_query = read_prompt("Search examples (keywords): ").strip()
                    kind = read_prompt("Type (all, commands, yaml, scripts, other): ").strip().lower() or "all"
                    screen = actions_return_screen
                    if kind not in {"all", "commands", "yaml", "scripts", "other"}:
                        status = "Unknown example type: {}".format(kind)
                        continue
                    scope_entries = find_area(all_entries, area)
                    if under_path:
                        scope_entries = find_under(scope_entries, under_path)
                    if category and category != "all":
                        scope_entries = find_category(scope_entries, category)
                    open_matching_examples(
                        scope_entries, example_query, kind,
                        "Cross-page examples: {} ({})".format(example_query or "all", kind),
                        actions_return_screen,
                    )
                elif action == "history":
                    try:
                        saved = load_saved_state()["history"]
                    except (OSError, ValueError) as exc:
                        screen = actions_return_screen
                        status = "Could not read history: {}".format(exc)
                        continue
                    documents = [item for item in saved if urlparse(item["url"]).netloc == urlparse(BASE_URL).netloc]
                    query = ""
                    selected = 0
                    list_offset = 0
                    screen = "list"
                    status = "{} pages in history for this documentation version.".format(len(documents))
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
                    section_kind = "all"
                    section_examples = None
                    section_return_screen = "article"
                    section_selected = 0
                    section_offset = 0
                    screen = "sections"
                elif action == "links" and current_document:
                    link_selected = 0
                    link_offset = 0
                    link_filter = ""
                    screen = "links"
                elif action in {"yaml", "commands", "scripts"} and current_document:
                    open_example_list(current_page, current_document["title"], action, "article")
            continue

        if screen == "categories":
            options = [("all", "All documentation")]
            options.extend((name, name.title()) for name in sorted(CATEGORY_PATHS))
            options.append(("modules", "Modules (Kubernetes components)"))
            if key in ("q", "\x1b") or key == curses.KEY_BACKSPACE:
                screen = "list"
            elif is_action(key, 'down'):
                selected = min(selected + 1, len(options) - 1)
            elif is_action(key, 'up'):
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
                    article_return_screen = "list"
                    fetch_document(matches[selected])
                    if screen == "article" and initial_section_results and documents is initial_page_results:
                        section_filter = ""
                        section_kind = "all"
                        section_examples = None
                        section_return_screen = "list"
                        section_selected = 0
                        section_offset = 0
                        screen = "sections"
                        status = "Select a heading or example; Enter opens it; / filters."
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
            elif is_action(key, 'up'):
                selected = max(0, selected - 1)
            elif is_action(key, 'down'):
                selected = min(max(0, len(matches) - 1), selected + 1)
            elif is_action(key, 'page_up') or key == curses.KEY_PPAGE:
                selected = max(0, selected - max(1, stdscr.getmaxyx()[0] - 4))
            elif is_action(key, 'page_down') or key == curses.KEY_NPAGE:
                selected = min(max(0, len(matches) - 1), selected + max(1, stdscr.getmaxyx()[0] - 4))
            elif key == "/":
                perform_content_search(read_prompt("Search page contents: ").strip())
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
                if query:
                    query = ""
                    selected = 0
                    list_offset = 0
                    status = "Search cleared."
                else:
                    return
            elif key in ("x", "y", "z"):
                if matches:
                    try:
                        page = fetch(matches[selected]["url"])
                        kind = {"x": "commands", "y": "yaml", "z": "scripts"}[key]
                        open_example_list(page, matches[selected]["title"], kind, "list")
                    except (HTTPError, URLError, TimeoutError) as exc:
                        status = "Could not load examples: {}".format(exc)
            continue

        if screen == "search_results":
            filtered_results = get_filtered_results()
            if key in ("q", "\x1b", curses.KEY_BACKSPACE, "\b", "\x7f"):
                screen = "list"
                result_filter = ""
                status = "Back to the documentation list."
            elif is_action(key, 'up'):
                result_selected = max(0, result_selected - 1)
                status = get_result_position_text()
            elif is_action(key, 'down'):
                result_selected = min(max(0, len(filtered_results) - 1), result_selected + 1)
                status = get_result_position_text()
            elif key == curses.KEY_PPAGE:
                result_selected = max(0, result_selected - max(1, (stdscr.getmaxyx()[0] - 4) // 2))
                status = get_result_position_text()
            elif key == curses.KEY_NPAGE:
                result_selected = min(max(0, len(filtered_results) - 1), result_selected + max(1, (stdscr.getmaxyx()[0] - 4) // 2))
                status = get_result_position_text()
            elif key == "/":
                new_filter = read_prompt("Additional filter (or empty to clear): ").strip()
                result_filter = new_filter
                result_selected = 0
                result_offset = 0
                if result_filter:
                    status = "Filtering by '{}': {} results (filtered from {})".format(
                        result_filter, len(get_filtered_results()), len(content_results)
                    )
                else:
                    status = "Filter cleared; showing all {} results.".format(len(content_results))
            elif key == "d":
                result_show_snippets = not result_show_snippets
                status = "Details: {}".format("ON (showing snippets)" if result_show_snippets else "OFF (showing titles only)")
            elif key in ("x", "y"):
                matching_pages = {}
                for item in filtered_results:
                    matching_pages.setdefault(item["url"], {
                        "title": item["title"], "path": item["path"], "url": item["url"],
                    })
                kind = "yaml" if key == "y" else "commands"
                label = "YAML" if kind == "yaml" else "Command"
                open_matching_examples(
                    list(matching_pages.values()), "", kind,
                    "{} examples in matching pages".format(label), "search_results",
                )
            elif key in ("\n", "\r", curses.KEY_ENTER) and filtered_results:
                item = filtered_results[result_selected]
                article_return_screen = "search_results"
                fetch_document(item)
                if screen == "article" and item.get("match_term"):
                    search = item["match_term"]
                    search_matches = find_search_matches(search)
                    if not search_matches:
                        search = re.search(r"[\w-]+", search).group()
                        search_matches = find_search_matches(search)
                    current_match = -1
                    if search_matches:
                        focus_match(0)
            continue

        if screen == "sections":
            matches = visible_sections()
            if key in ("\n", "\r") or key == curses.KEY_ENTER:
                if matches:
                    _, heading, section_text, is_example, code_spans = matches[min(section_selected, len(matches) - 1)]
                    set_content(heading, section_text, "content", code_spans)
                    status = "{} from {}. Press q to return to headings.".format(
                        "Example" if is_example else "Section", current_document["title"])
            elif is_action(key, 'up'):
                section_selected = max(0, section_selected - 1)
            elif is_action(key, 'down'):
                section_selected = min(max(0, len(matches) - 1), section_selected + 1)
            elif is_action(key, 'page_up') or key == curses.KEY_PPAGE:
                page_size = max(1, stdscr.getmaxyx()[0] - 2 - section_list_start())
                section_selected = max(0, section_selected - page_size)
                section_offset = max(0, section_offset - page_size)
            elif is_action(key, 'page_down') or key == curses.KEY_NPAGE:
                page_size = max(1, stdscr.getmaxyx()[0] - 2 - section_list_start())
                section_selected = min(max(0, len(matches) - 1), section_selected + page_size)
                section_offset = min(max(0, len(matches) - 1), section_offset + page_size)
            elif key == "/":
                section_filter = read_prompt("Filter headings and content: ").strip()
                section_selected = 0
                section_offset = 0
                status = "Enter opens the full section or example; / changes the filter."
            elif key == "e":
                section_examples = extract_page_examples(current_page, current_document)
                examples_return_screen = "sections"
                example_selected = 0
                screen = "examples"
            elif key == "t":
                kinds = ("all", "yaml", "commands", "scripts", "other")
                section_kind = kinds[(kinds.index(section_kind) + 1) % len(kinds)]
                section_selected = 0
                section_offset = 0
                status = "Showing {} examples{}.".format(
                    section_kind, " and all headings" if section_kind == "all" else "")
            elif key in ("\x1b", curses.KEY_BACKSPACE, "\b", "\x7f"):
                if section_filter:
                    section_filter = ""
                    section_selected = 0
                    section_offset = 0
                else:
                    if initial_sections:
                        return
                    leave_sections()
            elif key == "q":
                if initial_sections:
                    return
                else:
                    leave_sections()
            continue

        if screen == "links":
            matches = visible_links()
            if key in ("\n", "\r") or key == curses.KEY_ENTER:
                if matches:
                    open_link(matches[min(link_selected, len(matches) - 1)])
            elif is_action(key, 'up'):
                link_selected = max(0, link_selected - 1)
            elif is_action(key, 'down'):
                link_selected = min(max(0, len(matches) - 1), link_selected + 1)
            elif is_action(key, 'page_up') or key == curses.KEY_PPAGE:
                link_selected = max(0, link_selected - max(1, stdscr.getmaxyx()[0] - 4))
            elif is_action(key, 'page_down') or key == curses.KEY_NPAGE:
                link_selected = min(max(0, len(matches) - 1), link_selected + max(1, stdscr.getmaxyx()[0] - 4))
            elif key == "/":
                link_filter = read_prompt("Filter links: ").strip()
                link_selected = 0
                link_offset = 0
            elif key in ("\x1b", "q", curses.KEY_BACKSPACE, "\b", "\x7f"):
                screen = "article"
            continue

        if screen == "examples":
            if key in ("\x1b", "q", curses.KEY_BACKSPACE, "\b", "\x7f"):
                screen = examples_return_screen
                if screen == "sections":
                    status = "Returned to headings. Press e to choose example types."
            elif is_action(key, 'up'):
                example_selected = max(0, example_selected - 1)
            elif is_action(key, 'down'):
                example_selected = min(len(example_menu_options()) - 1, example_selected + 1)
            elif key in ("\n", "\r") or key == curses.KEY_ENTER:
                kind = example_menu_options()[example_selected][0]
                if examples_return_screen == "sections":
                    open_section_example_list(kind)
                else:
                    open_example_list(current_page, current_document["title"], kind, "examples")
            continue

        if screen == "example_items":
            matches = visible_example_items()
            item_kind = "section" if example_list_is_sections else "example"
            if key in ("\x1b", "q", curses.KEY_BACKSPACE, "\b", "\x7f"):
                if example_filter_history:
                    example_filter, example_item_selected = example_filter_history.pop()
                    status = "{} matching {}(s).".format(len(visible_example_items()), item_kind)
                    continue
                if return_to_example_viewer:
                    return
                screen = example_return_screen
            elif is_action(key, 'up'):
                example_item_selected = max(0, example_item_selected - 1)
            elif is_action(key, 'down'):
                example_item_selected = min(max(0, len(matches) - 1), example_item_selected + 1)
            elif is_action(key, 'page_up') or key == curses.KEY_PPAGE:
                example_item_selected = max(0, example_item_selected - max(
                    1, stdscr.getmaxyx()[0] - (5 if example_list_is_sections else 4),
                ))
            elif is_action(key, 'page_down') or key == curses.KEY_NPAGE:
                example_item_selected = min(max(0, len(matches) - 1), example_item_selected + max(
                    1, stdscr.getmaxyx()[0] - (5 if example_list_is_sections else 4),
                ))
            elif key == "/":
                new_filter = read_prompt("Filter {}s: ".format(item_kind)).strip()
                if new_filter != example_filter:
                    example_filter_history.append((example_filter, example_item_selected))
                example_filter = new_filter
                example_item_selected = 0
                status = "{} matching {}(s).".format(len(visible_example_items()), item_kind)
            elif key in ("\n", "\r", curses.KEY_ENTER) and matches:
                title, content = matches[example_item_selected]
                detail = example_item_content(content)
                if isinstance(content, dict) and content["kind"] == "section":
                    offset = len(detail) - len(content["content"])
                    code_spans = [(offset + start, offset + end, kind)
                                  for start, end, kind in content.get("code_spans", [])]
                elif isinstance(content, dict):
                    code_spans = search_example_code_span(content)
                else:
                    code_spans = example_string_spans.get(id(content), (None, []))[1]
                set_content(title, detail, code_spans=code_spans)
                status = "Press q to return to the {} list.".format(item_kind)
            continue

        if screen in {"article", "content"}:
            height = stdscr.getmaxyx()[0]
            page_size = max(1, height - 4)
            if key == "l" and screen == "article":
                link_selected = 0
                link_offset = 0
                link_filter = ""
                screen = "links"
            elif is_action(key, 'up'):
                content_scroll = max(0, content_scroll - 1)
            elif is_action(key, 'down'):
                content_scroll += 1
            elif is_action(key, 'page_up') or key == curses.KEY_PPAGE:
                content_scroll = max(0, content_scroll - page_size)
            elif is_action(key, 'page_down') or key == curses.KEY_NPAGE or key == " ":
                content_scroll += page_size
            elif key == "g":
                content_scroll = 0
            elif key == "G":
                content_scroll = max(0, len(content_lines) - page_size)
            elif key == "s" and screen == "article":
                section_filter = ""
                section_kind = "all"
                section_examples = None
                section_return_screen = "article"
                section_selected = 0
                section_offset = 0
                screen = "sections"
            elif key == "s" and screen == "content" and is_section_content():
                if content_stack[-1][0] == "sections":
                    restore_content()
                else:
                    _, item = visible_example_items()[example_item_selected]
                    document = {key: item[key] for key in ("title", "path", "url")}
                    status = "Loading {} ...".format(document["title"])
                    draw()
                    try:
                        page = fetch(document["url"])
                    except (HTTPError, URLError, TimeoutError, OSError) as exc:
                        status = "Could not load page: {}".format(exc)
                        continue
                    section_return_document_state = (current_document, current_page, sections, document_links)
                    section_return_example_state = (
                        example_items, example_item_selected, example_filter, example_filter_history[:],
                        example_return_screen, example_list_title, example_limit, example_failures,
                        example_list_is_sections, examples_return_screen,
                    )
                    current_document, current_page = document, page
                    sections = extract_heading_entries(page, preserve_code=True, include_spans=True,
                                                       include_search_text=True)
                    section_filter = ""
                    section_kind = "all"
                    section_examples = None
                    section_return_screen = "content"
                    section_selected = next(
                        (index for index, (_, heading, _, _, _) in enumerate(visible_sections())
                         if heading == current_title), 0,
                    )
                    section_offset = 0
                    screen = "sections"
                    status = "Enter opens the full section or example; q returns to the selected section."
            elif key == "e" and screen == "article":
                example_selected = 0
                examples_return_screen = "article"
                screen = "examples"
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
            elif key in {"x", "y", "z"} and screen == "article":
                kind = {"x": "commands", "y": "yaml", "z": "scripts"}[key]
                open_example_list(current_page, current_document["title"], kind, "article")
            elif key in ("\x1b", "q", curses.KEY_BACKSPACE, "\b", "\x7f"):
                if screen == "content" and content_stack:
                    restore_content()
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
                        screen = article_return_screen
                        current_document = None


def run_keyboard_browser(entries, category=None, area="documentation", under=None, document=None,
                         initial_examples=None, initial_status=None, initial_page_results=None,
                         initial_saved_pages=False, initial_heading_results=None, initial_sections=False,
                         initial_section_results=False, initial_section_filter=""):
    try:
        curses.wrapper(keyboard_browser, entries, category, area, under, document,
                       initial_examples, initial_status, initial_page_results, False,
                       initial_saved_pages, initial_heading_results, initial_sections, initial_section_results,
                       initial_section_filter)
    except curses.error as exc:
        print("Unable to start the keyboard browser: {}. Try running in a terminal.".format(exc), file=sys.stderr)


def read_document(entries, query, args, section_filter=""):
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
    except (HTTPError, URLError, TimeoutError) as exc:
        print("Unable to load {}: {}".format(document["url"], exc), file=sys.stderr)
        raise SystemExit(1)

    try:
        save_visit(document)
    except (OSError, ValueError) as exc:
        print("Warning: could not save browsing history: {}".format(exc), file=sys.stderr)

    if getattr(args, "sections", False):
        if section_filter:
            needle = normalized_section_text(section_filter)
            sections = [(level, title) for level, title, _, _, search_text
                        in extract_heading_entries(page, include_search_text=True)
                        if needle in normalized_section_text(title) or needle in search_text]
            if not sections:
                print("No sections matching '{}' found in {}.".format(section_filter, document["path"]),
                      file=sys.stderr)
                raise SystemExit(1)
        else:
            sections = extract_sections(page)
        header = "SECTIONS IN: {}\nSOURCE: {}\n{}\n".format(document["title"], document["url"], "-" * 60)
        view_in_less(header + "\n".join("{} {}".format("#" * level, title) for level, title in sections))
        return

    section_query = getattr(args, "section", None)
    if section_query:
        section = extract_section(page, section_query)
        if not section:
            print("No section matching '{}' found in {}.".format(section_query, document["path"]), file=sys.stderr)
            raise SystemExit(1)
        view_in_less(section)
        return

    if getattr(args, "raw_yaml", False):
        blocks, skipped = extract_raw_yaml(page)
        if skipped:
            print("Warning: {} mixed shell/YAML example(s) could not be separated.".format(skipped),
                  file=sys.stderr)
        if not blocks:
            print("No YAML examples found.", file=sys.stderr)
            raise SystemExit(1)
        output = blocks[0]
        for block in blocks[1:]:
            separator = "\n" if re.match(r"^---(?:[ \t]*(?:#.*)?)?(?:\n|$)", block) else "\n---\n"
            output += separator + block
        print(output)
        return

    if getattr(args, "commands", False):
        blocks = extract_code_blocks(page, "commands")
        print(format_command_output(page, blocks))
        return

    body = extract_article(page)
    if getattr(args, "yaml", False):
        blocks = extract_code_blocks(page, "yaml")
        body = "\n\n".join(blocks) if blocks else "No YAML examples found."
    header = "{} {}\n{} {}\n{} '/' to search | 'n' next match | 'q' quit\n{}\n".format(
        colorize("DOCUMENT:"),
        document["title"],
        colorize("SOURCE:"),
        document["url"],
        colorize("CONTROLS:"),
        "-" * 60,
    )
    view_in_less(header + body)


class ExampleTypeAction(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        namespace.example_type_explicit = True


def build_parser():
    parser = argparse.ArgumentParser(
        usage="%(prog)s [OPTIONS] [TOPIC]",
        description="Read Kubernetes documentation from the terminal.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(
            """\
            Examples:
              k8s-doc init               # Optionally warm the page cache
              k8s-doc --find pod
              k8s-doc --find "static pod create" --full-text
              k8s-doc --yaml deployment
              k8s-doc --commands kubeadm
              k8s-doc --services -l -n 10
              k8s-doc --search "kubelet" -type scripts

            While reading pages or keyword example results: g = beginning, G = end.
            For workflows and keyboard shortcuts: k8s-doc --guide
            Repository: {repository}
            """
        ).format(repository=REPOSITORY_URL),
    )

    # POSITIONAL ARGUMENTS
    parser.add_argument(
        "topic",
        nargs="?",
        help="topic name, slug, /docs/ path, or URL (or 'init' to initialize cache)",
    )

    # INFORMATION OPTIONS
    info_group = parser.add_argument_group('information', 'Display help and version information')
    info_group.add_argument("--guide", action="store_true", help="print complete user guide and exit")
    info_group.add_argument("--version", action="version", version=f"k8s-doc {VERSION}", help="show the k8s-doc application version and exit")

    # CACHE & INITIALIZATION
    cache_group = parser.add_argument_group('cache & initialization', 'Set up and manage documentation cache')
    cache_group.add_argument(
        "--init",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    cache_group.add_argument("--refresh", action="store_true", help="refresh sitemap and pages needed for this operation")
    cache_group.add_argument("--cache-info", action="store_true", help="show cache size and cached page count, then exit")
    cache_group.add_argument(
        "--cache-days", metavar="DAYS", type=cache_days_argument,
        help="set normal cache expiry in days, or use 'default' to restore defaults",
    )
    cache_group.add_argument("--clear-cache", action="store_true", help="delete cached pages and sitemap")
    cache_group.add_argument("--no-page-cache", action="store_true", help="fetch pages without caching (this search only)")

    # SEARCH OPTIONS
    search_group = parser.add_argument_group('search', 'Search documentation by topic, path, or content')
    search_group.add_argument(
        "-f",
        "--find",
        metavar="QUERY",
        help="search documentation titles and paths (combine with --area, --category, --under to narrow search)",
    )
    search_group.add_argument(
        "--full-text",
        action="store_true",
        help='search page content (slower first run); example: --find "static pod create" --full-text',
    )
    search_group.add_argument(
        "-l",
        "--list",
        nargs="?",
        const="",
        metavar="QUERY",
        help="list documentation pages, optionally filtered by QUERY (interactive in a terminal)",
    )

    # FILTERS & SCOPING
    filter_group = parser.add_argument_group('filters & scoping', 'Narrow searches to specific areas or sections')
    filter_group.add_argument(
        "--area",
        choices=DOC_AREAS,
        help="filter by documentation tab: 'concepts' (theory), 'tasks' (how-tos), 'reference' (API), 'tutorials', or 'documentation' (index)",
    )
    filter_group.add_argument(
        "--under",
        metavar="PATH",
        help="filter to pages under a specific /docs/ path (e.g., /docs/tasks/administer-cluster/)",
    )
    filter_group.add_argument("-n", "--number", type=int, default=None, metavar="COUNT", help="result limit: 0=all; default 100, or all for -y/-c keyword searches")

    # CATEGORIES
    category_group = parser.add_argument_group('categories', 'Browse specific topic areas')
    category_options = category_group.add_mutually_exclusive_group()
    category_options.add_argument(
        "--category",
        choices=sorted(set(CATEGORY_PATHS) | {"modules"}),
        help="browse a documentation category (or use shortcuts below)",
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
        help="Kubernetes system components (kube-apiserver, kubelet, kube-proxy, etc.)",
    )

    # EXAMPLES
    examples_group = parser.add_argument_group('examples', 'Extract YAML, kubectl commands, and scripts')
    examples_group.add_argument(
        "-y",
        "--yaml",
        action="store_true",
        help="search YAML examples by keyword, or show YAML from a specific /docs/ path",
    )
    examples_group.add_argument(
        "-c",
        "--commands",
        action="store_true",
        help="search kubectl/system command examples by keyword, or show all from a specific /docs/ path",
    )
    examples_group.add_argument(
        "-r",
        "--raw-yaml",
        action="store_true",
        help="browse YAML examples in a terminal; print page YAML when redirected",
    )
    examples_group.add_argument(
        "--search",
        dest="search_examples",
        metavar="QUERY",
        help="search examples across pages (interactive in a terminal; plain text when piped)",
    )
    examples_group.add_argument(
        "--search-examples",
        dest="search_examples",
        default=argparse.SUPPRESS,
        help=argparse.SUPPRESS,
    )
    parser.set_defaults(example_type_explicit=False)
    examples_group.add_argument(
        "-type",
        dest="example_type",
        action=ExampleTypeAction,
        choices=("all", "commands", "yaml", "scripts", "other"),
        default="all",
        help="filter --search examples or --sections headings by type",
    )
    examples_group.add_argument(
        "--example-type",
        dest="example_type",
        action=ExampleTypeAction,
        choices=("all", "commands", "yaml", "scripts", "other"),
        default=argparse.SUPPRESS,
        help=argparse.SUPPRESS,
    )

    # DOCUMENT DISPLAY
    display_group = parser.add_argument_group('document display', 'Control how documents are displayed')
    display_group.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    display_group.add_argument(
        "-s",
        "--sections",
        action="store_true",
        help="list headings; optionally search contents with --sections QUERY /docs/PATH",
    )
    display_group.add_argument(
        "--section",
        metavar="NAME",
        help="find headings across pages, or show a matching section or content in TOPIC",
    )
    display_group.add_argument("--no-color", action="store_true", help="disable colored terminal output")

    # DOCUMENTATION VERSIONS & OFFLINE
    version_group = parser.add_argument_group('documentation versions & offline', 'Select official Kubernetes documentation or browse offline')
    version_options = version_group.add_mutually_exclusive_group()
    version_options.add_argument(
        "--doc-version",
        metavar="VERSION",
        help="use an archived official Kubernetes documentation version, e.g. 1.34 (not the k8s-doc application version)",
    )
    version_group.add_argument(
        "--download-all",
        action="store_true",
        help="download all pages for offline use (then use --offline)",
    )
    version_group.add_argument(
        "--offline",
        action="store_true",
        help="browse downloaded documentation without internet (run --download-all first)",
    )

    # SAVED CONTENT
    saved_group = parser.add_argument_group('saved content', 'View browsing history')
    saved_group.add_argument("--history", action="store_true", help="list recently viewed pages")

    return parser


def parse_cli_args(parser, argv=None):
    args, remaining = parser.parse_known_args(argv)
    initial_section_filter = ""
    if remaining:
        if (args.sections and args.topic and not args.topic.startswith(("/docs/", "http://", "https://"))
                and remaining[-1].startswith(("/docs/", "http://", "https://"))
                and all(not word.startswith(("-", "/docs/", "http://", "https://")) for word in remaining[:-1])):
            if (args.example_type_explicit or args.section is not None or args.find is not None
                    or args.list is not None or args.search_examples is not None
                    or args.yaml or args.commands or args.raw_yaml):
                parser.error("--sections HEADING PATH cannot be combined with other search or content options")
            initial_section_filter = " ".join([args.topic] + remaining[:-1]).strip()
            if not initial_section_filter:
                parser.error("--sections HEADING PATH requires a non-empty heading filter")
            args.topic = remaining[-1]
        elif (args.section is not None and not args.sections and args.topic
              and not args.topic.startswith(("-", "/docs/", "http://", "https://"))
              and remaining[-1].startswith(("/docs/", "http://", "https://"))
              and all(not word.startswith(("-", "/docs/", "http://", "https://")) for word in remaining[:-1])):
            args.section = " ".join([args.section, args.topic] + remaining[:-1])
            args.topic = remaining[-1]
        elif (args.yaml or args.commands or args.raw_yaml or (args.sections and args.example_type_explicit)) and args.topic and not args.topic.startswith(("/docs/", "http://", "https://")) and all(
            not word.startswith("-") for word in remaining
        ):
            args.topic = " ".join([args.topic] + remaining)
        else:
            parser.error("unrecognized arguments: {}".format(" ".join(remaining)))
    return args, initial_section_filter


def main():
    global BASE_URL, SITEMAP_URL, CACHE_FILE, PAGE_CACHE_BYPASS, PAGE_CACHE_REFRESH, OFFLINE, NO_COLOR
    global CACHE_SECONDS, PAGE_CACHE_TTL, CONTENT_INDEX_TTL
    parser = build_parser()
    args, initial_section_filter = parse_cli_args(parser)

    # Set global NO_COLOR flag
    NO_COLOR = getattr(args, 'no_color', False)

    if args.cache_days is not None:
        defaults = parser.parse_args([])
        if any(value != getattr(defaults, name) for name, value in vars(args).items() if name != "cache_days"):
            parser.error("--cache-days must be used on its own")
        days = None if args.cache_days == "default" else args.cache_days
        try:
            write_json_atomic(cache_settings_path(), {"days": days})
        except OSError as exc:
            print("Unable to save cache settings: {}".format(exc), file=sys.stderr)
            raise SystemExit(1)
        if days is None:
            print("Restored default cache expiry: sitemap 1 day; pages and indexes 7 days.")
        else:
            print("Normal cache expiry set to {} days. Offline downloads are unchanged.".format(days))
        return

    if args.guide:
        print(USER_GUIDE)
        return

    try:
        cache_days = load_cache_days()
    except (OSError, ValueError, UnicodeError) as exc:
        print(
            "Unable to load cache settings: {}. Run --cache-days DAYS or --cache-days default to repair.".format(exc),
            file=sys.stderr,
        )
        raise SystemExit(1)
    CACHE_SECONDS = cache_days * 86400 if cache_days is not None else DEFAULT_CACHE_SECONDS
    PAGE_CACHE_TTL = cache_days * 86400 if cache_days is not None else DEFAULT_PAGE_CACHE_TTL
    CONTENT_INDEX_TTL = cache_days * 86400 if cache_days is not None else DEFAULT_CONTENT_INDEX_TTL

    terminal = sys.stdin.isatty() and sys.stdout.isatty()
    raw_yaml_terminal = bool(args.raw_yaml and terminal and not args.interactive and args.topic)
    raw_yaml_keyword_search = bool(raw_yaml_terminal and not args.topic.startswith(("/docs/", "http://", "https://")))
    yaml_keyword_search = bool(
        (args.yaml or raw_yaml_keyword_search) and not args.interactive and args.topic
        and not args.topic.startswith(("/docs/", "http://", "https://"))
    )
    command_keyword_search = bool(
        args.commands and not args.interactive and args.topic
        and not args.topic.startswith(("/docs/", "http://", "https://"))
    )
    keyword_search = yaml_keyword_search or command_keyword_search
    if args.number is None:
        args.number = 0 if keyword_search else 100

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
        print("Search index cache: {}".format(format_bytes(content_index_bytes)))
        print("Total cache size: {}".format(format_bytes(page_bytes + sitemap_bytes + content_index_bytes)))
        for label, seconds in (("Sitemap cache", CACHE_SECONDS), ("Page cache", PAGE_CACHE_TTL),
                               ("Search index", CONTENT_INDEX_TTL)):
            days = seconds // 86400
            print("{} expiry: {} day{}".format(label, days, "" if days == 1 else "s"))
        return

    initialize = args.init or (args.topic and args.topic.lower() == "init")
    if args.number < 0:
        parser.error("--number must be 0 or greater")
    if args.example_type_explicit and args.search_examples is None and not args.sections:
        parser.error("-type requires --search or --sections")
    if args.sections and args.example_type_explicit and (
        args.section or args.find or args.list is not None or args.raw_yaml or args.yaml or args.commands
    ):
        parser.error("--sections with -type cannot be combined with other search or content options")
    if (args.yaml or args.raw_yaml) and not args.topic and not args.interactive:
        parser.error("--yaml/--raw-yaml requires keywords or a documentation path")
    if keyword_search and (
        not args.topic.strip() or args.find or args.list is not None
        or args.sections or args.section or (args.raw_yaml and not raw_yaml_keyword_search)
        or (args.commands and (args.yaml or args.raw_yaml)) or (args.yaml and args.raw_yaml)
    ):
        parser.error("--yaml/--commands KEYWORDS cannot be empty or combined with other search or page content options")
    if args.sections and not args.topic:
        parser.error("--sections requires a documentation topic or path")
    if args.section is not None and not args.section.strip():
        parser.error("--section requires a non-empty heading search")
    if args.section and not args.topic and (
        args.find or args.list is not None or args.search_examples is not None
        or args.yaml or args.commands or args.raw_yaml or args.sections
    ):
        parser.error("global --section cannot be combined with other search or page content options")
    if args.offline and (args.download_all or args.refresh or args.no_page_cache):
        parser.error("--offline cannot be combined with --download-all, --refresh or --no-page-cache")
    if initialize and (args.offline or args.no_page_cache or args.download_all):
        parser.error("init cannot be combined with --offline, --no-page-cache or --download-all")
    if initialize and (
        args.area or args.under or args.category or args.find or args.list is not None
        or args.search_examples is not None or args.interactive or args.history
        or args.sections or args.section or args.raw_yaml or args.yaml or args.commands
        or (args.topic and args.topic.lower() != "init")
    ):
        parser.error("init warms the full page cache; omit search and browsing options")
    if args.download_all and (args.area or args.under or args.category):
        parser.error("--download-all downloads the entire documentation set; omit area, category and subtree filters")
    if args.download_all and (
        args.search_examples is not None or args.find or args.list is not None or args.topic
        or args.interactive or args.history
        or args.sections or args.section or args.raw_yaml or args.yaml or args.commands
    ):
        parser.error("--download-all cannot be combined with search, browsing or saved-page options")
    if args.history and (
        args.search_examples is not None or args.find or args.list is not None or args.topic or args.interactive
        or args.sections or args.section or args.raw_yaml or args.yaml or args.commands
    ):
        parser.error("--history cannot be combined with search or browsing options")
    if args.search_examples is not None and (
        args.find or args.list is not None or args.topic or args.interactive
        or args.sections or args.section or args.raw_yaml or args.yaml or args.commands
    ):
        parser.error("--search cannot be combined with document browsing or page content options")
    if args.full_text and not args.find:
        parser.error('--full-text requires --find QUERY; example: --find "static pod create" --full-text')
    if args.interactive and args.full_text:
        parser.error(
            "--full-text is a command-line search option; use the interactive browser's "
            "actions menu to search page content"
        )

    PAGE_CACHE_BYPASS = args.no_page_cache
    PAGE_CACHE_REFRESH = args.refresh
    OFFLINE = args.offline

    try:
        version = documentation_version(args.doc_version) if args.doc_version else None
    except ValueError as exc:
        print("Unable to select documentation version: {}".format(exc), file=sys.stderr)
        raise SystemExit(1)
    if version:
        BASE_URL = "https://{}.docs.kubernetes.io".format(version)
        SITEMAP_URL = BASE_URL + "/sitemap.xml"
        CACHE_FILE = os.path.join(CACHE_DIR, "sitemap-{}.json".format(version))

    if initialize:
        try:
            entries = load_sitemap(refresh=args.refresh)
            show_progress = sys.stderr.isatty() and bool(entries)
            if show_progress:
                report_terminal_progress("Caching pages", 0, len(entries))
            try:
                fetched, skipped, failures = initialize_page_cache(
                    entries, refresh=args.refresh,
                    progress=(lambda number, total, _entry: report_terminal_progress(
                        "Caching pages", number, total
                    )) if show_progress else None,
                )
            finally:
                if show_progress:
                    print(file=sys.stderr)
        except (HTTPError, URLError, TimeoutError, ET.ParseError, OSError, ValueError) as exc:
            print("Unable to initialize the page cache: {}".format(exc), file=sys.stderr)
            raise SystemExit(1)
        pages, _, _, _ = page_cache_stats()
        print("Downloaded {} pages; reused {} cached pages. {} pages currently retained.".format(
            fetched, skipped, pages,
        ))
        if failures:
            try:
                os.makedirs(CACHE_DIR, exist_ok=True)
                with open(os.path.join(CACHE_DIR, "init-errors.log"), "a", encoding="utf-8") as log:
                    for url, error in failures:
                        log.write("{}: {}\n".format(url, error))
            except OSError as exc:
                print("Unable to write initialization error log: {}".format(exc), file=sys.stderr)
                for url, error in failures:
                    print("Failed to cache {}: {}".format(url, error), file=sys.stderr)
            raise SystemExit(1)
        return

    if args.history:
        try:
            saved = load_saved_state()["history"]
        except (OSError, ValueError) as exc:
            print("Unable to read history: {}".format(exc), file=sys.stderr)
            raise SystemExit(1)
        saved = [item for item in saved if urlparse(item["url"]).netloc == urlparse(BASE_URL).netloc]
        if args.area:
            saved = find_area(saved, args.area)
        if args.category:
            saved = find_category(saved, args.category)
        if args.under:
            try:
                saved = find_under(saved, args.under)
            except ValueError as exc:
                parser.error(str(exc))
        if sys.stdin.isatty() and sys.stdout.isatty():
            shown = saved if args.number == 0 else saved[:args.number]
            run_keyboard_browser(
                saved, initial_page_results=shown, initial_saved_pages=True,
                initial_status="History: showing {} of {} pages".format(len(shown), len(saved)),
            )
        else:
            print_document_list(saved, args.number)
        return

    if (keyword_search or args.search_examples is not None) and sys.stdin.isatty() and sys.stdout.isatty():
        print("Loading results for '{}'...".format(
            args.topic if keyword_search else args.search_examples
        ), file=sys.stderr, flush=True)

    try:
        entries = load_sitemap(refresh=args.refresh)
    except (HTTPError, URLError, TimeoutError, ET.ParseError) as exc:
        print("Unable to load the Kubernetes documentation index: {}".format(exc), file=sys.stderr)
        raise SystemExit(1)

    all_entries = entries
    if args.download_all:
        show_progress = sys.stderr.isatty()
        def report_download_progress(number, total, _entry):
            report_terminal_progress("Downloading", number, total)
        try:
            if show_progress and entries:
                report_download_progress(0, len(entries), None)
            try:
                failures, available = download_offline_docs(
                    entries, args.refresh, report_download_progress if show_progress else None,
                )
            finally:
                if show_progress and entries:
                    print(file=sys.stderr)
        except (OSError, ValueError) as exc:
            print("Unable to save offline documentation: {}".format(exc), file=sys.stderr)
            raise SystemExit(1)
        if failures:
            log_path = os.path.join(offline_directory(), "download-errors.log")
            log_written = False
            try:
                os.makedirs(offline_directory(), exist_ok=True)
                with open(log_path, "a", encoding="utf-8") as log:
                    for url, error in failures:
                        log.write("{}: {}\n".format(url, error))
                log_written = True
            except OSError as exc:
                print("Unable to write offline download error log: {}".format(exc), file=sys.stderr)
            print(
                "Download incomplete: {} of {} pages available; {} requests failed. "
                "{}Retry --download-all to resume.".format(
                    available, len(entries), len(failures),
                    "You can browse available pages with --offline. " if available else "",
                ),
                file=sys.stderr,
            )
            for url, error in (failures[:3] if log_written else failures):
                print("Failed: {}\n  Reason: {}".format(url, error), file=sys.stderr)
            if log_written:
                if len(failures) > 3:
                    print("{} more failed requests; see the error log.".format(len(failures) - 3),
                          file=sys.stderr)
                print("Failure details: {}".format(log_path), file=sys.stderr)
            raise SystemExit(1)
        print("Downloaded {} pages for offline use to {}.".format(len(entries), offline_directory()))
        return
    if args.under:
        try:
            find_under(entries, args.under)
        except ValueError as exc:
            parser.error(str(exc))

    if args.interactive and not (args.section or args.sections):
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

    def browse_page_results(results, label):
        shown = results if args.number == 0 else results[:args.number]
        status = "Showing {} of {} pages{}.".format(
            len(shown), len(results), " for " + label if label else "",
        )
        run_keyboard_browser(
            all_entries, args.category, args.area or "documentation", under=args.under,
            initial_status=status, initial_page_results=shown,
        )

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

        if not args.find and args.list is None and not args.topic and args.search_examples is None and not args.section:
            if sys.stdin.isatty() and sys.stdout.isatty():
                browse_page_results(entries, "category '{}'".format(args.category))
            else:
                print("{} documentation pages in category '{}':".format(len(entries), args.category))
                print_document_list(entries, args.number)
            return

    if args.under and not entries:
        print(
            "No documentation pages found under '{}'.".format(args.under),
            file=sys.stderr,
        )
        raise SystemExit(1)

    if args.under and not args.find and args.list is None and not args.topic and args.search_examples is None and not args.section:
        scope = args.under.rstrip("/").rsplit("/", 1)[-1].replace("-", " ").title()
        if sys.stdin.isatty() and sys.stdout.isatty():
            browse_page_results(entries, "path '{}'".format(args.under))
        else:
            print("{} documentation pages in '{}':".format(len(entries), scope))
            print_document_list(entries, args.number)
        return

    if args.area and not args.find and args.list is None and not args.topic and args.search_examples is None and not args.section:
        if sys.stdin.isatty() and sys.stdout.isatty():
            browse_page_results(entries, "area '{}'".format(args.area))
        else:
            print("{} documentation pages in '{}':".format(len(entries), args.area.title()))
            print_document_list(entries, args.number)
        return

    typed_sections = args.sections and args.example_type_explicit
    if (args.section and not args.topic) or typed_sections:
        query = args.topic if typed_sections else args.section.strip()
        heading_entries = entries
        if typed_sections:
            if args.topic.startswith(("/docs/", "http://", "https://")):
                document = resolve_document(entries, args.topic)
                heading_entries = [entry for entry in entries if entry["path"].rstrip("/") == document["path"].rstrip("/")]
            else:
                heading_entries = find_documents(entries, args.topic)
            if not heading_entries:
                print("No documentation pages found for '{}'.".format(args.topic), file=sys.stderr)
                raise SystemExit(1)
        print("Searching headings in {} pages; Ctrl-C cancels.".format(len(heading_entries)), file=sys.stderr)
        try:
            interactive_headings = sys.stdin.isatty() and sys.stdout.isatty()
            if typed_sections:
                matches, failures = search_headings(heading_entries, "", args.example_type,
                                                   **({"preserve_code": True} if interactive_headings else {}))
            else:
                matches, failures = search_headings(heading_entries, query,
                                                   **({"preserve_code": True} if interactive_headings else {}))
        except KeyboardInterrupt:
            print("\nHeading search cancelled.", file=sys.stderr)
            raise SystemExit(130)
        except OSError as exc:
            print("Unable to search headings: {}".format(exc), file=sys.stderr)
            raise SystemExit(1)
        if failures:
            print("{} pages could not be fetched; section results are incomplete.".format(len(failures)), file=sys.stderr)
            for url, error in failures[:3]:
                print("  {}: {}".format(url, error), file=sys.stderr)
        if sys.stdin.isatty() and sys.stdout.isatty():
            run_keyboard_browser(
                all_entries, args.category, args.area or "documentation", args.under,
                initial_heading_results={
                    "matches": matches, "limit": args.number, "failures": len(failures),
                    "title": ("Sections with {}: {}".format(args.example_type, query)
                              if typed_sections else "Sections: {}".format(query)),
                },
            )
        elif matches:
            shown = matches if args.number == 0 else matches[:args.number]
            for item in shown:
                print("{} | {} | {}\n{}\n\n{}".format(
                    item["heading"], item["title"], item["path"], item["url"], item["content"],
                ))
            if len(shown) < len(matches):
                print("Showing {} of {} sections; use --number 0 for all.".format(len(shown), len(matches)), file=sys.stderr)
        else:
            print("No matching headings found for '{}'.".format(query), file=sys.stderr)
            if failures:
                raise SystemExit(1)
        return

    raw_yaml_page_search = raw_yaml_terminal and not raw_yaml_keyword_search
    if args.search_examples is not None or keyword_search or raw_yaml_page_search:
        example_query = args.topic if keyword_search else ("" if raw_yaml_page_search else args.search_examples)
        example_kind = ("yaml" if yaml_keyword_search or raw_yaml_page_search else "commands") if (
            keyword_search or raw_yaml_page_search
        ) else args.example_type
        search_kind = "commands_scripts" if command_keyword_search else example_kind
        search_entries = entries
        if raw_yaml_page_search:
            document = resolve_document(entries, args.topic)
            if document is None:
                read_document(entries, args.topic, args)
                return
            search_entries = [document]
        try:
            matches, failures, _ = search_examples(
                search_entries, example_query, search_kind, args.refresh,
                **({"include_page_text": True} if keyword_search else {}),
            )
        except KeyboardInterrupt:
            print("\nSearch cancelled; no partial index was saved.", file=sys.stderr)
            raise SystemExit(130)
        except OSError as exc:
            print("Unable to save example index: {}".format(exc), file=sys.stderr)
            raise SystemExit(1)
        if raw_yaml_page_search and failures:
            print("Unable to load YAML examples from {}.".format(search_entries[0]["url"]), file=sys.stderr)
            raise SystemExit(1)
        interactive_examples = sys.stdin.isatty() and sys.stdout.isatty()
        if failures and not interactive_examples:
            print("{} pages could not be fetched; results are incomplete.".format(failures), file=sys.stderr)
        if not matches and not interactive_examples:
            if keyword_search:
                print("No matching {} examples found for '{}'.".format(
                    "YAML" if yaml_keyword_search else "command", example_query,
                ))
                if failures:
                    raise SystemExit(1)
                return
            print("No matching examples found for '{}'.".format(example_query), file=sys.stderr)
            raise SystemExit(1)
        if interactive_examples and args.search_examples is not None:
            scope = []
            if args.category:
                scope.append("category: " + args.category)
            if args.area:
                scope.append("area: " + args.area)
            if args.under:
                scope.append("under: " + args.under)
            title = "Examples: {}{} | '{}'".format(
                example_kind, " | " + " | ".join(scope) if scope else "", example_query,
            )
            run_keyboard_browser(
                all_entries, args.category, args.area or "documentation", args.under,
                initial_examples={
                    "matches": matches, "title": title, "limit": args.number,
                    "failures": failures,
                },
            )
        elif interactive_examples:
            try:
                action = curses.wrapper(
                    example_search_browser, matches, example_query, args.number, args.refresh, failures,
                    example_kind, search_entries,
                )
            except curses.error as exc:
                print("Unable to start the results browser: {}.".format(exc), file=sys.stderr)
                raise SystemExit(1)
            if action == "main":
                run_keyboard_browser(all_entries)
        else:
            shown = matches if args.number == 0 else matches[:args.number]
            output = "\n\n---\n\n".join(format_search_example(item) for item in shown) + "\n"
            if len(shown) < len(matches):
                print("Showing {} of {} examples; use --number 0 for all.".format(len(shown), len(matches)), file=sys.stderr)
            if yaml_keyword_search or ("\033[" in output and sys.stdout.isatty()):
                view_in_less(output)
            else:
                print(output, end="")
        return

    if args.find:
        if args.full_text:
            try:
                matches, indexed_count, failures, _ = search_document_content(
                    entries,
                    args.find,
                    refresh=args.refresh,
                )
            except OSError as exc:
                print("Unable to save the full-text search index: {}".format(exc), file=sys.stderr)
                raise SystemExit(1)

            if failures:
                print(
                    "Full-text search checked {} pages; {} pages could not be fetched. "
                    "Results may be incomplete, and the partial index was not saved.".format(
                        indexed_count, failures
                    ),
                    file=sys.stderr,
                )
        else:
            matches = find_documents(entries, args.find)
        if not matches:
            print("No topics found for '{}'.".format(args.find), file=sys.stderr)
            raise SystemExit(1)
        
        if sys.stdin.isatty() and sys.stdout.isatty():
            browse_page_results(matches, "'{}'".format(args.find))
        else:
            print_document_list(matches, args.number)
        return

    if args.list is not None:
        matches = find_documents(entries, args.list) if args.list else entries
        if not matches:
            print("No topics found for '{}'.".format(args.list), file=sys.stderr)
            raise SystemExit(1)
        
        if sys.stdin.isatty() and sys.stdout.isatty():
            browse_page_results(matches, "'{}'".format(args.list) if args.list else "")
        else:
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
    if args.sections and not args.example_type_explicit and sys.stdin.isatty() and sys.stdout.isatty():
        initial_document = resolve_document(entries, args.topic)
        if initial_document is None:
            matches = find_documents(entries, args.topic)
            if not matches:
                read_document(entries, args.topic, args)
                return
            shown = matches if args.number == 0 else matches[:args.number]
            run_keyboard_browser(
                all_entries, args.category, args.area or "documentation", args.under,
                initial_status="{} of {} pages match '{}'; Enter opens sections.".format(
                    len(shown), len(matches), args.topic),
                initial_page_results=shown, initial_section_results=True,
            )
            return
        run_keyboard_browser(
            all_entries, args.category, args.area or "documentation", args.under,
            initial_document, initial_sections=True, initial_section_filter=initial_section_filter,
        )
        return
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

    read_document(entries, args.topic, args, initial_section_filter)


if __name__ == "__main__":
    main()
