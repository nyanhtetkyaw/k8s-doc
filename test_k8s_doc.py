import gzip
import importlib.util
import io
import json
import pathlib
import shlex
import shutil
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError


SCRIPT = pathlib.Path(__file__).parents[1] / "k8s-doc.py"
SPEC = importlib.util.spec_from_file_location("k8s_doc", SCRIPT)
k8s_doc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(k8s_doc)


class FakeScreen:
    def __init__(self, keys, height=12, width=100, poll_keys=()):
        self.keys = iter(keys)
        self.height = height
        self.width = width
        self.frames = []
        self.attributes = []
        self.poll_keys = iter(poll_keys)
        self.nonblocking = False

    def keypad(self, enabled):
        pass

    def getmaxyx(self):
        return self.height, self.width

    def erase(self):
        self.frames.append([])
        self.attributes.append([])

    def addnstr(self, y, x, text, count, attr=0):
        self.frames[-1].append((y, text[:count]))
        self.attributes[-1].append((y, x, text[:count], attr))

    def refresh(self):
        pass

    def get_wch(self):
        if self.nonblocking:
            return next(self.poll_keys, None) or self.no_input()
        return next(self.keys)

    def no_input(self):
        raise k8s_doc.curses.error()

    def timeout(self, delay):
        self.nonblocking = delay == 0

    def move(self, y, x):
        pass

    def clrtoeol(self):
        pass


DOCUMENT = {
    "title": "Pods",
    "path": "/docs/concepts/workloads/pods/",
    "url": "https://kubernetes.io/docs/concepts/workloads/pods/",
}
PAGE = (
    "<main><h1>Pods</h1><p>Overview of pods.</p>"
    + "".join("<h2>Section {}</h2><p>Details {}</p>".format(i, i) for i in range(15))
    + '<pre><code class="language-yaml">replicas: 2</code></pre>'
    + '<p>Use --namespace to select a namespace.</p>'
    + '<pre><code class="language-bash">kubectl get pods --namespace demo</code></pre>'
    + '<p>Inspect a node.</p>'
    + '<pre><code class="language-bash">kubectl get nodes</code></pre>'
    + '<a href="/docs/concepts/services-networking/service/">Service</a></main>'
)


def run_browser(screen, initial_document=DOCUMENT, page=PAGE, entries=None, initial_sections=False):
    with patch.object(k8s_doc.curses, "curs_set"):
        with patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair):
            with patch.object(k8s_doc, "fetch", return_value=page):
                with patch.object(k8s_doc, "save_visit"):
                    k8s_doc.keyboard_browser(screen, entries or [DOCUMENT], initial_document=initial_document,
                                             initial_sections=initial_sections)
    return screen_frames(screen)


def screen_frames(screen):
    frames = []
    for frame in screen.attributes:
        rows = {}
        for y, x, text, _ in frame:
            row = rows.setdefault(y, [])
            if len(row) < x + len(text):
                row.extend(" " * (x + len(text) - len(row)))
            row[x:x + len(text)] = text
        frames.append("\n".join("".join(rows[y]).rstrip() for y in sorted(rows)))
    return frames


