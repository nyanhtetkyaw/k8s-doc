# K8S-Doc Keybindings

The main interactive browser supports configurable navigation keys. Keep
`k8s_doc_config.py` alongside `k8s-doc.py`, or install both as described in
the [README](README.md).

## Common shortcuts

Use the arrow keys or `j` for up and `k` for down. These directions apply in
every mode, including when custom bindings are configured; they are the
reverse of traditional Vim.

| Key | Action |
|-----|--------|
| Enter | Open the selected item |
| Page Up / Page Down | Navigate a page at a time where supported |
| `g` / `G` | Jump to beginning / end when reading a page, section, or keyword-example results |
| `?` / `h` | Help in the main browser |
| `o` | Actions menu in the main browser |
| `l` | Links when reading a page |
| `/` | Search or filter the current view |
| `q` / Escape | Go back or quit, depending on the view |
| `m` / Home | Return to the main list |
| `Q` | Quit the interactive browser |

Other shortcuts depend on the current screen; press `?` for its help.

## Modes

Edit `~/.k8s-doc/config.ini` and restart the tool:

```ini
[keybindings]
mode = emacs
```

| Mode | Additional main-browser navigation |
|------|------------------------------------|
| `normal` | No additional keys; this is the default. |
| `vim` | `b` / `f` move a page up / down where supported. |
| `vim_righthand` | `l` moves down in lists; `i` moves a page up where supported. On a page, `l` opens links. `o` opens the actions menu. |
| `emacs` | Ctrl+p / Ctrl+n move up / down; Space moves a page down where supported. |

Mode-specific keys apply to the main browser, including its lists and page
reader. The keyword-example results viewer has its own shortcuts; press `?`
there to see them. Direct views opened in `less` use `less` keybindings, with
`j` / `k` adjusted if `lesskey` is available.

## Custom navigation keys

Custom bindings apply to the main browser. For example:

```ini
[keybindings]
mode = normal

[keybindings_custom]
w = up
t = down
```

Supported navigation actions are `up`, `down`, `page_up`, and `page_down`
where the current screen supports them. `move_up` and `move_down` are aliases
for `up` and `down`. Existing screen-specific shortcuts can take priority, so
choose keys that are not already used on the screens you visit. `j` and `k`
always remain up and down.

If a mode does not take effect, check the spelling, ensure the configuration
module is installed, and restart the tool.
