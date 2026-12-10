# Architecture

DiskDiary is a single-process local web app. A Python HTTP server serves a
static UI and a small JSON API; all state lives in files under `db/`.

## Components

```
┌──────────────────────────── browser ────────────────────────────┐
│  ui/index.html + app.js + style.css                             │
│  stats · gauge · line chart · heatmap · browser · largest files │
└───────────────────────────────┬─────────────────────────────────┘
                                │  HTTP (127.0.0.1 only)
┌───────────────────────────────▼─────────────────────────────────┐
│  server/server.py                                               │
│  ThreadingHTTPServer                                            │
│   ├── static files from ui/                                     │
│   ├── /api/current   → statvfs("/") + today's delta              │
│   ├── /api/history   → db/disk_history.csv                       │
│   ├── /api/scan      → du -d 1 <path>   (cache 10 min)           │
│   └── /api/largest   → background find  (cache 6 h)              │
│                                                                 │
│  background threads                                             │
│   ├── snapshot loop: upsert today's row every hour               │
│   └── largest-file scan (one at a time)                          │
└───────────────────────────────┬─────────────────────────────────┘
                                │  file I/O
┌───────────────────────────────▼─────────────────────────────────┐
│  db/                                                            │
│   ├── disk_history.csv    date,total_bytes,used_bytes,free_bytes │
│   ├── scan_cache.json     folder listings (TTL 10 min)           │
│   └── largest_cache.json  biggest files     (TTL 6 h)            │
└─────────────────────────────────────────────────────────────────┘
```

## API

| Endpoint | Returns |
| --- | --- |
| `GET /api/current` | `{total, used, free, pct, today, delta, home}` |
| `GET /api/history` | `{rows: [{date, total_bytes, used_bytes, free_bytes}]}` |
| `GET /api/scan?path=/x` | `{type:"dir", total, entries:[{name, path, size, is_dir}], cached}` or `{type:"file", path, size}` |
| `GET /api/largest?limit=10&refresh=1` | `{status:"ready"|"scanning", root, generated_at, files:[{path, size}]}` |

Errors are returned as JSON `{error: "..."}` with a matching HTTP status
(404 not found, 504 scan timeout, 500 unexpected).

## Storage format

`db/disk_history.csv` is the database:

```csv
date,total_bytes,used_bytes,free_bytes
2026-12-10,245107195904,143795015680,101312180224
```

One row per calendar day, upserted (not appended) whenever a snapshot runs,
so the latest numbers for the day win. The file is rewritten atomically via a
temporary file + `os.replace`.

## Design decisions

- **Python standard library only.** Nothing to install, nothing to update, no
  supply chain. Works offline on any Mac with Python 3.
- **CSV as the database.** Human-readable, greppable, trivially backed up, and
  tiny at one row per day. No database server to run or keep alive.
- **Lazy measurement.** Sizing a folder recursively is the expensive part, so
  it only happens on click, one level deep, with a TTL cache. Nothing scans in
  the background except the largest-files job.
- **Background largest-file scan.** A full walk can take a minute, so the API
  returns immediately with `status:"scanning"` (plus the previous cached list
  if there is one) and the UI polls every 2 seconds.
- **User-level scope for largest files.** The scan starts at the home folder
  and prunes Docker's VM disk image, because VM images are sparse containers,
  not user files. Results are ranked by allocated blocks (`st_blocks * 512`)
  and deduplicated by inode, so the list reflects real space used.
- **Localhost only.** The server binds `127.0.0.1`; there is no
  authentication because nothing is reachable from the network.
- **No framework.** The UI is ~450 lines of vanilla JS with an SVG chart, so
  there is no build step and no node_modules.

## Failure modes

- Protected folders: `du`/`find` print errors to stderr which are ignored;
  entries are simply missing or smaller. Full Disk Access fixes this.
- Scan timeout: folder scans give up after 120 s (HTTP 504); the largest-file
  walk after 15 min.
- Deleted paths: cached entries can be stale for up to their TTL.
- First run: no history, so the chart shows "no snapshots yet" until the
  second day.