class InteractiveTests(unittest.TestCase):
    def test_sections_filter_searches_body_and_opens_full_section(self):
        page = ('<main><h1>Overview</h1><p>Unrelated.</p>'
                '<h2>Scheduling</h2><p>The scheduler\nchooses a suitable node.</p>'
                '<h2>Networking</h2><p>Connections.</p></main>')
        screen = FakeScreen(["/", *"SCHEDULER chooses a suitable node", "\n",
                             "\n", "q", "\x1b", "Q"], height=24, width=120)
        frames = run_browser(screen, page=page, initial_sections=True)
        filtered = next(frame for frame in frames
                        if "Filter: SCHEDULER chooses a suitable node" in frame)
        self.assertIn("Scheduling", filtered)
        self.assertNotIn("Overview", filtered)
        self.assertNotIn("Networking", filtered)
        self.assertTrue(any("Section from Pods" in frame and "suitable node" in frame for frame in frames))
        self.assertIn("Networking", frames[-1])

    def test_sections_body_filter_combines_with_example_type(self):
        page = ('<main><h1>Overview</h1><h2>Scheduling</h2>'
                '<p>The scheduler chooses a suitable node.</p>'
                '<pre><code class="language-yaml">kind: Pod</code></pre>'
                '<h2>Other</h2><pre><code class="language-yaml">kind: Service</code></pre></main>')
        screen = FakeScreen(["/", *"suitable node", "\n", "t", "Q"], height=24, width=120)
        filtered = run_browser(screen, page=page, initial_sections=True)[-1]
        self.assertIn("Type: yaml", filtered)
        self.assertIn("Scheduling", filtered)
        self.assertIn("[YAML] kind: Pod", filtered)
        self.assertNotIn("Other", filtered)

    def test_main_banner_right_aligns_repository_when_it_fits(self):
        for width in (35, 80, 120):
            with self.subTest(width=width):
                frames = run_browser(FakeScreen(["Q"], height=20, width=width), initial_document=None)
                header = frames[-1].splitlines()[0]
                self.assertIn("k8s-doc  |  1 result", header)
                if width == 35:
                    self.assertNotIn(k8s_doc.REPOSITORY_URL, header)
                else:
                    self.assertTrue(header.endswith(k8s_doc.REPOSITORY_URL))
                    self.assertEqual(len(header), width - 1)

    def test_example_list_renders_details_only_when_needed_and_filters_options(self):
        item = dict(DOCUMENT, heading="Inspect", kind="commands", content="kubectl get pods",
                    description="List pods", options=[("--context", "Choose a cluster")],
                    usage=["kubectl get pods [flags]"])
        initial = {"matches": [item], "title": "Examples", "limit": 0, "failures": 0}
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
             patch.object(k8s_doc, "format_search_example", wraps=k8s_doc.format_search_example) as formatter:
            k8s_doc.keyboard_browser(FakeScreen(["Q"], height=25, width=120),
                                     [DOCUMENT], initial_examples=initial)
            formatter.assert_not_called()
            screen = FakeScreen(["/", *"--context", "\n", "\n", "q", "q", "Q"], height=25, width=120)
            k8s_doc.keyboard_browser(screen, [DOCUMENT], initial_examples=initial)
            self.assertEqual(formatter.call_count, 2)
            self.assertFalse(formatter.call_args_list[0].kwargs["include_details"])
            self.assertEqual(formatter.call_args_list[1].args, (item,))
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertTrue(any("Filter: --context | 1 results" in frame for frame in frames))
        self.assertTrue(any("Choose a cluster" in frame for frame in frames))

    def test_filtered_example_navigation_reuses_matches_and_shared_references(self):
        options = [("--shared-flag", "A shared option")]
        usage = ["kubectl shared-usage"]
        items = [
            dict(DOCUMENT, heading="Section {}".format(i), kind="commands",
                 content="kubectl command-{}".format(i), description="Example {}".format(i),
                 options=options, usage=usage)
            for i in range(25)
        ]
        initial = {"matches": items, "title": "Examples", "limit": 10, "failures": 0}
        screen = FakeScreen(["/", *"shared-flag", "\n", *["k"] * 20,
                             "/", *"shared-usage", "\n", "q", "Q"], height=25, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
             patch.object(k8s_doc, "format_search_example", wraps=k8s_doc.format_search_example) as formatter, \
             patch.object(k8s_doc, "format_option_references", wraps=k8s_doc.format_option_references) as render_options:
            k8s_doc.keyboard_browser(screen, [DOCUMENT], initial_examples=initial)
        self.assertEqual(formatter.call_count, len(items))
        render_options.assert_called_once_with(options)
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertTrue(any("Filter: shared-flag | 10 of 25 results" in frame for frame in frames))
        self.assertTrue(any("Filter: shared-usage | 10 of 25 results" in frame for frame in frames))
        self.assertTrue("Filter: shared-flag | 10 of 25 results" in frames[-1])

    def test_usage_only_shows_labeled_phase_reference_and_filtered_list(self):
        item = {
            "title": "Kubeadm Upgrade Apply",
            "path": "/docs/reference/setup-tools/kubeadm/generated/kubeadm_upgrade/kubeadm_upgrade_apply/",
            "url": "https://kubernetes.io/docs/reference/setup-tools/kubeadm/generated/kubeadm_upgrade/kubeadm_upgrade_apply/",
            "heading": "Synopsis",
            "kind": "commands",
            "description": 'Example: preflight Run preflight [...] | Synopsis | The "apply" command executes the following phases',
            "content": "preflight        Run preflight checks\naddon            Upgrade addons\n  /kube-proxy      Upgrade the kube-proxy addon",
            "usage": ["kubeadm upgrade apply [version]"],
        }
        screen = FakeScreen(["u", "e", "\n", "q", "q", "Q"], height=25, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair):
            k8s_doc.example_search_browser(screen, [item], "kubelet proxy", 0, False, 0, "commands")
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertIn("[usage only]", frames[1])
        self.assertIn("PHASE REFERENCE", frames[1])
        self.assertIn("addon/kube-proxy", frames[1])
        self.assertTrue(any("PHASES | Phase reference" in frame for frame in frames))
        self.assertTrue(any("leading / in the source marks a subphase" in frame for frame in frames))
        self.assertIn("PHASE REFERENCE", frames[-1])

    def test_heading_results_open_filter_and_go_back(self):
        items = [
            dict(DOCUMENT, heading="Kubelet proxy", content="## Kubelet proxy\nFirst section"),
            dict(DOCUMENT, heading="Kubelet proxy", content="## Kubelet proxy\nSecond section"),
        ]
        screen = FakeScreen(["/", *"Second", "\n", "\n", "q", "q", "Q"], height=25, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair):
            k8s_doc.keyboard_browser(screen, [DOCUMENT], initial_heading_results={
                "matches": items, "limit": 0, "failures": 0, "title": "Sections: kubelet proxy",
            })
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertTrue(any("Second section" in frame and "SOURCE:" in frame for frame in frames))
        self.assertTrue(any("Filter: Second" in frame for frame in frames))
        self.assertIn("Sections: kubelet proxy", frames[-1])

    def test_selected_section_opens_page_headings_and_returns_to_filtered_results(self):
        page = ('<main><h1>Pods</h1><h2>Filesystem manifest</h2>'
                '<p>Filesystem body.</p><pre><code class="language-yaml">kind: Pod</code></pre>'
                '<h2>Web manifest</h2><p>Web body.</p></main>')
        items = [dict(DOCUMENT, heading="Filesystem manifest",
                      content="## Filesystem manifest\nFilesystem body."),
                 dict(DOCUMENT, heading="Web manifest", content="## Web manifest\nWeb body.")]
        screen = FakeScreen(["/", *"Filesystem", "\n", "\n", "s", "\n", "s",
                             "e", "\n", "q", "q", "q", "q", "Q"], height=25, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
             patch.object(k8s_doc, "fetch", return_value=page) as fetch:
            k8s_doc.keyboard_browser(screen, [DOCUMENT], initial_heading_results={
                "matches": items, "limit": 0, "failures": 0, "title": "Sections with yaml: pods",
            })
        frames = screen_frames(screen)
        detail = next(frame for frame in frames if "Press q to return to the section list." in frame)
        self.assertIn("s headings", detail)
        self.assertNotIn("l links", detail)
        self.assertNotIn("e examples", detail)
        heading_frames = [frame for frame in frames if "Headings in Pods" in frame]
        self.assertGreaterEqual(len(heading_frames), 2)
        self.assertTrue(all("Filesystem manifest" in frame and "Web manifest" in frame
                            for frame in heading_frames))
        self.assertTrue(any("YAML examples  (1 found)" in frame for frame in frames))
        self.assertIn("Filter: Filesystem | 1 results", frames[-1])
        fetch.assert_called_once_with(DOCUMENT["url"])

    def test_selected_section_reports_failure_opening_page_headings(self):
        item = dict(DOCUMENT, heading="Filesystem", content="## Filesystem\nBody.")
        screen = FakeScreen(["\n", "s", "q", "Q"], height=20, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
             patch.object(k8s_doc, "fetch", side_effect=URLError("unavailable")):
            k8s_doc.keyboard_browser(screen, [DOCUMENT], initial_heading_results={
                "matches": [item], "limit": 0, "failures": 0, "title": "Sections with yaml: pods",
            })
        frames = screen_frames(screen)
        self.assertTrue(any("Could not load page" in frame and "unavailable" in frame for frame in frames))
        self.assertIn("Sections with yaml: pods", frames[-1])

    def test_selected_sections_open_headings_for_each_page_and_search_type(self):
        documents = [
            {"title": "Pods Concepts", "path": "/docs/concepts/pods/",
             "url": "https://kubernetes.io/docs/concepts/pods/"},
            {"title": "Pods Tasks", "path": "/docs/tasks/pods/",
             "url": "https://kubernetes.io/docs/tasks/pods/"},
        ]
        pages = {
            doc["url"]: ('<main><h2>Shared heading</h2><p>{} details.</p>'
                         '<pre><code class="language-yaml">kind: Pod</code></pre>'
                         '<pre><code class="language-bash">kubectl get pods\n'
                         'kubectl describe pods</code></pre>'
                         '<pre><code class="language-json">{{"enabled":true}}</code></pre>'
                         '<h2>{} extra heading</h2></main>').format(doc["title"], doc["title"])
            for doc in documents
        }
        cases = [["--section", "Shared heading"]] + [
            ["-s", "pods", "-type", kind] for kind in ("yaml", "commands", "scripts", "other", "all")
        ]
        for args in cases:
            for index, document in enumerate(documents):
                with self.subTest(args=args, page=document["path"]):
                    screen = FakeScreen(["k"] * index + ["\n", "s", "q", "q", "Q"],
                                        height=24, width=140)
                    output = io.StringIO()
                    with patch.object(k8s_doc.sys, "argv", ["k8s-doc", *args]), \
                         patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
                         patch.object(output, "isatty", return_value=True), \
                         patch.object(k8s_doc, "load_sitemap", return_value=documents), \
                         patch.object(k8s_doc, "fetch", side_effect=lambda url: pages[url]), \
                         patch.object(k8s_doc.curses, "curs_set"), \
                         patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
                         patch.object(k8s_doc.curses, "wrapper", side_effect=lambda fn, *a: fn(screen, *a)), \
                         redirect_stdout(output), redirect_stderr(io.StringIO()):
                        k8s_doc.main()
                    frames = screen_frames(screen)
                    self.assertTrue(any("Headings in " + document["title"] in frame
                                        and document["title"] + " extra heading" in frame
                                        for frame in frames))
                    self.assertIn("Shared heading", frames[-1])
                    self.assertIn("Page: " + document["title"], frames[-1])

    def test_heading_results_group_by_page_and_keep_navigation_and_filtering(self):
        other = dict(DOCUMENT, title="Configure Pods", path="/docs/tasks/configure-pods/",
                     url="https://kubernetes.io/docs/tasks/configure-pods/")
        items = [
            dict(DOCUMENT, heading="First heading", content="## First heading\nFirst body"),
            dict(DOCUMENT, heading="Second heading", content="## Second heading\nSecond body"),
            dict(other, heading="Third heading", content="## Third heading\nThird body"),
        ]
        screen = FakeScreen(["k", "k", "\n", "q", "/", *"tasks", "\n", "\n", "q", "q", "Q"],
                            height=12, width=92)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair):
            k8s_doc.keyboard_browser(screen, [DOCUMENT, other], initial_heading_results={
                "matches": items, "limit": 0, "failures": 0, "title": "Sections with commands: pods",
            })
        initial = [line for _, line in screen.frames[0]]
        self.assertEqual(sum(DOCUMENT["path"] in line for line in initial), 1)
        self.assertEqual(sum(other["path"] in line for line in initial), 1)
        self.assertIn("  > First heading", initial)
        self.assertIn("    Second heading", initial)
        self.assertFalse(any(DOCUMENT["path"] in line and "heading" in line for line in initial))
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertTrue(any("Page: Configure Pods" in frame and "> Third heading" in frame for frame in frames))
        self.assertTrue(any("Third body" in frame and other["url"] in frame for frame in frames))
        self.assertTrue(any("Filter: tasks | 1 results" in frame for frame in frames))
        self.assertTrue(any("Filter sections:" in frame for frame in frames))
        self.assertIn("Filter: (none) | 3 results", frames[-1])

    def test_heading_results_show_group_context_while_scrolling_and_wrap_source(self):
        path = "/docs/tasks/" + "a-long-document-name-" * 5 + "example/"
        doc = dict(DOCUMENT, title="Long document", path=path, url="https://kubernetes.io" + path)
        items = [dict(doc, heading="Heading {}".format(i), content="## Heading {}\nBody".format(i))
                 for i in range(12)]
        screen = FakeScreen(["k"] * 9 + ["\n", "q", "Q"], height=8, width=48)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair):
            k8s_doc.keyboard_browser(screen, [doc], initial_heading_results={
                "matches": items, "limit": 0, "failures": 0, "title": "Sections with yaml: example",
            })
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertTrue(any("..." in line and "Long document" in line for _, line in screen.frames[0]))
        self.assertTrue(any("Page: Long document" in frame and "> Heading 9" in frame for frame in frames))
        content_frame = next(frame for frame in screen.frames if any("SOURCE:" in line for _, line in frame))
        source = "".join(line.strip().removeprefix("SOURCE: ") for row, line in content_frame
                         if 2 <= row <= 5)
        self.assertEqual(source, doc["url"])

    def test_saved_list_opens_returns_and_loads_main_lazily(self):
        screen = FakeScreen(["\n", "q", "m", "Q"], height=25, width=120)
        other = dict(DOCUMENT, title="Other", path="/docs/other/", url="https://kubernetes.io/docs/other/")
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
             patch.object(k8s_doc, "fetch", return_value=PAGE), \
             patch.object(k8s_doc, "save_visit"), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT, other]) as sitemap:
            k8s_doc.keyboard_browser(screen, [DOCUMENT], initial_page_results=[DOCUMENT],
                                     initial_saved_pages=True)
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertTrue(any("Overview of pods" in frame for frame in frames))
        self.assertIn("Pods", frames[2])
        self.assertIn("Other", frames[-1])
        sitemap.assert_called_once()

    def test_interactive_pages_include_the_introduction(self):
        screen = FakeScreen(["Q"], height=25, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
             patch.object(k8s_doc, "fetch", return_value=PAGE), \
             patch.object(k8s_doc, "save_visit"):
            k8s_doc.keyboard_browser(screen, [DOCUMENT], initial_document=DOCUMENT)
        text = "\n".join(line for frame in screen.frames for _, line in frame)
        self.assertIn("Pods", text)
        self.assertIn("Overview of pods", text)
        self.assertIn("Details 0", text)

    def test_no_color_applies_to_both_curses_browsers(self):
        item = dict(DOCUMENT, heading="Setup", kind="yaml", content="kind: Pod", description="Pod")
        for browser in ("pages", "examples"):
            for disabled in (False, True):
                with self.subTest(browser=browser, disabled=disabled), \
                     patch.object(k8s_doc, "NO_COLOR", disabled), \
                     patch.object(k8s_doc.curses, "curs_set"), \
                     patch.object(k8s_doc.curses, "start_color"), \
                     patch.object(k8s_doc.curses, "use_default_colors"), \
                     patch.object(k8s_doc.curses, "init_pair"), \
                     patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair << 8):
                    screen = FakeScreen(["Q"], height=25, width=120)
                    if browser == "pages":
                        k8s_doc.keyboard_browser(screen, [DOCUMENT])
                    else:
                        k8s_doc.example_search_browser(screen, [item], "pods", 0, False, 0)
                    attributes = [attr for frame in screen.attributes for _, _, _, attr in frame]
                    self.assertEqual(any(attr & k8s_doc.curses.A_COLOR for attr in attributes), not disabled)
                    self.assertTrue(any(attr & (k8s_doc.curses.A_BOLD | k8s_doc.curses.A_DIM)
                                        for attr in attributes))

    def test_example_results_color_code_not_descriptions_and_preserve_find_highlight(self):
        examples = [
            dict(DOCUMENT, heading="YAML", kind="yaml", description="Manifest description",
                 content="- replicas: 3\n  customField: true"),
            dict(DOCUMENT, heading="Command", kind="commands", description="Command description",
                 content="sudo kubeadm init --config example.yaml"),
            dict(DOCUMENT, heading="Script", kind="scripts", description="Script description",
                 content="for node in nodes; do\n  echo \"$node\"\ndone"),
        ]
        screen = FakeScreen(["/", *"kubeadm", "\n", "Q"], height=40, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "start_color"), \
             patch.object(k8s_doc.curses, "use_default_colors"), \
             patch.object(k8s_doc.curses, "init_pair"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair << 8):
            k8s_doc.example_search_browser(screen, examples, "pods", 0, False, 0, "all")
        initial = screen.attributes[0]
        self.assertTrue(any(text == "replicas" and attr & k8s_doc.curses.A_COLOR == 7 << 8
                            for _, _, text, attr in initial))
        self.assertTrue(any("sudo kubeadm init" in text and attr & k8s_doc.curses.A_COLOR == 6 << 8
                            for _, _, text, attr in initial))
        self.assertTrue(any(text == "for" and attr & k8s_doc.curses.A_COLOR == 12 << 8
                            for _, _, text, attr in initial))
        self.assertTrue(any("Manifest description" in text and attr == 0 for _, _, text, attr in initial))
        searched = screen.attributes[-1]
        self.assertTrue(any(text == "kubeadm" and attr & k8s_doc.curses.A_COLOR == 5 << 8
                            for _, _, text, attr in searched))
        self.assertTrue(any("sudo " in text and attr & k8s_doc.curses.A_COLOR == 6 << 8
                            for _, _, text, attr in searched))

    def test_example_detail_colors_all_code_types_and_respects_no_color(self):
        cases = [
            ("yaml", "  - customField: value", "customField", 7),
            ("commands", "sudo kubeadm init --config file", "sudo kubeadm init", 6),
            ("scripts", "for node in nodes; do\n  echo \"$node\"\ndone", "for", 12),
        ]
        for kind, content, expected, color in cases:
            for disabled in (False, True):
                with self.subTest(kind=kind, disabled=disabled), \
                     patch.object(k8s_doc, "NO_COLOR", disabled), \
                     patch.object(k8s_doc.curses, "curs_set"), \
                     patch.object(k8s_doc.curses, "start_color"), \
                     patch.object(k8s_doc.curses, "use_default_colors"), \
                     patch.object(k8s_doc.curses, "init_pair"), \
                     patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair << 8):
                    item = dict(DOCUMENT, heading="Setup", kind=kind, content=content,
                                description="Plain description")
                    screen = FakeScreen(["\n", "Q"], height=30, width=120)
                    initial = {"matches": [item], "title": "Examples", "limit": 0, "failures": 0}
                    k8s_doc.keyboard_browser(screen, [DOCUMENT], initial_examples=initial)
                    self.assertTrue(any(expected in text and
                                        (attr & k8s_doc.curses.A_COLOR) == (0 if disabled else color << 8)
                                        for _, _, text, attr in screen.attributes[-1]))
                    self.assertTrue(any("Plain description" in text and attr == 0
                                        for _, _, text, attr in screen.attributes[-1]))

    def test_example_results_color_wrapped_script_and_disable_colors(self):
        item = dict(DOCUMENT, heading="Run", kind="scripts", description="Run this script",
                    content="echo " + "x" * 50 + "endmarker")
        for disabled in (False, True):
            with self.subTest(disabled=disabled), \
                 patch.object(k8s_doc, "NO_COLOR", disabled), \
                 patch.object(k8s_doc.curses, "curs_set"), \
                 patch.object(k8s_doc.curses, "start_color"), \
                 patch.object(k8s_doc.curses, "use_default_colors"), \
                 patch.object(k8s_doc.curses, "init_pair"), \
                 patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair << 8):
                screen = FakeScreen(["Q"], height=30, width=35)
                k8s_doc.example_search_browser(screen, [item], "pods", 0, False, 0, "scripts")
                self.assertTrue(any("endmarker" in text and
                                    (attr & k8s_doc.curses.A_COLOR) == (0 if disabled else 6 << 8)
                                    for _, _, text, attr in screen.attributes[-1]))

    def test_page_example_details_color_code_without_coloring_page_options(self):
        page = ('<main><h1>Examples</h1><p>Example description</p>'
                '<pre><code class="language-bash">sudo kubeadm init --config test.yaml</code></pre>'
                '<pre><code class="language-yaml">kind: Pod\nspec:\n  customField: true</code></pre>'
                '<pre><code class="language-bash">for i in 1 2; do\n  echo "$i"\ndone</code></pre></main>')
        for key, expected, color in (("x", "sudo kubeadm init", 6),
                                     ("y", "kind", 7),
                                     ("z", "for", 12)):
            with self.subTest(key=key), \
                 patch.object(k8s_doc.curses, "curs_set"), \
                 patch.object(k8s_doc.curses, "start_color"), \
                 patch.object(k8s_doc.curses, "use_default_colors"), \
                 patch.object(k8s_doc.curses, "init_pair"), \
                 patch.object(k8s_doc, "fetch", return_value=page), \
                 patch.object(k8s_doc, "save_visit"), \
                 patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair << 8):
                screen = FakeScreen([key, "\n", "Q"], height=30, width=120)
                k8s_doc.keyboard_browser(screen, [DOCUMENT], initial_document=DOCUMENT)
                self.assertTrue(any(expected in text and attr & k8s_doc.curses.A_COLOR == color << 8
                                    for _, _, text, attr in screen.attributes[-1]))

    def test_sections_color_only_code_and_keep_syntax_during_search(self):
        page = (
            '<main><h1>Guide</h1><h2>Section</h2>'
            '<p>kubectl can inspect your cluster.</p>'
            '<pre><code class="language-bash">#!/bin/sh\n# a comment\n'
            'for node in nodes; do\n  echo $node\n'
            '  kubectl get pods --context demo\ndone</code></pre></main>'
        )
        for keys in (["k", "\n", "/", *"pods", "\n", "Q"],
                     ["e", "k", "k", "\n", "\n", "/", *"pods", "\n", "Q"]):
            with self.subTest(keys=keys), \
                 patch.object(k8s_doc, "NO_COLOR", False), \
                 patch.object(k8s_doc.curses, "curs_set"), \
                 patch.object(k8s_doc.curses, "start_color"), \
                 patch.object(k8s_doc.curses, "use_default_colors"), \
                 patch.object(k8s_doc.curses, "init_pair"), \
                 patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair << 8), \
                 patch.object(k8s_doc, "fetch", return_value=page), \
                 patch.object(k8s_doc, "save_visit"):
                screen = FakeScreen(keys, height=30, width=120)
                k8s_doc.keyboard_browser(screen, [DOCUMENT], initial_document=DOCUMENT, initial_sections=True)
            frame = screen.attributes[-1]
            styled = [(text, attr & k8s_doc.curses.A_COLOR) for _, _, text, attr in frame]
            self.assertIn(("for", 12 << 8), styled)
            self.assertIn(("$node", 7 << 8), styled)
            self.assertIn(("--context", 9 << 8), styled)
            self.assertTrue(any(text == "pods" and color in (4 << 8, 5 << 8)
                                for text, color in styled))
            self.assertTrue(any("kubectl get " in text and color == 6 << 8 for text, color in styled))
            self.assertTrue(any("# a comment" in text and attr & k8s_doc.curses.A_DIM
                                for _, _, text, attr in frame))
            if keys[0] == "k":
                self.assertIn(("kubectl can inspect your cluster.", 0), styled)

    def test_long_unbroken_script_text_is_not_clipped_in_details(self):
        marker = "ENDMARKER"
        item = dict(DOCUMENT, heading="Long script", kind="scripts", description="Long line",
                    content="printf " + "x" * 80 + marker)
        screen = FakeScreen(["\n", "Q"], height=30, width=60)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair << 8):
            k8s_doc.keyboard_browser(screen, [DOCUMENT], initial_examples={
                "matches": [item], "title": "Examples", "limit": 0, "failures": 0,
            })
        frame = screen_frames(screen)[-1]
        self.assertIn("x" * 80 + marker, "".join(line.strip() for line in frame.splitlines()))

    def test_wrapped_script_string_keeps_its_color(self):
        item = dict(DOCUMENT, heading="Script", kind="scripts", description="Run",
                    content='echo "' + "x" * 70 + ' #not-a-comment" --mode')
        screen = FakeScreen(["\n", "Q"], height=30, width=55)
        with patch.object(k8s_doc, "NO_COLOR", False), \
             patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "start_color"), \
             patch.object(k8s_doc.curses, "use_default_colors"), \
             patch.object(k8s_doc.curses, "init_pair"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair << 8):
            k8s_doc.keyboard_browser(screen, [DOCUMENT], initial_examples={
                "matches": [item], "title": "Examples", "limit": 0, "failures": 0,
            })
        styled = [(text, attr & k8s_doc.curses.A_COLOR) for _, _, text, attr in screen.attributes[-1]]
        self.assertTrue(any("#not-a-comment" in text and color == 10 << 8 for text, color in styled))
        self.assertIn(("--mode", 9 << 8), styled)

    def test_mixed_shell_yaml_is_highlighted_by_language_in_all_detail_views(self):
        page = (
            '<main><h1>Guide</h1><h2>Deploy</h2><pre><code class="language-bash">'
            'kubectl apply --context "$CTX" -f - &lt;&lt;EOF\n'
            'apiVersion: v1\nkind: Pod\nEOF</code></pre></main>'
        )
        item = k8s_doc.extract_page_examples(page, DOCUMENT)[0]
        for view in ("sections", "page", "search"):
            with self.subTest(view=view), \
                 patch.object(k8s_doc, "NO_COLOR", False), \
                 patch.object(k8s_doc.curses, "curs_set"), \
                 patch.object(k8s_doc.curses, "start_color"), \
                 patch.object(k8s_doc.curses, "use_default_colors"), \
                 patch.object(k8s_doc.curses, "init_pair"), \
                 patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair << 8), \
                 patch.object(k8s_doc, "fetch", return_value=page), \
                 patch.object(k8s_doc, "save_visit"):
                keys = ["e", "k", "k", "\n", "\n", "Q"] if view == "sections" else (["z", "\n", "Q"] if view == "page" else ["\n", "Q"])
                screen = FakeScreen(keys, height=30, width=120)
                options = ({"initial_document": DOCUMENT, "initial_sections": True} if view == "sections"
                           else {"initial_document": DOCUMENT} if view == "page"
                           else {"initial_examples": {"matches": [item], "title": "Examples",
                                                      "limit": 0, "failures": 0}})
                k8s_doc.keyboard_browser(screen, [DOCUMENT], **options)
            styled = [(text, attr & k8s_doc.curses.A_COLOR) for _, _, text, attr in screen.attributes[-1]]
            self.assertTrue(any("kubectl apply " in text and color == 6 << 8 for text, color in styled))
            self.assertIn(("--context", 9 << 8), styled)
            self.assertIn(("apiVersion", 7 << 8), styled)

    def test_global_section_results_preserve_script_highlighting(self):
        page = ('<main><h2>Deploy</h2><p>kubectl can inspect your cluster.</p>'
                '<pre><code class="language-bash">for node in nodes; do\n'
                '  kubectl get pods --context "$node"\ndone</code></pre></main>')
        cases = (["--sections", DOCUMENT["path"], "-type", "scripts"], ["--section", "Deploy"])
        for arguments in cases:
            with self.subTest(arguments=arguments):
                screen = FakeScreen(["\n", "Q"], height=30, width=120)
                output = io.StringIO()
                with patch.object(k8s_doc.sys, "argv", ["k8s-doc", *arguments]), \
                     patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
                     patch.object(output, "isatty", return_value=True), redirect_stdout(output), \
                     redirect_stderr(io.StringIO()), \
                     patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
                     patch.object(k8s_doc, "fetch", return_value=page), \
                     patch.object(k8s_doc.curses, "curs_set"), \
                     patch.object(k8s_doc.curses, "start_color"), \
                     patch.object(k8s_doc.curses, "use_default_colors"), \
                     patch.object(k8s_doc.curses, "init_pair"), \
                     patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair << 8), \
                     patch.object(k8s_doc.curses, "wrapper", side_effect=lambda func, *args: func(screen, *args)):
                    k8s_doc.main()
                styled = [(text, attr & k8s_doc.curses.A_COLOR)
                          for _, _, text, attr in screen.attributes[-1]]
                self.assertIn(("kubectl can inspect your cluster.", 0), styled)
                self.assertIn(("for", 12 << 8), styled)
                self.assertIn(("--context", 9 << 8), styled)

    def test_keyword_results_help_returns_without_losing_search(self):
        item = dict(DOCUMENT, heading="Setup", kind="commands", content="kubectl get pods",
                    description="List pods")
        screen = FakeScreen(["/", *"kubectl", "\n", "?", "q", "q", "Q"], height=25, width=120)
        with patch.object(k8s_doc.curses, "curs_set"):
            k8s_doc.example_search_browser(screen, [item], "pods", 0, False, 0, "commands")
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        help_index = next(i for i, frame in enumerate(frames)
                          if "Example results | Quick guide" in frame)
        self.assertIn("j / Up       Scroll up", frames[help_index])
        self.assertIn("k / Down     Scroll down", frames[help_index])
        self.assertIn("g / G        Jump to beginning / end", frames[help_index])
        self.assertIn("Match 1 of 1", frames[help_index + 1])
        self.assertNotIn("Match 1 of 1", frames[help_index + 2])

    def test_keyword_results_help_supports_main_and_quit(self):
        item = dict(DOCUMENT, heading="Setup", kind="yaml", content="kind: Pod",
                    description="Pod")
        for key, expected in (("m", "main"), ("Q", None)):
            with self.subTest(key=key), patch.object(k8s_doc.curses, "curs_set"):
                screen = FakeScreen(["?", key], height=8, width=50)
                self.assertEqual(k8s_doc.example_search_browser(
                    screen, [item], "pods", 0, False, 0), expected)
                self.assertTrue(any("Example results | Quick guide" in text
                                    for frame in screen.frames for _, text in frame))

    def test_keyword_results_help_scrolls_on_small_terminals(self):
        screen = FakeScreen(["?", *["k"] * 30, "q", "Q"], height=9, width=36)
        with patch.object(k8s_doc.curses, "curs_set"):
            k8s_doc.example_search_browser(screen, [], "pods", 0, False, 0)
        frames = ["\n".join(text for _, text in frame) for frame in screen.frames]
        self.assertTrue(any("j / Up       Scroll up" in frame for frame in frames))
        self.assertTrue(any("x            Commands and scripts" in frame for frame in frames))
        self.assertTrue(any("u            Toggle usage/options" in frame for frame in frames))
        self.assertTrue(any("Example list: / filter, Enter open," in frame for frame in frames))
        self.assertIn("YAML results for", frames[-1])
        self.assertIn("'pods'", frames[-1])

    def test_usage_filter_q_returns_to_results_in_all_example_types(self):
        for kind in ("yaml", "commands", "scripts", "all"):
            with self.subTest(kind=kind):
                item_kind = "yaml" if kind == "all" else kind
                item = dict(DOCUMENT, heading="Setup", kind=item_kind,
                            content="example content", description="Example")
                screen = FakeScreen(["u", "q", "q"], height=25, width=120)
                with patch.object(k8s_doc.curses, "curs_set"):
                    k8s_doc.example_search_browser(screen, [item], "kubeadm", 0, False, 2, kind)
                frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
                self.assertIn("[usage only]", frames[1])
                self.assertIn("No examples with usage or option information found", frames[1])
                self.assertNotIn("[usage only]", frames[2])
                self.assertIn("example content", frames[2])
                self.assertIn("2 initial", frames[2])

    def test_q_restores_type_usage_and_search_in_reverse_order(self):
        yaml = dict(DOCUMENT, heading="Manifest", kind="yaml", content="kind: Pod", description="Pod")
        command = dict(DOCUMENT, heading="Commands", kind="commands", content="kubectl get pods",
                       description="List pods", usage=["kubectl get"])
        script = dict(DOCUMENT, heading="Script", kind="scripts", content="echo pods",
                      description="Script", usage=["echo"])
        screen = FakeScreen(["x", "/", *"kubectl", "\n", "z", "u",
                             "q", "q", "q", "q", "q"], height=30, width=160)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc, "search_examples", side_effect=[
                 ([command], 1, False), ([script], 0, False),
             ]) as search:
            k8s_doc.example_search_browser(screen, [yaml], "pods", 0, False, 0, "yaml", [DOCUMENT])
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        usage = next(i for i, frame in enumerate(frames) if "SCRIPTS [usage only]" in frame)
        self.assertIn("SCRIPTS results", frames[usage + 1])
        self.assertNotIn("[usage only]", frames[usage + 1])
        self.assertIn("COMMANDS results", frames[usage + 2])
        self.assertIn("1 filter page failures", frames[usage + 2])
        self.assertIn("Match 1 of 1", frames[usage + 2])
        self.assertIn("COMMANDS results", frames[usage + 3])
        self.assertIn("YAML results", frames[usage + 4])
        self.assertEqual(search.call_count, 2)

    def test_usage_filter_includes_documented_options_without_usage(self):
        examples = [
            dict(DOCUMENT, heading="Options", kind="commands", content="kubectl get pods",
                 description="List pods", usage=[], options=[("--all", "Show all")]),
            dict(DOCUMENT, heading="Other", kind="commands", content="kubectl get nodes",
                 description="List nodes", usage=[], options=[]),
        ]
        screen = FakeScreen(["u", "e", "q", "q", "Q"], height=30, width=160)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair):
            k8s_doc.example_search_browser(screen, examples, "pods", 0, False, 0, "commands")
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        listing = next(frame for frame in frames if "COMMANDS examples: pods" in frame)
        self.assertIn("List pods", listing)
        self.assertNotIn("List nodes", listing)
        self.assertIn("COMMANDS results", frames[-1])

    def test_q_restores_empty_search_and_repeated_usage_toggles(self):
        item = dict(DOCUMENT, heading="Setup", kind="commands", content="kubectl get pods",
                    description="List pods", usage=["kubectl get"])
        screen = FakeScreen(["/", *"kubectl", "\n", "/", "\n", "u", "u",
                             "q", "q", "q", "q", "Q"], height=25, width=120)
        with patch.object(k8s_doc.curses, "curs_set"):
            k8s_doc.example_search_browser(screen, [item], "pods", 0, False, 0, "commands")
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        toggled_off = next(i for i, frame in enumerate(frames)
                           if "Showing all examples. Press 'u'" in frame)
        self.assertIn("[usage only]", frames[toggled_off + 1])
        self.assertNotIn("[usage only]", frames[toggled_off + 2])
        self.assertIn("Match 1 of 1", frames[toggled_off + 3])
        self.assertNotIn("Match 1 of 1", frames[toggled_off + 4])

    def test_failed_type_switch_does_not_add_back_history(self):
        item = dict(DOCUMENT, heading="Manifest", kind="yaml", content="kind: Pod",
                    description="Pod")
        screen = FakeScreen(["x", "q"], height=25, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc, "search_examples", side_effect=OSError("index unavailable")):
            k8s_doc.example_search_browser(screen, [item], "pods", 0, False, 0, "yaml", [DOCUMENT])
        self.assertIn("Unable to save example index: index unavailable",
                      "\n".join(line for _, line in screen.frames[-1]))

    def test_main_and_quit_work_from_example_details(self):
        item = dict(DOCUMENT, heading="Setup", kind="commands", content="kubectl get pods",
                    description="List pods")
        for key, expected in (("m", "main"), ("Q", None)):
            with self.subTest(key=key), patch.object(k8s_doc.curses, "curs_set"), \
                 patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair):
                screen = FakeScreen(["e", "\n", key], height=25, width=120)
                self.assertEqual(k8s_doc.example_search_browser(
                    screen, [item], "pods", 0, False, 0, "commands"), expected)
                self.assertIn("kubectl get pods",
                              "\n".join(line for _, line in screen.frames[-1]))

    def test_example_list_q_restores_filter_and_selection(self):
        items = [
            dict(DOCUMENT, heading="First", kind="commands", content="kubectl one",
                 description="Command: kubectl one"),
            dict(DOCUMENT, heading="Second", kind="commands", content="kubectl two",
                 description="Command: kubectl two"),
        ]
        screen = FakeScreen(["e", "k", "/", *"one", "\n", "/", *"missing", "\n",
                             "q", "q", "\n", "q", "q", "Q"], height=25, width=160)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair):
            k8s_doc.example_search_browser(screen, items, "pods", 0, False, 0, "commands")
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        missing = next(i for i, frame in enumerate(frames) if "Filter: missing | 0 results" in frame)
        self.assertIn("Filter: one | 1 results", frames[missing + 1])
        self.assertIn("Filter: (none) | 2 results", frames[missing + 2])
        self.assertIn("kubectl two", frames[missing + 3])
        self.assertIn(DOCUMENT["url"], frames[missing + 3])

    def test_keyword_results_list_filters_all_results_and_preserves_selection(self):
        for kind, prefix in (("yaml", "kind: ConfigMap"),
                             ("commands", "kubectl get pods"),
                             ("scripts", "echo script")):
            with self.subTest(kind=kind):
                items = [
                    dict(DOCUMENT, heading="Section {}".format(i), kind=kind,
                         content="{}\nunique-target-{}".format(prefix, i),
                         description="Example {}".format(i))
                    for i in range(84)
                ]
                screen = FakeScreen(["e", "/", *"unique-target-83", "\n",
                                     "\n", "q", "q", "q", "Q"], height=25, width=160)
                with patch.object(k8s_doc.curses, "curs_set"), \
                     patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
                     patch.object(k8s_doc, "search_examples") as search:
                    k8s_doc.example_search_browser(screen, items, "cni", 10, False, 2, kind)
                frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
                listing = next(frame for frame in frames if "{} examples: cni".format(kind.upper()) in frame
                               and "10 of 84 results" in frame)
                self.assertIn("Incomplete: 2 pages failed", listing)
                self.assertTrue(any("Filter: unique-target-83 | 1 results" in frame
                                    and "Example 83" in frame for frame in frames))
                self.assertTrue(any("unique-target-83" in frame and DOCUMENT["url"] in frame for frame in frames))
                returned = [frame for frame in frames if "Filter: unique-target-83 | 1 results" in frame]
                self.assertGreaterEqual(len(returned), 2)
                self.assertIn("{} results for 'cni'".format(kind.upper()), frames[-1])
                search.assert_not_called()

    def test_keyword_cli_opens_list_for_yaml_and_commands(self):
        for flag, kind in (("-y", "yaml"), ("--commands", "commands")):
            with self.subTest(flag=flag):
                items = [
                    dict(DOCUMENT, heading="Section {}".format(i), kind=kind,
                         content="example-{}".format(i), description="Description {}".format(i))
                    for i in range(84)
                ]
                screen = FakeScreen(["e", "/", *"example-83", "\n", "\n", "q", "q", "Q"],
                                    height=25, width=160)
                output = io.StringIO()
                with patch.object(k8s_doc.sys, "argv", ["k8s-doc", flag, "cni"]), \
                     patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
                     patch.object(output, "isatty", return_value=True), \
                     patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
                     patch.object(k8s_doc, "search_examples", return_value=(items, 0, False)) as search, \
                     patch.object(k8s_doc.curses, "curs_set"), \
                     patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
                     patch.object(k8s_doc.curses, "wrapper", side_effect=lambda fn, *args: fn(screen, *args)), \
                     redirect_stdout(output), redirect_stderr(io.StringIO()):
                    k8s_doc.main()
                frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
                self.assertTrue(any("84 results" in frame and "examples: cni" in frame for frame in frames))
                self.assertTrue(any("Filter: example-83 | 1 results" in frame for frame in frames))
                self.assertTrue(any("example-83" in frame and DOCUMENT["url"] in frame for frame in frames))
                self.assertEqual(search.call_count, 1)

    def test_keyword_results_list_respects_usage_and_quit_actions(self):
        items = [
            dict(DOCUMENT, heading="First", kind="commands", content="kubectl get pods",
                 description="List pods", usage=["kubectl get"]),
            dict(DOCUMENT, heading="Second", kind="commands", content="kubectl get nodes",
                 description="List nodes", usage=[]),
        ]
        screen = FakeScreen(["u", "e", "q", "Q"], height=30, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair):
            k8s_doc.example_search_browser(screen, items, "pods", 0, False, 0, "commands")
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        listing = next(frame for frame in frames if "COMMANDS examples: pods" in frame)
        self.assertIn("1 results", listing)
        self.assertIn("List pods", listing)
        self.assertNotIn("List nodes", listing)
        for key, expected in (("m", "main"), ("Q", None)):
            with self.subTest(key=key), patch.object(k8s_doc.curses, "curs_set"), \
                 patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair):
                screen = FakeScreen(["e", key], height=20, width=120)
                self.assertEqual(k8s_doc.example_search_browser(
                    screen, items, "pods", 0, False, 0, "commands"), expected)

    def test_keyword_results_list_uses_selected_type_and_handles_empty_results(self):
        yaml = dict(DOCUMENT, heading="YAML", kind="yaml", content="kind: Pod", description="Pod")
        script = dict(DOCUMENT, heading="Script", kind="scripts",
                      content="echo pod", description="Run pod script")
        screen = FakeScreen(["z", "e", "q", "q", "e", "q", "Q"], height=30, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
             patch.object(k8s_doc, "search_examples", return_value=([script], 1, False)) as search:
            k8s_doc.example_search_browser(screen, [yaml], "pod", 0, False, 0, "yaml", [DOCUMENT])
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        listing = next(frame for frame in frames if "SCRIPTS examples: pod" in frame)
        self.assertIn("Run pod script", listing)
        self.assertIn("Incomplete: 1 pages failed", listing)
        self.assertTrue(any("YAML examples: pod" in frame and "Pod" in frame for frame in frames))
        self.assertEqual(search.call_args.args[2], "scripts")
        screen = FakeScreen(["e", "q", "Q"], height=20, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair):
            k8s_doc.example_search_browser(screen, [], "missing", 0, False, 0)
        self.assertTrue(any("No matching examples" in "\n".join(text for _, text in frame)
                            for frame in screen.frames))

    def test_j_up_k_down_in_browser_selection_screens(self):
        page = (
            '<main><h1>Overview</h1><h2>First section</h2><h2>Second section</h2>'
            '<p>First manifest.</p><pre><code class="language-yaml">kind: Pod</code></pre>'
            '<p>Second manifest.</p><pre><code class="language-yaml">kind: Service</code></pre>'
            '<a href="/docs/first/">First link</a><a href="/docs/second/">Second link</a></main>'
        )
        other = dict(DOCUMENT, title="Other", path="/docs/other/", url="https://kubernetes.io/docs/other/")
        cases = [
            ([], None), (["o"], None), (["c"], None),
            (["s"], DOCUMENT), (["l"], DOCUMENT),
            (["e"], DOCUMENT), (["y"], DOCUMENT),
        ]
        for prefix, initial in cases:
            with self.subTest(screen=prefix):
                screen = FakeScreen(prefix + ["k", "j", "Q"], height=30, width=160)
                run_browser(screen, initial_document=initial, page=page, entries=[DOCUMENT, other])
                selections = [
                    [(row, text) for row, _, text, attr in frame if attr == 2 and row < 28]
                    for frame in screen.attributes[-3:]
                ]
                self.assertTrue(selections[0])
                self.assertNotEqual(selections[0], selections[1])
                self.assertEqual(selections[0], selections[2])

    def test_j_up_k_down_in_content_search_results(self):
        other = dict(DOCUMENT, title="Other", path="/docs/other/", url="https://kubernetes.io/docs/other/")
        indexed = [dict(DOCUMENT, text="needle first"), dict(other, text="needle second")]
        screen = FakeScreen(["/", *"needle", "\n", "k", "j", "Q"], height=24, width=120)
        with patch.object(k8s_doc, "build_content_index", return_value=(indexed, False, 0)):
            run_browser(screen, initial_document=None, entries=[DOCUMENT, other])
        selected = [
            [text for _, _, text, attr in frame if attr == 2 and text.startswith("▶")]
            for frame in screen.attributes[-3:]
        ]
        self.assertIn("Pods", selected[0][0])
        self.assertIn("Other", selected[1][0])
        self.assertEqual(selected[0], selected[2])

    def test_j_up_k_down_in_cross_page_example_viewer(self):
        item = dict(DOCUMENT, heading="Pod", kind="yaml", content="\n".join(
            "line {}".format(i) for i in range(20)), description="Pod")
        screen = FakeScreen(["k", "j", "Q"], height=9, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair):
            k8s_doc.example_search_browser(screen, [item], "pod", 0, False, 0, "yaml")
        first_rows = [[text for row, text in frame if row == 3] for frame in screen.frames]
        self.assertNotEqual(first_rows[0], first_rows[1])
        self.assertEqual(first_rows[0], first_rows[2])

    def test_j_up_k_down_in_article_and_help(self):
        page = "<main><h1>Overview</h1>" + "".join(
            "<p>Line {} of the document.</p>".format(i) for i in range(20)
        ) + "</main>"
        for prefix in ([], ["?"]):
            with self.subTest(screen=prefix):
                screen = FakeScreen(prefix + ["k", "j", "Q"], height=8, width=120)
                run_browser(screen, page=page)
                contents = [[(row, text) for row, text in frame if 1 <= row < 6]
                            for frame in screen.frames[-3:]]
                self.assertNotEqual(contents[0], contents[1])
                self.assertEqual(contents[0], contents[2])

    def test_emacs_control_keys_scroll_without_overriding_search_keys(self):
        from k8s_doc_config import KeybindingManager

        config = MagicMock()
        config.get.return_value = "emacs"
        config.config.has_section.return_value = False
        manager = KeybindingManager(config)
        page = "<main><h1>Overview</h1>" + "".join(
            "<p>Line {} of the document.</p>".format(i) for i in range(20)
        ) + "</main>"
        screen = FakeScreen(["\x0e", "\x10", "Q"], height=8, width=120)
        with patch.object(k8s_doc, "get_keybinding_manager", return_value=manager):
            run_browser(screen, page=page)
        contents = [[(row, text) for row, text in frame if 1 <= row < 6]
                    for frame in screen.frames[-3:]]
        self.assertNotEqual(contents[0], contents[1])
        self.assertEqual(contents[0], contents[2])
        self.assertFalse(manager.is_action_key("n", "down"))
        self.assertFalse(manager.is_action_key("p", "up"))

    def test_right_hand_mode_keeps_page_links_accessible(self):
        from k8s_doc_config import KeybindingManager

        config = MagicMock()
        config.get.return_value = "vim_righthand"
        config.config.has_section.return_value = False
        with patch.object(k8s_doc, "get_keybinding_manager", return_value=KeybindingManager(config)):
            frames = run_browser(FakeScreen(["l", "Q"], height=25, width=120))
        self.assertIn("Documentation links in Pods", frames[-1])

    def test_configured_modes_navigate_and_keep_common_shortcuts(self):
        import k8s_doc_config

        page = "<main><h1>Overview</h1>" + "".join(
            "<p>Document line {:02d}.</p>".format(i) for i in range(30)
        ) + '<a href="/docs/example/">Example link</a></main>'
        shortcuts = {
            "normal": ("k", "j"),
            "vim": ("f", "b"),
            "vim_righthand": ("k", "i"),
            "emacs": ("\x0e", "\x10"),
        }
        with tempfile.TemporaryDirectory() as directory:
            config_dir = pathlib.Path(directory) / ".k8s-doc"
            config_dir.mkdir()
            config_path = config_dir / "config.ini"
            with patch.object(k8s_doc_config, "CONFIG_DIR", config_dir), \
                 patch.object(k8s_doc_config, "THEMES_DIR", config_dir / "themes"), \
                 patch.object(k8s_doc_config, "CONFIG_FILE", config_path):
                for mode, (down, up) in shortcuts.items():
                    with self.subTest(mode=mode):
                        config_path.write_text("[keybindings]\nmode = {}\n".format(mode), encoding="utf-8")
                        manager = k8s_doc_config.KeybindingManager(k8s_doc_config.ConfigManager())
                        self.assertEqual(manager.mode, mode)
                        screen = FakeScreen([down, up, "G", "g", "l", "q", "o", "Q"],
                                            height=10, width=120)
                        with patch.object(k8s_doc, "get_keybinding_manager", return_value=manager):
                            frames = run_browser(screen, page=page)[-8:]
                        self.assertNotEqual(frames[0], frames[1])
                        self.assertIn("Document line 00", frames[2])
                        self.assertIn("Document line 29", frames[3])
                        self.assertIn("Document line 00", frames[4])
                        self.assertIn("Documentation links in Pods", frames[5])
                        self.assertIn("Available actions", frames[7])

                        if mode == "vim_righthand":
                            other = dict(DOCUMENT, title="Other", path="/docs/other/",
                                         url="https://kubernetes.io/docs/other/")
                            screen = FakeScreen(["l", "Q"], height=20, width=120)
                            with patch.object(k8s_doc, "get_keybinding_manager", return_value=manager):
                                run_browser(screen, initial_document=None, entries=[DOCUMENT, other])
                            selections = [
                                [text for _, _, text, attr in frame if attr == 2 and text.startswith("▶")]
                                for frame in screen.attributes[-2:]
                            ]
                            self.assertIn("Pods", selections[0][0])
                            self.assertIn("Other", selections[1][0])

    def test_g_and_G_jump_to_beginning_and_end_in_readers(self):
        page = "<main><h1>Overview</h1>" + "".join(
            "<p>Document line {:02d}.</p>".format(i) for i in range(30)
        ) + "</main>"
        screen = FakeScreen(["G", "g", "Q"], height=10, width=120)
        frames = run_browser(screen, page=page)[-3:]
        self.assertIn("Document line 00", frames[0])
        self.assertIn("Document line 29", frames[1])
        self.assertIn("Document line 00", frames[2])
        self.assertNotIn("Document line 29", frames[2])

        item = dict(DOCUMENT, heading="Pod", kind="yaml", description="Pod",
                    content="\n".join("example line {:02d}".format(i) for i in range(30)))
        screen = FakeScreen(["G", "g", "Q"], height=10, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair):
            k8s_doc.example_search_browser(screen, [item], "pod", 0, False, 0, "yaml")
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertIn("Pods | Pod | yaml", frames[0])
        self.assertIn("example line 29", frames[1])
        self.assertIn("Pods | Pod | yaml", frames[2])
        self.assertNotIn("example line 29", frames[2])

    def test_reader_keyboard_help_documents_g_and_G(self):
        screen = FakeScreen(["?", "Q"], height=40, width=120)
        frames = run_browser(screen, page=PAGE)
        self.assertTrue(any("g / G" in frame and "Jump to the beginning / end" in frame
                            for frame in frames))

    def test_page_example_list_shows_and_filters_resource_and_section(self):
        page = (
            '<main><h1>ConfigMap</h1><h2>Mount configuration files</h2>'
            '<p>The output is similar to this:</p>'
            '<pre><code class="language-yaml">apiVersion: v1\nkind: ConfigMap\n'
            'metadata:\n  name: settings</code></pre>'
            '<h2>Set container environment variables</h2>'
            '<pre><code class="language-yaml">apiVersion: v1\nkind: Pod\n'
            'metadata:\n  name: app</code></pre></main>'
        )
        screen = FakeScreen(["e", "\n", "/", *"Mount configuration", "\n", "Q"], height=20, width=160)
        frames = run_browser(screen, page=page)
        listing = next(frame for frame in frames if "YAML examples: Pods" in frame)
        self.assertIn("YAML output: ConfigMap/settings | Mount configuration files", listing)
        self.assertIn("Pod/app | Set container environment variables", listing)
        self.assertNotIn("YAML: Pod/app", listing)
        self.assertNotIn("output is similar", listing)
        filtered = next(frame for frame in frames if "Filter: Mount configuration | 1 results" in frame)
        self.assertIn("ConfigMap/settings", filtered)
        self.assertNotIn("Pod/app", filtered)

    def test_examples_filter_by_usage_shows_only_examples_with_usage(self):
        examples = [
            dict(DOCUMENT, heading="One", kind="commands", content="kubectl get pods", description="List pods", usage=["kubectl get pods [FLAGS]"]),
            dict(DOCUMENT, heading="Two", kind="scripts", content="crictl ps", description="Inspect node", usage=[]),
            dict(DOCUMENT, heading="Three", kind="yaml", content="kind: Pod", description="Pod manifest", usage=[]),
        ]
        screen = FakeScreen(["a", "u", "u", "Q"], height=40, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc, "search_examples", return_value=(examples, 0, False)) as search:
            k8s_doc.example_search_browser(screen, [examples[0]], "pods", 1, False, 0, "commands", [DOCUMENT])
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertTrue(any("with documented usage" in frame for frame in frames) or any("usage only" in frame.lower() for frame in frames))
        self.assertTrue(any("kubectl get pods" in frame for frame in frames))
        self.assertEqual(search.call_count, 1)

    def test_examples_filter_by_yaml_structure_shows_only_matching_yaml(self):
        examples = [
            dict(DOCUMENT, heading="Pod", kind="yaml", content="apiVersion: v1\nkind: Pod\nmetadata:\n  name: example\nspec:\n  containers:\n  - name: app\n    image: nginx", description="Pod with containers"),
            dict(DOCUMENT, heading="Service", kind="yaml", content="apiVersion: v1\nkind: Service\nmetadata:\n  name: example\nspec:\n  selector:\n    app: nginx\n  ports:\n  - port: 80", description="Service with ports"),
            dict(DOCUMENT, heading="ConfigMap", kind="yaml", content="apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: example\ndata:\n  key: value", description="ConfigMap with data"),
        ]
        screen = FakeScreen(["v", "Q"], height=40, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc, "search_examples", return_value=(examples, 0, False)) as search:
            k8s_doc.example_search_browser(screen, [examples[0]], "yaml test", 1, False, 0, "yaml", [DOCUMENT])
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        # 'v' key shows helpful guidance about available filters
        self.assertTrue(any("Use [e] to list and filter examples" in frame for frame in frames))
        self.assertTrue(any("[a/x/y/z] to switch types" in frame for frame in frames))

    def test_yaml_keyword_examples_search_full_scope_even_with_no_initial_yaml(self):
        other = {"title": "Static Pods", "path": "/docs/tasks/static-pod/", "url": "https://kubernetes.io/docs/tasks/static-pod/"}
        page = ('<main><h1>Static Pod</h1><p>Inspect a static pod.</p>'
                '<pre><code class="language-shell">crictl ps</code></pre>'
                '<p>Run a helper script.</p><pre><code class="language-python">print("static pod")</code></pre></main>')
        screen = FakeScreen(["a", "q", "Q"], height=40, width=120)
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "load_sitemap", return_value=[other]), \
             patch.object(k8s_doc, "fetch", return_value=page), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--yaml", "static", "pod"]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
             patch.object(output, "isatty", return_value=True), \
             patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "wrapper", side_effect=lambda fn, *args: fn(screen, *args)), \
             redirect_stdout(output), redirect_stderr(io.StringIO()):
            k8s_doc.main()
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertTrue(any("No yaml examples found" in frame for frame in frames))
        self.assertTrue(any("ALL results for 'static pod'" in frame and "crictl ps" in frame
                            and 'print("static pod")' in frame and "Examples: 2" in frame for frame in frames))

    def test_command_keyword_examples_reuse_initial_index_and_include_yaml_only_pages(self):
        other = {"title": "Static Pods", "path": "/docs/tasks/static-pod/", "url": "https://kubernetes.io/docs/tasks/static-pod/"}
        pages = {
            DOCUMENT["url"]: '<main><h1>Static Pod</h1><p>Inspect a static pod.</p>'
            '<pre><code class="language-shell">crictl ps</code></pre></main>',
            other["url"]: '<main><h1>Static Pod</h1><p>Example manifest.</p>'
            '<pre><code class="language-yaml">kind: Pod</code></pre></main>',
        }
        screen = FakeScreen(["a", "Q"], height=40, width=120)
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT, other]), \
             patch.object(k8s_doc, "fetch", side_effect=lambda url: pages[url]) as fetch, \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--commands", "static pod", "--refresh"]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
             patch.object(output, "isatty", return_value=True), \
             patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "wrapper", side_effect=lambda fn, *args: fn(screen, *args)), \
             redirect_stdout(output), redirect_stderr(io.StringIO()):
            k8s_doc.main()
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertTrue(any("ALL results for 'static pod'" in frame and "crictl ps" in frame
                            and "kind: Pod" in frame for frame in frames))
        self.assertEqual(fetch.call_count, 2)

    def test_examples_view_shows_types_descriptions_and_view_totals(self):
        item = dict(DOCUMENT, heading="Pod", kind="yaml", is_script=True,
                    content="kind: Pod\nmetadata: {}", description="Pod")
        page = (
            '<main><p>Pod manifest.</p><pre><code class="language-shell">kind: Pod\nmetadata: {}</code></pre>'
            '<p>Inspect pods.</p><pre><code class="language-shell">kubectl get pods\nkubectl get nodes</code></pre>'
            '<p>Run Python.</p><pre><code class="language-python">print("hello")</code></pre>'
            '<p>Other example.</p><pre><code>example value</code></pre></main>'
        )
        screen = FakeScreen(["a", "x", "q", "Q"], height=70, width=160)
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "fetch", return_value=page) as fetch, \
             patch.object(k8s_doc.curses, "curs_set"):
            k8s_doc.example_search_browser(screen, [item], "pod", 0, False, 0)
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertIn("YAML examples: 1", frames[0])
        all_frame = next(frame for frame in frames if "ALL results for 'pod'" in frame)
        self.assertIn("Examples: 4", all_frame)
        self.assertIn("TYPES: commands, scripts", all_frame)
        self.assertIn("Inspect pods", all_frame)
        self.assertIn("TYPES: yaml", all_frame)
        self.assertIn("Other example", all_frame)
        self.assertTrue(any("COMMANDS results" in frame and "Command examples: 2" in frame
                            and "kubectl get nodes" in frame
                            and "Run Python" in frame for frame in frames))
        self.assertIn("[x] Commands  [y] YAML", frames[-1])
        self.assertNotIn("Commands + scripts", frames[-1])
        self.assertIn("[z] Scripts", frames[-1])
        self.assertEqual(fetch.call_count, 1)

    def test_description_previews_can_be_expanded_and_filter_uses_full_text(self):
        description = "Note that on AWS, type LoadBalancer creates an ELB. " + (
            "The hostname identifies this service. " * 5
        ) + "Requires a special controller."
        items = [
            dict(DOCUMENT, heading="Pod", kind=kind, content=content, description=description)
            for kind, content in (("yaml", "kind: Pod"), ("commands", "kubectl get pods"),
                                  ("scripts", "print('pod')"))
        ]
        screen = FakeScreen(["/", *"special controller", "\n", "d", "d", "Q"], height=50, width=160)
        with patch.object(k8s_doc.curses, "curs_set"):
            k8s_doc.example_search_browser(screen, items, "pods", 0, False, 0, "all")
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertIn("type LoadBalancer creates an ELB", frames[0])
        self.assertNotIn("Note that on AWS", frames[0].split("[/] Find")[0])
        self.assertIn("...", frames[0])
        self.assertNotIn("special controller", frames[0].split("[/] Find")[0])
        full = next(frame for frame in frames if "[d] Brief descriptions" in frame)
        self.assertIn("Note that on AWS", full)
        self.assertTrue("Requires a" in full and "special controller" in full)
        self.assertIn("[d] Full descriptions", frames[-1])

    def test_aggressive_description_preview_removes_boilerplate(self):
        cases = [
            ("Note that on AWS, type LoadBalancer creates an ELB.", "type LoadBalancer creates an ELB."),
            ("You can acquire all these from the nginx example.", "nginx example."),
            ("This requires having go and make tools installed.", "having go and make tools installed."),
            ("Each container has access to the keys through ssl.", "keys through ssl."),
        ]
        for full_desc, expected_start in cases:
            with self.subTest(description=full_desc):
                preview = k8s_doc.description_preview(full_desc)
                self.assertTrue(preview.startswith(expected_start), 
                               f"{preview} should start with {expected_start}")

    def test_example_search_next_and_previous_use_n_and_p(self):
        items = [
            dict(DOCUMENT, heading="One", kind="yaml", content="needle one", description="First"),
            dict(DOCUMENT, heading="Two", kind="yaml", content="needle two", description="Second"),
        ]
        screen = FakeScreen(["/", *"needle", "\n", "n", "p", "Q"], height=20, width=80)
        with patch.object(k8s_doc.curses, "curs_set"):
            k8s_doc.example_search_browser(screen, items, "pods", 0, False, 0)
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertTrue(any("Match 2 of 2." in frame for frame in frames))
        self.assertIn("Match 1 of 2.", frames[-1])
        self.assertIn("[n] Next  [p] Previous", frames[-1])
        self.assertNotIn("n/N", frames[-1])

    def test_example_search_highlights_each_occurrence_and_moves_focus(self):
        item = dict(DOCUMENT, heading="Example", kind="yaml",
                    content="sidecar and SIDECAR\nlast sidecar", description="Example")
        screen = FakeScreen(["/", *"sidecar", "\n", "n", "n", "p", "Q"], height=30, width=120)
        with patch.object(k8s_doc.curses, "curs_set"):
            k8s_doc.example_search_browser(screen, [item], "pods", 0, False, 0)
        def find_frame(status):
            return next(i for i, frame in enumerate(screen.frames) if any(status in line for _, line in frame))
        first = screen.attributes[find_frame("Match 1 of 3.")]
        second = screen.attributes[find_frame("Match 2 of 3.")]
        third = screen.attributes[find_frame("Match 3 of 3.")]
        def highlights(frame):
            return [(text, attr) for _, _, text, attr in frame if text.casefold() == "sidecar" and attr]
        self.assertEqual(len(highlights(first)), 3)
        self.assertEqual([bool(attr & k8s_doc.curses.A_REVERSE) for _, attr in highlights(first)], [True, False, False])
        self.assertEqual([bool(attr & k8s_doc.curses.A_REVERSE) for _, attr in highlights(second)], [False, True, False])
        self.assertEqual([bool(attr & k8s_doc.curses.A_REVERSE) for _, attr in highlights(third)], [False, False, True])
        self.assertIn("Match 2 of 3.", "\n".join(line for _, line in screen.frames[-1]))

    def test_example_search_highlights_a_match_split_across_wrapped_lines(self):
        item = dict(DOCUMENT, heading="", kind="yaml", content="x" * 15 + "sidecaroption",
                    description="Example")
        screen = FakeScreen(["/", *"sidecar", "\n", "Q"], height=30, width=20)
        with patch.object(k8s_doc.curses, "curs_set"):
            k8s_doc.example_search_browser(screen, [item], "pods", 0, False, 0)
        highlighted = [
            text for _, _, text, attr in screen.attributes[-1]
            if attr & k8s_doc.curses.A_REVERSE and text in {"side", "car"}
        ]
        self.assertEqual("".join(highlighted), "sidecar")
        self.assertTrue(any("Match 1 of 1" in line for _, line in screen.frames[-1]))

    def test_example_search_keeps_match_position_on_resize_and_can_clear(self):
        class ResizingScreen(FakeScreen):
            def get_wch(self):
                key = super().get_wch()
                if key == "resize-test":
                    self.width = 40
                    return k8s_doc.curses.KEY_RESIZE
                return key
        item = dict(DOCUMENT, heading="Example", kind="yaml", content="sidecar one\nsidecar two",
                    description="Example")
        screen = ResizingScreen(["/", *"sidecar", "\n", "n", "resize-test", "p", "/", "\n", "Q"],
                                height=30, width=100)
        with patch.object(k8s_doc.curses, "curs_set"):
            k8s_doc.example_search_browser(screen, [item], "pods", 0, False, 0)
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        second = next(i for i, frame in enumerate(frames) if "Match 2 of 2." in frame)
        self.assertTrue(any("Match 1 of 2." in frame for frame in frames[second + 1:]))
        self.assertIn("Search cleared.", frames[-1])
        self.assertTrue(any("sidecar one" in text and attr == 0 for _, _, text, attr in screen.attributes[-1]))

    def test_command_keyword_view_filters_and_keeps_query_in_banner(self):
        query = "kubelet proxy namespace"
        item = dict(DOCUMENT, heading="Examples", kind="commands", content="kubectl get pods",
                    description="List pods")
        yaml = dict(DOCUMENT, heading="Manifest", kind="yaml", content="kind: Pod", description="Pod")
        screen = FakeScreen(["y", "q", "Q"], height=30, width=100)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc, "search_examples", return_value=([yaml], 0, False)):
            k8s_doc.example_search_browser(screen, [item], query, 0, False, 0, "commands")
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertTrue(any("YAML results for '{}'".format(query) in frame and "kind: Pod" in frame for frame in frames))
        self.assertIn("COMMANDS results for '{}'".format(query), frames[-1])

    def test_command_keyword_view_wraps_long_query_in_banner(self):
        query = "kubelet proxy namespace deployment"
        screen = FakeScreen(["Q"], height=20, width=20)
        with patch.object(k8s_doc.curses, "curs_set"):
            k8s_doc.example_search_browser(screen, [], query, 0, False, 0, "commands")
        header = "".join(text for row, text in screen.frames[-1] if row < 5)
        self.assertIn(query, header)

    def test_keyword_example_banners_do_not_show_repository(self):
        for kind in ("commands", "yaml", "scripts"):
            for width in (101, 120):
                with self.subTest(kind=kind, width=width), patch.object(k8s_doc.curses, "curs_set"):
                    screen = FakeScreen(["Q"], height=20, width=width)
                    k8s_doc.example_search_browser(screen, [], "deployment", 0, False, 0, kind)
                    header = next(text for row, text in screen.frames[-1] if row == 0)
                    self.assertIn("{} results for 'deployment'".format(kind.upper()), header)
                    self.assertNotIn(k8s_doc.REPOSITORY_URL.split("://", 1)[-1], header)

    def test_yaml_keyword_view_filters_examples_from_all_matching_pages(self):
        other = {"title": "Tasks", "path": "/docs/tasks/setup/", "url": "https://kubernetes.io/docs/tasks/setup/"}
        matches = [
            dict(DOCUMENT, heading="YAML", kind="yaml", content="kind: Pod", description="Pod manifest"),
            dict(DOCUMENT, heading="YAML", kind="yaml", content="kind: Service", description="Service manifest"),
            dict(other, heading="YAML", kind="yaml", content="kind: Job", description="Job manifest"),
        ]
        pages = {
            DOCUMENT["url"]: '<main><p>Inspect a pod.</p><pre><code class="language-bash">kubectl get pods</code></pre></main>',
            other["url"]: '<main><p>Run a setup script.</p><pre><code class="language-bash">#!/bin/sh\nkubectl get jobs</code></pre></main>',
        }
        screen = FakeScreen(["x", "/", *"Inspect a pod", "\n", "q", "q", "q"], height=40, width=140)
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "fetch", side_effect=lambda url: pages[url]) as fetch, \
             patch.object(k8s_doc.curses, "curs_set"):
            k8s_doc.example_search_browser(screen, matches, "needle", 0, False, 0)
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertTrue(any("YAML results for 'needle'" in frame and "kind: Job" in frame for frame in frames))
        self.assertTrue(any("COMMANDS results" in frame and "Inspect a pod" in frame
                            and "kubectl get pods" in frame and DOCUMENT["url"] in frame for frame in frames))
        self.assertTrue(any("Match 1 of 1." in frame for frame in frames))
        self.assertTrue(any("COMMANDS results" in frame and "Run a setup script" in frame
                            and "#!/bin/sh" in frame and other["url"] in frame for frame in frames))
        self.assertIn("YAML results", frames[-1])
        self.assertEqual(fetch.call_count, 2)

    def test_yaml_keyword_view_empty_cancel_and_incomplete_filter(self):
        item = dict(DOCUMENT, heading="", kind="yaml", content="kind: Pod", description="Pod")
        screen = FakeScreen(["x", "q", "a", "q"], height=24, poll_keys=["q"])

        def find_examples(entries, query, kind, refresh, progress):
            if kind == "all":
                progress(1, 1, entries[0])
            return ([], 1, False) if kind == "commands_scripts" else ([], 0, False)

        with patch.object(k8s_doc, "search_examples", side_effect=find_examples), \
             patch.object(k8s_doc.curses, "curs_set"):
            k8s_doc.example_search_browser(screen, [item], "pods", 0, False, 2)
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertTrue(any("No command examples found" in frame and "2 initial, 1 filter" in frame for frame in frames))
        self.assertTrue(any("Filter cancelled" in frame and "2 initial" in frame for frame in frames))
        self.assertIn("YAML results", frames[-1])

    def test_yaml_keyword_view_main_and_quit_work_from_filtered_view_and_indexing(self):
        item = dict(DOCUMENT, heading="", kind="yaml", content="kind: Pod", description="Pod")
        for key, expected in (("m", "main"), ("Q", None)):
            with self.subTest(key=key), patch.object(k8s_doc.curses, "curs_set"), \
                 patch.object(k8s_doc, "search_examples", return_value=([], 0, False)):
                screen = FakeScreen(["x", key])
                self.assertEqual(k8s_doc.example_search_browser(screen, [item], "pods", 0, False, 0), expected)
            with self.subTest(indexing=key), patch.object(k8s_doc.curses, "curs_set"):
                screen = FakeScreen(["x"], poll_keys=[key])
                def search(entries, query, kind, refresh, progress):
                    progress(1, 1, entries[0])
                with patch.object(k8s_doc, "search_examples", side_effect=search):
                    self.assertEqual(k8s_doc.example_search_browser(screen, [item], "pods", 0, False, 0), expected)
                    self.assertFalse(screen.nonblocking)

    def test_yaml_keyword_view_searches_wrapped_lines_and_filters_all_matches_under_limit(self):
        other = {"title": "Tasks", "path": "/docs/tasks/setup/", "url": "https://kubernetes.io/docs/tasks/setup/"}
        matches = [
            dict(DOCUMENT, heading="", kind="yaml", content="kind: Pod", description="Pod"),
            dict(other, heading="", kind="yaml", content="a very long phrase crossing the terminal edge", description="Job"),
        ]
        screen = FakeScreen(["/", *"crossing the terminal", "\n", "x", "q", "Q"], height=40, width=22)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc, "search_examples", return_value=([], 0, False)) as search:
            k8s_doc.example_search_browser(screen, matches, "pods", 1, False, 0)
        self.assertEqual([entry["url"] for entry in search.call_args.args[0]], [DOCUMENT["url"], other["url"]])
        self.assertTrue(any("No matches found." in "\n".join(line for _, line in frame)
                            for frame in screen.frames))
        screen = FakeScreen(["/", *"crossing the terminal", "\n", "Q"], height=40, width=22)
        with patch.object(k8s_doc.curses, "curs_set"):
            k8s_doc.example_search_browser(screen, matches, "pods", 0, False, 0)
        self.assertTrue(any("Match 1 of 1." in "\n".join(line for _, line in frame)
                            for frame in screen.frames))

    def test_content_results_filter_yaml_and_commands_with_descriptions(self):
        other = {"title": "Tasks", "path": "/docs/tasks/setup/", "url": "https://kubernetes.io/docs/tasks/setup/"}
        page = (
            '<main><h1>Examples</h1><p>First YAML description.</p>'
            '<pre><code class="language-yaml">kind: Pod\nmetadata:\n  name: demo</code></pre>'
            '<p>Inspect a node.</p><pre><code class="language-bash">kubectl get nodes</code></pre></main>'
        )
        indexed = [
            dict(DOCUMENT, text="needle first. needle again."),
            dict(other, text="needle on another page."),
        ]
        screen = FakeScreen([
            "/", *"needle", "\n", "y", "/", *"YAML description", "\n", "\n", "q", "q", "q",
            "x", "\n", "q", "q", "Q",
        ], height=24, width=140)
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "build_content_index", return_value=(indexed, False, 0)), \
             patch.object(k8s_doc, "search_examples", wraps=k8s_doc.search_examples) as search:
            frames = run_browser(screen, initial_document=None, page=page, entries=[DOCUMENT, other])
        self.assertEqual(len(search.call_args_list), 2)
        self.assertEqual([entry["url"] for entry in search.call_args_list[0].args[0]], [DOCUMENT["url"], other["url"]])
        self.assertEqual(search.call_args_list[0].args[1:3], ("", "yaml"))
        self.assertEqual(search.call_args_list[1].args[1:3], ("", "commands"))
        self.assertTrue(any("YAML examples in matching pages" in frame and "First YAML description" in frame for frame in frames))
        self.assertTrue(any("kind: Pod" in frame and DOCUMENT["url"] in frame for frame in frames))
        self.assertTrue(any("Command examples in matching pages" in frame and "Inspect a node" in frame for frame in frames))
        self.assertTrue(any("kubectl get nodes" in frame and DOCUMENT["url"] in frame for frame in frames))
        self.assertIn("Search  |", frames[-1])

    def test_content_result_filter_cancel_returns_to_results(self):
        indexed = [dict(DOCUMENT, text="needle present")]
        screen = FakeScreen(["/", *"needle", "\n", "y", "Q"], poll_keys=["q"], height=24)
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "build_content_index", return_value=(indexed, False, 0)):
            frames = run_browser(screen, initial_document=None)
        self.assertIn("Search  |", frames[-1])
        self.assertIn("cancelled", frames[-1].lower())

    def test_filtered_example_does_not_show_previous_page_as_its_source(self):
        other = {"title": "Tasks", "path": "/docs/tasks/setup/", "url": "https://kubernetes.io/docs/tasks/setup/"}
        result = dict(other, heading="Example", kind="yaml", content="kind: Pod",
                      description="A pod manifest")
        screen = FakeScreen(["q", "/", *"needle", "\n", "y", "\n", "Q"], height=24, width=140)
        with patch.object(k8s_doc, "build_content_index", return_value=(
            [dict(other, text="needle")], False, 0,
        )), patch.object(k8s_doc, "search_examples", return_value=([result], 0, False)):
            frames = run_browser(screen, entries=[DOCUMENT, other])
        detail = next(frame for frame in frames if "Source shown below" in frame)
        self.assertIn(other["url"], detail)
        self.assertNotIn(DOCUMENT["url"], detail)

    def test_content_result_filter_shows_empty_and_incomplete_results(self):
        indexed = [dict(DOCUMENT, text="needle present")]
        result = {"title": "Pods", "heading": "Example", "path": DOCUMENT["path"],
                  "url": DOCUMENT["url"], "kind": "yaml", "content": "kind: Pod",
                  "description": "A pod manifest"}
        screen = FakeScreen(["/", *"needle", "\n", "x", "q", "y", "q", "Q"], height=24)
        with patch.object(k8s_doc, "build_content_index", return_value=(indexed, False, 0)), \
             patch.object(k8s_doc, "search_examples", side_effect=[([], 0, False), ([result], 1, False)]):
            frames = run_browser(screen, initial_document=None)
        self.assertTrue(any("No matching examples" in frame and "Command examples in matching pages" in frame for frame in frames))
        self.assertTrue(any("A pod manifest" in frame and "results may be incomplete" in frame for frame in frames))
        self.assertIn("Search  |", frames[-1])

    def test_page_script_examples_show_usage_and_options(self):
        page = (
            "<main><h1>Deploy</h1><h2>Usage</h2><p>Run deploy.sh [options].</p>"
            "<h2>Example</h2><p>Deploy a pod.</p>"
            '<pre><code class="language-bash">#!/bin/sh\nkubectl apply -f pod.yaml</code></pre>'
            "<p><code>-f</code> selects a file.</p></main>"
        )
        screen = FakeScreen(["e", "k", "k", "\n", "\n", "Q"], height=40)
        frames = run_browser(screen, page=page)
        self.assertTrue(any("Script examples: Pods" in frame for frame in frames))
        self.assertTrue(any("#!/bin/sh" in frame and "Run deploy.sh [options]" in frame
                            and "selects a file" in frame for frame in frames))

    def test_multiline_shell_examples_are_available_as_whole_scripts(self):
        page = (
            '<main><h1>Deploy</h1><pre><code class="language-bash">'
            "kubectl get pods\nkubectl apply -f pod.yaml</code></pre></main>"
        )
        frames = run_browser(FakeScreen(["z", "\n", "Q"], height=24), page=page)
        self.assertTrue(any("Script examples: Pods" in frame for frame in frames))
        self.assertTrue(any("kubectl get pods" in frame and "kubectl apply -f pod.yaml" in frame for frame in frames))

    def test_command_detail_shows_documented_options(self):
        screen = FakeScreen(["x", "\n", "Q"], height=40)
        frames = run_browser(screen)
        self.assertTrue(any("Command:  kubectl get pods --namespace demo" in frame
                            and "OPTIONS MENTIONED IN THIS DOCUMENT" in frame
                            and "--namespace" in frame for frame in frames))

    def test_main_search_no_matches_returns_to_menu_with_q(self):
        screen = FakeScreen(["/", *"missing", "\n", "y", "q", "Q"], height=24)
        with patch.object(k8s_doc, "build_content_index", return_value=(
            [dict(DOCUMENT, text="Overview of pods.")], False, 0,
        )):
            frames = run_browser(screen, initial_document=None)
        self.assertTrue(any("No pages matched" in frame for frame in frames))
        self.assertTrue(any("No matching pages to filter." in frame for frame in frames))
        self.assertIn("Pods", frames[-1])
        self.assertIn("k8s-doc  |  1 result", frames[-1])

    def test_main_search_can_cancel_indexing_and_return_to_menu(self):
        screen = FakeScreen(["/", *"pods", "\n", "Q"], poll_keys=["q"])
        with tempfile.TemporaryDirectory() as directory, patch.object(k8s_doc, "CACHE_DIR", directory):
            frames = run_browser(screen, initial_document=None)
            self.assertEqual(list(pathlib.Path(directory).iterdir()), [])
        self.assertIn("Search cancelled", frames[-1])
        self.assertIn("Pods", frames[-1])

    def test_main_search_groups_occurrences_by_page_and_opens_matches(self):
        task = {"title": "Tasks", "path": "/docs/tasks/example/", "url": "https://kubernetes.io/docs/tasks/example/"}
        task_page = "<main><h1>Tasks</h1><p>First secret phrase.</p><p>Second SECRET phrase.</p></main>"
        indexed = [dict(task, text=k8s_doc.extract_article(task_page))]
        screen = FakeScreen(["3", "/", *"secret phrase", "\n", "\n", "n", "q", "q", "Q"], height=24)
        with patch.object(k8s_doc, "build_content_index", return_value=(indexed, False, 0)) as build:
            frames = run_browser(screen, initial_document=None, page=task_page, entries=[DOCUMENT, task])
        self.assertEqual(build.call_args.args[0], [task])
        self.assertTrue(any("1 matching page" in frame
                            and "First secret phrase" in frame and task["path"] in frame for frame in frames))
        self.assertTrue(any("Found 'secret phrase' (2/2)" in frame for frame in frames))
        self.assertIn("k8s-doc  |  1 result", frames[-1])
        self.assertIn("Tasks", frames[-1])

    def test_content_search_details_toggle_and_reset_for_new_search(self):
        indexed = [dict(DOCUMENT, text="needle first occurrence. needle again.")]
        screen = FakeScreen(["/", *"needle", "\n", "d", "q",
                             "/", *"needle", "\n", "Q"], height=24, width=140)
        with patch.object(k8s_doc, "build_content_index", return_value=(indexed, False, 0)):
            frames = run_browser(screen, initial_document=None)
        results = [frame for frame in frames if "matching page" in frame]
        self.assertIn("needle first occurrence", results[0])
        self.assertIn("2 matches", results[0])
        self.assertNotIn("needle first occurrence", results[1])
        self.assertIn("needle first occurrence", results[-1])

    def test_content_search_shows_excerpt_with_long_page_path(self):
        long_page = dict(DOCUMENT, path="/docs/concepts/" + "long-section/" * 8)
        indexed = [dict(long_page, text="needle useful context")]
        screen = FakeScreen(["/", *"needle", "\n", "Q"], height=24, width=70)
        with patch.object(k8s_doc, "build_content_index", return_value=(indexed, False, 0)):
            frames = run_browser(screen, initial_document=None, entries=[long_page])
        self.assertIn("needle useful context", frames[-1])

    def test_title_search_q_clears_filter_instead_of_exiting(self):
        screen = FakeScreen(["o", "\n", *"missing", "\n", "q", "Q"], height=24)
        frames = run_browser(screen, initial_document=None)
        self.assertTrue(any("0 matching documents" in frame for frame in frames))
        self.assertIn("Search cleared.", frames[-1])
        self.assertIn("Pods", frames[-1])

    def test_cross_page_search_in_browser(self):
        result = {"title": "Pods", "heading": "Setup", "path": DOCUMENT["path"],
                  "url": DOCUMENT["url"], "kind": "commands", "content": "kubectl get pods"}
        screen = FakeScreen(["o", *["k"] * 15, "\n", *"pods", "\n", *"commands", "\n", "\n", "q", "q", "Q"], height=24)
        with patch.object(k8s_doc, "search_examples", return_value=([result], 0, False)):
            frames = run_browser(screen)
        self.assertTrue(any("Cross-page examples: pods (commands)" in frame for frame in frames))
        self.assertTrue(any(DOCUMENT["url"] in frame for frame in frames))

    def test_cross_page_example_filter_and_details_include_page_options(self):
        result = dict(DOCUMENT, heading="Setup", kind="commands", content="kubectl get pods",
                      description="List pods", options=[("--context", "Choose a cluster")], usage=[])
        screen = FakeScreen(["o", *["k"] * 15, "\n", *"pods", "\n", *"commands", "\n",
                             "/", *"--context", "\n", "\n", "Q"], height=24, width=120)
        with patch.object(k8s_doc, "search_examples", return_value=([result], 0, False)):
            frames = run_browser(screen)
        self.assertTrue(any("Filter: --context | 1 results" in frame for frame in frames))
        self.assertTrue(any("Choose a cluster" in frame for frame in frames))

    def test_example_list_navigation(self):
        page = '<main><h1>Pod</h1><pre><code class="language-yaml">kind: Pod\n  metadata:\n    name: demo</code></pre></main>'
        frames = run_browser(FakeScreen(["y", "C", "w", "\n", "q", "m", "Q"], height=24, width=120), page=page)
        self.assertTrue(any("m main" in frame
                            and "C copy" not in frame and "w export" not in frame for frame in frames))
        self.assertTrue(any("kind: Pod" in frame and "metadata:" in frame for frame in frames))
        self.assertIn("Back to the main documentation list.", frames[-1])

    def test_example_list_page_navigation_opens_selected_example(self):
        page = "<main>" + "".join(
            '<p>Manifest {0}.</p><pre><code class="language-yaml">kind: Pod\n'
            'metadata:\n  name: pod-{0}</code></pre>'.format(index)
            for index in range(6)
        ) + "</main>"
        frames = run_browser(FakeScreen(["y", k8s_doc.curses.KEY_NPAGE, "\n", " ", "Q"],
                                        height=8, width=120), page=page)
        self.assertIn("Manifest 4", frames[-1])
        self.assertTrue(any("Manifest" in frame and "kind: Pod" in frame for frame in frames))

    def test_history_remains_accessible_without_bookmark_actions(self):
        screen = FakeScreen(["b", "o", *["k"] * 16, "\n", "Q"], height=24)
        with patch.object(k8s_doc, "load_saved_state", return_value={"history": [DOCUMENT]}):
            frames = run_browser(screen)
        self.assertFalse(any("bookmark" in frame.lower() for frame in frames))
        self.assertTrue(any("1 pages in history for this documentation version." in frame for frame in frames))

    def test_heading_examples_can_be_filtered_and_opened(self):
        page = (
            "<main><h1>Guide</h1><h2>First</h2>"
            "<pre><code>kubectl get pods\nkubectl describe pods</code></pre>"
            "<h2>Second</h2><pre><code>echo hello\nkubectl get nodes</code></pre>"
            "<h2>Second</h2><p>Unique second section</p>"
            "<pre><code>echo duplicate</code></pre></main>"
        )
        screen = FakeScreen([
            "s", "/", *"kubectl", "\n", "k", "k", "k", "\n", "q",
            "/", *"duplicate", "\n", "\n", "q", "\x1b", "Q",
        ], height=24)
        frames = run_browser(screen, page=page)
        initial = next(frame for frame in frames if "Headings in Pods" in frame)
        self.assertIn("kubectl get pods", initial)
        self.assertIn("echo duplicate", initial)
        filtered = next(frame for frame in frames if "Filter: kubectl" in frame)
        self.assertIn("First", filtered)
        self.assertIn("Second", filtered)
        self.assertNotIn("echo duplicate", filtered)
        self.assertTrue(any("Unique second section" in frame for frame in frames))
        self.assertTrue(any("Filter: (none)" in frame for frame in frames[-2:]))

    def test_heading_filter_matches_scripts_yaml_and_headings(self):
        page = (
            "<main><h1>Guide</h1><h2>Setup</h2>"
            "<pre><code>#!/bin/sh\nprintf &quot;hello&quot;</code></pre>"
            "<h3>Manifest</h3><pre><code>kind: Pod\nmetadata:\n  name: demo</code></pre>"
            "<h2>Other</h2><pre><code>echo hello</code></pre></main>"
        )
        screen = FakeScreen([
            "s", "/", *"hello", "\n",
            "/", *"MANIFEST", "\n",
            "/", *"not-present", "\n", "\x1b", "Q",
        ], height=24)
        frames = run_browser(screen, page=page)
        hello = next(frame for frame in frames if "Filter: hello" in frame)
        self.assertIn('printf "hello"', hello)
        self.assertIn("echo hello", hello)
        self.assertNotIn("kind: Pod", hello)
        manifest = next(frame for frame in frames if "Filter: MANIFEST" in frame)
        self.assertIn("kind: Pod", manifest)
        self.assertNotIn("name: demo", manifest)
        self.assertTrue(any("No matching headings or examples" in frame for frame in frames))
        self.assertIn("Filter: (none)", frames[-1])

    def test_initial_sections_filter_code_open_details_and_quit(self):
        page = (
            "<main><h1>Pods</h1><h2>Workloads</h2><p>Workload details.</p>"
            "<h4>Note:</h4><p>Important note.</p>"
            "<h2>Commands</h2><pre><code>kubectl get pods</code></pre></main>"
        )
        screen = FakeScreen(["/", *"kubectl", "\n", "k", "\n", "q", "\x1b", "q"], height=20)
        frames = run_browser(screen, page=page, initial_sections=True)
        initial = next(frame for frame in frames if "Headings in Pods" in frame)
        self.assertIn("Workloads", initial)
        self.assertIn("kubectl get pods", initial)
        self.assertNotIn("Note:", initial)
        filtered = next(frame for frame in frames if "Filter: kubectl" in frame)
        self.assertIn("Commands", filtered)
        self.assertNotIn("Workloads", filtered)
        self.assertTrue(any("Example from Pods" in frame and "kubectl get pods" in frame for frame in frames))
        self.assertIn("Filter: (none)", frames[-1])

    def test_initial_sections_main_then_other_page_returns_to_article(self):
        screen = FakeScreen(["m", "\n", "s", "q", "Q"], height=20)
        frames = run_browser(screen, initial_sections=True)
        self.assertIn("Headings in Pods", frames[-2])
        self.assertIn("Press l for page links", frames[-1])

    def test_sections_type_filter_and_context_help(self):
        page = (
            '<main><h1>Guide</h1><h2>Manifests</h2>'
            '<pre><code class="language-yaml">kind: Pod\nmetadata:\n  name: secret</code></pre>'
            '<h2>Commands</h2><pre><code class="language-bash">kubectl get pods</code></pre>'
            '<h2>Scripts</h2><pre><code class="language-python">print("hello")</code></pre>'
            '<h2>Explanation</h2><p>No examples.</p></main>'
        )
        screen = FakeScreen(["t", "?", "q", "/", *"secret", "\n", "k", "\n", "q",
                             "\x1b", "t", "t", "e", "e", "Q"], height=24, width=120)
        frames = run_browser(screen, page=page, initial_sections=True)
        initial = next(frame for frame in frames if "Type: all | Filter: (none)" in frame)
        self.assertIn("[YAML] kind: Pod", initial)
        self.assertNotIn("name: secret", initial)
        yaml = next(frame for frame in frames if "Type: yaml | Filter: (none)" in frame)
        self.assertIn("Manifests", yaml)
        self.assertNotIn("Commands", yaml)
        self.assertNotIn("Explanation", yaml)
        help_frame = next(frame for frame in frames if "Headings and examples help" in frame)
        self.assertIn("e               Choose example type", help_frame)
        self.assertIn("t               Cycle", help_frame)
        filtered = next(frame for frame in frames if "Type: yaml | Filter: secret" in frame)
        self.assertIn("name: secret", filtered)
        self.assertTrue(any("Example from Pods" in frame and "kind: Pod" in frame
                            and "name: secret" in frame for frame in frames))
        commands = next(frame for frame in frames if "Type: commands | Filter: (none)" in frame)
        self.assertIn("kubectl get pods", commands)
        self.assertNotIn("Manifests", commands)
        scripts = next(frame for frame in frames if "Type: scripts | Filter: (none)" in frame)
        self.assertIn('print("hello")', scripts)
        self.assertTrue(any("Type: all | Filter: (none)" in frame for frame in frames[1:]))

    def test_sections_e_shows_example_types_and_restores_heading_view(self):
        page = (
            '<main><pre><code class="language-bash">kubectl version</code></pre>'
            '<h1>Guide</h1><h2>Manifests</h2>'
            '<pre><code class="language-yaml">kind: Pod\nmetadata:\n  name: secret</code></pre>'
            '<h2>Commands</h2><pre><code class="language-bash">kubectl get pods</code></pre>'
            '<h2>Scripts</h2><pre><code class="language-python">print("hello")</code></pre>'
            '<h2>Explanation</h2><p>No examples.</p></main>'
        )
        screen = FakeScreen(["t", "e", "\n", "/", *"secret", "\n", "\n", "q",
                             "q", "q", "q", "Q"], height=24, width=120)
        frames = run_browser(screen, page=page, initial_sections=True)
        menu = next(frame for frame in frames if "Examples in Pods" in frame)
        self.assertIn("YAML examples  (1 found)", menu)
        self.assertIn("Command examples  (2 found; 0 flags mentioned)", menu)
        self.assertIn("Script examples  (1 found; 0 flags mentioned)", menu)
        self.assertNotIn("All examples", menu)
        self.assertNotIn("Other examples", menu)
        listing = next(frame for frame in frames if "YAML examples: Pods" in frame)
        self.assertIn("Pod/secret | Manifests", listing)
        filtered = next(frame for frame in frames if "YAML examples: Pods" in frame and "Filter: secret" in frame)
        self.assertIn("Pod/secret", filtered)
        self.assertTrue(any("Press q to return to the example list" in frame and "kind: Pod" in frame
                            and "name: secret" in frame for frame in frames))
        self.assertIn("Headings in Pods", frames[-1])
        self.assertIn("Type: yaml", frames[-1])

    def test_sections_example_totals_exclude_console_output(self):
        page = ('<main><h1>Guide</h1><h2>Observe</h2>'
                '<pre><code class="language-shell">kubectl get pods</code></pre>'
                '<pre><code class="language-console"><span class="go">'
                'NAME    READY\npod     1/1</span></code></pre></main>')
        frames = run_browser(FakeScreen(["e", "Q"], height=20, width=120),
                             page=page, initial_sections=True)
        menu = next(frame for frame in frames if "Examples in Pods" in frame)
        self.assertIn("Command examples  (1 found; 0 flags mentioned)", menu)
        self.assertIn("Script examples  (0 found; 0 flags mentioned)", menu)

    def test_sections_e_restores_filtered_headings_and_handles_empty_page(self):
        page = "<main><h1>Guide</h1><h2>Empty</h2><p>No examples.</p></main>"
        screen = FakeScreen(["/", *"Empty", "\n", "e", "\n", "q", "q", "Q"], height=20, width=120)
        frames = run_browser(screen, page=page, initial_sections=True)
        self.assertTrue(any("YAML examples: Pods" in frame and "No matching examples" in frame
                            for frame in frames))
        empty = next(frame for frame in frames if "Examples in Pods" in frame)
        self.assertIn("YAML examples  (none found)", empty)
        self.assertIn("Command examples  (0 found; 0 flags mentioned)", empty)
        self.assertIn("Script examples  (0 found; 0 flags mentioned)", empty)
        self.assertIn("Headings in Pods", frames[-1])
        self.assertIn("Filter: Empty", frames[-1])

    def test_sections_example_totals_are_page_wide_and_allow_overlapping_types(self):
        page = (
            '<main><h1>Guide</h1><p>Use --namespace and --context to choose a cluster.</p>'
            '<pre><code class="language-yaml">kind: Pod\nmetadata:\n  name: secret</code></pre>'
            '<pre><code class="language-bash">kubectl get pods --all-namespaces\n'
            'kubectl get nodes</code></pre>'
            '<pre><code class="language-python">print("hello")</code></pre>'
            '<pre><code class="language-text">plain output</code></pre></main>'
        )
        screen = FakeScreen(["e", "\n", "/", *"secret", "\n", "q", "q", "Q"], height=24, width=120)
        frames = run_browser(screen, page=page, initial_sections=True)
        listing = next(frame for frame in frames if "Examples in Pods" in frame)
        self.assertIn("YAML examples  (1 found)", listing)
        self.assertIn("Command examples  (1 found; 2 flags mentioned)", listing)
        self.assertIn("Script examples  (2 found; 2 flags mentioned)", listing)
        self.assertNotIn("Other examples", listing)
        self.assertNotIn("All examples", listing)
        self.assertTrue(any("YAML examples: Pods" in frame and "Filter: secret | 1 results" in frame
                            for frame in frames))

    def test_sections_other_examples_remain_available_via_heading_filter(self):
        page = ('<main><h1>Guide</h1><h2>Output</h2>'
                '<pre><code class="language-text">plain output</code></pre></main>')
        screen = FakeScreen(["e", "q", "t", "t", "t", "t", "k", "\n", "Q"],
                            height=24, width=100)
        frames = run_browser(screen, page=page, initial_sections=True)
        menu = next(frame for frame in frames if "Examples in Pods" in frame)
        self.assertNotIn("Other examples", menu)
        self.assertNotIn("All examples", menu)
        self.assertTrue(any("Type: other" in frame and "[OTHER] plain output" in frame for frame in frames))
        self.assertTrue(any("Example from Pods" in frame and "plain output" in frame for frame in frames))

    def test_sections_menu_counts_match_descriptive_type_lists(self):
        page = '<main><h1>Guide</h1>' + "".join(
            '<h2>Section {0}</h2><pre><code class="language-yaml">'
            'apiVersion: v1\nkind: Pod\nmetadata:\n  name: pod-{0}</code></pre>'.format(index)
            for index in range(10)
        ) + ('<h2>Commands</h2><pre><code class="language-bash">kubectl get pods</code></pre>'
             '<h2>Script</h2><pre><code class="language-python">print("hello")</code></pre>'
             '<h2>Other</h2><pre><code>plain output</code></pre></main>')
        screen = FakeScreen(["e", "?", "q", "\n", "/", *"pod-9", "\n", "\n", "q",
                             "q", "q", "k", "\n", "q", "k", "\n", "q",
                             "k", "\n", "Q"], height=30, width=120)
        frames = run_browser(screen, page=page, initial_sections=True)
        menu = next(frame for frame in frames if "Examples in Pods" in frame)
        for expected in ("YAML examples  (10 found)", "Command examples  (1 found",
                         "Script examples  (1 found"):
            self.assertIn(expected, menu)
        self.assertNotIn("Other examples", menu)
        self.assertNotIn("All examples", menu)
        yaml = next(frame for frame in frames if "YAML examples: Pods" in frame
                    and "Filter: (none) | 10 results" in frame)
        self.assertIn("Pod/pod-0 | Section 0", yaml)
        self.assertIn("Pod/pod-9 | Section 9", yaml)
        self.assertTrue(any("Page examples help" in frame and "Filter examples" in frame for frame in frames))
        self.assertTrue(any("Filter: pod-9 | 1 results" in frame for frame in frames))
        self.assertTrue(any("name: pod-9" in frame and "Press q to return to the example list" in frame
                            for frame in frames))
        for title, count in (("Command", 1), ("Script", 1)):
            self.assertTrue(any("{} examples: Pods".format(title) in frame
                                and "Filter: (none) | {} results".format(count) in frame
                                for frame in frames), title)

    def test_sections_example_totals_and_paging_in_small_terminal(self):
        page = (
            '<main><h1>Guide</h1>'
            '<pre><code class="language-yaml">kind: Pod</code></pre>'
            '<pre><code class="language-bash">kubectl get pods</code></pre>'
            '<pre><code class="language-python">print("hello")</code></pre>'
            '<pre><code class="language-text">plain output</code></pre></main>'
        )
        screen = FakeScreen(["e", "k", "k", "k", "\n", "\n", k8s_doc.curses.KEY_NPAGE, "Q"],
                            height=8, width=38)
        frames = run_browser(screen, page=page, initial_sections=True)
        self.assertTrue(any("Script examples  (1 found;" in frame for frame in frames))
        self.assertFalse(any("Other examples" in frame or "All examples" in frame for frame in frames))
        self.assertTrue(any('print("hello")' in frame
                            for frame in frames))

    def test_sections_examples_opened_from_page_and_actions(self):
        document = {"title": "Deployments", "path": "/docs/concepts/workloads/controllers/deployment/",
                    "url": "https://kubernetes.io/docs/concepts/workloads/controllers/deployment/"}
        page = ('<main><h1>Deployments</h1><h2>Examples</h2>'
                '<pre><code class="language-yaml">kind: Deployment</code></pre>'
                '<pre><code class="language-bash">kubectl get deployments</code></pre>'
                '<pre><code class="language-python">print("deployment")</code></pre></main>')
        actions_to_sections = 4 + len(k8s_doc.DOC_AREAS)
        screen = FakeScreen(["s", "e", "o", *["k"] * actions_to_sections, "\n", "e", "Q"],
                            height=24, width=120)
        frames = run_browser(screen, initial_document=document, page=page)
        examples = [frame for frame in frames if "Examples in Deployments" in frame]
        self.assertGreaterEqual(len(examples), 2)
        for frame in examples:
            self.assertIn("YAML examples  (1 found)", frame)
            self.assertIn("Command examples  (1 found; 0 flags mentioned)", frame)
            self.assertIn("Script examples  (1 found; 0 flags mentioned)", frame)
        self.assertTrue(any("Headings in Deployments" in frame for frame in frames))

    def test_sections_page_chooser_keeps_list_on_fetch_failure(self):
        first = dict(DOCUMENT, title="Static Pods", path="/docs/concepts/static-pods/",
                     url="https://kubernetes.io/docs/concepts/static-pods/")
        second = dict(DOCUMENT, title="Static Pod", path="/docs/tasks/static-pod/",
                      url="https://kubernetes.io/docs/tasks/static-pod/")
        screen = FakeScreen(["\n", "k", "\n", "q", "q"], height=20, width=120)
        with patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
             patch.object(k8s_doc, "fetch", side_effect=[URLError("unavailable"),
                                                        "<main><h1>Task heading</h1></main>"]), \
             patch.object(k8s_doc, "save_visit"):
            k8s_doc.keyboard_browser(screen, [first, second], initial_page_results=[first, second],
                                     initial_section_results=True)
        frames = screen_frames(screen)
        self.assertTrue(any("Could not load page" in frame and "unavailable" in frame for frame in frames))
        self.assertTrue(any("Headings in Static Pod" in frame and "Task heading" in frame for frame in frames))
        self.assertIn("Choose a page", frames[-1])

    def test_heading_code_lines_can_be_paged_and_opened(self):
        page = (
            "<main><h2>Script</h2><p>Script details.</p><pre><code>"
            + "\n".join("echo line{}".format(i) for i in range(20))
            + "</code></pre></main>"
        )
        screen = FakeScreen(["s", k8s_doc.curses.KEY_NPAGE, "\n",
                             k8s_doc.curses.KEY_NPAGE, "q", "Q"], height=10)
        frames = run_browser(screen, page=page)
        initial = next(frame for frame in frames if "Headings in Pods" in frame)
        self.assertIn("echo line0", initial)
        self.assertNotIn("echo line6", initial)
        self.assertTrue(any("Example from Pods" in frame and "echo line6" in frame for frame in frames))
        self.assertIn("Headings in Pods", frames[-1])

    def test_scrolled_actions_and_headings_remain_visible(self):
        screen = FakeScreen(["o", *["k"] * 13, "q", "s", *["k"] * 12, "Q"])
        frames = run_browser(screen)
        self.assertTrue(any("Show command examples" in frame for frame in frames))
        self.assertTrue(any("Section 11" in frame for frame in frames))

    def test_help_returns_to_the_page(self):
        frames = run_browser(FakeScreen(["?", "q", "Q"]))
        help_index = next(i for i, frame in enumerate(frames) if "Keyboard guide" in frame)
        self.assertIn("Pods", frames[help_index + 1])
        self.assertIn("internal links", frames[help_index + 1])

    def test_nested_language_class_identifies_yaml(self):
        blocks = k8s_doc.extract_code_blocks(PAGE, "yaml")
        self.assertEqual(len(blocks), 1)
        self.assertIn("replicas: 2", blocks[0])

    def test_examples_are_filterable_and_return_to_the_selected_category(self):
        screen = FakeScreen([
            "e", "k", "\n",
            "/", *"nodes", "\n", "\n", "/", *"kubectl", "\n", "n", "q",
            "/", "\n", "k", "k", "\n", "q", "q", "q", "Q",
        ], height=24)
        frames = run_browser(screen)
        filtered = [frame for frame in frames if "Filter: nodes | 1 results" in frame]
        self.assertTrue(filtered)
        self.assertIn("Inspect a node", filtered[0])
        self.assertNotIn("Command 1", filtered[0])
        self.assertTrue(any("kubectl get nodes" in frame for frame in frames))
        self.assertTrue(any("OPTIONS MENTIONED IN THIS DOCUMENT" in frame for frame in frames))
        self.assertTrue(any("Examples in Pods" in frame for frame in frames))

    def test_document_search_headings_links_and_back_navigation(self):
        screen = FakeScreen([
            "/", *"overview", "\n", "n",
            "s", "/", *"Section 10", "\n", "\n", "q", "q",
            "l", "/", *"service", "\n", "\n", "q", "q", "m", "Q",
        ], height=24)
        frames = run_browser(screen)
        self.assertTrue(any("Found 'overview'" in frame for frame in frames))
        self.assertTrue(any("Filter: Section 10" in frame for frame in frames))
        self.assertTrue(any("Details 10" in frame for frame in frames))
        self.assertTrue(any("Documentation links in Pods" in frame for frame in frames))
        self.assertTrue(any("Filter: service" in frame for frame in frames))
        self.assertTrue(any("Back to the main documentation list." in frame for frame in frames))

    def test_direct_examples_from_list_return_to_list(self):
        frames = run_browser(FakeScreen(["y", "\n", "q", "q", "Q"], height=24), initial_document=None)
        self.assertTrue(any("YAML examples: Pods" in frame for frame in frames))
        self.assertTrue(any("replicas: 2" in frame for frame in frames))
        self.assertIn("k8s-doc  |  1 result", frames[-1])

    def test_every_page_action_can_be_selected(self):
        cases = [
            (0, [*"pods", "\n", "Q"], "matching documents"),
            (1, [*"pods", "\n", "Q"], "Full-text search used cached index"),
            (2, ["Q"], "Choose documentation category"),
            (3, ["Q"], "pages in Documentation"),
            (4, ["Q"], "pages in Concepts"),
            (5, ["Q"], "pages in Tasks"),
            (6, ["Q"], "pages in Tutorials"),
            (7, ["Q"], "pages in Reference"),
            (8, [*"overview", "\n", "Q"], "Found 'overview'"),
            (9, ["Q"], "Headings in Pods"),
            (10, ["Q"], "Documentation links in Pods"),
            (11, ["Q"], "YAML examples: Pods"),
            (12, ["Q"], "Command examples: Pods"),
            (13, ["Q"], "Back to the main documentation list"),
            (14, [], "Quit the browser"),
        ]
        for index, remaining, expected in cases:
            with self.subTest(action=index):
                screen = FakeScreen(["o", *["k"] * index, "\n", *remaining], height=24)
                with patch.object(
                    k8s_doc, "search_document_content",
                    return_value=([DOCUMENT], 1, 0, True),
                ):
                    frames = run_browser(screen)
                self.assertTrue(any(expected in frame for frame in frames))


