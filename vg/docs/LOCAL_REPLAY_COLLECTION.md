# Local replay collection (desktop and mobile export inbox)

This collector backs up **already accessible** files only. It does not change
game files, launch a client, send files to a server, or prove match completion.
The game's documented cache retains only the latest replay; export immediately
after results, before leaving replay or starting the next match.

## Windows PC client (automatic once started)

From a repository checkout with Python 3.12+, run in PowerShell:

```powershell
python -B -m vg.core.vgr_watcher "$HOME\VGRArchive" --temp "$env:TEMP" --interval 1
```

The actual Windows path is the process's TEMP folder; check it before running.
Stop with Ctrl+C. Keep the archive disjoint from the source, local and private.
The watcher examines only direct numbered VGR families; it does not crawl
unrelated TEMP subfolders. `--once` is useful for a manual import or one-time
check. A one-second interval is a delay *after* each completed hash/copy scan,
not a guarantee of capture latency. Keep a short interval on a dedicated inbox.

## Android: export first, then automate preservation

Android 11 and later restrict accessing other apps' dedicated external storage,
including the documented game cache
`/Android/data/com.superevilmegacorp.game/cache`. Ordinary permissions,
the Storage Access Framework folder picker, and all-files access cannot grant
this directory access. Do not build a collector that promises direct mobile
cache access or relies on privileged workarounds.

1. If the game or a supported export mechanism exposes a replay, use it before
   leaving the result/replay screen. Place all numbered pieces and any matching
   replay manifest together in a dedicated shared export folder, e.g.
   `Download/VGRInbox`. If no supported exporter is available, this step
   remains blocked. A file picker cannot reach the game-private cache.
2. Transfer the exported folder's files to a dedicated local desktop folder
   using your own USB/file transfer, or another user-approved local method.
   Keep original filenames; avoid cloud synchronization.
3. Run the same watcher against that desktop inbox. Example on macOS/Linux:

   ```sh
   mkdir -p "$HOME/VGRInbox"
   python -B -m vg.core.vgr_watcher "$HOME/VGRArchive" --temp "$HOME/VGRInbox" --interval 1
   ```

   On Windows substitute the desktop inbox path for `$env:TEMP` above.

Both USB and wireless ADB are **developer** test routes only. ADB requires an
explicitly authorized device and host; no pairing keys or debugging setting
changes are done by this tool. A normal-access test on a user-owned phone should
first check an already authorized connection and whether the stock game offers
a supported export. Stop on a permission denial. Real-device access and actual
replay export are unverified. This prototype is not a direct Android collector.

Official Android documentation:
- https://developer.android.com/about/versions/11/privacy/storage
- https://developer.android.com/training/data-storage/manage-all-files
- https://developer.android.com/training/data-storage/shared/documents-files
- https://developer.android.com/tools/adb

## What is preserved

Every stable contiguous family beginning with section 0 and its exact associated
manifest, when available, is copied and SHA-256 verified before publication.
A changed/extended family becomes a new snapshot; previous snapshots survive
source deletion and identical-name overwrites. Incomplete or changing inputs
may be rejected/retried. A stable prefix is not necessarily a completed match:
do not treat snapshot count as matches or use it for ranked statistics. No
raw replay or identifying data is transmitted. Source names and paths occur
in local logs and receipts; keep those private too.

No poll-based watcher can recover data that is created and deleted entirely
between successful scans. A true mobile-first automatic export ultimately
requires a supported game integration or another genuinely authorized export
mechanism, which has not been established.
