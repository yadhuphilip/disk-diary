#!/usr/bin/env python3
"""Take a disk snapshot of / and upsert it into db/disk_history.csv.

One row per day, so the file stays tiny (~100 bytes/day, ~36 KB/year).
Run directly (`python3 snapshot.py`) or let server.py call it hourly.
"""
import csv
import os
from datetime import date

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(BASE, "db")
HISTORY = os.path.join(DATA, "disk_history.csv")
FIELDS = ["date", "total_bytes", "used_bytes", "free_bytes"]


def read_disk(path="/"):
    """Return (total, used, free) in bytes for the filesystem at `path`."""
    st = os.statvfs(path)
    total = st.f_blocks * st.f_frsize
    free = st.f_bavail * st.f_frsize
    used = (st.f_blocks - st.f_bfree) * st.f_frsize
    return total, used, free


def read_history():
    """Read the CSV database as a list of rows with integer byte counts."""
    if not os.path.exists(HISTORY):
        return []
    rows = []
    with open(HISTORY, newline="") as f:
        for r in csv.DictReader(f):
            try:
                rows.append({
                    "date": r["date"],
                    "total_bytes": int(r["total_bytes"]),
                    "used_bytes": int(r["used_bytes"]),
                    "free_bytes": int(r["free_bytes"]),
                })
            except (KeyError, ValueError):
                continue
    return rows


def take_snapshot():
    """Upsert today's row with the current numbers. Returns the row."""
    os.makedirs(DATA, exist_ok=True)
    rows = read_history()
    today = date.today().isoformat()
    total, used, free = read_disk()
    row = {"date": today, "total_bytes": total, "used_bytes": used, "free_bytes": free}
    for i, r in enumerate(rows):
        if r["date"] == today:
            rows[i] = row
            break
    else:
        rows.append(row)
    rows.sort(key=lambda r: r["date"])
    tmp = HISTORY + ".tmp"
    with open(tmp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, HISTORY)
    return row


if __name__ == "__main__":
    row = take_snapshot()
    gb = 1024 ** 3
    print(f"{row['date']}: used {row['used_bytes'] / gb:.1f} GB "
          f"of {row['total_bytes'] / gb:.1f} GB "
          f"({row['free_bytes'] / gb:.1f} GB free) -> {HISTORY}")
