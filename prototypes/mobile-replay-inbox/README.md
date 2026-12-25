# VGR local inbox (no-debug import prototype)

This standalone browser tool imports replay fragments the user **already has permission to select**, and preserves exact bytes locally. It never accesses private app data, discovers files, changes device settings, uploads data, or contacts a service.

## Use

1. Obtain raw VGR files (for example, a previously exported replay) in a user-accessible folder. For an existing ZIP, extract it into such a folder with a normal file manager.
2. Open `mobile-replay-inbox.html` in a modern secure browser context. On desktop, opening the file directly may work; alternatively serve this directory on localhost with `python -m http.server 8765 --bind 127.0.0.1`. A phone-hosted deployment must use an authorized HTTPS origin; no deployment or installation is included.
3. Select **all** available numbered VGR fragments plus their exact associated manifest, if present. Click import. The original files are not modified.
4. Inspect the queue: numbering is checked, not actual match completeness. A missing manifest or gap is disclosed; available bytes can be preserved even when the match is incomplete. A structurally contiguous series can still be missing its ending.
5. Reopen the same browser origin/profile to use the queue. Export a standard ZIP with the original names and exact bytes. Re-importing an identical filename/content inventory deduplicates; a changed snapshot is separate. No merging of independent selections is attempted.

Limits: 1000 files and 256 MiB per selection; safe ASCII basenames and numbered fragments with indices 0–999999; exact matching replayManifest basename or either canonical UUID in a pair. Conflicting names, zero-byte inputs, ambiguous/unrelated manifests rejected. Files are copied into memory before a single IndexedDB transaction. Browser storage can be cleared/evicted, even if persistence is requested; always export ZIP for a durable backup. Source mutation during selection is not independently detected if byte size remains unchanged; select already-exported stable files. Data remains within the current browser origin/profile, which should not be shared with unrelated apps.

No network requests from this prototype (restrictive CSP). Capture/import requires a user selection, never background polling of private storage. This is not a deployed PWA, native share-target app, Android system file-access capability, or official game export integration.

## Why automatic stock-client acquisition is blocked

- Android 11+ [scoped storage](https://developer.android.com/about/versions/11/privacy/storage), [all-files access](https://developer.android.com/training/data-storage/manage-all-files), and [SAF](https://developer.android.com/training/data-storage/shared/documents-files) prohibit ordinary third-party apps selecting or directly reading another app's app-specific external data directory. Stock VGRs reside under Android/data/com.superevilmegacorp.game/cache.
- [FileProvider](https://developer.android.com/reference/androidx/core/content/FileProvider) requires an explicit grant from the source app; the presence of a provider is not permission. The game publisher could implement an in-game raw replay export (numbered fragments and manifest ZIP) using a permitted shared location or explicit share intent. No such current stock-client raw export has been confirmed.
- The [original replay/record announcement](https://tl.vainglorygame.com/vainglorylive/update-1-24-flicker-notes-replay-record-stream/) describes replay viewing and video highlights, not raw VGR export.
- [VGNA](https://vgna.net/) is a community-run custom game client, not an official SEMC client. Its [changelog](https://client.vgna.net/changelog/) describes uploading its recorded replays after matches. No documented public raw-replay export API for external collectors has been confirmed. An opt-in export/integration would require documented support and provider approval, not hidden endpoints or client modifications.
- USB or wireless debugging does not meet the no-debug requirement. Root, sandbox bypass, client modification, and private endpoints are not part of this prototype.

## Tests

`node test_mobile_inbox.mjs` (Node 24 verified; synthetic fixture data only) validates snapshot construction, hash, filename/family matching, gaps, mutation identity, malformed input, and ZIP emission. The test creates a synthetic ZIP beside itself; remove it after inspecting with Python zipfile.

Node 24 core synthetic checks (14) passed; independent Python ZIP CRC and all 3 original file contents were verified.

`python test_mobile_inbox.py` requires Playwright and Chromium. An independent cloud run using Chromium 158.0.8127.0 produced **11/11 PASS**: local HTML launch at 390 CSS px, contiguous family and exact manifest, IndexedDB reload persistence, duplicate selection, incomplete snapshot labelling, same-name content change, invalid input rejection, duplicate-name conflict rejection, byte-exact ZIP and CRC, 320 CSS px no horizontal overflow, and zero page errors/external HTTP requests. The suite uses synthetic files only.

The regular Playwright CDN download was blocked with HTTP 403. The independent run used pinned `@sparticuz/chromium@158.0.1` from npm (downloaded with `npm pack --ignore-scripts`, unpacked Chromium and SwiftShader into a temporary directory), then `CHROMIUM_EXECUTABLE=/path/to/chromium python test_mobile_inbox.py`. An existing Chromium or standard Playwright-installed runtime also works in principle; only the pinned cloud run above was observed.

Physical Android, Android file-provider behavior, mobile browser storage policies, and stock-game raw export remain **unverified**. A desktop browser at phone-sized viewport is not device acceptance. No real replay data or external upload was tested.
