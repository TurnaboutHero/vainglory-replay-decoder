# Mobile replay provider export handoff (independent prototype)

## What new evidence says (checked 2026-12-25 KST)

- The [VGNA project's changelog](https://client.vgna.net/changelog/) documents v1.02 (2026-07-28) iOS replay Save/Share/Open Saved, v1.05 (2026-08-03) one-file saved replays on both iOS and Android, and Android capturing replay/scoreboard before match teardown. In v1.09 Android saved replays are documented; v1.22 moved replay browsing to Spectate.
- v1.23 (2026-12-22) documents automatic post-match transfer to VGNA itself, retry after relaunch and approximately seven-day replay retention (possibly longer for bug reports). Latest v1.24 is dated December 24. [VGNA](https://vgna.net/) explicitly identifies itself as community-run, unaffiliated with SEMC. The older v1.02 described account upload modes; this does **not** prove a local-only setting is still available or exempts v1.23 uploads. Its current Android external raw-file share UI, raw format, local-only mode and third-party export/API are not documented sufficiently to establish compatibility.
- Android [app-specific storage](https://developer.android.com/training/data-storage/app-specific), [SAF](https://developer.android.com/training/data-storage/shared/documents-files) and [all-files access](https://developer.android.com/training/data-storage/manage-all-files) prohibit ordinary third-party direct access to another app's Android/data. Samsung's [My Files documentation](https://www.samsung.com/us/support/answer/ANS10002531/) and [Android USB transfer](https://support.google.com/android/answer/9064445/transfer-files-between-your-computer-and-android-device) describe normal MTP transfers, not a supported per-app-cache exception; MTP also requires a cable/host. No platform-supported automatic stock-cache retrieval without debugging was established.
- The current exact stock game has no confirmed raw-export share flow. Neither app-private path probing nor modification, root, debugging, VGNA installs/settings changes, private endpoints, external contact, or uploads were performed.

## Smallest viable producer integration (proposal, not VGNA's documented format)

The owner/publisher of the client that recorded the replay already has lawful read access to its own data. If they provide an official export, no extra storage privilege is necessary.

1. An explicit opt-in **keep raw replays locally** preference should snapshot only finished/closed replay bytes at match end, before replacement. First use chooses a permitted local location via Android [ACTION_CREATE_DOCUMENT](https://developer.android.com/training/data-storage/shared/documents-files) or a permitted shared folder. The owner controls retention and can revoke this preference. No upload, account identity, or global file permission needed.
2. Produce one atomic, bounded, immutable ZIP per recorded match using the contract below. Temporary writes should not be presented as completed exports; keep a crash-recoverable staged package, and report storage-full/permission/retry states. Never delete original game data on receiver failure.
3. Give the user a normal Save/Share activity. Android [FileProvider](https://developer.android.com/reference/androidx/core/content/FileProvider) can grant a selected read-only content URI with ACTION_SEND, application/zip and the temporary URI permission. Receiver must copy the single provided URI promptly while permission is valid. No guessed URI or broad provider access. Native share receiver is **not** implemented here.
4. Existing prototype requires only one already-exported ZIP selection, no manual unpacking or choosing 134 individual fragments. Future approved producer integration could open the collector through standard share UI. This prototype is not a stock game export, does not register a native share target, and is not a hosted application.

### Proposed interoperable archive format

- Ordinary uncompressed (STORE, method 0), single-disk ZIP. No encryption, comments, data descriptors, nested paths, extra fields, links, or ZIP64. ASCII basenames max 181 chars. Local headers and central directory must agree on flags, sizes, names, CRC and exact adjacent byte ranges. ZIP limit 257 MiB, up to 1,000 payload members and 256 MiB payload; optional contract metadata up to 256 KiB.
- Exactly one numbered VGR family: original `family.0.vgr`, `family.1.vgr` etc., and at most one genuinely associated original `replayManifest-<identifier>.txt` (original family or either canonical UUID in a paired family). Preserve names and bytes. Files with gaps are archive-only (not complete-game claims). No unrelated entries.
- Optional `vgr-export-v1.json` with this exact structure:
  ```json
  {
    "format": "vgr-local-export-v1",
    "sealed": true,
    "files": [
      {"name": "family.0.vgr", "size": 123, "sha256": "<64 lowercase hex>"}
    ]
  }
  ```
  All payload members (including optional original manifest) must be listed exactly once with exact size/SHA-256. Example sha is placeholder. No IDs, credentials or account data requested. `sealed` is an untrusted producer assertion, not a signature or evidence of the match ending. Receiver recomputes CRC and SHA-256; it retains the original ZIP exactly, identifies by archive content digest, and does not modify or upload it.
- Plain #48 ZIP with one replay family is accepted without producer metadata. This is *our proposed standard* for authorized exports, not a claim that existing VGNA saved replays conform to it. Different packaging of the same payload can remain separate archives; the contract does not authenticate sender or provenance.

### Prototype usage

Open `provider-export-inbox.html` in a local secure browser context. Select one already-exported STORE ZIP and click 검증 후 로컬 보관. The original ZIP is verified and stored in a separate local IndexedDB; reload retains it, and original ZIP download reproduces the exact source bytes. No networking in the app (CSP connect-src none). The browser can evict storage. Export a durable copy. Memory overhead includes archive and payload copies; the configured size limit is not a promise on low-memory phones. No physical phone or official provider file was tested.

Current decoder scoreboard #43 only accepts loose VGRs (one family, 1–256 files, <=32 MiB), so keep archive unchanged and extract a separate local working copy for that tool. Do not upload contract file, manifest or ZIP to #43. Incomplete/oversize archives are preservation-only.

## Verification

- `node test_contract.mjs`: 13 synthetic assertions passed, including #48 ordinary ZIP, proposed provider manifest SHA verification, original-byte archive hash, self-declaration false, invalid manifest/hash, gap, multi-family, CRC/truncation, traversal, duplicate member, compression inconsistency.
- `CHROMIUM_EXECUTABLE=/path/to/chromium python test_contract_browser.py`: 5 assertions passed using cloud Chromium 158.0.8127.0 with a 390 CSS px mobile-emulated viewport. Python-generated standard STORE ZIP selected directly, metadata checked, original archive persisted after reload, exact repeat deduplicated, download byte-for-byte identical, zero external HTTP/page errors. Native Android Sharesheet, actual VGNA file format, mobile permissions/retention and stock acquisition remain unverified.
