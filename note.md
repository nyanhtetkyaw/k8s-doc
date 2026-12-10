# About Kubernetes Documentation CLI

**Project:** Kubernetes Documentation CLI (`k8s-doc`)  
**Author:** [@nyanhtetkyaw](https://github.com/nyanhtetkyaw)  
**Repository:** [k8s-doc](https://github.com/nyanhtetkyaw/k8s-doc)  
**License:** MIT for this project's original source code; see [LICENSE](./LICENSE).

## GitHub repository description

Suggested text for the repository's short description field:

> An independent Python CLI for searching and browsing Kubernetes documentation from your terminal. Find pages by title, path, or full text; explore related sections; and review documented command and YAML examples, with local caching and no third-party dependencies.

Suggested repository topics: `kubernetes`, `documentation`, `cli`, `python`,
`devops`, `cloud-native`, `terminal`.

## What this tool is

`k8s-doc` is an independent Python command-line browser and reference tool for
the official Kubernetes documentation. It helps users find and read relevant
guidance directly from the terminal.

The tool is documentation-only. It does not connect to or manage clusters,
execute commands, or apply manifests. Extracted commands and YAML are
references for users to review and adapt to their environments.

## Why I built it

Kubernetes work often involves switching between a terminal and documentation
to find the right page, locate a command or manifest, or follow a related
concept. I wanted a practical way to handle these common lookups from the
terminal.

The project grew through practical requests and iteration. The goal was not
just to print pages, but to make common documentation tasks easy to discover:

- Search page titles and paths, or opt in to searching page contents.
- Narrow searches to a documentation area or subtree.
- Browse pages and follow links, headings, and sections.
- Find YAML and command examples with their nearby descriptions.
- See command-line options that are explicitly mentioned on a page, without
  implying that the list is complete or applies to every command.
- Reuse local caches to reduce repeat downloads.
- Download documentation for offline browsing, with failed pages reported
  so they can be retried.
- Use an interactive browser or ordinary command-line output.

The tool keeps upstream documentation pages visible as the source of the
information, so users can review the original guidance and context.

## Who it may help

This tool is intended for Kubernetes learners, operators, developers, and
others who regularly consult Kubernetes guidance while working in a terminal.
It aims to make everyday reference work more convenient and provide a
consistent way to find documentation across working environments.

It is a companion to the official documentation, not a replacement for it.
Documentation pages can change, examples may need adaptation, and users should
review commands and manifests before using them in their own environments.

## Independence and attribution

This project is independently created and maintained by
[@nyanhtetkyaw](https://github.com/nyanhtetkyaw). It is not an official
Kubernetes project and is not affiliated with, endorsed by, or sponsored by
the Kubernetes project or the Cloud Native Computing Foundation (CNCF).

Kubernetes names and documentation belong to their respective owners. This
project provides a way to navigate Kubernetes documentation; it does not claim
ownership of that documentation. The MIT license in this repository applies
to the project's original code, not to content retrieved from
kubernetes.io/docs.

## Contributing

Contributions, suggestions, bug reports, and documentation improvements are
welcome through the
[GitHub repository](https://github.com/nyanhtetkyaw/k8s-doc).
Useful contributions include reproducible bug reports, tests for extraction
and search behavior, accessibility improvements, and changes that make the
tool faster or easier to use.

Please keep the tool documentation-focused, preserve clear links to upstream
Kubernetes pages, and avoid presenting extracted examples or option references
as complete or universally applicable.

## LinkedIn post draft

I built **Kubernetes Documentation CLI (`k8s-doc`)** to make a frequent part
of Kubernetes work more convenient: finding and reviewing documentation
without leaving the terminal.

With this independent, documentation-only Python tool, you can search
Kubernetes documentation by title or path, optionally search within page
content, browse related pages and sections, and find documented command and
YAML examples. Local caching helps make repeat lookups quicker, and
documentation can be downloaded for offline browsing.

The goal is a straightforward reference tool: show documentation and its
source, without requiring extra Python packages. It does not run commands or
apply manifests; users stay in control of what they choose to use.

I developed it by iterating on practical terminal workflows, including clearer
example descriptions, easier navigation, content search, and reusable caching.
I hope it helps make everyday Kubernetes lookups more convenient and supports
a consistent way to find upstream documentation across working environments.

The project is independent and is not affiliated with or sponsored by the
Kubernetes project or CNCF. Contributions and feedback are welcome:
https://github.com/nyanhtetkyaw/k8s-doc

#Kubernetes #CloudNative #DevOps #OpenSource #Python #DeveloperTools
