# rekordboxtools

Tools around rekordbox, in one [uv](https://docs.astral.sh/uv/) workspace.

| Tool | What it does | Run |
| --- | --- | --- |
| [rbcopy](tools/rbcopy/README.md) | Copies stars, tags and cues from streamed tracks to their MP3s | `uv run rbcopy` |
| [rbtagger](tools/rbtagger/README.md) | Stars and My Tags for the song playing in BetterSoundCloud | `uv run rbtagger` |
| [lightshow](tools/lightshow/README.md) | Rekordbox-synced light show for a second monitor | `uv run lightshow` |
| [scdownloader](tools/scdownloader/README.md) | Free-download links for a SoundCloud playlist, MP3s for the rest | `uv run scdownloader` |

    uv sync        # once: installs every tool into .venv
    uv run pytest  # all tests

## Adding a tool

Make `tools/<name>/` with a `pyproject.toml` (copy an existing one), then add `<name>` to the root
`pyproject.toml` under `dependencies` and `[tool.uv.sources]`.

## Rbtagger

Main goal: easily discover, star and tag tracks in rekordbox while listening to them in BetterSoundCloud.

> Especially useful for larger sets of tracks, where you want to quickly mark and tag them. The preview in Rekordbox is clunky and slow, and hard to use quickly for higher volumes.

![rbtagger](tools/rbtagger/docs/example.png)

## License

MIT License. See [LICENSE](LICENSE) for details.
