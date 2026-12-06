# About Kubernetes Documentation CLI

**Project:** Kubernetes Documentation CLI (`k8s-doc`)  
**Author:** [@nyanhtetkyaw](https://github.com/nyanhtetkyaw)  
**Repository:** [Kubernetes-Documentation-CLI](https://github.com/nyanhtetkyaw/Kubernetes-Documentation-CLI/)  
**License:** MIT for this project's original source code; see [LICENSE](./LICENSE).

## What this tool is

`k8s-doc` is an independent, terminal-based browser and reference tool for the
official Kubernetes documentation. It helps people find and read documentation
without having to leave their terminal for every lookup.

The tool is documentation-only. It does not manage clusters, run commands,
apply manifests, or generate AI answers. Commands and YAML are shown as
references for people to review and use in their own environments.

## Why I built it

Kubernetes work involves frequent context switching between a terminal and
documentation: finding the right page, locating a command or manifest, and
following related concepts. I wanted a quick, consistent way to do that from
the terminal.

The project grew through practical requests and iteration. The goal was not
just to print pages, but to make common documentation tasks easy to discover:

- Search page titles and paths, or opt in to searching page contents.
- Narrow searches to a documentation area or subtree.
- Browse pages and follow links, headings, and sections.
- Find YAML and command examples with their nearby descriptions.
- See command-line options that are explicitly mentioned on a page, without
  implying that the list is complete or applies to every command.
- Reuse local caches to reduce repeat downloads.
- Use an interactive browser or ordinary command-line output.

I chose to keep this version without AI. A focused documentation tool is easier
to understand, does not depend on a model or AI service, and keeps the source
of the information visible: the Kubernetes documentation page itself.

## Who it may help

This tool is intended for Kubernetes learners, operators, developers, and
anyone who regularly looks up Kubernetes guidance while working in a terminal.
It aims to make everyday reference work more convenient and help people follow
a familiar lookup workflow across machines and teams.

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
[GitHub repository](https://github.com/nyanhtetkyaw/Kubernetes-Documentation-CLI/).
Useful contributions include reproducible bug reports, tests for extraction
and search behavior, accessibility improvements, and changes that make the
tool faster or easier to use.

Please keep the tool documentation-focused, preserve clear links to upstream
Kubernetes pages, and avoid presenting extracted examples or option references
as complete or universally applicable.

## LinkedIn post draft

I built **Kubernetes Documentation CLI (`k8s-doc`)** to make a common part of
Kubernetes work a little easier: finding the right documentation while staying
in the terminal.

With this independent, documentation-only Python tool, you can search
Kubernetes documentation by title or path, optionally search within page
content, browse related pages and sections, and find documented command and
YAML examples. Local caching helps make repeat lookups quicker.

I kept this version deliberately **without AI**. The goal is a straightforward
reference tool: show the documentation and its source, without requiring an AI
service, model, or extra Python packages. It does not run commands or apply
manifests; users stay in control of what they choose to use.

I built it by iterating on practical terminal workflows: clearer command
descriptions, easier navigation, content search, and reusable caching. I hope
it can make everyday Kubernetes lookups more convenient and encourage a more
consistent way to find trusted documentation across working environments.

The project is independent and is not affiliated with or sponsored by the
Kubernetes project or CNCF. Contributions and feedback are welcome:
https://github.com/nyanhtetkyaw/Kubernetes-Documentation-CLI/

#Kubernetes #CloudNative #DevOps #OpenSource #Python #DeveloperTools
