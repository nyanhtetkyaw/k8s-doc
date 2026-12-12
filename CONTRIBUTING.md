# Contributing

Bug reports, documentation improvements, and code contributions are welcome.

## Setup and tests

Keep `k8s-doc.py` and `k8s_doc_config.py` together. The project uses Python's
standard library; the test suite requires Python 3.9 or later.

```bash
python3 k8s-doc.py --help
python3 -m unittest discover -s tests -p test_k8s_doc.py
```

Interactive browsing requires a terminal with Python's `curses` support.

## Making changes

- For bugs, describe the command, expected and actual behavior, and steps to
  reproduce it. Remove personal information from any output you share.
- Keep changes focused and add tests for behavior that changes.
- Update the relevant documentation. The built-in guide in `k8s-doc.py` and
  `guide.txt` must match; the test suite checks this.
- Run the tests before submitting a pull request and describe what you changed
  and how you tested it.

The tool displays documentation and examples; it does not execute example
commands or apply manifests. Preserve links to the original documentation.
