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

## Retry a partial batch

Run the same command with `--once` to check one flat inbox. This works from a
source checkout after files have been made available locally.

```sh
python -B -m vg.core.vgr_watcher "$HOME/VGRArchive" --temp "$HOME/VGRInbox" --once
```

Inspect every JSON row. Exit code 1 means at least one family needs attention.
Other families can still be saved. Keep the files together, check the indicated
`retry_section` against the same export, then run the command again. Never
renumber pieces, combine different exports or delete the originals on a partial
result. Unchanged verified backups return `unchanged` on restart.

| Status and error code | Next check |
| --- | --- |
| `pending` / `replay_missing_start` | Find the original `.0.vgr`. The row names the lowest available numbered file. |
| `error` / `replay_gap` | Restore the first missing number inside the sequence. |
| `pending` / `replay_shorter` | The last verified backup from this source has more sections and already contains every incoming file with matching bytes. Check its next section. The existing backup and receipt stay in place. |
| `pending` / `replay_incomplete` | The last section contains a readable recording clock followed by a malformed record. Wait for the write to finish. If it persists, check that section against the original. |
| `pending` / `replay_overlap` | A rewrite left some sections unchanged, or two recorded rosters disagree. Wait for the copy to finish. Check the first retained section or the two numbers in the warning. |
| `pending` / `replay_source_mismatch` | The numbered bytes differ from the independent reference. Recheck the entire selection. A digest alone cannot identify which file is wrong. |

These rows have an empty snapshot path. The watcher leaves the inputs and
previous receipt untouched. A mixed set can stay stable across restarts.
Appending bytes to one section or changing a manifest alone does not indicate
a mixed export. The watcher checks the ends and the opening roster records
of the middle sections. A changed or unrecognized opening gets a full roster
check. Only conflicting readable rosters trigger a roster warning. Matching
actors, characters and teams cannot establish a common source. Player names
are excluded from the comparison.

## Confirm one numbered series

A successful or unchanged raw backup reports `source_check=review_required`
by default. Check the selection against an independent original. A reused
filename, an apparent session ID, matching rosters and continuous clocks can
all occur with a foreign middle section. A pause between complete records
can look like a stable prefix.

If you have an independently trusted `snapshot.json` for this recording,
use its `source_scope` in a dedicated one-recording inbox. Keep the trusted
receipt apart from the files under test. A receipt produced from that same
unverified selection cannot serve as an independent check.

```sh
pin=$(python -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["source_scope"])' ./trusted/snapshot.json)
python -B -m vg.core.vgr_watcher ./archive --temp ./inbox --once --expected-source-scope "$pin"
```

The option applies to every family in the selected folder. It requires
`sha256:` followed by 64 lowercase hex digits. A mismatch also blocks reuse
of an existing receipt. `source_check=ordered_bytes_match` covers section
numbers, lengths and bytes. Filenames and associated manifests are outside
that comparison. This check cannot authenticate the reference, identify an
official match or establish completion.

An exact reference can unlock a corrected input of the same section count
when an older mixed copy left a conflicting receipt. Old snapshots remain
intact. A shorter prefix of a verified longer copy stays on hold. For a
separately verified shorter export use its own empty input folder. Keep the
originals intact. If no independent reference exists, review any ambiguity
before including the recording in results.

## What is preserved

For each new snapshot the watcher copies and SHA-256 verifies the stable,
contiguous sections beginning with section 0 and any exact associated
manifest before publication. Previous snapshots survive
source deletion and identical-name overwrites. Incomplete or changing inputs
may be rejected/retried. Snapshot counts cannot establish completed match counts or ranked statistics. No
raw replay or identifying data is transmitted. Source names and paths occur
in local logs and receipts; keep those private too.

No poll-based watcher can recover data that is created and deleted entirely
between successful scans. A true mobile-first automatic export ultimately
requires a supported game integration or another genuinely authorized export
mechanism, which has not been established.