class FeatureTests(unittest.TestCase):
    def test_cache_info_does_not_show_repository(self):
        for is_terminal, no_color in ((True, False), (True, True), (False, False)):
            with self.subTest(is_terminal=is_terminal, no_color=no_color):
                output = io.StringIO()
                args = ["k8s-doc", "--cache-info"] + (["--no-color"] if no_color else [])
                with patch.object(k8s_doc.sys, "argv", args), \
                     patch.object(k8s_doc, "load_cache_days", return_value=None), \
                     patch.object(k8s_doc, "page_cache_stats", return_value=(2, 100, 50, 25)), \
                     patch.object(output, "isatty", return_value=is_terminal), redirect_stdout(output):
                    k8s_doc.main()
                lines = output.getvalue().splitlines()
                self.assertNotIn(k8s_doc.REPOSITORY_URL, output.getvalue())
                self.assertTrue(lines[0].startswith("Cache directory: "))
                self.assertIn("Cached documentation pages: 2", lines)

    def test_cache_days_persists_across_processes_and_can_restore_defaults(self):
        with tempfile.TemporaryDirectory() as home:
            env = dict(k8s_doc.os.environ, HOME=home)
            command = [k8s_doc.sys.executable, str(SCRIPT)]

            def run(*arguments):
                return k8s_doc.subprocess.run(
                    [*command, *arguments], env=env, stdin=k8s_doc.subprocess.DEVNULL,
                    capture_output=True, text=True, timeout=30,
                )

            result = run("--cache-days", "365")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("365 days", result.stdout)
            result = run("--cache-info")
            self.assertEqual(result.returncode, 0, result.stderr)
            for label in ("Sitemap cache", "Page cache", "Search index"):
                self.assertIn("{} expiry: 365 days".format(label), result.stdout)
            self.assertEqual(run("--clear-cache").returncode, 0)
            self.assertIn("Page cache expiry: 365 days", run("--cache-info").stdout)
            for value in ("0", "-1", "abc", "1.5"):
                self.assertNotEqual(run("--cache-days", value).returncode, 0)
            self.assertNotEqual(run("--cache-days", "7", "--find", "pods").returncode, 0)
            self.assertIn("Page cache expiry: 365 days", run("--cache-info").stdout)
            self.assertEqual(run("--cache-days", "default").returncode, 0)
            info = run("--cache-info")
            self.assertIn("Sitemap cache expiry: 1 day\n", info.stdout)
            self.assertIn("Page cache expiry: 7 days", info.stdout)
            self.assertIn("Search index expiry: 7 days", info.stdout)

            settings = pathlib.Path(home, ".local", "share", "k8s-doc", "cache-settings.json")
            settings.write_text("{bad", encoding="utf-8")
            result = run("--cache-info")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Unable to load cache settings", result.stderr)
            self.assertEqual(run("--cache-days", "365").returncode, 0)
            self.assertIn("Page cache expiry: 365 days", run("--cache-info").stdout)

    def test_cache_days_controls_sitemap_page_and_both_search_indexes(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "STATE_FILE", str(pathlib.Path(directory, "state", "state.json"))), \
             patch.object(k8s_doc, "CACHE_DIR", str(pathlib.Path(directory, "cache"))), \
             patch.object(k8s_doc, "CACHE_FILE", str(pathlib.Path(directory, "cache", "sitemap.json"))), \
             patch.object(k8s_doc, "PAGE_CACHE_DIR", str(pathlib.Path(directory, "cache", "pages"))), \
             patch.object(k8s_doc, "CACHE_SECONDS", k8s_doc.DEFAULT_CACHE_SECONDS), \
             patch.object(k8s_doc, "PAGE_CACHE_TTL", k8s_doc.DEFAULT_PAGE_CACHE_TTL), \
             patch.object(k8s_doc, "CONTENT_INDEX_TTL", k8s_doc.DEFAULT_CONTENT_INDEX_TTL), \
             patch.object(k8s_doc, "OFFLINE", False), redirect_stdout(io.StringIO()):
            def run(*arguments):
                with patch.object(k8s_doc.sys, "argv", ["k8s-doc", *arguments]):
                    k8s_doc.main()

            run("--cache-days", "365")
            run("--cache-info")
            cache_dir = pathlib.Path(k8s_doc.CACHE_DIR)
            cache_dir.mkdir(parents=True)
            sitemap = pathlib.Path(k8s_doc.CACHE_FILE)
            sitemap.write_text(json.dumps([DOCUMENT]), encoding="utf-8")
            page = pathlib.Path(k8s_doc.page_cache_path(DOCUMENT["url"]))
            page.parent.mkdir()
            with gzip.open(page, "wt", encoding="utf-8") as handle:
                handle.write(PAGE)
            index = pathlib.Path(k8s_doc.content_index_path([DOCUMENT]))
            with gzip.open(index, "wt", encoding="utf-8") as handle:
                json.dump([DOCUMENT], handle)
            with patch.object(k8s_doc, "fetch", return_value=PAGE):
                k8s_doc.search_examples([DOCUMENT], "pods")
            example_index = next(cache_dir.glob("examples-index-*.json.gz"))
            with gzip.open(example_index, "rt", encoding="utf-8") as handle:
                example_data = json.load(handle)
            old = time.time() - 8 * 86400
            example_data["built_at"] = old
            with gzip.open(example_index, "wt", encoding="utf-8") as handle:
                json.dump(example_data, handle)
            for path in (sitemap, page, index, example_index):
                k8s_doc.os.utime(path, (old, old))
            with patch.object(k8s_doc, "fetch", side_effect=AssertionError("unexpected network")):
                self.assertEqual(k8s_doc.load_sitemap(), [DOCUMENT])
                self.assertEqual(k8s_doc.read_cached_page(str(page)), PAGE)
                self.assertEqual(k8s_doc.load_content_index(str(index)), [DOCUMENT])
                self.assertTrue(k8s_doc.search_examples([DOCUMENT], "pods")[2])

            run("--cache-days", "default")
            run("--cache-info")
            k8s_doc.os.utime(page, (old, old))
            self.assertIsNone(k8s_doc.read_cached_page(str(page)))
            self.assertIsNone(k8s_doc.load_content_index(str(index)))
            with patch.object(k8s_doc, "fetch", side_effect=URLError("expired")):
                with self.assertRaises(URLError):
                    k8s_doc.load_sitemap()
            with patch.object(k8s_doc, "fetch", return_value=PAGE) as fetch:
                self.assertFalse(k8s_doc.search_examples([DOCUMENT], "pods")[2])
                fetch.assert_called_once()

    def test_cache_days_reports_write_failure(self):
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--cache-days", "365"]), \
             patch.object(k8s_doc, "write_json_atomic", side_effect=PermissionError("access denied")), \
             redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit) as exc:
                k8s_doc.main()
        self.assertEqual(exc.exception.code, 1)
        self.assertIn("Unable to save cache settings", errors.getvalue())

    def test_phase_reference_displays_hierarchy_and_preserves_original_content(self):
        content = (
            "preflight        Run preflight checks before upgrade\n"
            "upload-config    Upload the kubeadm and kubelet configurations to ConfigMaps\n"
            "  /kubeadm         Upload the kubeadm ClusterConfiguration to a ConfigMap\n"
            "  /kubelet         Upload the kubelet configuration to a ConfigMap\n"
            "addon            Upgrade the default kubeadm addons\n"
            "  /coredns         Upgrade the CoreDNS addon\n"
            "  /kube-proxy      Upgrade the kube-proxy addon\n"
            "post-upgrade     Run post upgrade tasks"
        )
        item = dict(
            DOCUMENT, path="/docs/reference/setup-tools/kubeadm/generated/kubeadm_upgrade/kubeadm_upgrade_apply/",
            heading="Synopsis", kind="commands", content=content,
            description='Example: preflight Run preflight [...] | Synopsis | The "apply" command executes the following phases',
        )
        result = k8s_doc.format_search_example(item, include_details=False)
        self.assertIn("Synopsis | phase reference", result)
        self.assertIn("PHASE REFERENCE (these names are not complete commands)", result)
        self.assertIn("leading / in the source marks a subphase", result)
        for name in ("upload-config/kubeadm", "upload-config/kubelet", "addon/coredns", "addon/kube-proxy"):
            self.assertIn(name, result)
        self.assertIn("Run post upgrade tasks", result)
        self.assertNotIn("Example: preflight", result)
        self.assertTrue(all(len(line) <= 78 for line in result.splitlines()))
        self.assertEqual(item["content"], content)
        self.assertIn("PHASES | Phase reference", k8s_doc.example_list_label(item))

    def test_non_phase_command_blocks_are_not_reformatted(self):
        content = "kubectl get pods\nkubectl describe pod demo"
        item = dict(DOCUMENT, heading="Phases", kind="commands", content=content,
                    description="Command: kubectl get pods | Phases")
        self.assertIsNone(k8s_doc.phase_reference_entries(item))
        self.assertIn(content, k8s_doc.format_search_example(item))
        malformed = dict(item, content="addon    Install addons\n  /child    Description\nkubectl get pods")
        self.assertIsNone(k8s_doc.phase_reference_entries(malformed))
        self.assertIn(malformed["content"], k8s_doc.format_search_example(malformed))

    def test_phase_reference_with_realistic_cached_example_index(self):
        page = (
            '<main><h2>Synopsis</h2><p>The "init" command executes the following phases:</p>'
            '<pre>preflight      Run pre-flight checks\n'
            'certs          Certificate generation\n'
            '  /apiserver-kubelet-client  Generate the certificate for the API server to connect to kubelet\n'
            'etcd           Generate the static Pod manifest for local etcd\n'
            'addon          Install required addons\n'
            '  /kube-proxy    Install the kube-proxy addon</pre>'
            '<pre>kubeadm init [flags]</pre></main>'
        )
        document = dict(DOCUMENT, path="/docs/reference/setup-tools/kubeadm/generated/kubeadm_init/",
                        url="https://kubernetes.io/docs/reference/setup-tools/kubeadm/generated/kubeadm_init/")
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "fetch", return_value=page):
            first, failures, reused = k8s_doc.search_examples([document], "kubelet proxy", "commands_scripts",
                                                               include_page_text=True)
            self.assertEqual((failures, reused), (0, False))
            cached, failures, reused = k8s_doc.search_examples([document], "kubelet proxy", "commands_scripts",
                                                                include_page_text=True)
        self.assertEqual((failures, reused), (0, True))
        phase = next(item for item in cached if k8s_doc.phase_reference_entries(item))
        formatted = k8s_doc.format_search_example(phase)
        self.assertIn("certs/apiserver-kubelet-client", formatted)
        self.assertIn("addon/kube-proxy", formatted)
        self.assertIn("  /kube-proxy", phase["content"])
        self.assertEqual([k8s_doc.format_search_example(item) for item in first],
                         [k8s_doc.format_search_example(item) for item in cached])

    def test_article_includes_introduction(self):
        page = "<main><h1>Title</h1><p>First <strong>paragraph</strong>.</p><h2>Details</h2><p>Keep this.</p></main>"
        normal = k8s_doc.extract_article(page)
        self.assertIn("First paragraph", normal)
        self.assertIn("Title", normal)
        self.assertIn("Details", normal)
        self.assertIn("Keep this", normal)
        with patch.object(k8s_doc, "fetch", return_value=page), \
             patch.object(k8s_doc, "save_visit"), \
             patch.object(k8s_doc, "view_in_less") as pager:
            args = k8s_doc.build_parser().parse_args(["pods"])
            k8s_doc.read_document([DOCUMENT], "pods", args)
            self.assertIn("First paragraph", pager.call_args.args[0])
            self.assertIn("Keep this", pager.call_args.args[0])

    def test_removed_options_are_rejected(self):
        for option in ("--no-intro", "--export", "--copy", "--kubernetes-system"):
            with self.subTest(option=option), redirect_stderr(io.StringIO()) as errors:
                with self.assertRaises(SystemExit) as exc:
                    k8s_doc.build_parser().parse_args([option])
                self.assertEqual(exc.exception.code, 2)
                self.assertIn("unrecognized arguments: " + option, errors.getvalue())

    def test_no_color_disables_ansi_without_affecting_default(self):
        with patch.object(k8s_doc.sys.stdout, "isatty", return_value=True):
            with patch.object(k8s_doc, "NO_COLOR", False):
                self.assertIn("\033[", k8s_doc.colorize("text"))
            with patch.object(k8s_doc, "NO_COLOR", True):
                self.assertEqual(k8s_doc.colorize("text"), "text")

    def test_heading_search_matches_heading_words_and_duplicate_sections(self):
        page = ("<main><h1>Title</h1><p>kubelet proxy in body only</p>"
                "<h2>Kubelet proxy configuration</h2><p>First</p>"
                "<h2>Kubelet proxy configuration</h2><p>Second</p></main>")
        other = dict(DOCUMENT, title="Other", path="/docs/other/", url="https://kubernetes.io/docs/other/")
        def fake_fetch(url):
            if url == other["url"]:
                raise URLError("failed")
            return page
        with patch.object(k8s_doc, "fetch", side_effect=fake_fetch):
            matches, failures = k8s_doc.search_headings([DOCUMENT, other], "PROXY kubelet")
        self.assertEqual(len(matches), 2)
        self.assertIn("First", matches[0]["content"])
        self.assertNotIn("Second", matches[0]["content"])
        self.assertIn("Second", matches[1]["content"])
        self.assertEqual(failures[0][0], other["url"])

    def test_heading_code_spans_distinguish_prose_and_preserve_existing_shape(self):
        page = ('<main><h2>Example</h2><p>kubectl get pods</p>'
                '<pre><code class="language-bash">kubectl get pods</code></pre></main>')
        plain = k8s_doc.extract_heading_entries(page, preserve_code=True)[0]
        detailed = k8s_doc.extract_heading_entries(page, preserve_code=True, include_spans=True)[0]
        self.assertEqual(len(plain), 4)
        self.assertEqual(plain, detailed[:4])
        text, spans = detailed[3], detailed[4]
        self.assertEqual(len(spans), 1)
        start, end, kind = spans[0]
        self.assertEqual(text[start:end], "kubectl get pods")
        self.assertGreater(start, text.index("kubectl get pods"))
        self.assertEqual(kind, "commands")

    def test_cli_global_section_scopes_limits_and_reports_failures(self):
        other = dict(DOCUMENT, title="Other", path="/docs/tasks/other/", url="https://kubernetes.io/docs/tasks/other/")
        matches = [dict(DOCUMENT, heading="Kubelet proxy", content="## Kubelet proxy\nFirst"),
                   dict(DOCUMENT, heading="Kubelet proxy", content="## Kubelet proxy\nSecond")]
        with patch.object(k8s_doc.sys, "argv",
                          ["k8s-doc", "--section", "kubelet proxy", "--area", "concepts", "-n", "1"]), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT, other]), \
             patch.object(k8s_doc, "search_headings", return_value=(matches, [(other["url"], "failed")])) as search, \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            k8s_doc.main()
        search.assert_called_once_with([DOCUMENT], "kubelet proxy")
        self.assertIn("First", output.getvalue())
        self.assertNotIn("Second", output.getvalue())
        self.assertIn("incomplete", errors.getvalue())
        self.assertIn(other["url"], errors.getvalue())
        self.assertIn("Showing 1 of 2", errors.getvalue())

    def test_cli_global_section_starts_interactive_list(self):
        item = dict(DOCUMENT, heading="Kubelet proxy", content="## Kubelet proxy\nDetails")
        output = io.StringIO()
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--section", "kubelet proxy"]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
             patch.object(output, "isatty", return_value=True), redirect_stdout(output), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "search_headings", return_value=([item], [])), \
             patch.object(k8s_doc, "run_keyboard_browser") as browser, redirect_stderr(io.StringIO()):
            k8s_doc.main()
        self.assertEqual(browser.call_args.kwargs["initial_heading_results"]["matches"], [item])

    def test_typed_section_headings_across_matching_pages_and_duplicates(self):
        first = dict(DOCUMENT, title="Static Pods", path="/docs/concepts/static-pods/",
                     url="https://kubernetes.io/docs/concepts/static-pods/")
        second = dict(DOCUMENT, title="Static Pod", path="/docs/tasks/static-pod/",
                      url="https://kubernetes.io/docs/tasks/static-pod/")
        pages = {
            first["url"]: (
                "<main><h1>Introduction</h1><p>No examples here.</p>"
                "<h2>Repeated</h2><h3>Caution:</h3><p>Be careful.</p>"
                "<pre><code class='language-yaml'>kind: Pod\nmetadata:\n  name: demo</code></pre>"
                "<h2>Repeated</h2><pre><code class='language-bash'>kubectl get pods</code></pre>"
                "<h2>Deploy script</h2><pre><code class='language-python'>print('hi')</code></pre>"
                "<h2>Parent</h2><h3>Nested</h3>"
                "<pre><code class='language-yaml'>kind: ConfigMap</code></pre></main>"
            ),
            second["url"]: (
                "<main><h2>Manifest</h2><pre><code class='language-yaml'>kind: Pod</code></pre>"
                "<h2>Plain text</h2><pre><code>not code</code></pre></main>"
            ),
        }
        cases = (
            ("yaml", ["Repeated", "Nested", "Manifest"]),
            ("commands", ["Repeated"]),
            ("scripts", ["Deploy script"]),
            ("other", ["Plain text"]),
            ("all", ["Repeated", "Repeated", "Deploy script", "Nested", "Manifest", "Plain text"]),
        )
        for kind, expected in cases:
            with self.subTest(kind=kind), \
                 patch.object(k8s_doc, "fetch", side_effect=lambda url: pages[url]):
                matches, failures = k8s_doc.search_headings([first, second], "", kind)
            self.assertEqual([item["heading"] for item in matches], expected)
            self.assertEqual(failures, [])
            if kind == "yaml":
                self.assertIn("metadata:\n  name: demo", matches[0]["content"])
        output = io.StringIO()
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "-s", "static", "pod", "-type", "yaml"]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
             patch.object(output, "isatty", return_value=True), \
             patch.object(k8s_doc, "load_sitemap", return_value=[first, second, DOCUMENT]), \
             patch.object(k8s_doc, "fetch", side_effect=lambda url: pages[url]) as fetch, \
             patch.object(k8s_doc, "run_keyboard_browser") as browser, \
             redirect_stdout(output), redirect_stderr(io.StringIO()):
            k8s_doc.main()
        results = browser.call_args.kwargs["initial_heading_results"]
        self.assertEqual([item["heading"] for item in results["matches"]], ["Repeated", "Nested", "Manifest"])
        self.assertIn("yaml", results["title"])
        self.assertEqual(fetch.call_count, 2)

    def test_typed_sections_scoping_redirects_and_failures(self):
        first = dict(DOCUMENT, title="Static Pods", path="/docs/concepts/static-pods/",
                     url="https://kubernetes.io/docs/concepts/static-pods/")
        second = dict(DOCUMENT, title="Static Pod", path="/docs/tasks/static-pod/",
                      url="https://kubernetes.io/docs/tasks/static-pod/")
        page = "<main><h2>Manifest</h2><pre><code class='language-yaml'>kind: Pod</code></pre></main>"

        def fake_fetch(url):
            if url == second["url"]:
                raise URLError("failed")
            return page

        for arguments, expected_calls, expected_warning in (
            (["-s", "static pod", "-type", "yaml"], 2, True),
            (["--sections", first["path"], "--example-type", "yaml"], 1, False),
            (["-s", "static pod", "-type", "yaml", "--area", "concepts"], 1, False),
        ):
            with self.subTest(arguments=arguments), \
                 patch.object(k8s_doc.sys, "argv", ["k8s-doc", *arguments]), \
                 patch.object(k8s_doc, "load_sitemap", return_value=[first, second]), \
                 patch.object(k8s_doc, "fetch", side_effect=fake_fetch) as fetch, \
                 redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
                k8s_doc.main()
            self.assertIn("Manifest", output.getvalue())
            self.assertIn(first["url"], output.getvalue())
            self.assertEqual(fetch.call_count, expected_calls)
            self.assertEqual("incomplete" in errors.getvalue(), expected_warning)
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "-s", "missing", "-type", "yaml"]), \
             patch.object(k8s_doc, "load_sitemap", return_value=[first]), \
             patch.object(k8s_doc, "fetch") as fetch, redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                k8s_doc.main()
        fetch.assert_not_called()

    def test_sections_without_type_keeps_page_heading_behavior(self):
        page = "<main><h1>Pods</h1><h2>Overview</h2><p>No code needed.</p></main>"
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "-s", DOCUMENT["path"]]), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "fetch", return_value=page), \
             patch.object(k8s_doc, "view_in_less") as pager:
            k8s_doc.main()
        self.assertIn("Overview", pager.call_args.args[0])

    def test_sections_without_type_opens_interactive_heading_browser(self):
        output = io.StringIO()
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--sections", "pods"]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
             patch.object(output, "isatty", return_value=True), redirect_stdout(output), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "run_keyboard_browser") as browser, \
             patch.object(k8s_doc, "view_in_less") as pager:
            k8s_doc.main()
        self.assertEqual(browser.call_args.args[4], DOCUMENT)
        self.assertTrue(browser.call_args.kwargs["initial_sections"])
        pager.assert_not_called()

    def test_sections_heading_and_path_open_filtered_browser(self):
        page = ('<main><h1>Pods</h1><h2>Scheduling options</h2>'
                '<pre><code class="language-yaml">kind: Pod\nmetadata:\n  name: demo</code></pre>'
                '<h2>Networking</h2><p>Network details.</p></main>')
        for heading_words in (["scheduling"], ["Scheduling"], ["scheduling", "options"],
                              ["scheduling options"]):
            with self.subTest(heading_words=heading_words):
                screen = FakeScreen(["e", "q", "\x1b", "Q"], height=24, width=120)
                output = io.StringIO()
                with patch.object(k8s_doc.sys, "argv",
                                  ["k8s-doc", "--sections", *heading_words, DOCUMENT["path"]]), \
                     patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
                     patch.object(output, "isatty", return_value=True), redirect_stdout(output), \
                     patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
                     patch.object(k8s_doc, "fetch", return_value=page), \
                     patch.object(k8s_doc, "save_visit"), \
                     patch.object(k8s_doc.curses, "curs_set"), \
                     patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
                     patch.object(k8s_doc.curses, "wrapper", side_effect=lambda func, *args: func(screen, *args)):
                    k8s_doc.main()
                frames = screen_frames(screen)
                filtered = next(frame for frame in frames if "Headings in Pods" in frame)
                self.assertIn("Filter: " + " ".join(heading_words), filtered)
                self.assertIn("Scheduling options", filtered)
                self.assertNotIn("Networking", filtered)
                self.assertTrue(any("Examples in Pods" in frame and "YAML examples  (1 found)" in frame
                                    for frame in frames))
                self.assertIn("Filter: (none)", frames[-1])
                self.assertIn("Networking", frames[-1])

    def test_sections_heading_and_path_redirected_and_no_match(self):
        page = ('<main><h1>Pods</h1><h2>Scheduling options</h2>'
                '<h2>Networking</h2></main>')
        for query in ("scheduling", "missing"):
            with self.subTest(query=query), \
                 patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--sections", query, DOCUMENT["path"]]), \
                 patch.object(k8s_doc.sys.stdin, "isatty", return_value=False), \
                 patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
                 patch.object(k8s_doc, "fetch", return_value=page), \
                 patch.object(k8s_doc, "save_visit"), \
                 patch.object(k8s_doc, "view_in_less") as pager, \
                 redirect_stderr(io.StringIO()) as errors:
                if query == "missing":
                    with self.assertRaises(SystemExit) as result:
                        k8s_doc.main()
                    self.assertEqual(result.exception.code, 1)
                    self.assertIn("No sections matching 'missing'", errors.getvalue())
                    pager.assert_not_called()
                else:
                    k8s_doc.main()
                    self.assertIn("Scheduling options", pager.call_args.args[0])
                    self.assertNotIn("Networking", pager.call_args.args[0])

    def test_sections_heading_path_rejects_conflicting_options(self):
        for option in (["-type", "yaml"], ["--find", "pods"], ["--search", "pods"]):
            with self.subTest(option=option), \
                 patch.object(k8s_doc.sys, "argv",
                              ["k8s-doc", "--sections", "scheduling", DOCUMENT["path"], *option]), \
                 patch.object(k8s_doc, "load_sitemap") as sitemap, \
                 redirect_stderr(io.StringIO()) as errors:
                with self.assertRaises(SystemExit) as result:
                    k8s_doc.main()
                self.assertEqual(result.exception.code, 2)
                self.assertIn("cannot be combined", errors.getvalue())
                sitemap.assert_not_called()

    def test_sections_path_finds_sentence_in_body_and_code(self):
        page = ('<main><h1>Introduction</h1><p>Unrelated introduction.</p>'
                '<h2>Workloads</h2><p>The scheduler\nchooses a suitable node.</p>'
                '<pre><code class="language-bash">kubectl get pods\n'
                'kubectl describe pod demo</code></pre>'
                '<h2>Networking</h2><p>Connections and ports.</p></main>')
        cases = [
            (["the scheduler chooses a suitable node"], "Workloads"),
            (["scheduler", "chooses", "a", "suitable", "node"], "Workloads"),
            (["describe pod demo"], "kubectl describe pod demo"),
        ]
        for words, expected in cases:
            with self.subTest(words=words):
                screen = FakeScreen(["\n", "Q"], height=24, width=120)
                output = io.StringIO()
                with patch.object(k8s_doc.sys, "argv",
                                  ["k8s-doc", "--sections", *words, DOCUMENT["path"]]), \
                     patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
                     patch.object(output, "isatty", return_value=True), redirect_stdout(output), \
                     patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
                     patch.object(k8s_doc, "fetch", return_value=page), \
                     patch.object(k8s_doc, "save_visit"), \
                     patch.object(k8s_doc.curses, "curs_set"), \
                     patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
                     patch.object(k8s_doc.curses, "wrapper", side_effect=lambda func, *args: func(screen, *args)):
                    k8s_doc.main()
                frames = screen_frames(screen)
                listing = next(frame for frame in frames if "Headings in Pods" in frame)
                self.assertIn(expected, listing)
                self.assertIn("Workloads", listing)
                self.assertNotIn("Introduction", listing)
                self.assertNotIn("Networking", listing)
                self.assertTrue(any("Section from Pods" in frame and "suitable node" in frame
                                    for frame in frames))

    def test_section_path_searches_full_text_and_accepts_unquoted_sentence(self):
        page = ('<main><h1>Introduction</h1><p>Overview.</p><h2>Scheduling</h2>'
                '<p>The scheduler\nchooses a suitable node for each Pod.</p>'
                '<h2>Networking</h2><p>Other content.</p></main>')
        for location in (DOCUMENT["path"], DOCUMENT["url"]):
            for words in (["scheduler chooses a suitable node"],
                          ["scheduler", "chooses", "a", "suitable", "node"]):
                with self.subTest(words=words, location=location), \
                     patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--section", *words, location]), \
                     patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
                     patch.object(k8s_doc, "fetch", return_value=page), \
                     patch.object(k8s_doc, "save_visit"), \
                     patch.object(k8s_doc, "view_in_less") as pager:
                    k8s_doc.main()
                    text = pager.call_args.args[0]
                    self.assertIn("## Scheduling", text)
                    self.assertIn("suitable node for each Pod", text)
                    self.assertNotIn("Networking", text)

    def test_section_unquoted_query_rejects_unknown_options(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as result:
            k8s_doc.parse_cli_args(k8s_doc.build_parser(),
                                   ["--section", "suitable", "node", "--unknown", DOCUMENT["path"]])
        self.assertEqual(result.exception.code, 2)

    def test_section_search_prefers_heading_and_preserves_code(self):
        page = ('<main><h1>Overview</h1><p>Scheduling appears here.</p>'
                '<h2>Scheduling</h2><pre><code>kubectl get pods\n'
                'kubectl describe pod demo</code></pre></main>')
        section = k8s_doc.extract_section(page, "scheduling")
        self.assertTrue(section.startswith("## Scheduling\n"))
        self.assertIn("kubectl get pods\nkubectl describe pod demo", section)
        self.assertTrue(k8s_doc.extract_section(page, "describe pod demo").startswith("## Scheduling\n"))
        self.assertIsNone(k8s_doc.extract_section(page, "not present"))

    def test_sections_redirected_searches_direct_content_for_paths_and_urls(self):
        documents = [
            DOCUMENT,
            {"title": "Deployments", "path": "/docs/concepts/workloads/controllers/deployment/",
             "url": "https://kubernetes.io/docs/concepts/workloads/controllers/deployment/"},
        ]
        page = ('<main><h1>Parent</h1><p>Overview.</p><h2>Child</h2>'
                '<p>The scheduler\nchooses a suitable node.</p>'
                '<pre><code>kubectl describe pod demo</code></pre></main>')
        for document in documents:
            for location in (document["path"], document["url"]):
                for query in ("SCHEDULER chooses a suitable node", "describe pod demo"):
                    with self.subTest(location=location, query=query), \
                         patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--sections", query, location]), \
                         patch.object(k8s_doc.sys.stdin, "isatty", return_value=False), \
                         patch.object(k8s_doc, "load_sitemap", return_value=documents), \
                         patch.object(k8s_doc, "fetch", return_value=page), \
                         patch.object(k8s_doc, "save_visit"), \
                         patch.object(k8s_doc, "view_in_less") as pager:
                        k8s_doc.main()
                        self.assertIn("## Child", pager.call_args.args[0])
                        self.assertNotIn("# Parent", pager.call_args.args[0])

    def test_sections_ambiguous_phrase_lets_user_choose_pages_and_examples(self):
        documents = [
            {"title": "Static Pods", "path": "/docs/concepts/workloads/pods/static-pods/",
             "url": "https://kubernetes.io/docs/concepts/workloads/pods/static-pods/"},
            {"title": "Static Pod", "path": "/docs/tasks/configure-pod-container/static-pod/",
             "url": "https://kubernetes.io/docs/tasks/configure-pod-container/static-pod/"},
        ]
        pages = {
            documents[0]["url"]: ('<main><h1>Concept page</h1>'
                                  '<pre><code class="language-yaml">kind: Pod</code></pre></main>'),
            documents[1]["url"]: ('<main><h1>Task page</h1>'
                                  '<pre><code class="language-bash">kubectl get pods</code></pre></main>'),
        }
        screen = FakeScreen(["\n", "e", "q", "q", "k", "\n", "e", "q", "q", "q"],
                            height=24, width=120)
        output = io.StringIO()
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--sections", "static pod"]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
             patch.object(output, "isatty", return_value=True), redirect_stdout(output), \
             patch.object(k8s_doc, "load_sitemap", return_value=documents), \
             patch.object(k8s_doc, "fetch", side_effect=lambda url: pages[url]) as fetch, \
             patch.object(k8s_doc, "save_visit"), \
             patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
             patch.object(k8s_doc.curses, "wrapper", side_effect=lambda func, *args: func(screen, *args)):
            k8s_doc.main()
        frames = screen_frames(screen)
        self.assertIn("Static Pods", frames[0])
        self.assertIn("Static Pod", frames[0])
        self.assertIn("Enter opens sections", frames[0])
        self.assertTrue(any("Headings in Static Pods" in frame and "Concept page" in frame
                            for frame in frames))
        self.assertTrue(any("Examples in Static Pods" in frame and "YAML examples  (1 found)" in frame
                            for frame in frames))
        self.assertTrue(any("Headings in Static Pod" in frame and "Task page" in frame
                            for frame in frames))
        self.assertTrue(any("Examples in Static Pod" in frame and "Command examples  (1 found" in frame
                            for frame in frames))
        self.assertEqual([call.args[0] for call in fetch.call_args_list],
                         [documents[0]["url"], documents[1]["url"]])
        self.assertIn("Choose a page", frames[-1])

    def test_sections_ambiguous_phrase_without_terminal_lists_paths(self):
        documents = [
            {"title": "Static Pods", "path": "/docs/concepts/static-pods/",
             "url": "https://kubernetes.io/docs/concepts/static-pods/"},
            {"title": "Static Pod", "path": "/docs/tasks/static-pod/",
             "url": "https://kubernetes.io/docs/tasks/static-pod/"},
        ]
        output = io.StringIO()
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--sections", "static pod"]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=False), \
             patch.object(k8s_doc, "load_sitemap", return_value=documents), \
             redirect_stdout(output), self.assertRaises(SystemExit) as result:
            k8s_doc.main()
        self.assertEqual(result.exception.code, 1)
        self.assertIn("Multiple topics match", output.getvalue())
        self.assertIn(documents[0]["path"], output.getvalue())
        self.assertIn(documents[1]["path"], output.getvalue())

    def test_sections_examples_work_for_different_topics_and_paths(self):
        cases = (
            ("deployments", "Deployments", "/docs/concepts/workloads/controllers/deployment/", "Deployment"),
            ("services", "Services", "/docs/concepts/services-networking/service/", "Service"),
            ("/docs/concepts/configuration/configmap/", "ConfigMaps",
             "/docs/concepts/configuration/configmap/", "ConfigMap"),
        )
        for topic, title, path, kind in cases:
            with self.subTest(topic=topic):
                document = {"title": title, "path": path, "url": "https://kubernetes.io" + path}
                page = (
                    '<main><h1>{0}</h1><h2>Example</h2>'
                    '<pre><code class="language-yaml">kind: {1}\nmetadata:\n  name: target-{1}</code></pre>'
                    '<pre><code class="language-bash">kubectl get {1}</code></pre>'
                    '<pre><code class="language-python">print("{1}")</code></pre></main>'
                ).format(title, kind)
                screen = FakeScreen(["e", "\n", "/", *("target-" + kind), "\n", "\n", "q", "Q"],
                                    height=24, width=120)
                output = io.StringIO()
                with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--sections", topic]), \
                     patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
                     patch.object(output, "isatty", return_value=True), redirect_stdout(output), \
                     patch.object(k8s_doc, "load_sitemap", return_value=[document]), \
                     patch.object(k8s_doc, "fetch", return_value=page), \
                     patch.object(k8s_doc, "save_visit"), \
                     patch.object(k8s_doc.curses, "curs_set"), \
                     patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
                     patch.object(k8s_doc.curses, "wrapper", side_effect=lambda func, *args: func(screen, *args)):
                    k8s_doc.main()
                frames = screen_frames(screen)
                listing = next(frame for frame in frames if "Examples in {}".format(title) in frame)
                self.assertIn("YAML examples  (1 found)", listing)
                self.assertIn("Command examples  (1 found", listing)
                self.assertIn("Script examples  (1 found", listing)
                self.assertTrue(any("YAML examples: {}".format(title) in frame
                                    and "Filter: target-" + kind in frame for frame in frames))
                self.assertTrue(any("Press q to return to the example list" in frame
                                    and "name: target-" + kind in frame for frame in frames))

    def test_offline_global_section_uses_downloaded_pages_without_network(self):
        page = "<main><h1>Pods</h1><h2>Kubelet proxy</h2><p>Configuration details</p></main>"
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "BASE_URL", "https://kubernetes.io"), \
             patch.object(k8s_doc, "OFFLINE", False):
            with patch.object(k8s_doc, "fetch", return_value=page):
                k8s_doc.download_offline_docs([DOCUMENT])
            with patch.object(k8s_doc.sys, "argv",
                              ["k8s-doc", "--offline", "--section", "kubelet proxy"]), \
                 patch.object(k8s_doc, "urlopen", side_effect=AssertionError("network used")), \
                 redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
                k8s_doc.main()
            self.assertIn("Kubelet proxy", output.getvalue())
            self.assertIn("Configuration details", output.getvalue())

    def test_saved_cli_is_interactive_in_terminal_and_plain_when_redirected(self):
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--history", "-n", "1"]), \
             patch.object(k8s_doc, "load_saved_state", return_value={"history": [DOCUMENT]}), \
             patch.object(k8s_doc, "run_keyboard_browser") as browser, \
             patch.object(k8s_doc, "load_sitemap", side_effect=AssertionError("premature sitemap")), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True):
            output = io.StringIO()
            with patch.object(output, "isatty", return_value=True), redirect_stdout(output):
                k8s_doc.main()
            self.assertEqual(browser.call_args.kwargs["initial_page_results"], [DOCUMENT])
            self.assertTrue(browser.call_args.kwargs["initial_saved_pages"])
            browser.reset_mock()
            with redirect_stdout(io.StringIO()) as redirected:
                k8s_doc.main()
            browser.assert_not_called()
            self.assertIn(DOCUMENT["path"], redirected.getvalue())

    def test_guide_commands_use_supported_arguments(self):
        examples = [shlex.split(line.strip(), comments=True)
                    for line in k8s_doc.USER_GUIDE.splitlines()
                    if line.startswith("  k8s-doc")]
        self.assertGreater(len(examples), 20)
        for example in examples:
            with self.subTest(command=example):
                if "--help" in example or "--version" in example:
                    continue
                end = next((index for index, value in enumerate(example)
                            if value in ("|", ">")), len(example))
                k8s_doc.parse_cli_args(k8s_doc.build_parser(), example[1:end])

    def test_help_and_guide_are_available_without_network_or_cache(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_FILE", str(pathlib.Path(directory, "missing.json"))), \
             patch.object(k8s_doc, "load_sitemap", side_effect=AssertionError("network used")):
            for flag in ("--help", "--guide"):
                with self.subTest(flag=flag), \
                     patch.object(k8s_doc.sys, "argv", ["k8s-doc", flag]), \
                     redirect_stdout(io.StringIO()) as output:
                    if flag == "--help":
                        with self.assertRaises(SystemExit) as exc:
                            k8s_doc.main()
                        self.assertEqual(exc.exception.code, 0)
                        self.assertIn(k8s_doc.REPOSITORY_URL, output.getvalue())
                        self.assertIn("--search QUERY", output.getvalue())
                        self.assertIn("-type ", output.getvalue())
                        self.assertIn("g = beginning, G = end", output.getvalue())
                        self.assertIn('k8s-doc --find "static pod create" --full-text', output.getvalue())
                        full_text_help = output.getvalue().split("--full-text           ", 1)[1].split("-l [QUERY]", 1)[0]
                        self.assertIn('example: --find "static pod create" --full-text',
                                      " ".join(full_text_help.split()))
                        self.assertNotIn("--cache-workers", output.getvalue())
                        self.assertIn("for -y/-c keyword searches",
                                      " ".join(output.getvalue().split()))
                    else:
                        k8s_doc.main()
                        self.assertIn("g jumps to the beginning and G jumps to the end", output.getvalue())
                        self.assertEqual(output.getvalue().strip(),
                                         pathlib.Path(SCRIPT.parent, "guide.txt").read_text().strip())
                    self.assertIn("--doc-version", output.getvalue())
                    self.assertIn("official Kubernetes", " ".join(output.getvalue().split()))
                    self.assertIn("application version", " ".join(output.getvalue().split()))

    def test_documentation_version_remains_supported(self):
        args, _ = k8s_doc.parse_cli_args(k8s_doc.build_parser(), ["--doc-version", "1.34", "--offline"])
        self.assertEqual(args.doc_version, "1.34")
        self.assertTrue(args.offline)

    def test_full_text_without_find_reports_example(self):
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--full-text", "static pod create"]), \
             patch.object(k8s_doc, "load_cache_days", return_value=None), \
             redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit) as exc:
            k8s_doc.main()
        self.assertEqual(exc.exception.code, 2)
        self.assertIn('--find "static pod create" --full-text', errors.getvalue())

    def test_interactive_option_is_hidden_but_remains_compatible(self):
        help_text = k8s_doc.build_parser().format_help()
        self.assertNotIn("--interactive", help_text)
        self.assertNotRegex(help_text, r"(?m)^\s+-i(?:[,\s]|$)")
        self.assertNotIn("--interactive", k8s_doc.USER_GUIDE)
        for flag in ("-i", "--interactive"):
            with self.subTest(flag=flag), \
                 patch.object(k8s_doc.sys, "argv", ["k8s-doc", flag, "--yaml", DOCUMENT["path"]]), \
                 patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
                 patch.object(k8s_doc.sys.stdout, "isatty", return_value=True), \
                 patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
                 patch.object(k8s_doc, "run_keyboard_browser") as browser, \
                 patch.object(k8s_doc, "search_examples") as search:
                k8s_doc.main()
            self.assertEqual(browser.call_args.args[4], DOCUMENT)
            search.assert_not_called()

    def test_first_search_does_not_require_initialization(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "CACHE_FILE", str(pathlib.Path(directory, "missing.json"))), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]) as sitemap, \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--find", "pods"]), \
             redirect_stdout(io.StringIO()) as output:
            k8s_doc.main()
        sitemap.assert_called_once()
        self.assertIn(DOCUMENT["path"], output.getvalue())

    def test_init_warms_normal_cache_and_reuses_pages(self):
        class Response(io.BytesIO):
            def __init__(self):
                super().__init__(PAGE.encode())
                self.headers = MagicMock()
                self.headers.get_content_charset.return_value = "utf-8"

        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "PAGE_CACHE_DIR", directory), \
             patch.object(k8s_doc, "OFFLINE", False), \
             patch.object(k8s_doc, "PAGE_CACHE_REFRESH", False), \
             patch.object(k8s_doc, "PAGE_CACHE_BYPASS", False), \
             patch.object(k8s_doc, "urlopen", side_effect=lambda *args, **kwargs: Response()) as network, \
             redirect_stderr(io.StringIO()):
            self.assertEqual(k8s_doc.initialize_page_cache([DOCUMENT], workers=2), (1, 0, []))
            self.assertEqual(k8s_doc.fetch(DOCUMENT["url"]), PAGE)
            self.assertEqual(k8s_doc.initialize_page_cache([DOCUMENT], workers=2), (0, 1, []))
            self.assertEqual(network.call_count, 1)
            self.assertEqual(k8s_doc.initialize_page_cache([DOCUMENT], refresh=True, workers=2), (1, 0, []))
            self.assertEqual(network.call_count, 2)

    def test_init_uses_selected_version_and_reports_failures(self):
        doc = dict(DOCUMENT, url="https://v1-34.docs.kubernetes.io" + DOCUMENT["path"])
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "PAGE_CACHE_DIR", directory), \
             patch.object(k8s_doc, "CACHE_FILE", str(pathlib.Path(directory, "sitemap.json"))), \
             patch.object(k8s_doc, "BASE_URL", "https://kubernetes.io"), \
             patch.object(k8s_doc, "SITEMAP_URL", "https://kubernetes.io/sitemap.xml"), \
             patch.object(k8s_doc, "OFFLINE", False), \
             patch.object(k8s_doc, "PAGE_CACHE_REFRESH", False), \
             patch.object(k8s_doc, "PAGE_CACHE_BYPASS", False), \
             patch.object(k8s_doc, "load_sitemap", return_value=[doc]), \
             patch.object(k8s_doc, "fetch", return_value=PAGE), \
             patch.object(k8s_doc, "write_cached_page", side_effect=PermissionError("access denied")), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--init", "--doc-version", "1.34"]), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit) as exc:
                k8s_doc.main()
            self.assertEqual(k8s_doc.BASE_URL, "https://v1-34.docs.kubernetes.io")
            log = pathlib.Path(directory, "init-errors.log").read_text()
        self.assertEqual(exc.exception.code, 1)
        self.assertNotIn(doc["url"], errors.getvalue())
        self.assertIn(doc["url"], log)
        self.assertIn("access denied", log)

    def test_init_cli_and_alias_reuse_normal_page_cache(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "PAGE_CACHE_DIR", directory), \
             patch.object(k8s_doc, "CACHE_FILE", str(pathlib.Path(directory, "sitemap.json"))), \
             patch.object(k8s_doc, "BASE_URL", "https://kubernetes.io"), \
             patch.object(k8s_doc, "OFFLINE", False), \
             patch.object(k8s_doc, "PAGE_CACHE_REFRESH", False), \
             patch.object(k8s_doc, "PAGE_CACHE_BYPASS", False), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "fetch", return_value=PAGE) as fetch, \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
            for arguments in (["--init"], ["init"], ["init", "--no-color"]):
                with patch.object(k8s_doc.sys, "argv", ["k8s-doc", *arguments]):
                    k8s_doc.main()
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(k8s_doc.read_cached_page(k8s_doc.page_cache_path(DOCUMENT["url"])), PAGE)
        self.assertIn("Downloaded 1 pages; reused 0 cached pages", output.getvalue())
        self.assertIn("Downloaded 0 pages; reused 1 cached pages", output.getvalue())

    def test_init_is_documented_as_a_command_and_legacy_flag_remains_accepted(self):
        parser = k8s_doc.build_parser()
        self.assertIn("k8s-doc init", parser.format_help())
        self.assertNotIn("--init", parser.format_help())
        self.assertIn("k8s-doc init", k8s_doc.USER_GUIDE)
        self.assertNotIn("--init", k8s_doc.USER_GUIDE)
        self.assertTrue(parser.parse_args(["--init"]).init)
        self.assertEqual(parser.parse_args(["init"]).topic, "init")

    def test_removed_cache_workers_option_is_not_advertised_or_accepted(self):
        parser = k8s_doc.build_parser()
        self.assertNotIn("--cache-workers", parser.format_help())
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
            parser.parse_args(["--init", "--cache-workers", "8"])
        self.assertEqual(exc.exception.code, 2)

    def test_init_cli_shows_one_terminal_progress_bar_for_both_forms(self):
        other = dict(DOCUMENT, path="/docs/other/", url="https://kubernetes.io/docs/other/")
        for arguments in (["--init"], ["init"]):
            with self.subTest(arguments=arguments), tempfile.TemporaryDirectory() as directory:
                errors, output = io.StringIO(), io.StringIO()
                with patch.object(k8s_doc, "PAGE_CACHE_DIR", directory), \
                     patch.object(k8s_doc, "OFFLINE", False), \
                     patch.object(k8s_doc, "PAGE_CACHE_REFRESH", False), \
                     patch.object(k8s_doc, "PAGE_CACHE_BYPASS", False), \
                     patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT, other]), \
                     patch.object(k8s_doc, "fetch", return_value=PAGE), \
                     patch.object(k8s_doc.shutil, "get_terminal_size", return_value=k8s_doc.os.terminal_size((80, 24))), \
                     patch.object(errors, "isatty", return_value=True), \
                     patch.object(k8s_doc.sys, "argv", ["k8s-doc", *arguments]), \
                     redirect_stdout(output), redirect_stderr(errors):
                    k8s_doc.main()
                progress = errors.getvalue()
                self.assertEqual(progress.count("\n"), 1)
                self.assertNotIn(k8s_doc.REPOSITORY_URL, progress)
                self.assertEqual(progress.count("\r"), 3)
                self.assertIn("  0% (0/2)", progress)
                self.assertIn(" 50% (1/2)", progress)
                self.assertIn("100% (2/2)", progress)
                self.assertIn("Downloaded 2 pages", output.getvalue())

    def test_init_reports_failures_with_or_without_terminal(self):
        for is_terminal in (True, False):
            with self.subTest(is_terminal=is_terminal), tempfile.TemporaryDirectory() as directory:
                errors, output = io.StringIO(), io.StringIO()
                with patch.object(k8s_doc, "CACHE_DIR", directory), \
                     patch.object(k8s_doc, "PAGE_CACHE_DIR", directory), \
                     patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
                     patch.object(k8s_doc, "fetch", side_effect=URLError("network failed")), \
                     patch.object(errors, "isatty", return_value=is_terminal), \
                     patch.object(k8s_doc.sys, "argv", ["k8s-doc", "init"]), \
                     redirect_stdout(output), redirect_stderr(errors):
                    with self.assertRaises(SystemExit) as exc:
                        k8s_doc.main()
                self.assertEqual(exc.exception.code, 1)
                log = pathlib.Path(directory, "init-errors.log").read_text()
                self.assertIn("network failed", log)
                self.assertIn(DOCUMENT["url"], log)
                self.assertNotIn("network failed", errors.getvalue())
                self.assertNotIn("failed", errors.getvalue())
                self.assertNotIn(DOCUMENT["url"], errors.getvalue())
                if is_terminal:
                    self.assertTrue(errors.getvalue().endswith("100% (1/1)\n"))
                else:
                    self.assertEqual(errors.getvalue(), "")

    def test_init_appends_all_failures_to_log_without_terminal_messages(self):
        failures = [
            ("https://kubernetes.io/docs/a/", "HTTP Error 403: Forbidden"),
            ("https://kubernetes.io/docs/b/", "HTTP Error 403: Forbidden"),
            ("https://kubernetes.io/docs/c/", "access denied"),
        ]
        with tempfile.TemporaryDirectory() as directory:
            log_path = pathlib.Path(directory, "init-errors.log")
            log_path.write_text("previous error\n")
            with patch.object(k8s_doc, "CACHE_DIR", directory), \
                 patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
                 patch.object(k8s_doc, "initialize_page_cache", return_value=(0, 0, failures)), \
                 patch.object(k8s_doc.sys, "argv", ["k8s-doc", "init"]), \
                 redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
                with self.assertRaises(SystemExit) as exc:
                    k8s_doc.main()
            self.assertEqual(exc.exception.code, 1)
            self.assertEqual(errors.getvalue(), "")
            log = log_path.read_text()
            self.assertIn("previous error\n", log)
            for url, error in failures:
                self.assertIn("{}: {}".format(url, error), log)

    def test_init_reports_failures_if_error_log_cannot_be_written(self):
        failures = [(DOCUMENT["url"], "HTTP Error 403: Forbidden")]
        with patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "initialize_page_cache", return_value=(0, 0, failures)), \
             patch.object(k8s_doc.os, "makedirs", side_effect=PermissionError("access denied")), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "init"]), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit) as exc:
                k8s_doc.main()
        self.assertEqual(exc.exception.code, 1)
        self.assertIn("Unable to write initialization error log", errors.getvalue())
        self.assertIn("access denied", errors.getvalue())
        self.assertIn("HTTP Error 403: Forbidden", errors.getvalue())

    def test_init_rejects_conflicting_options(self):
        for options in (["--offline"], ["--no-page-cache"], ["--download-all"], ["--area", "tasks"]):
            with self.subTest(options=options), \
                 patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--init", *options]), \
                 patch.object(k8s_doc, "load_sitemap") as sitemap, \
                 redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    k8s_doc.main()
                self.assertEqual(exc.exception.code, 2)
                sitemap.assert_not_called()

    def test_example_list_labels_remove_only_redundant_type_prefix(self):
        cases = [
            ("commands", "Command: kubeadm init | Bootstrap", "COMMANDS | kubeadm init | Bootstrap"),
            ("commands", "YAML: Pod/demo | Setup", "COMMANDS | Pod/demo | Setup"),
            ("scripts", "Command: kubeadm init | Bootstrap", "SCRIPTS | kubeadm init | Bootstrap"),
            ("scripts", "YAML: Pod/demo | Setup", "SCRIPTS | Pod/demo | Setup"),
            ("scripts", "Script: echo ready | Prepare", "SCRIPTS | echo ready | Prepare"),
            ("scripts", "Example: cd /tmp | Prepare", "SCRIPTS | Example: cd /tmp | Prepare"),
            ("yaml", "YAML: Pod/demo | Setup", "YAML | Pod/demo | Setup"),
            ("yaml", "YAML output: Pod/demo | Setup", "YAML | Output: Pod/demo | Setup"),
        ]
        for kind, description, expected in cases:
            with self.subTest(kind=kind, description=description):
                item = dict(DOCUMENT, heading="Setup", kind=kind, description=description)
                self.assertTrue(k8s_doc.example_list_label(item).startswith(expected))

    def test_category_shortcuts_and_scopes_open_limited_page_lists_in_terminal(self):
        categories = list(k8s_doc.CATEGORY_PATHS) + ["modules"]
        for category in categories:
            with self.subTest(category=category):
                prefix = k8s_doc.CATEGORY_PATHS["components" if category == "modules" else category][0]
                entries = [
                    {"title": name, "path": prefix + name + "/", "url": "https://kubernetes.io" + prefix + name + "/"}
                    for name in ("one", "two")
                ]
                option = ["--category", "commands"] if category == "commands" else ["--" + category]
                for listing in ([], ["-l"]):
                    output = io.StringIO()
                    with patch.object(k8s_doc.sys, "argv", ["k8s-doc", *option, *listing, "-n", "1"]), \
                         patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
                         patch.object(output, "isatty", return_value=True), \
                         patch.object(k8s_doc, "load_sitemap", return_value=entries), \
                         patch.object(k8s_doc, "run_keyboard_browser") as browser, \
                         redirect_stdout(output):
                        k8s_doc.main()
                    self.assertEqual(browser.call_args.kwargs["initial_page_results"], entries[:1])
                    self.assertIn("Showing 1 of 2 pages", browser.call_args.kwargs["initial_status"])
                    self.assertEqual(browser.call_args.args[1], category)

    def test_category_piped_list_stays_plain_text_and_respects_limit(self):
        prefix = k8s_doc.CATEGORY_PATHS["services"][0]
        entries = [
            {"title": name, "path": prefix + name + "/", "url": "https://kubernetes.io" + prefix + name + "/"}
            for name in ("one", "two")
        ]
        output = io.StringIO()
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--services", "-l", "-n", "1"]), \
             patch.object(k8s_doc, "load_sitemap", return_value=entries), \
             patch.object(k8s_doc, "run_keyboard_browser") as browser, redirect_stdout(output):
            k8s_doc.main()
        browser.assert_not_called()
        self.assertIn(entries[0]["path"], output.getvalue())
        self.assertNotIn(entries[1]["path"], output.getvalue())

    def test_area_under_and_page_search_respect_terminal_limits(self):
        prefix = "/docs/tasks/example/"
        entries = [
            {"title": name, "path": prefix + name + "/", "url": "https://kubernetes.io" + prefix + name + "/"}
            for name in ("item-one", "item-two")
        ]
        for options, limit in (
            (["--area", "tasks"], "1"),
            (["--under", prefix], "1"),
            (["--find", "item"], "1"),
            (["-l", "item"], "0"),
        ):
            with self.subTest(options=options):
                output = io.StringIO()
                with patch.object(k8s_doc.sys, "argv", ["k8s-doc", *options, "-n", limit]), \
                     patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
                     patch.object(output, "isatty", return_value=True), \
                     patch.object(k8s_doc, "load_sitemap", return_value=entries), \
                     patch.object(k8s_doc, "run_keyboard_browser") as browser, redirect_stdout(output):
                    k8s_doc.main()
                shown = browser.call_args.kwargs["initial_page_results"]
                self.assertEqual(len(shown), 2 if limit == "0" else 1)

    def test_category_list_returns_to_results_after_opening_page(self):
        path = "/docs/concepts/services-networking/service/"
        doc = {"title": "Service", "path": path, "url": "https://kubernetes.io" + path}
        screen = FakeScreen(["\n", "q", "m", "Q"], height=24, width=160)
        output = io.StringIO()
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--services", "-l", "-n", "1"]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
             patch.object(output, "isatty", return_value=True), \
             patch.object(k8s_doc, "load_sitemap", return_value=[doc, DOCUMENT]), \
             patch.object(k8s_doc, "fetch", return_value=PAGE), \
             patch.object(k8s_doc, "save_visit"), \
             patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
             patch.object(k8s_doc.curses, "wrapper", side_effect=lambda fn, *args: fn(screen, *args)), \
             redirect_stdout(output):
            k8s_doc.main()
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertIn("Showing 1 of 1 pages", frames[0])
        article = next(index for index, frame in enumerate(frames) if "internal links" in frame)
        self.assertTrue(any("Category: services" in frame and "Service" in frame
                            and "Showing 1 of 1 pages" in frame
                            for frame in frames[article + 1:]))
        self.assertIn("Pods", frames[-1])

    def test_cli_example_search_opens_filterable_results_and_preserves_return(self):
        path = "/docs/reference/command-line-tools-reference/kubelet/"
        doc = {"title": "Kubelet", "path": path, "url": "https://kubernetes.io" + path}
        results = [
            dict(doc, heading="Inspect", kind="commands", content="kubectl get pods", description="List pods"),
            dict(doc, heading="Logs", kind="commands", content="journalctl -u kubelet", description="Kubelet logs"),
        ]
        screen = FakeScreen(["/", *"journalctl", "\n", "\n", "q", "Q"], height=24, width=160)
        output = io.StringIO()
        with patch.object(k8s_doc.sys, "argv", [
                "k8s-doc", "--modules", "--search", "kubelet",
                "-type", "commands", "-n", "1",
             ]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
             patch.object(output, "isatty", return_value=True), \
             patch.object(k8s_doc, "load_sitemap", return_value=[doc]), \
             patch.object(k8s_doc, "search_examples", return_value=(results, 1, False)) as search, \
             patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "color_pair", side_effect=lambda pair: pair), \
             patch.object(k8s_doc.curses, "wrapper", side_effect=lambda fn, *args: fn(screen, *args)), \
             redirect_stdout(output), redirect_stderr(io.StringIO()):
            k8s_doc.main()
        self.assertEqual(search.call_args.args[:3], ([doc], "kubelet", "commands"))
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertIn("category: modules", frames[0])
        self.assertIn("1 of 2 results", frames[0])
        self.assertIn("Incomplete: 1 pages failed", frames[0])
        self.assertTrue(any("journalctl -u kubelet" in frame and doc["url"] in frame for frame in frames))
        self.assertIn("Filter: journalctl | 1 results", frames[-1])
        self.assertIn("Incomplete: 1 pages failed", frames[-1])

    def test_cli_example_types_and_empty_search_open_terminal_results(self):
        for kind in ("all", "commands", "yaml", "scripts", "other"):
            with self.subTest(kind=kind):
                output = io.StringIO()
                with patch.object(k8s_doc.sys, "argv", [
                        "k8s-doc", "--search", "missing", "-type", kind,
                     ]), \
                     patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
                     patch.object(output, "isatty", return_value=True), \
                     patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
                     patch.object(k8s_doc, "search_examples", return_value=([], 0, False)), \
                     patch.object(k8s_doc, "run_keyboard_browser") as browser, \
                     redirect_stdout(output), redirect_stderr(io.StringIO()):
                    k8s_doc.main()
                self.assertEqual(browser.call_args.kwargs["initial_examples"]["matches"], [])
                self.assertIn(kind, browser.call_args.kwargs["initial_examples"]["title"])

    def test_example_search_aliases_and_type_validation(self):
        parser = k8s_doc.build_parser()
        for search_flag, type_flag in (
            ("--search", "-type"),
            ("--search-examples", "--example-type"),
            ("--search", "--example-type"),
            ("--search-examples", "-type"),
        ):
            with self.subTest(search_flag=search_flag, type_flag=type_flag):
                args = parser.parse_args([search_flag, "kubelet proxy", type_flag, "commands"])
                self.assertEqual((args.search_examples, args.example_type), ("kubelet proxy", "commands"))
        args = parser.parse_args(["--search", "kubeadm"])
        self.assertEqual(args.example_type, "all")
        for arguments in (["--search", "kubeadm", "-type", "invalid"],
                          ["-type", "commands"]):
            with self.subTest(arguments=arguments), \
                 patch.object(k8s_doc.sys, "argv", ["k8s-doc", *arguments]), \
                 patch.object(k8s_doc, "load_sitemap") as sitemap, \
                 redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    k8s_doc.main()
                self.assertEqual(exc.exception.code, 2)
                sitemap.assert_not_called()

    def test_interactive_search_opens_without_rendering_unused_plain_output(self):
        item = dict(DOCUMENT, heading="Inspect", kind="commands", content="kubectl get pods",
                    description="List pods")
        for args in (["--search-examples", "pods"], ["--commands", "pods"]):
            output = io.StringIO()
            with self.subTest(args=args), \
                 patch.object(k8s_doc.sys, "argv", ["k8s-doc"] + args), \
                 patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
                 patch.object(output, "isatty", return_value=True), \
                 patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
                 patch.object(k8s_doc, "search_examples", return_value=([item], 0, False)), \
                 patch.object(k8s_doc, "format_search_example") as formatter, \
                 patch.object(k8s_doc, "run_keyboard_browser") as browser, \
                 patch.object(k8s_doc.curses, "wrapper", return_value=None) as viewer, \
                 redirect_stdout(output), redirect_stderr(io.StringIO()):
                k8s_doc.main()
            formatter.assert_not_called()
            if args[0] == "--search-examples":
                self.assertEqual(browser.call_args.kwargs["initial_examples"]["matches"], [item])
            else:
                self.assertEqual(viewer.call_args.args[1], [item])

    def test_cli_example_search_piped_is_noninteractive(self):
        results = [dict(DOCUMENT, heading="Inspect", kind="commands",
                        content="kubectl get pods", description="List pods")]
        output = io.StringIO()
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--search-examples", "pods"]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
             patch.object(output, "isatty", return_value=False), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "search_examples", return_value=(results, 0, False)), \
             patch.object(k8s_doc, "run_keyboard_browser") as browser, \
             redirect_stdout(output), redirect_stderr(io.StringIO()):
            k8s_doc.main()
        browser.assert_not_called()
        self.assertIn("kubectl get pods", output.getvalue())
        self.assertIn(DOCUMENT["url"], output.getvalue())

    def test_raw_yaml_terminal_searches_keywords_and_exact_page(self):
        other = dict(DOCUMENT, title="Other", path="/docs/other/", url="https://kubernetes.io/docs/other/")
        for arguments, expected_entries, query in (
            (["-r", "replicaset"], [DOCUMENT, other], "replicaset"),
            (["--raw-yaml", "static", "pod"], [DOCUMENT, other], "static pod"),
            (["-r", DOCUMENT["path"]], [DOCUMENT], ""),
            (["-r", DOCUMENT["url"]], [DOCUMENT], ""),
        ):
            output = io.StringIO()
            with self.subTest(arguments=arguments), \
                 patch.object(k8s_doc.sys, "argv", ["k8s-doc", *arguments]), \
                 patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
                 patch.object(output, "isatty", return_value=True), \
                 patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT, other]), \
                 patch.object(k8s_doc, "search_examples", return_value=([], 0, False)) as search, \
                 patch.object(k8s_doc, "read_document") as read, \
                 patch.object(k8s_doc.curses, "wrapper") as viewer, \
                 redirect_stdout(output), redirect_stderr(io.StringIO()):
                k8s_doc.main()
            self.assertEqual(search.call_args.args[:3], (expected_entries, query, "yaml"))
            self.assertEqual(search.call_args.kwargs.get("include_page_text", False), bool(query))
            self.assertEqual(viewer.call_args.args[0], k8s_doc.example_search_browser)
            read.assert_not_called()

    def test_raw_yaml_piped_retains_page_output_and_unknown_path_reports_error(self):
        output = io.StringIO()
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "-r", DOCUMENT["path"]]), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "fetch", return_value=PAGE), \
             patch.object(k8s_doc, "search_examples") as search, redirect_stdout(output):
            k8s_doc.main()
        self.assertEqual(output.getvalue(), "replicas: 2\n")
        search.assert_not_called()
        output = io.StringIO()
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "-r", "/docs/missing/"]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
             patch.object(output, "isatty", return_value=True), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "search_examples", return_value=([], 1, False)) as search, \
             redirect_stdout(output), redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit):
                k8s_doc.main()
        search.assert_called_once()
        self.assertIn("Unable to load YAML examples", errors.getvalue())

    def test_raw_yaml_piped_extracts_manifest_from_heredoc(self):
        page = ('<main><pre><code class="language-yaml">kind: ConfigMap\n'
                'metadata:\n  name: settings</code></pre>'
                '<pre><code class="language-shell">cat &lt;&lt;EOF &gt;pod.yaml\n'
                '---\napiVersion: v1\nkind: Pod\nmetadata:\n  name: demo\nEOF</code></pre></main>')
        output = io.StringIO()
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--raw-yaml", DOCUMENT["path"]]), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "fetch", return_value=page), \
             patch.object(k8s_doc, "save_visit"), redirect_stdout(output):
            k8s_doc.main()
        self.assertEqual(output.getvalue(), 'kind: ConfigMap\nmetadata:\n  name: settings\n'
                         '---\napiVersion: v1\nkind: Pod\nmetadata:\n  name: demo\n')

    def test_raw_yaml_piped_reports_when_no_manifest_is_available(self):
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--raw-yaml", DOCUMENT["path"]]), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "fetch", return_value="<main><h1>Empty</h1></main>"), \
             patch.object(k8s_doc, "save_visit"), redirect_stdout(output), redirect_stderr(errors):
            with self.assertRaises(SystemExit) as result:
                k8s_doc.main()
        self.assertEqual(result.exception.code, 1)
        self.assertEqual(output.getvalue(), "")
        self.assertIn("No YAML examples found.", errors.getvalue())

    def test_raw_yaml_warns_and_skips_unseparable_shell_output(self):
        page = ('<main><pre><code class="language-yaml">kind: Pod</code></pre>'
                '<pre><code>kubectl get pods -o yaml\nkind: Pod\nmetadata:\n'
                '  name: result</code></pre></main>')
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--raw-yaml", DOCUMENT["path"]]), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "fetch", return_value=page), \
             patch.object(k8s_doc, "save_visit"), redirect_stdout(output), redirect_stderr(errors):
            k8s_doc.main()
        self.assertEqual(output.getvalue(), "kind: Pod\n")
        self.assertIn("1 mixed shell/YAML", errors.getvalue())

    def test_direct_pager_uses_compiled_j_k_bindings(self):
        result = MagicMock(returncode=0, stderr="")
        with patch.object(k8s_doc.sys.stdout, "isatty", return_value=True), \
             patch.object(k8s_doc.shutil, "which", side_effect=lambda name: "/bin/" + name), \
             patch.object(k8s_doc.subprocess, "run", return_value=result) as run:
            k8s_doc.view_in_less("example")
        compile_call, pager_call = run.call_args_list
        self.assertEqual(compile_call.args[0][:2], ["/bin/lesskey", "-o"])
        self.assertEqual(compile_call.kwargs["input"], "j back-line\nk forw-line\n")
        self.assertEqual(pager_call.args[0], ["/bin/less", "-R", "-k", compile_call.args[0][2]])
        self.assertEqual(pager_call.kwargs["input"], "example")

    def test_direct_pager_warns_if_keybindings_cannot_be_set(self):
        for compiler in (None, "/bin/lesskey"):
            with self.subTest(compiler=compiler):
                result = MagicMock(returncode=1, stderr="compiler error")
                output = io.StringIO()
                with patch.object(k8s_doc.sys.stdout, "isatty", return_value=True), \
                     patch.object(k8s_doc.shutil, "which", side_effect=lambda name: "/bin/less" if name == "less" else compiler), \
                     patch.object(k8s_doc.subprocess, "run", return_value=result), \
                     redirect_stderr(output):
                    k8s_doc.view_in_less("example")
                expected = "lesskey not found" if compiler is None else "compiler error"
                self.assertIn(expected, output.getvalue())

    def test_j_k_directions_are_reserved_in_all_keybinding_modes(self):
        from k8s_doc_config import KeybindingManager

        for mode in KeybindingManager.MODES:
            with self.subTest(mode=mode):
                config = MagicMock()
                config.get.return_value = mode
                config.config.has_section.return_value = True
                config.config.items.return_value = [("j", "down"), ("k", "up")]
                manager = KeybindingManager(config)
                self.assertTrue(manager.is_action_key("j", "up"))
                self.assertFalse(manager.is_action_key("j", "down"))
                self.assertTrue(manager.is_action_key("k", "down"))
                self.assertFalse(manager.is_action_key("k", "up"))
                self.assertTrue(manager.is_action_key(k8s_doc.curses.KEY_UP, "up"))
                self.assertTrue(manager.is_action_key(k8s_doc.curses.KEY_DOWN, "down"))

    def test_custom_move_aliases_are_loaded_from_config_file(self):
        import k8s_doc_config

        with tempfile.TemporaryDirectory() as directory:
            config_dir = pathlib.Path(directory) / ".k8s-doc"
            config_dir.mkdir()
            config_path = config_dir / "config.ini"
            config_path.write_text(
                "[keybindings]\nmode = normal\n[keybindings_custom]\nw = move_up\nt = move_down\n",
                encoding="utf-8",
            )
            with patch.object(k8s_doc_config, "CONFIG_DIR", config_dir), \
                 patch.object(k8s_doc_config, "THEMES_DIR", config_dir / "themes"), \
                 patch.object(k8s_doc_config, "CONFIG_FILE", config_path):
                manager = k8s_doc_config.KeybindingManager(k8s_doc_config.ConfigManager())
            self.assertTrue(manager.is_action_key("w", "up"))
            self.assertTrue(manager.is_action_key("t", "down"))

    def test_example_descriptions_use_section_content_and_do_not_reuse_prior_text(self):
        page = (
            '<main><h1>Networking</h1><h2>Create a service</h2>'
            '<p>Create the backend service.</p>'
            '<pre><code class="language-yaml">kind: Service\nmetadata:\n  name: backend</code></pre>'
            '<h3>Note:</h3><p>The output is similar to this:</p>'
            '<pre><code class="language-yaml">kind: Service\nmetadata:\n  name: result</code></pre>'
            '<h2>Inspect the service</h2><p>List the service.</p>'
            '<pre><code class="language-bash">kubectl get services</code></pre>'
            '<h2>Automate a check</h2>'
            '<pre><code class="language-python">print("check")</code></pre></main>'
        )
        examples = k8s_doc.extract_page_examples(page, DOCUMENT)
        descriptions = [item["description"] for item in examples]
        self.assertIn("YAML: Service/backend | Create a service | Create the backend service", descriptions[0])
        self.assertIn("YAML output: Service/result | Create a service", descriptions[1])
        self.assertNotIn("Create the backend service", descriptions[1])
        self.assertIn("Command: kubectl get services | Inspect the service | List the service", descriptions[2])
        self.assertIn('Script: print("check") | Automate a check', descriptions[3])
        self.assertNotIn("List the service", descriptions[3])
        self.assertEqual(examples[1]["heading"], "Create a service")

    def test_console_output_is_not_a_command_or_script(self):
        page = ('<main><h2>Observe static pod behavior</h2><h3>Note:</h3>'
                '<pre><code class="language-console"><span class="go">'
                'NAME                  READY   STATUS\nstatic-web-my-node1   1/1     Running'
                '</span></code></pre>'
                '<pre><code class="language-console"><span class="gp">$ </span>'
                '<span class="nb">kubectl get pods</span>\n'
                '<span class="go">NAME    READY\npod     1/1</span></code></pre>'
                '<p>The output is similar to this:</p>'
                '<pre><code class="language-shell">On branch master\nChanges not staged</code></pre>'
                '</main>')
        output, mixed, plain_output = k8s_doc.extract_page_examples(page, DOCUMENT)
        self.assertEqual(output["heading"], "Observe static pod behavior")
        self.assertEqual(output["kind"], "other")
        self.assertFalse(k8s_doc.matches_example_type(output, "commands"))
        self.assertFalse(k8s_doc.matches_example_type(output, "scripts"))
        self.assertTrue(k8s_doc.matches_example_type(mixed, "commands"))
        self.assertEqual(plain_output["kind"], "other")

    def test_direct_command_view_includes_common_shell_commands(self):
        page = ('<main><h2>Filesystem manifest</h2>'
                '<pre><code class="language-shell">ssh my-node1</code></pre>'
                '<pre><code class="language-shell">mkdir -p /etc/kubernetes/manifests</code></pre>'
                '<pre><code class="language-shell">rm /tmp/static-web.yaml\n'
                'sleep 20\necho done</code></pre></main>')
        commands = k8s_doc.extract_code_blocks(page, "commands")
        self.assertEqual(len(commands), 5)
        self.assertIn("ssh my-node1", commands[0])
        self.assertIn("mkdir -p /etc/kubernetes/manifests", commands[1])
        self.assertIn("rm /tmp/static-web.yaml", commands[2])
        self.assertIn("sleep 20", commands[3])
        self.assertIn("echo done", commands[4])

    def test_yaml_description_identifies_quoted_kind_and_indented_metadata(self):
        page = (
            '<main><h2>Configure an application</h2><p>Create configuration.</p>'
            '<pre><code class="language-yaml">kind: "ConfigMap" # settings\n'
            'metadata:\n    labels:\n        name: misleading\n'
            '    name: app-settings\n</code></pre></main>'
        )
        example = k8s_doc.extract_page_examples(page, DOCUMENT)[0]
        self.assertIn("YAML: ConfigMap/app-settings", example["description"])
        self.assertIn("Configure an application", example["description"])
        self.assertNotIn("ConfigMap/misleading", example["description"])

    def test_example_description_index_rebuilds_old_cache_and_is_reused(self):
        page = ('<main><h2>Mount settings</h2><p>The output is similar to this:</p>'
                '<pre><code class="language-yaml">kind: ConfigMap\n'
                'metadata:\n  name: settings</code></pre></main>')
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "fetch", return_value=page) as fetch:
            first, _, reused = k8s_doc.search_examples([DOCUMENT], "", "yaml")
            self.assertFalse(reused)
            index = next(pathlib.Path(directory).glob("examples-index-v12-*.json.gz"))
            index.rename(index.with_name(index.name.replace("-v12-", "-v11-")))
            rebuilt, _, reused = k8s_doc.search_examples([DOCUMENT], "", "yaml")
            self.assertFalse(reused)
            self.assertEqual(fetch.call_count, 2)
            cached, _, reused = k8s_doc.search_examples([DOCUMENT], "", "yaml")
            self.assertTrue(reused)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(first[0]["description"], rebuilt[0]["description"])
            self.assertEqual(cached[0]["description"], rebuilt[0]["description"])
            self.assertIn("ConfigMap/settings | Mount settings", cached[0]["description"])

    def test_each_command_in_one_block_has_its_own_searchable_description(self):
        page = ('<main><h2>Manage pods</h2><p>Inspect or remove pods.</p>'
                '<pre><code class="language-shell">kubectl get pods\n'
                'kubectl delete pod demo</code></pre></main>')
        commands = k8s_doc.extract_code_blocks(page, "commands")
        self.assertEqual(len(commands), 2)
        descriptions = [item.split("\n\n", 1)[0] for item in commands]
        self.assertIn("kubectl get pods", descriptions[0])
        self.assertIn("kubectl delete pod demo", descriptions[1])
        self.assertTrue(all("Command:" not in description for description in descriptions))
        self.assertNotIn("kubectl get pods", descriptions[1])
        self.assertTrue(all("Manage pods" in description for description in descriptions))

    def test_command_classification_preserves_continuations_and_deduplication(self):
        block = (
            "kubectl get pods \\\n  --namespace demo\n"
            "kubectl get pods \\\n  --namespace demo\n"
            "kubectl get nodes \\\n"
        )
        commands = k8s_doc.extract_commands([(block, "language-shell", True, "Inspect workloads")])
        self.assertEqual(len(commands), 2)
        self.assertIn("kubectl get pods --namespace demo", commands[0])
        self.assertIn("kubectl get nodes", commands[1])
        page = '<main><pre><code class="language-shell">{}</code></pre></main>'.format(block)
        example = k8s_doc.extract_page_examples(page, DOCUMENT)[0]
        self.assertEqual(example["kind"], "commands")
        self.assertTrue(example["is_command"])
        yaml = 'kind: Pod\nmetadata:\n  name: demo\nkubectl get pods'
        self.assertEqual(k8s_doc.extract_commands([(yaml, "", True, "")]), [])

    def test_mixed_heredoc_is_searchable_as_command_script_and_yaml(self):
        page = (
            '<main><h1>Deploy</h1><p>Use --context to select a cluster.</p>'
            '<pre><code class="language-shell">kubectl apply -f - &lt;&lt;EOF\n'
            'apiVersion: v1\nkind: Secret\nmetadata:\n  name: demo-secret\nEOF'
            '</code></pre></main>'
        )
        example = k8s_doc.extract_page_examples(page, DOCUMENT)[0]
        self.assertEqual(example["kind"], "commands")
        for kind in ("commands", "scripts", "yaml"):
            self.assertTrue(k8s_doc.matches_example_type(example, kind))
        self.assertIn("COMMANDS/SCRIPTS/YAML", k8s_doc.example_list_label(example))
        commands = k8s_doc.extract_code_blocks(page, "commands")
        self.assertEqual(len(commands), 1)
        self.assertIn("kubectl apply -f - <<EOF\napiVersion: v1", commands[0])
        self.assertIn("\nEOF", commands[0])
        self.assertEqual(len(k8s_doc.extract_code_blocks(page, "yaml")), 1)
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "fetch", return_value=page):
            for kind in ("commands", "scripts", "yaml"):
                with self.subTest(kind=kind):
                    results, failures, _ = k8s_doc.search_examples([DOCUMENT], "demo-secret", kind)
                    self.assertEqual(failures, 0)
                    self.assertEqual(len(results), 1)
                    self.assertIn("name: demo-secret", results[0]["content"])
                    if kind in {"commands", "scripts"}:
                        self.assertIn("--context", dict(results[0]["options"]))
            yaml_results, _, _ = k8s_doc.search_examples([DOCUMENT], "demo-secret", "yaml",
                                                        include_page_text=True)
            self.assertEqual(len(yaml_results), 1)

    def test_untagged_shell_loops_and_tagged_manifests_remain_distinct(self):
        loop = 'for node in nodes; do\n  echo "$node"\ndone'
        item = k8s_doc.classify_example(loop, "")
        self.assertEqual(item["kind"], "scripts")
        self.assertTrue(k8s_doc.matches_example_type(item, "scripts"))
        manifest = 'apiVersion: v1\nkind: Pod\nscript: |\n  cat <<EOF\n  echo hello\n  EOF'
        for class_name in ("", "language-yaml"):
            with self.subTest(class_name=class_name):
                item = k8s_doc.classify_example(manifest, class_name)
                self.assertEqual(item["kind"], "yaml")
                self.assertFalse(k8s_doc.matches_example_type(item, "scripts"))
        typed_python = k8s_doc.classify_example("kind: str = 'pod'\nprint(kind)", "language-python")
        self.assertEqual(typed_python["kind"], "scripts")
        self.assertFalse(k8s_doc.matches_example_type(typed_python, "yaml"))
        page = '<main><pre><code class="language-python">kind: str = "pod"\nprint(kind)</code></pre></main>'
        self.assertEqual(k8s_doc.extract_code_blocks(page, "yaml"), [])

    def test_long_command_preview_keeps_its_section_visible(self):
        page = ('<main><h2>Create a deployment</h2>'
                '<pre><code class="language-shell">kubectl apply -f '
                'https://example.test/a-very-long-path/to/a/deployment.yaml</code></pre></main>')
        example = k8s_doc.extract_page_examples(page, DOCUMENT)[0]
        preview = k8s_doc.description_preview(example["description"])
        self.assertIn("Create a deployment", preview)
        self.assertIn("[...]", preview)

    def test_full_text_index_fetches_concurrently_and_preserves_page_order(self):
        documents = [
            {"title": "Page {}".format(i), "path": "/docs/page{}/".format(i),
             "url": "https://kubernetes.io/docs/page{}/".format(i)}
            for i in range(8)
        ]
        barrier = threading.Barrier(8)
        def fetch_page(url):
            barrier.wait(timeout=3)
            time.sleep((7 - int(url.split("page")[1].strip("/"))) * 0.002)
            return "<main><p>Document {}</p></main>".format(url)
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "fetch", side_effect=fetch_page):
            indexed, reused, failures = k8s_doc.build_content_index(documents)
            self.assertEqual((reused, failures), (False, 0))
            self.assertEqual([item["url"] for item in indexed], [item["url"] for item in documents])
            with patch.object(k8s_doc, "fetch", side_effect=AssertionError("unexpected network")):
                cached, reused, failures = k8s_doc.build_content_index(documents)
            self.assertEqual((cached, reused, failures), (indexed, True, 0))

    def test_full_text_index_failure_and_cancellation_do_not_save_partial_data(self):
        other = dict(DOCUMENT, title="Other", path="/docs/other/", url="https://kubernetes.io/docs/other/")
        documents = [DOCUMENT, other]
        def fetch_page(url):
            if url == other["url"]:
                raise URLError("unavailable")
            return PAGE
        class Cancelled(Exception):
            pass
        with tempfile.TemporaryDirectory() as directory, patch.object(k8s_doc, "CACHE_DIR", directory):
            with patch.object(k8s_doc, "fetch", side_effect=fetch_page):
                indexed, reused, failures = k8s_doc.build_content_index(documents)
            self.assertEqual(([item["url"] for item in indexed], reused, failures),
                             ([DOCUMENT["url"]], False, 1))
            self.assertFalse(pathlib.Path(k8s_doc.content_index_path(documents)).exists())
            calls = []
            def cancel(number, total, entry):
                calls.append(number)
                if len(calls) == 2:
                    raise Cancelled()
            with patch.object(k8s_doc, "fetch", return_value=PAGE), self.assertRaises(Cancelled):
                k8s_doc.build_content_index(documents, progress=cancel)
            self.assertFalse(pathlib.Path(k8s_doc.content_index_path(documents)).exists())

    def test_example_search_fetches_concurrently_and_preserves_page_order(self):
        documents = [
            {"title": "Page {}".format(i), "path": "/docs/page{}/".format(i),
             "url": "https://kubernetes.io/docs/page{}/".format(i)}
            for i in range(8)
        ]
        barrier = threading.Barrier(8)
        lock = threading.Lock()
        active = 0
        peak = 0
        def fetch_page(url):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            barrier.wait(timeout=3)
            with lock:
                active -= 1
            return '<main><pre><code class="language-shell">kubectl get pods</code></pre></main>'
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "fetch", side_effect=fetch_page):
            matches, failures, reused = k8s_doc.search_examples(documents, "kubectl", "commands")
        self.assertEqual((peak, failures, reused), (8, 0, False))
        self.assertEqual([item["url"] for item in matches], [item["url"] for item in documents])

    def test_partial_example_index_retries_only_failed_pages_and_retains_warning(self):
        other = {"title": "Other", "path": "/docs/other/", "url": "https://kubernetes.io/docs/other/"}
        page = '<main><h1>Pod</h1><pre><code class="language-yaml">kind: Pod</code></pre></main>'
        with tempfile.TemporaryDirectory() as directory, patch.object(k8s_doc, "CACHE_DIR", directory):
            def failing_page(url):
                if url == other["url"]:
                    raise URLError("unavailable")
                return page
            with patch.object(k8s_doc, "fetch", side_effect=failing_page):
                first, failures, reused = k8s_doc.search_examples(
                    [DOCUMENT, other], "pod", "yaml", include_page_text=True,
                )
            self.assertEqual((len(first), failures, reused), (1, 1, False))
            with patch.object(k8s_doc, "fetch", side_effect=URLError("still unavailable")) as fetch:
                second, failures, reused = k8s_doc.search_examples(
                    [DOCUMENT, other], "pod", "yaml", include_page_text=True,
                )
            fetch.assert_called_once_with(other["url"])
            self.assertEqual((len(second), failures, reused), (1, 1, True))
            with patch.object(k8s_doc, "fetch", return_value=page) as fetch:
                third, failures, reused = k8s_doc.search_examples(
                    [DOCUMENT, other], "pod", "yaml", include_page_text=True,
                )
            fetch.assert_called_once_with(other["url"])
            self.assertEqual((len(third), failures, reused), (2, 0, True))
            self.assertEqual([item["url"] for item in third], [DOCUMENT["url"], other["url"]])
            with patch.object(k8s_doc, "fetch", side_effect=AssertionError("unexpected network")):
                _, failures, reused = k8s_doc.search_examples(
                    [DOCUMENT, other], "pod", "yaml", include_page_text=True,
                )
            self.assertEqual((failures, reused), (0, True))

    def test_partial_index_retry_does_not_extend_original_expiry(self):
        other = {"title": "Other", "path": "/docs/other/", "url": "https://kubernetes.io/docs/other/"}
        page = '<main><pre><code class="language-yaml">kind: Pod</code></pre></main>'
        def partial_fetch(url):
            if url == other["url"]:
                raise URLError("unavailable")
            return page
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory):
            with patch.object(k8s_doc, "fetch", side_effect=partial_fetch):
                k8s_doc.search_examples([DOCUMENT, other], "pod", "yaml", include_page_text=True)
            path = next(pathlib.Path(directory).glob("examples-index-*.json.gz"))
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                cached = json.load(handle)
            cached["built_at"] = time.time() - k8s_doc.CONTENT_INDEX_TTL - 1
            with gzip.open(path, "wt", encoding="utf-8") as handle:
                json.dump(cached, handle)
            with patch.object(k8s_doc, "fetch", return_value=page) as fetch:
                matches, failures, reused = k8s_doc.search_examples(
                    [DOCUMENT, other], "pod", "yaml", include_page_text=True,
                )
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual((len(matches), failures, reused), (2, 0, False))

    def test_command_keyword_search_includes_script_examples(self):
        page = ('<main><h1>Deployment</h1><p>Deployment script.</p>'
                '<pre><code class="language-python">print("deploy")</code></pre></main>')
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "fetch", return_value=page), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--commands", "deployment"]), \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
            k8s_doc.main()
        self.assertIn('print("deploy")', output.getvalue())
        self.assertIn("scripts", output.getvalue())

    def test_keyword_search_hides_individual_fetch_errors_but_reports_incomplete_results(self):
        failed = {"title": "Blocked", "path": "/docs/blocked/", "url": "https://kubernetes.io/docs/blocked/"}
        response = MagicMock()
        response.__enter__.return_value = response
        response.headers.get_content_charset.return_value = "utf-8"
        response.read.return_value = (
            b'<main><h1>Deployment</h1><p>List pods.</p>'
            b'<pre><code class="language-shell">kubectl get pods</code></pre></main>'
        )
        forbidden = HTTPError(failed["url"], 403, "Forbidden", {}, None)
        def open_page(request, timeout):
            if request.full_url == failed["url"]:
                raise forbidden
            return response
        screen = FakeScreen(["Q"], height=24, width=100)
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT, failed]), \
             patch.object(k8s_doc, "urlopen", side_effect=open_page), \
             patch.object(k8s_doc, "PAGE_CACHE_BYPASS", True), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--commands", "deployment", "--no-page-cache"]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
             patch.object(output, "isatty", return_value=True), \
             patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "wrapper", side_effect=lambda fn, *args: fn(screen, *args)), \
             redirect_stdout(output), redirect_stderr(io.StringIO()) as errors:
            k8s_doc.main()
            self.assertEqual(len(list(pathlib.Path(directory).glob("examples-index-*.json.gz"))), 1)
        self.assertIn("Loading results", errors.getvalue())
        self.assertNotIn("Error fetching", errors.getvalue())
        self.assertNotIn("403", errors.getvalue())
        self.assertNotIn(failed["url"], errors.getvalue())
        self.assertNotIn("pages could not be fetched", errors.getvalue())
        frame = "\n".join(line for _, line in screen.frames[-1])
        self.assertIn("Incomplete (1 initial, 0 filter page failures)", frame)
        self.assertIn("kubectl get pods", frame)

    def test_exact_page_fetch_failure_is_still_reported(self):
        failure = HTTPError(DOCUMENT["url"], 403, "Forbidden", {}, None)
        with patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "fetch", side_effect=failure), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--commands", DOCUMENT["path"]]), \
             redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit) as exc:
                k8s_doc.main()
        self.assertEqual(exc.exception.code, 1)
        self.assertIn("Unable to load", errors.getvalue())
        self.assertIn("403", errors.getvalue())

    def test_command_keyword_finds_named_tools_and_page_text(self):
        page = (
            '<main><h1>Node operations</h1><p>etcd-client configuration and static pod namespaces.</p>'
            '<pre><code class="language-shell">etcdctl snapshot save backup.db</code></pre>'
            '<pre><code class="language-shell">kubectl cordon node1\nkubectl uncordon node1\nkubectl drain node1</code></pre>'
            '<pre><code class="language-shell">crictl pods</code></pre>'
            '<pre><code class="language-shell">./backup.sh --all</code></pre></main>'
        )
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "fetch", return_value=page):
            for query, expected in (
                ("etcd-client", "etcdctl"), ("etcdctl", "etcdctl"), ("cordon", "cordon"),
                ("uncordon", "uncordon"), ("drain", "drain"), ("staticpod", "kubectl"),
                ("namespaces", "kubectl"), ("crictl", "crictl"), ("backup.sh", "./backup.sh"),
            ):
                with self.subTest(query=query):
                    matches, failures, _ = k8s_doc.search_examples(
                        [DOCUMENT], query, "commands", include_page_text=True,
                    )
                    self.assertEqual(failures, 0)
                    self.assertTrue(any(expected in item["content"] for item in matches))
                    self.assertTrue(all(item["url"] == DOCUMENT["url"] for item in matches))

    def test_cli_commands_keywords_and_exact_path(self):
        page = ('<main><h1>Kubelet proxy</h1><p>List pods.</p>'
                '<pre><code class="language-shell">kubectl get pods</code></pre></main>')
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "fetch", return_value=page), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--commands", "kubelet", "proxy"]), \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            k8s_doc.main()
        self.assertIn("kubectl get pods", output.getvalue())
        self.assertIn(DOCUMENT["url"], output.getvalue())
        self.assertEqual(errors.getvalue(), "")
        with patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "fetch", return_value=page), \
             patch.object(k8s_doc, "save_visit"), \
             patch.object(k8s_doc, "search_examples", side_effect=AssertionError("unexpected indexing")), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--commands", DOCUMENT["path"]]), \
             redirect_stdout(io.StringIO()) as output:
            k8s_doc.main()
        self.assertIn("kubectl get pods", output.getvalue())
        self.assertIn("DESCRIPTION", output.getvalue())

    def test_cli_commands_no_match_is_friendly(self):
        with patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "search_examples", return_value=([], 0, False)), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--commands", "etctctl"]), \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            k8s_doc.main()
        self.assertIn("No matching command examples found", output.getvalue())
        self.assertEqual(errors.getvalue(), "")

    def test_cli_commands_piped_honors_scope_and_result_limit(self):
        task = {"title": "Tasks", "path": "/docs/tasks/setup/", "url": "https://kubernetes.io/docs/tasks/setup/"}
        results = [
            dict(task, heading="Setup", kind="commands", content="kubectl cordon node1", description="Cordon"),
            dict(task, heading="Setup", kind="commands", content="kubectl drain node1", description="Drain"),
        ]
        with patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT, task]), \
             patch.object(k8s_doc, "search_examples", return_value=(results, 0, False)) as search, \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--commands", "node", "--area", "tasks",
                                                "--number", "1"]), \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            k8s_doc.main()
        self.assertEqual(search.call_args.args[:3], ([task], "node", "commands_scripts"))
        self.assertEqual(search.call_args.kwargs, {"include_page_text": True})
        self.assertIn("kubectl cordon node1", output.getvalue())
        self.assertIn(task["url"], output.getvalue())
        self.assertNotIn("kubectl drain node1", output.getvalue())
        self.assertIn("Showing 1 of 2", errors.getvalue())

    def test_cli_commands_shows_loading_and_opens_empty_session(self):
        output = io.StringIO()
        screen = FakeScreen(["y", "q", "Q"], height=24, width=100)
        with patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "search_examples", return_value=([], 0, False)) as search, \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--commands", "etctctl"]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
             patch.object(output, "isatty", return_value=True), \
             patch.object(k8s_doc.curses, "curs_set"), \
             patch.object(k8s_doc.curses, "wrapper", side_effect=lambda fn, *args: fn(screen, *args)), \
             redirect_stdout(output), redirect_stderr(io.StringIO()) as errors:
            k8s_doc.main()
        self.assertIn("Loading results for 'etctctl'", errors.getvalue())
        self.assertEqual(search.call_count, 2)
        self.assertEqual(search.call_args.args[:3], ([DOCUMENT], "etctctl", "yaml"))
        self.assertTrue(search.call_args.kwargs["include_page_text"])
        frames = ["\n".join(line for _, line in frame) for frame in screen.frames]
        self.assertTrue(any("COMMANDS results for 'etctctl'" in frame and "No command examples" in frame for frame in frames))
        self.assertIn("COMMANDS results for 'etctctl'", frames[-1])

    def test_keyword_no_results_from_failed_pages_remains_an_error(self):
        with patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "search_examples", return_value=([], 1, False)), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--commands", "crictl"]), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit) as exc:
                k8s_doc.main()
        self.assertEqual(exc.exception.code, 1)
        self.assertIn("results are incomplete", errors.getvalue())

    def test_cli_yaml_keyword_opens_filterable_view_in_terminal(self):
        other = {"title": "Tasks", "path": "/docs/tasks/setup/", "url": "https://kubernetes.io/docs/tasks/setup/"}
        results = [
            dict(DOCUMENT, heading="", kind="yaml", content="kind: Pod", description="Pod"),
            dict(other, heading="", kind="yaml", content="kind: Job", description="Job"),
        ]
        output = io.StringIO()
        with patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT, other]), \
             patch.object(k8s_doc, "search_examples", return_value=(results, 0, False)), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--yaml", "pods", "--number", "1"]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
             patch.object(output, "isatty", return_value=True), \
             patch.object(k8s_doc.curses, "wrapper") as wrapper, \
             redirect_stdout(output), redirect_stderr(io.StringIO()):
            k8s_doc.main()
        self.assertEqual(wrapper.call_args.args, (
            k8s_doc.example_search_browser, results, "pods", 1, False, 0, "yaml", [DOCUMENT, other],
        ))
        self.assertEqual(output.getvalue(), "")

    def test_cli_yaml_keyword_main_opens_unfiltered_main_list(self):
        other = {"title": "Tasks", "path": "/docs/tasks/setup/", "url": "https://kubernetes.io/docs/tasks/setup/"}
        result = dict(other, heading="", kind="yaml", content="kind: Job", description="Job")
        output = io.StringIO()
        with patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT, other]), \
             patch.object(k8s_doc, "search_examples", return_value=([result], 0, False)), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--yaml", "jobs", "--area", "tasks"]), \
             patch.object(k8s_doc.sys.stdin, "isatty", return_value=True), \
             patch.object(output, "isatty", return_value=True), \
             patch.object(k8s_doc.curses, "wrapper", return_value="main"), \
             patch.object(k8s_doc, "run_keyboard_browser") as browser, \
             redirect_stdout(output), redirect_stderr(io.StringIO()):
            k8s_doc.main()
        browser.assert_called_once_with([DOCUMENT, other])

    def test_cli_full_text_search_does_not_print_page_loading(self):
        indexed = [dict(DOCUMENT, text="needle in documentation")]
        with patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "build_content_index", return_value=(indexed, False, 0)), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--find", "needle", "--full-text"]), \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            k8s_doc.main()
        self.assertIn(DOCUMENT["path"], output.getvalue())
        self.assertEqual(errors.getvalue(), "")

    def test_yaml_keyword_search_finds_page_text_and_reuses_index(self):
        pages = {
            DOCUMENT["url"]: (
                "<main><h1>Networking</h1><p>Kube proxy configuration guide.</p>"
                '<h2>Example</h2><pre><code class="language-yaml">kind: ConfigMap\nmetadata:\n  name: proxy</code></pre>'
                '<pre><code class="language-yaml">kind: Service\nmetadata:\n  name: proxy-service</code></pre></main>'
            ),
        }
        with tempfile.TemporaryDirectory() as directory, patch.object(k8s_doc, "CACHE_DIR", directory):
            with patch.object(k8s_doc, "fetch", side_effect=lambda url: pages[url]):
                matches, failures, reused = k8s_doc.search_examples(
                    [DOCUMENT], "kube-proxy", "yaml", include_page_text=True,
                )
            self.assertEqual((len(matches), failures, reused), (2, 0, False))
            self.assertTrue(all(item["url"] == DOCUMENT["url"] for item in matches))
            self.assertTrue(all(item["match_scope"] == "page text" for item in matches))
            with patch.object(k8s_doc, "fetch", side_effect=AssertionError("unexpected network")):
                cached, _, reused = k8s_doc.search_examples(
                    [DOCUMENT], "kube proxy", "yaml", include_page_text=True,
                )
            self.assertTrue(reused)
            self.assertEqual([item["content"] for item in cached], [item["content"] for item in matches])

    def test_cli_yaml_keyword_finds_every_page_with_sources_and_accepts_unquoted_words(self):
        other = {"title": "Config", "path": "/docs/tasks/config/", "url": "https://kubernetes.io/docs/tasks/config/"}
        pages = {
            DOCUMENT["url"]: '<main><h1>Guide</h1><p>Kubeconfig overview.</p><h2>One</h2><pre><code class="language-yaml">kind: Config\nclusters: []</code></pre></main>',
            other["url"]: '<main><h1>Other</h1><p>More about kube config.</p><h2>Two</h2><pre><code class="language-yaml">apiVersion: v1\nkind: Config</code></pre></main>',
        }
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT, other]), \
             patch.object(k8s_doc, "fetch", side_effect=lambda url: pages[url]), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--yaml", "kube", "config"]), \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            k8s_doc.main()
        self.assertEqual(errors.getvalue(), "")
        self.assertIn(DOCUMENT["url"], output.getvalue())
        self.assertIn(other["url"], output.getvalue())
        self.assertIn("clusters: []", output.getvalue())
        self.assertIn("apiVersion: v1", output.getvalue())

    def test_cli_yaml_exact_path_keeps_existing_single_page_behavior(self):
        with patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "fetch", return_value=PAGE), \
             patch.object(k8s_doc, "save_visit"), \
             patch.object(k8s_doc, "search_examples", side_effect=AssertionError("unexpected indexing")), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--yaml", DOCUMENT["path"]]), \
             redirect_stdout(io.StringIO()) as output:
            k8s_doc.main()
        self.assertIn("SOURCE:", output.getvalue())
        self.assertIn("replicas: 2", output.getvalue())

    def test_cli_yaml_keyword_shows_all_by_default_and_obeys_explicit_limit(self):
        page = "<main><h1>ReplicaSet</h1>" + "".join(
            '<pre><code class="language-yaml">kind: Pod\nname: item{}</code></pre>'.format(i)
            for i in range(105)
        ) + "</main>"
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "fetch", return_value=page):
            output = io.StringIO()
            with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--yaml", "replicaset"]), \
                 redirect_stdout(output), redirect_stderr(io.StringIO()):
                k8s_doc.main()
            self.assertEqual(output.getvalue().count(DOCUMENT["url"]), 105)
            self.assertIn("name: item104", output.getvalue())
            output = io.StringIO()
            errors = io.StringIO()
            with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--yaml", "replica", "set", "--number", "2"]), \
                 redirect_stdout(output), redirect_stderr(errors):
                k8s_doc.main()
            self.assertEqual(output.getvalue().count(DOCUMENT["url"]), 2)
            self.assertIn("Showing 2 of 105", errors.getvalue())

    def test_yaml_keyword_search_reports_partial_failures_and_caches_successes(self):
        other = {"title": "Failed", "path": "/docs/failed/", "url": "https://kubernetes.io/docs/failed/"}
        page = '<main><h1>API configuration</h1><pre><code class="language-yaml">kind: Config</code></pre></main>'
        def fetch_page(url):
            if url == other["url"]:
                raise URLError("unavailable")
            return page
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT, other]), \
             patch.object(k8s_doc, "fetch", side_effect=fetch_page), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--yaml", "api", "config"]), \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            k8s_doc.main()
            self.assertIn("kind: Config", output.getvalue())
            self.assertIn("1 pages could not be fetched", errors.getvalue())
            self.assertIn("incomplete", errors.getvalue())
            self.assertEqual(len(list(pathlib.Path(directory).glob("examples-index-*.json.gz"))), 1)

    def test_yaml_keyword_search_no_matches_is_friendly(self):
        page = '<main><h1>Unrelated</h1><pre><code class="language-yaml">kind: Pod</code></pre></main>'
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "fetch", return_value=page), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--yaml", "unlikely-keyword"]), \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            k8s_doc.main()
        self.assertIn("No matching YAML examples found", output.getvalue())
        self.assertEqual(errors.getvalue(), "")

    def test_yaml_keyword_search_can_be_cancelled_without_saving_partial_index(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "fetch", side_effect=KeyboardInterrupt), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--yaml", "deployment"]), \
             redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit) as exc:
                k8s_doc.main()
            self.assertEqual(list(pathlib.Path(directory).iterdir()), [])
        self.assertEqual(exc.exception.code, 130)
        self.assertIn("Search cancelled", errors.getvalue())

    def test_yaml_keyword_search_ranks_direct_examples_ahead_of_page_only_matches(self):
        page = (
            '<main><h1>Overview</h1><p>Deployment guide.</p><h2>Other</h2>'
            '<pre><code class="language-yaml">kind: Pod</code></pre>'
            '<h2>Example</h2><pre><code class="language-yaml">kind: Deployment</code></pre></main>'
        )
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), patch.object(k8s_doc, "fetch", return_value=page):
            matches, _, _ = k8s_doc.search_examples([DOCUMENT], "deployment", "yaml", include_page_text=True)
        self.assertEqual([item["match_scope"] for item in matches], ["example", "page text"])
        self.assertIn("kind: Deployment", matches[0]["content"])

    def test_example_search_ranks_direct_matches_ahead_of_page_references(self):
        documents = [
            dict(DOCUMENT, title="Pods overview"),
            dict(DOCUMENT, title="Commands", path="/docs/commands/",
                 url="https://kubernetes.io/docs/commands/"),
            dict(DOCUMENT, title="Options", path="/docs/options/",
                 url="https://kubernetes.io/docs/options/"),
        ]
        pages = {
            documents[0]["url"]: '<main><pre><code>kubectl get nodes</code></pre></main>',
            documents[1]["url"]: '<main><pre><code>kubectl get pods</code></pre>'
                                 '<pre><code>kubectl describe pods</code></pre></main>',
            documents[2]["url"]: '<main><pre><code>kubectl get nodes</code></pre>'
                                 '<p><code>--pods</code> selects workloads.</p></main>',
        }
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "fetch", side_effect=lambda url: pages[url]):
            matches, _, _ = k8s_doc.search_examples(documents, "pods", "commands")
            cached, _, reused = k8s_doc.search_examples(documents, "pods", "commands")
        self.assertTrue(reused)
        self.assertEqual([item["url"] for item in matches],
                         [documents[1]["url"], documents[1]["url"],
                          documents[0]["url"], documents[2]["url"]])
        self.assertEqual([item["content"] for item in matches[:2]],
                         ["kubectl get pods", "kubectl describe pods"])
        self.assertEqual([k8s_doc.format_search_example(item) for item in matches],
                         [k8s_doc.format_search_example(item) for item in cached])

    def test_example_search_combines_example_page_and_option_terms(self):
        page = (
            '<main><h1>Overview</h1><p>Configure kubelet proxy networking.</p>'
            '<h2>Examples</h2><pre><code class="language-bash">kubectl get pods</code></pre>'
            '<p><code>--context</code> selects a cluster context.</p></main>'
        )
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "fetch", return_value=page):
            matches, _, _ = k8s_doc.search_examples([DOCUMENT], "pods --context", "commands")
            self.assertEqual(len(matches), 1)
            self.assertIn("kubectl get pods", matches[0]["content"])
            self.assertIn("--context", dict(matches[0]["options"]))
            missing, _, reused = k8s_doc.search_examples([DOCUMENT], "pods --missing", "commands")
            self.assertTrue(reused)
            self.assertEqual(missing, [])
            matches, _, _ = k8s_doc.search_examples(
                [DOCUMENT], "proxy --context", "commands", include_page_text=True,
            )
            self.assertEqual(len(matches), 1)
            self.assertEqual(matches[0]["match_scope"], "page text")

    def test_yaml_keyword_search_uses_scope_and_piped_output(self):
        task = {"title": "Tasks", "path": "/docs/tasks/setup/", "url": "https://kubernetes.io/docs/tasks/setup/"}
        page = '<main><h1>Deployment</h1><pre><code class="language-yaml">kind: Deployment</code></pre></main>'
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(k8s_doc, "CACHE_DIR", directory), \
                 patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT, task]), \
                 patch.object(k8s_doc, "fetch", return_value=page) as fetch, \
                 patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--yaml", "deployment", "--area", "tasks"]), \
                 redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
                k8s_doc.main()
            fetch.assert_called_once_with(task["url"])
            self.assertIn(task["url"], output.getvalue())

    def test_yaml_keyword_search_uses_offline_download_without_network(self):
        page = '<main><h1>API configuration</h1><pre><code class="language-yaml">kind: Config</code></pre></main>'
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "OFFLINE", False), \
             patch.object(k8s_doc, "PAGE_CACHE_REFRESH", False), \
             patch.object(k8s_doc, "PAGE_CACHE_BYPASS", False), \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
            with patch.object(k8s_doc, "fetch", return_value=page):
                self.assertEqual(k8s_doc.download_offline_docs([DOCUMENT]), ([], 1))
            with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--offline", "--yaml", "api", "config"]), \
                 patch.object(k8s_doc, "urlopen", side_effect=AssertionError("network used")):
                k8s_doc.main()
        self.assertIn("kind: Config", output.getvalue())

    def test_generated_reference_option_rows_include_aliases_and_descriptions(self):
        page = (
            "<main><h2>Options</h2><table>"
            "<tr><td colspan='2'>-A, --all-namespaces</td></tr>"
            "<tr><td></td><td><p>List across namespaces; ignores --namespace.</p></td></tr>"
            "<tr><td colspan='2'>-o, --output string</td></tr>"
            "<tr><td></td><td><p>Output format.</p></td></tr>"
            "</table></main>"
        )
        options = dict(k8s_doc.extract_command_options(page))
        self.assertEqual(options["-A"], "List across namespaces; ignores --namespace.")
        self.assertEqual(options["--all-namespaces"], options["-A"])
        self.assertEqual(options["-o"], "Output format.")
        self.assertEqual(options["--output"], "Output format.")
        self.assertNotIn("--namespace", options)

    def test_command_output_places_page_options_with_each_example(self):
        examples = k8s_doc.extract_code_blocks(PAGE, "commands")
        output = k8s_doc.format_command_output(PAGE, examples)
        first, second = output.split("DESCRIPTION\n-----------\n", 2)[1:]
        self.assertIn("kubectl get pods --namespace demo", first)
        self.assertIn("OPTIONS MENTIONED IN THIS DOCUMENT", first)
        self.assertIn("kubectl get nodes", second)
        self.assertIn("OPTIONS MENTIONED IN THIS DOCUMENT", second)
        self.assertIn("may not apply to every example", second)

    def test_command_description_does_not_repeat_command_label(self):
        command = "kubeadm join phase kubelet-start --help"
        description = "Command: {} | Using join phases | See available options".format(command)
        formatted = k8s_doc.format_command_example(description, command)
        description_text, command_text = formatted.split("\n\n  Command:  ", 1)
        self.assertNotIn("Command:", description_text)
        self.assertIn(command, description_text)
        self.assertEqual(command_text, command)

        item = dict(DOCUMENT, heading="Using join phases", kind="commands",
                    content=command, description=description)
        search_output = k8s_doc.format_search_example(item)
        self.assertNotIn("Command:", search_output)
        self.assertIn(command, search_output)
        self.assertIn("Using join phases", search_output)

        description = "Run the command: safely, then check the results."
        self.assertIn(description, " ".join(k8s_doc.format_description(description).split()))

    def test_yaml_description_omits_prefix_in_results_and_details(self):
        description = "YAML: Deployment/nginx-deployment | Setup | Example manifest"
        content = "apiVersion: apps/v1\nkind: Deployment"
        item = dict(DOCUMENT, heading="Setup", kind="yaml", content=content, description=description)
        for formatted in (k8s_doc.format_example(description, "YAML", content),
                          k8s_doc.format_search_example(item)):
            self.assertNotIn("YAML: Deployment", formatted)
            self.assertIn("Deployment/nginx-deployment", formatted)
            self.assertIn("apiVersion: apps/v1", formatted)
        self.assertIn("YAML\n----", k8s_doc.format_example(description, "YAML", content))
        self.assertIn("YAML output: Pod/demo", k8s_doc.format_description("YAML output: Pod/demo"))
        self.assertIn("The YAML: is valid", k8s_doc.format_description("The YAML: is valid"))

    def test_script_search_includes_usage_and_options_even_from_cached_index(self):
        page = (
            "<main><h2>Script</h2><p>Run the deployment script.</p>"
            '<pre><code class="language-bash">./deploy.sh --dry-run</code></pre>'
            "<p><code>--dry-run</code> previews changes.</p>"
            "<p><code>--config</code> chooses a configuration.</p>"
            "<p>Usage: Run ./deploy.sh to deploy.</p></main>"
        )
        with tempfile.TemporaryDirectory() as directory, patch.object(k8s_doc, "CACHE_DIR", directory):
            with patch.object(k8s_doc, "fetch", return_value=page):
                matches, failures, reused = k8s_doc.search_examples([DOCUMENT], "--config", "scripts")
            self.assertEqual((len(matches), failures, reused), (1, 0, False))
            formatted = k8s_doc.format_search_example(matches[0])
            self.assertIn("./deploy.sh --dry-run", formatted)
            self.assertIn("Run the deployment script", formatted)
            self.assertIn("--config", formatted)
            self.assertIn("chooses a configuration", formatted)
            self.assertIn("Usage: Run ./deploy.sh to deploy.", formatted)
            with patch.object(k8s_doc, "fetch", side_effect=AssertionError("unexpected network")):
                cached, _, reused = k8s_doc.search_examples([DOCUMENT], "--config", "scripts")
            self.assertTrue(reused)
            self.assertEqual(k8s_doc.format_search_example(cached[0]), formatted)

    def test_multiline_shell_block_is_searchable_as_command_and_script(self):
        page = '<main><h2>Example</h2><pre><code class="language-bash">kubectl get pods\nkubectl apply -f pod.yaml</code></pre></main>'
        with tempfile.TemporaryDirectory() as directory, patch.object(k8s_doc, "CACHE_DIR", directory):
            with patch.object(k8s_doc, "fetch", return_value=page):
                commands, _, _ = k8s_doc.search_examples([DOCUMENT], "kubectl", "commands")
                scripts, _, reused = k8s_doc.search_examples([DOCUMENT], "kubectl", "scripts")
        self.assertEqual(len(commands), 1)
        self.assertEqual(len(scripts), 1)
        self.assertTrue(reused)
        self.assertEqual(scripts[0]["kind"], "scripts")
        self.assertIn("kubectl get pods\nkubectl apply", scripts[0]["content"])

    def test_command_output_includes_documented_synopsis(self):
        page = (
            "<main><h1>kubectl get</h1><h2>Synopsis</h2>"
            "<pre><code>kubectl get TYPE [NAME] [flags]</code></pre>"
            "<h2>Examples</h2><pre><code>kubectl get pods</code></pre></main>"
        )
        output = k8s_doc.format_command_output(page, k8s_doc.extract_code_blocks(page, "commands"))
        detail = output.split("Command:  kubectl get pods", 1)[1]
        self.assertIn("USAGE MENTIONED IN THIS DOCUMENT", detail)
        self.assertIn("kubectl get TYPE [NAME] [flags]", detail)

    def test_content_pages_include_separated_words_and_title_only_results(self):
        pages = [
            dict(DOCUMENT, text="Networks protect workloads. PODS run here. pod logs."),
            {"title": "Pod networks", "path": "/docs/pod-networks/",
             "url": "https://kubernetes.io/docs/pod-networks/", "text": "No related text."},
        ]
        with patch.object(k8s_doc, "build_content_index", return_value=(pages, True, 0)):
            matched, _, _, _ = k8s_doc.search_document_content(pages, "pod network")
        results = k8s_doc.content_search_pages(matched, "pod network")
        pod = next(item for item in results if item["path"] == DOCUMENT["path"])
        self.assertEqual((len(results), pod["match_count"], pod["match_kind"]), (2, 3, "keyword"))
        self.assertTrue(any(item["match_snippet"] == "Match in title or path" for item in results))

    def test_content_pages_group_repeated_hyphenated_phrases(self):
        pages = [
            dict(DOCUMENT, text=("Kubernetes services. " * 100) + "kube-proxy handles traffic. kube proxy runs."),
            {"title": "Kube Proxy", "path": "/docs/kube-proxy/",
             "url": "https://kubernetes.io/docs/kube-proxy/", "text": "kube-proxy config."},
        ]
        with patch.object(k8s_doc, "build_content_index", return_value=(pages, True, 0)):
            matched, _, _, _ = k8s_doc.search_document_content(pages, "kube proxy")
        results = k8s_doc.content_search_pages(matched, "kube proxy")
        self.assertEqual(len(results), 2)
        pod = next(item for item in results if item["url"] == DOCUMENT["url"])
        self.assertEqual((pod["match_count"], pod["match_kind"], pod["match_term"]), (2, "phrase", "kube-proxy"))
        self.assertEqual(results[0]["path"], "/docs/kube-proxy/")

    def test_example_search_filters_content_heading_and_type_across_pages(self):
        documents = [
            DOCUMENT,
            {"title": "Deployments", "path": "/docs/concepts/deployments/", "url": "https://kubernetes.io/docs/concepts/deployments/"},
        ]
        pages = {
            documents[0]["url"]: '<main><h2>Setup</h2><pre><code class="language-bash">kubectl get pods</code></pre>'
            '<h2>Manifest</h2><pre><code class="language-yaml">kind: Pod\nmetadata:\n  name: demo</code></pre></main>',
            documents[1]["url"]: '<main><h2>Update</h2><pre><code>kubectl get deployments</code></pre>'
            '<pre><code class="language-bash">echo hello</code></pre></main>',
        }
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(k8s_doc, "CACHE_DIR", directory), patch.object(k8s_doc, "fetch", side_effect=lambda url: pages[url]):
                matches, failures, reused = k8s_doc.search_examples(documents, "kubectl get", "commands")
                self.assertEqual((len(matches), failures, reused), (2, 0, False))
                self.assertEqual([item["heading"] for item in matches], ["Setup", "Update"])
                self.assertIn(documents[0]["url"], k8s_doc.format_search_example(matches[0]))
                with patch.object(k8s_doc, "fetch", side_effect=AssertionError("unexpected network")):
                    yaml, _, reused = k8s_doc.search_examples(documents, "manifest demo", "yaml")
                    scripts, _, _ = k8s_doc.search_examples(documents, "hello", "scripts")
                    self.assertTrue(reused)
                    self.assertEqual(yaml[0]["content"], "kind: Pod\nmetadata:\n  name: demo")
                    self.assertEqual(scripts[0]["heading"], "Update")

    def test_incomplete_example_index_is_not_cached(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(k8s_doc, "CACHE_DIR", directory):
            with patch.object(k8s_doc, "fetch", side_effect=URLError("offline")):
                matches, failures, reused = k8s_doc.search_examples([DOCUMENT], "pods")
            self.assertEqual((matches, failures, reused), ([], 1, False))
            self.assertEqual(list(pathlib.Path(directory).iterdir()), [])

    def test_offline_download_resumes_and_offline_never_uses_network(self):
        other = {"title": "Other", "path": "/docs/other/", "url": "https://kubernetes.io/docs/other/"}
        documents = [DOCUMENT, other]
        with tempfile.TemporaryDirectory() as directory, patch.object(k8s_doc, "CACHE_DIR", directory):
            with patch.object(k8s_doc, "fetch", side_effect=[PAGE, URLError("failed")]):
                failures, available = k8s_doc.download_offline_docs(documents)
            self.assertEqual(len(failures), 1)
            self.assertEqual(available, 1)
            with patch.object(k8s_doc, "OFFLINE", True), \
                 patch.object(k8s_doc, "urlopen", side_effect=AssertionError("network used")), \
                 redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(k8s_doc.load_sitemap(), [DOCUMENT])
                self.assertEqual(k8s_doc.fetch(DOCUMENT["url"]), PAGE)
                with self.assertRaises(URLError):
                    k8s_doc.fetch(other["url"])
            self.assertEqual(errors.getvalue(), "")
            with patch.object(k8s_doc, "fetch", return_value="<main>Other</main>") as fetch:
                self.assertEqual(k8s_doc.download_offline_docs(documents), ([], 2))
                fetch.assert_called_once_with(other["url"], use_cache=False)
            with patch.object(k8s_doc, "OFFLINE", True), patch.object(k8s_doc, "urlopen", side_effect=AssertionError("network used")):
                self.assertEqual(k8s_doc.load_sitemap(), documents)
                self.assertEqual(k8s_doc.fetch(DOCUMENT["url"]), PAGE)
                with self.assertRaises(URLError):
                    k8s_doc.fetch("https://kubernetes.io/docs/missing/")
            with self.assertRaises(ValueError):
                k8s_doc.download_offline_docs([])

    def test_download_progress_counts_completed_skipped_and_failed_pages(self):
        other = dict(DOCUMENT, title="Other", path="/docs/other/", url="https://kubernetes.io/docs/other/")
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "BASE_URL", "https://kubernetes.io"):
            with patch.object(k8s_doc, "fetch", return_value=PAGE):
                self.assertEqual(k8s_doc.download_offline_docs([DOCUMENT]), ([], 1))
            events = []
            def progress(number, total, entry):
                events.append((number, total, entry["url"],
                               pathlib.Path(k8s_doc.offline_page_path(entry["url"])).exists()))
            with patch.object(k8s_doc, "fetch", side_effect=URLError("failed")):
                failures, available = k8s_doc.download_offline_docs([DOCUMENT, other], progress=progress)
            self.assertEqual(events, [(1, 2, DOCUMENT["url"], True), (2, 2, other["url"], False)])
            self.assertEqual(len(failures), 1)
            self.assertEqual(available, 1)

    def test_offline_zero_success_refresh_failure_and_legacy_manifest(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory):
            with patch.object(k8s_doc, "fetch", side_effect=URLError("failed")):
                self.assertEqual(k8s_doc.download_offline_docs([DOCUMENT])[1], 0)
            manifest = pathlib.Path(k8s_doc.offline_directory(), "sitemap.json")
            self.assertFalse(manifest.exists())
            with patch.object(k8s_doc, "fetch", return_value=PAGE):
                k8s_doc.download_offline_docs([DOCUMENT])
            with patch.object(k8s_doc, "fetch", side_effect=URLError("refresh failed")):
                failures, available = k8s_doc.download_offline_docs([DOCUMENT], refresh=True)
            self.assertEqual((len(failures), available), (1, 1))
            with patch.object(k8s_doc, "OFFLINE", True), redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(k8s_doc.load_sitemap(), [DOCUMENT])
                self.assertEqual(k8s_doc.fetch(DOCUMENT["url"]), PAGE)
                self.assertEqual(errors.getvalue(), "")
                manifest.write_text(json.dumps([DOCUMENT]), encoding="utf-8")
                self.assertEqual(k8s_doc.load_sitemap(), [DOCUMENT])
                manifest.write_text(json.dumps({"entries": [DOCUMENT], "total_pages": 0,
                                                "download_failures": 0}), encoding="utf-8")
                with self.assertRaises(URLError):
                    k8s_doc.load_sitemap()

    def test_download_cli_uses_one_terminal_progress_line(self):
        def download(entries, refresh, progress):
            progress(1, 2, entries[0])
            progress(2, 2, entries[1])
            return [], 2
        other = dict(DOCUMENT, title="Other", path="/docs/other/", url="https://kubernetes.io/docs/other/")
        for no_color in (False, True):
            with self.subTest(no_color=no_color):
                output, errors = io.StringIO(), io.StringIO()
                args = ["k8s-doc", "--download-all"] + (["--no-color"] if no_color else [])
                with patch.object(k8s_doc.sys, "argv", args), \
                     patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT, other]), \
                     patch.object(k8s_doc, "download_offline_docs", side_effect=download), \
                     patch.object(errors, "isatty", return_value=True), \
                     redirect_stdout(output), redirect_stderr(errors):
                    k8s_doc.main()
                self.assertIn("0%", errors.getvalue())
                self.assertIn("50%", errors.getvalue())
                self.assertIn("100%", errors.getvalue())
                self.assertEqual(errors.getvalue().count("\n"), 1)
                self.assertNotIn(k8s_doc.REPOSITORY_URL, errors.getvalue())
                self.assertEqual(errors.getvalue().count("\r"), 3)
                self.assertIn("Downloaded 2", output.getvalue())

    def test_nonterminal_download_reports_failures_without_progress(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--download-all"]), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "download_offline_docs",
                          return_value=([(DOCUMENT["url"], "network failed")], 0)) as download, \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit) as exc:
                k8s_doc.main()
            log = pathlib.Path(k8s_doc.offline_directory(), "download-errors.log").read_text()
        self.assertEqual(exc.exception.code, 1)
        self.assertIsNone(download.call_args.args[2])
        self.assertIn("network failed", log)
        self.assertIn(DOCUMENT["url"], errors.getvalue())
        self.assertIn("network failed", errors.getvalue())
        self.assertIn("0 of 1 pages available", errors.getvalue())
        self.assertIn("Retry --download-all", errors.getvalue())
        self.assertNotIn("\r", errors.getvalue())
        self.assertNotIn("Downloaded", output.getvalue())

    def test_download_failure_summary_limits_output_but_logs_every_failure(self):
        failures = [("https://kubernetes.io/docs/missing-{}/".format(i), "HTTP 403") for i in range(5)]
        for log_fails in (False, True):
            with self.subTest(log_fails=log_fails), tempfile.TemporaryDirectory() as directory, \
                 patch.object(k8s_doc, "CACHE_DIR", directory), \
                 patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--download-all"]), \
                 patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT] * 5), \
                 patch.object(k8s_doc, "download_offline_docs", return_value=(failures, 0)), \
                 redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
                if log_fails:
                    with patch.object(k8s_doc, "load_cache_days", return_value=None), \
                         patch("builtins.open", side_effect=OSError("read-only")):
                        with self.assertRaises(SystemExit):
                            k8s_doc.main()
                    self.assertIn("Unable to write offline download error log", errors.getvalue())
                    self.assertTrue(all(url in errors.getvalue() for url, _ in failures))
                else:
                    with self.assertRaises(SystemExit):
                        k8s_doc.main()
                    log = pathlib.Path(k8s_doc.offline_directory(), "download-errors.log").read_text()
                    self.assertTrue(all(url in log for url, _ in failures))
                    self.assertIn("2 more failed requests", errors.getvalue())
                    self.assertTrue(all(url in errors.getvalue() for url, _ in failures[:3]))
                    self.assertNotIn(failures[3][0], errors.getvalue())

    def test_offline_missing_version_has_actionable_guidance_and_corruption_is_reported(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "BASE_URL", "https://v1-34.docs.kubernetes.io"), \
             patch.object(k8s_doc, "OFFLINE", True):
            with self.assertRaisesRegex(URLError, r"--doc-version 1\.34 --download-all"):
                k8s_doc.load_sitemap()
            manifest = pathlib.Path(k8s_doc.offline_directory(), "sitemap.json")
            manifest.parent.mkdir(parents=True)
            manifest.write_text("{bad", encoding="utf-8")
            with self.assertRaises(URLError) as exc:
                k8s_doc.load_sitemap()
            self.assertNotIn("--download-all", str(exc.exception))
            self.assertIn("Expecting", str(exc.exception))

    def test_archive_sitemap_uses_archive_host(self):
        root = '<sitemapindex><sitemap><loc>https://kubernetes.io/en/sitemap.xml</loc></sitemap></sitemapindex>'
        sitemap = '<urlset><url><loc>https://kubernetes.io/docs/example/</loc></url></urlset>'
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(k8s_doc, "BASE_URL", "https://v1-34.docs.kubernetes.io"), \
                 patch.object(k8s_doc, "SITEMAP_URL", "https://v1-34.docs.kubernetes.io/sitemap.xml"), \
                 patch.object(k8s_doc, "CACHE_DIR", directory), \
                 patch.object(k8s_doc, "CACHE_FILE", str(pathlib.Path(directory, "sitemap.json"))), \
                 patch.object(k8s_doc, "fetch", side_effect=[root, sitemap]) as fetch:
                entries = k8s_doc.load_sitemap()
                self.assertEqual(fetch.call_args_list[1].args[0], "https://v1-34.docs.kubernetes.io/en/sitemap.xml")
                self.assertEqual(entries[0]["url"], "https://v1-34.docs.kubernetes.io/docs/example/")
                links = k8s_doc.extract_document_links(
                    '<main><a href="https://kubernetes.io/docs/example/">Example</a></main>',
                    entries[0]["url"],
                )
                self.assertEqual(links[0]["url"], entries[0]["url"])

    def test_removed_cluster_version_and_manual_version_validation(self):
        parser = k8s_doc.build_parser()
        self.assertNotIn("--cluster-version", parser.format_help())
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["--cluster-version"])
        self.assertEqual(k8s_doc.documentation_version("v1.34.2-eks"), "v1-34")
        with self.assertRaises(ValueError):
            k8s_doc.documentation_version("https://example.com")

    def test_history_preserves_existing_bookmark_data(self):
        with tempfile.TemporaryDirectory() as directory:
            state = pathlib.Path(directory, "state.json")
            state.write_text(json.dumps({"bookmarks": [DOCUMENT], "history": []}))
            with patch.object(k8s_doc, "STATE_FILE", str(state)):
                k8s_doc.save_visit(dict(DOCUMENT, text="unnecessary page content"))
                k8s_doc.save_visit(DOCUMENT)
                saved = k8s_doc.load_saved_state()
                self.assertEqual(saved["bookmarks"], [DOCUMENT])
                self.assertEqual(saved["history"], [DOCUMENT])
                state.write_text(json.dumps({"bookmarks": "legacy data", "history": []}))
                k8s_doc.save_visit(DOCUMENT)
                self.assertEqual(k8s_doc.load_saved_state()["bookmarks"], "legacy data")

    def test_bookmarks_option_is_removed(self):
        parser = k8s_doc.build_parser()
        self.assertNotIn("--bookmarks", parser.format_help())
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
            parser.parse_args(["--bookmarks"])
        self.assertEqual(exc.exception.code, 2)

    def test_invalid_or_unreadable_saved_state_is_reported_without_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory, "state.json")
            path.write_text("{invalid", encoding="utf-8")
            with patch.object(k8s_doc, "STATE_FILE", str(path)):
                with self.assertRaisesRegex(ValueError, "invalid history file"):
                    k8s_doc.save_visit(DOCUMENT)
                self.assertEqual(path.read_text(encoding="utf-8"), "{invalid")
                with patch("builtins.open", side_effect=PermissionError("access denied")):
                    with self.assertRaisesRegex(PermissionError, "access denied"):
                        k8s_doc.load_saved_state()

    def test_cli_search_respects_scope_and_prints_results(self):
        results = [{"title": "Pods", "heading": "Setup", "path": DOCUMENT["path"],
                    "url": DOCUMENT["url"], "kind": "commands", "content": "kubectl get pods"}]
        args = ["k8s-doc", "--search-examples", "pods", "--area", "concepts",
                "--example-type", "commands"]
        with patch.object(k8s_doc.sys, "argv", args), \
             patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
             patch.object(k8s_doc, "search_examples", return_value=(results, 0, False)) as search, \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
            k8s_doc.main()
        self.assertEqual(search.call_args.args[:3], ([DOCUMENT], "pods", "commands"))
        self.assertIn("kubectl get pods", output.getvalue())

    def test_redirected_and_piped_search_work_in_a_real_process(self):
        page = ('<main><h1>Pods</h1><h2>Inspect pods</h2>'
                '<pre><code class="language-bash">kubectl get pods</code></pre></main>')
        with tempfile.TemporaryDirectory() as home:
            offline = pathlib.Path(home, ".cache", "k8s-doc", "offline", "kubernetes.io")
            pages = offline / "pages"
            pages.mkdir(parents=True)
            (offline / "sitemap.json").write_text(json.dumps([DOCUMENT]), encoding="utf-8")
            digest = k8s_doc.hashlib.sha256(DOCUMENT["url"].encode("utf-8")).hexdigest()
            with gzip.open(pages / (digest + ".html.gz"), "wt", encoding="utf-8") as handle:
                handle.write(page)
            env = dict(k8s_doc.os.environ, HOME=home)
            command = [k8s_doc.sys.executable, str(SCRIPT), "--offline", "--search", "pods", "-type", "commands"]
            redirected = pathlib.Path(home, "results.txt")
            with redirected.open("w", encoding="utf-8") as handle:
                result = k8s_doc.subprocess.run(
                    command, env=env, stdin=k8s_doc.subprocess.DEVNULL, stdout=handle,
                    stderr=k8s_doc.subprocess.PIPE, text=True, timeout=30,
                )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("kubectl get pods", redirected.read_text())
            result = k8s_doc.subprocess.run(
                command, env=env, stdin=k8s_doc.subprocess.DEVNULL,
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("kubectl get pods", result.stdout)
            self.assertIn(DOCUMENT["url"], result.stdout)
            command = [k8s_doc.sys.executable, str(SCRIPT), "--offline", "--find", "pods", "--full-text"]
            result = k8s_doc.subprocess.run(
                command, env=env, stdin=k8s_doc.subprocess.DEVNULL,
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(DOCUMENT["path"], result.stdout)
            indexes = list(pathlib.Path(home, ".cache", "k8s-doc").glob("content-index-*.json.gz"))
            self.assertEqual(len(indexes), 1)
            original_mtime = indexes[0].stat().st_mtime_ns
            cached = k8s_doc.subprocess.run(
                command, env=env, stdin=k8s_doc.subprocess.DEVNULL,
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(cached.returncode, 0, cached.stderr)
            self.assertEqual(cached.stdout, result.stdout)
            self.assertEqual(indexes[0].stat().st_mtime_ns, original_mtime)

    def test_cli_download_then_search_entirely_offline(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(k8s_doc, "CACHE_DIR", directory), \
                 patch.object(k8s_doc, "CACHE_FILE", str(pathlib.Path(directory, "sitemap.json"))), \
                 patch.object(k8s_doc, "OFFLINE", False), \
                 patch.object(k8s_doc, "PAGE_CACHE_REFRESH", False), \
                 patch.object(k8s_doc, "PAGE_CACHE_BYPASS", False), \
                 redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
                with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--download-all"]), \
                     patch.object(k8s_doc, "load_sitemap", return_value=[DOCUMENT]), \
                     patch.object(k8s_doc, "fetch", return_value=PAGE):
                    k8s_doc.main()
                with patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--offline", "--search-examples", "kubectl"]), \
                     patch.object(k8s_doc, "urlopen", side_effect=AssertionError("network used")):
                    k8s_doc.main()
                self.assertIn("kubectl get pods --namespace demo", output.getvalue())

    def test_cli_offline_without_download_reports_error_without_network(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(k8s_doc, "CACHE_DIR", directory), \
             patch.object(k8s_doc, "CACHE_FILE", str(pathlib.Path(directory, "sitemap.json"))), \
             patch.object(k8s_doc, "OFFLINE", False), \
             patch.object(k8s_doc.sys, "argv", ["k8s-doc", "--offline", "--search-examples", "kubectl"]), \
             patch.object(k8s_doc, "urlopen", side_effect=AssertionError("network used")), \
             redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit) as exc:
                k8s_doc.main()
        self.assertEqual(exc.exception.code, 1)
        self.assertIn("Offline documentation is not available", errors.getvalue())

    def test_versioned_offline_download_works_after_copying_offline_directory(self):
        doc = dict(DOCUMENT, url="https://v1-34.docs.kubernetes.io" + DOCUMENT["path"])
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as target, \
             patch.object(k8s_doc, "CACHE_DIR", source), \
             patch.object(k8s_doc, "BASE_URL", "https://v1-34.docs.kubernetes.io"), \
             patch.object(k8s_doc, "SITEMAP_URL", "https://kubernetes.io/sitemap.xml"), \
             patch.object(k8s_doc, "CACHE_FILE", str(pathlib.Path(target, "sitemap.json"))), \
             patch.object(k8s_doc, "OFFLINE", False), \
             patch.object(k8s_doc, "PAGE_CACHE_REFRESH", False), \
             patch.object(k8s_doc, "PAGE_CACHE_BYPASS", False):
            with patch.object(k8s_doc, "fetch", return_value=PAGE):
                self.assertEqual(k8s_doc.download_offline_docs([doc]), ([], 1))
            shutil.copytree(pathlib.Path(source, "offline"), pathlib.Path(target, "offline"))
            with patch.object(k8s_doc, "CACHE_DIR", target), \
                 patch.object(k8s_doc, "BASE_URL", "https://kubernetes.io"), \
                 patch.object(k8s_doc, "urlopen", side_effect=AssertionError("network used")), \
                 patch.object(k8s_doc.sys, "argv",
                              ["k8s-doc", "--doc-version", "1.34", "--offline", "--find", "pods"]), \
                 redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
                k8s_doc.main()
            self.assertIn(DOCUMENT["path"], output.getvalue())


if __name__ == "__main__":
    unittest.main()
