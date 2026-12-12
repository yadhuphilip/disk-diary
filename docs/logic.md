# Logic

This explains the actual computations behind each feature.

## 1. Disk numbers (`snapshot.read_disk`)

```python
st = os.statvfs("/")
total = st.f_blocks  * st.f_frsize
free  = st.f_bavail  * st.f_frsize
used  = (st.f_blocks - st.f_bfree) * st.f_frsize
```

- `used` matches `df`'s "Used" column (blocks minus free blocks).
- `free` uses `f_bavail` (space available to a normal user).
- **APFS caveat:** on macOS several volumes share one container, so
  `used + free` does not equal `total`. That is expected and matches Finder/df.
- Percentage = `used / total * 100`, shown on the gauge.

## 2. Daily history (`snapshot.take_snapshot`)

- Read all rows from `db/disk_history.csv`.
- If today's date already exists, replace that row; otherwise append one.
- Sort by date and rewrite the file atomically (`tmp` + `os.replace`).
- The server calls this at startup and every hour. Rewriting is harmless: the
  row for the day is upserted and the file stays a few KB.

`delta` (the "Today" card) = current `used` minus the `used` value of the most
recent previous day's row. Positive = space was consumed, negative = freed.

## 3. Folder browser (`server.scan_path`)

1. If the path is a file: return `os.path.getsize(path)`.
2. If it is a directory: check `db/scan_cache.json` for an entry younger than
   10 minutes; if fresh, return it.
3. Otherwise run `du -k -d 1 <path>`:
   - Each output line is `size_kb<TAB>path`.
   - The line whose path equals the root is the folder total.
   - Every other line is an immediate child directory; `os.path.relpath`
     confirms depth is exactly one.
   - BSD `du` does not print files (and rejects `-a` together with `-d`), so
     the files directly inside the folder are added from `os.scandir`, using
     their allocated size (`st_blocks * 512`).
4. Stat each child to mark it `is_dir`, sort by size descending, cache, return.

A global lock ensures only one `du` runs at a time, so rapid clicking cannot
spike CPU. `du` errors on protected folders are ignored (stderr dropped).

## 4. Largest files (`server.find_largest`)

```sh
find ~ -xdev \
  \( -path ~/Library/Containers/com.docker.docker -prune \) -o \
  -type f -size +20M -print0
```

- Scans the **home folder**, not the whole disk, so system internals and other
  volumes don't pollute the list. `-xdev` still skips other mounts.
- Docker Desktop's VM disk image is pruned: it is a sparse container holding
  all Docker data, not a user file, and it otherwise dominates the list.
- Only files over 20 MB are candidates, so the walk only stats files.
- Each candidate is `os.stat`ed and ranked by **allocated size**
  (`st_blocks * 512`), not logical size (hard links are counted once and
  sparse files report what they really occupy). Duplicates are dropped by
  `(st_dev, st_ino)`, since macOS can expose one file under two paths.
- The top 50 are stored in `db/largest_cache.json` with a version, root, and
  timestamp. Changing the root or the scan rules bumps `LARGEST_VERSION`, which
  invalidates old caches.

The endpoint returns cached results if they are under 6 hours old. Otherwise
it starts one background scan and answers `status:"scanning"` immediately.
The UI polls every 2 s until the cache is refreshed. `refresh=1` forces a new
scan. A scan never runs twice concurrently.

Cached paths are checked with `os.path.exists` on every request (cheap: at
most 50 stats). Entries deleted since the scan are dropped from the response
and invalidate the cache, so a deleted file disappears immediately and a
rescan starts in the background. The UI reloads the tab every time it is
opened, and static files are served with `Cache-Control: no-cache`, so an
updated `app.js` is never hidden by the browser cache.

## 5. UI rendering (`ui/app.js`)

- **Line chart:** maps history rows to an SVG path. Y range is padded 12%
  beyond min/max so the line is not glued to the edges; X is evenly spaced by
  index. The area under the line uses a gradient. The tooltip picks the point
  nearest the cursor's X position.
- **Heatmap:** builds a 12-week grid aligned to Sundays (`grid-auto-flow:
  column`, 7 rows). Each day's used value is normalised between the min and
  max of the whole history and mapped to levels 1–5 for colour intensity.
  Missing days are transparent with a "no snapshot" tooltip.
- **Browser:** keeps `path`, `entries`, and sort state; folders navigate on
  click, files show a detail bar. Breadcrumbs are clickable.
- **Largest files:** fetched lazily the first time the tab opens; the limit
  selector (5/10) re-requests with a different `limit`; clicking a row opens
  its parent folder in the Browser tab.
- **Theme:** `data-theme` on `<html>`; defaults to the system preference and
  persists in `localStorage`. All colours are CSS variables.

## 6. Polling

| What | Interval |
| --- | --- |
| capacity + stats | 30 s |
| history/chart | 5 min |
| largest-files while scanning | 2 s |
| snapshot write | 1 h (upserts the day) |

Nothing polls when the relevant tab is not in use except the two global
timers above, which are cheap local requests.
