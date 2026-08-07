# md-tree-gen

`md-tree-gen` generates a UTF-8 Markdown directory tree using names and
box-drawing connectors.

## Install and use

Install the package first:

```text
python -m pip install .
```

Then use either installed entry point:

```text
md-tree-gen SOURCE_DIRECTORY [--output OUTPUT_PATH] [--depth N]
python -m md_tree_gen SOURCE_DIRECTORY [--output OUTPUT_PATH] [--depth N]
```

For example:

```text
md-tree-gen ./my-project
md-tree-gen ./my-project --output ./docs/tree.md --depth 2
```

If `--output` is omitted, the destination is `tree.md` in the invocation
current working directory (not necessarily the source directory). A custom
`--output` writes to that exact path; its parent directory must already exist.
A successful command writes no stdout or stderr.

## Generated tree behavior

- The source directory itself is the root line. Traversal is unlimited by
  default. `--depth` is root-counted: `--depth 0` renders only the root,
  `--depth 1` includes its direct entries, and so on.
- Entries are deterministic: real directories come first, then non-directory
  leaves; each group is ordered case-insensitively, with the original name used
  to break case-insensitive ties.
- Output contains names only—no sizes or other metadata.
- Hidden directories and directories named `.git`, `__pycache__`,
  `node_modules`, or `venv` are omitted with their contents. Hidden regular
  files are still rendered.
- Symlink-like descendants (including Windows reparse points) are rendered as
  leaves and are never traversed. Link-like entries with an ignored directory
  name are omitted.
- When an output or its live same-parent staging file is encountered within the
  source tree, only those exact path entries are omitted. Similar-looking names
  such as `tree.md.bak` remain visible.

Writing is atomic: output is first staged in the destination parent, flushed,
and then atomically replaces the destination. If traversal or publication
fails before replacement, the temporary stage is cleaned up and an existing
destination is preserved. Operational problems (such as an invalid/unreadable
source or an unwritable destination) produce one concise `md-tree-gen:` error
on stderr and a non-zero exit status; no partial output is published.

## Checkout use and development

A bare source checkout does **not** support `python -m md_tree_gen`, because
the package lives under `src/`. After installation, use the installed module
command shown above. For developer-only checkout execution, explicitly include
`<checkout>/src` in `PYTHONPATH`, combining it with any existing entries using
the platform path separator (`os.pathsep`; `:` on typical Unix systems and `;`
on Windows):

```text
PYTHONPATH="<checkout>/src${PYTHONPATH:+:${PYTHONPATH}}" python -m md_tree_gen SOURCE_DIRECTORY
```

Use the equivalent separator-aware environment setup on non-Unix shells.

Run the development test suite from the repository root through an installed
virtual-environment interpreter:

```text
<venv-python> -m pip install -e .
<venv-python> -m unittest discover -s tests -v
```
