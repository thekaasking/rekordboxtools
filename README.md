# rekordboxtools

Tools around rekordbox, in one [uv](https://docs.astral.sh/uv/) workspace.

| Tool | What it does | Run |
|---|---|---|
| [rbtagger](tools/rbtagger/README.md) | Stars and My Tags for the song playing in BetterSoundCloud | `uv run rbtagger` |
| [lightshow](tools/lightshow/README.md) | Rekordbox-synced light show for a second monitor | `uv run lightshow` |

    uv sync        # once: installs every tool into .venv
    uv run pytest  # all tests

## Adding a tool

Make `tools/<name>/` with a `pyproject.toml` (copy an existing one), then add `<name>` to the root
`pyproject.toml` under `dependencies` and `[tool.uv.sources]`.
