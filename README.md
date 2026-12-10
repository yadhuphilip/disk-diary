# DiskDiary

A lightweight, local dashboard for your Mac's disk usage: daily history in a
CSV file, a chart and heatmap, a click-through file browser, and a list of the
biggest files on disk.

No dependencies, no build step, no internet. Python 3 standard library plus
plain HTML/JS/CSS. Everything runs on your machine and the server only listens
on `127.0.0.1`.

## Table of Contents

- [Quick start](#quick-start)
- [What it shows](#what-it-shows)
- [How it works](#how-it-works)
- [Project structure](#project-structure)
- [Permissions](#permissions)
- [Releases](#releases)
- [PR title suggestions](#pr-title-suggestions)
- [Contributing](#contributing)
- [Development and tests](#development-and-tests)
- [License](#license)

## Quick start

```sh
cd ~/AI-Workspace/disk-diary
python3 server/server.py
```

Open <http://127.0.0.1:8765> in your browser. Press `Ctrl+C` to stop.

Optional flags:

```sh
python3 server/server.py --port 9000   # different port
python3 server/snapshot.py            # take a snapshot without the server
```

## What it shows

- **Total / Used / Free** for the local disk, plus today's delta
- **Capacity gauge** that shifts colour as the disk fills up
- **Daily used-space line chart** and a 12-week **heatmap**
- **Browser tab** – click through folders, sizes measured on demand
- **Largest files tab** – the biggest files in your home folder with full
  paths, ranked by real space used (Docker's VM disk image is excluded)

## How it works

1. Once a day (checked hourly) the server reads the filesystem stats and
   writes one row to `db/disk_history.csv`. The CSV *is* the database: about
   100 bytes per day, roughly 36 KB per year.
2. The UI reads that history and draws the chart and heatmap. It polls the
   current capacity every 30 seconds.
3. Folder sizes are only measured when you click a folder (`du`, one level
   deep) and the result is cached for 10 minutes.
4. The largest-files list comes from one background walk of your home folder
   (`~/Library/Containers/com.docker.docker` is skipped) and is cached for
   6 hours. Sizes are allocated blocks, so sparse files can't fake a huge
   size, and duplicates (same inode) are dropped. The UI polls while the scan
   runs, so nothing blocks.
5. All state lives in small local files under `db/`. Nothing leaves your Mac.

History starts on the first day you run it. There is no backfill.

## Project structure

```
disk-diary/
├── server/
│   ├── server.py       # local HTTP server + JSON API
│   └── snapshot.py     # daily disk snapshot -> CSV
├── ui/
│   ├── index.html
│   ├── app.js
│   └── style.css
├── tests/
│   ├── test_server.py
│   └── test_snapshot.py
├── .github/workflows/release.yml
├── db/                 # created at runtime, git-ignored
│   ├── disk_history.csv
│   ├── scan_cache.json
│   └── largest_cache.json
├── docs/
│   ├── architecture.md
│   └── logic.md
├── LICENSE
└── README.md
```

## Permissions

macOS protects some folders (`/System`, `~/Library`, Desktop, Documents,
Downloads, ...). Without **Full Disk Access** those are skipped or reported
smaller than they are. To grant it: System Settings → Privacy & Security →
Full Disk Access → add your terminal app, then restart it. Capacity numbers
work either way.

## Releases

Every push to `main` runs the unit tests in `.github/workflows/release.yml`.
When the merged PR title (or direct-push commit subject) contains one of these
keywords, a new `vX.Y.Z` tag is created after the tests pass:

| Keyword | Version change | Example |
|---------|----------------|---------|
| `major` | first number   | `v1.2.3` → `v2.0.0` |
| `minor` | second number  | `v1.2.3` → `v1.3.0` |
| `patch` | third number   | `v1.2.3` → `v1.2.4` |

If several keywords appear, `major` wins over `minor`, and `minor` over
`patch`. With no keyword, the tests still run but no tag is created. Tags are
the source of truth; there is no version file. The workflow uses the
short-lived `GITHUB_TOKEN` and only pushes the tag, so it does not need write
access to protected branches.

The workflow is split into three visible job blocks:

| Job block | Purpose |
|-----------|---------|
| **Validate** | Runs `python -m unittest` (read-only). |
| **Generate release notes** | Resolves the bump and groups commits since the previous tag. |
| **Create annotated tag** | Runs only if the previous jobs succeed and a tag is needed. |

The annotated tag message contains the notes, for example:

```text
Release v1.2.0 (minor)

Merged PR: feat: minor add largest-files filter

### Features
- add largest-files filter (`a1b2c3d`)

### Fixes
- browser now lists files (`d4e5f6a`)
```

Commits are grouped by their conventional prefix: **Breaking changes**
(`!:` / `BREAKING CHANGE`), **Features** (`feat:`), **Fixes** (`fix:`),
**Documentation** (`docs:`), **Maintenance** (`chore:`, `ci:`, `test:`,
`refactor:`, `perf:`, `build:`, `style:`, `revert:`), and **Other** for anything
else. Squash-merged PRs give the cleanest notes because each merge becomes one
commit. The message can be read with `git tag -l --format='%(contents)' <tag>`.

## PR title suggestions

Put the release keyword in the **PR title** when opening a PR into `main`.
The title is what the release workflow reads after the merge (direct pushes use
the commit subject instead).

| Change type | Suggested PR title | Result from `v1.0.1` |
|-------------|--------------------|----------------------|
| Breaking change | `feat: major replace scan API` | `v2.0.0` |
| New feature | `feat: minor add per-folder history` | `v1.1.0` |
| Fix / docs / chore | `fix: patch browser file listing` | `v1.0.2` |
| No release needed | `docs: update setup steps` | tests only, no tag |

Rules:

- Keywords are matched as whole words and are case-insensitive.
- If several appear, precedence is `major` > `minor` > `patch`.
- Keep the keyword in the title, not only in the description.
- Check the current version with `git tag --sort=-v:refname | head -1`.
- The workflow only pushes a tag; it never commits to `main`.

## Contributing

1. Branch from `main`:

   ```sh
   git checkout main
   git pull --ff-only
   git checkout -b feat/my-change
   ```

2. Make your change and run the tests:

   ```sh
   python3 -m unittest discover -s tests -v
   ```

3. Commit and push:

   ```sh
   git add -A
   git commit -m "feat: minor describe your change"
   git push -u origin feat/my-change
   ```

4. Open a PR into `main`. Include `major`, `minor`, or `patch` in the title so
   the release workflow tags the merge (see [PR title suggestions](#pr-title-suggestions)).

Guidelines:

- Keep PRs focused: one change per PR.
- Keep it dependency-free: Python standard library and vanilla JS only.
- Keep it light: no continuous scanning or watchers. Expensive work should be
  on demand, cached, or run in a background thread.
- Do not commit `db/`, `__pycache__/`, or `.venv/`; they are already ignored.
- Update `docs/` when you change behaviour, and test both light and dark UI.

Ideas that fit well: configurable snapshot time, export/import of history,
excluding more folders from the largest-files scan, or a per-folder history
view.

## Development and tests

The release workflow runs on every push to `main` and before creating a tag.
There are no dependencies to install; the tests use the standard library:

```sh
python3 -m unittest discover -s tests -v
```

They cover the CSV upsert logic, malformed history rows, folder scanning
(files, directories, missing paths), and the largest-files cache.

## License

MIT - see [LICENSE](LICENSE).
