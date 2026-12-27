# Vainglory Replay Decoder

English · [한국어](README.ko.md)

Open a Vainglory `.vgr` recording on your computer to see who played, compare both teams
and inspect the scoreboard at a chosen time. You can also save a JSON report or an
interactive HTML timeline. The decoder runs offline without the game client.

## Start here

Use Python 3.12 or 3.13 in a virtual environment. From the project folder containing
`pyproject.toml`, install this checkout and launch the viewer.

```sh
python -m pip install .
vgr-web
```

The viewer opens in Korean. Try **예시 점수판 보기** for a synthetic example.
If the tab doesn't open, visit the `127.0.0.1` address printed in the terminal on the same computer.

1. Select or drop **all parts of one match together**, starting with `match.0.vgr`.
   Unzip archives first. The viewer accepts up to 256 files and 32 MiB in total.
2. Choose **마지막 기록** for the last recorded state or **시각 지정** for a game time.
3. Click **점수판 보기**. Check the applied record time and estimated game time before
   comparing the result with a screenshot. Press **Ctrl+C** in the terminal to stop the viewer.

## Read the scoreboard

- When available, it shows teams, heroes, kills/deaths/assists (K/D/A), creep score (CS)
  and held items. A dash means unknown. An observed zero stays zero.
- The last record can precede the end of a match. The viewer leaves winner, exact end
  time, gold and kill targets unconfirmed. Item holdings alone cannot establish purchases.
- Live server lookups, automatic collection from phones and in-game playback are unavailable.
  Some recordings and event types remain unsupported.

## Save a report

Keep numbered parts together in `replays` and create a separate `reports` folder first.
Pass only the first part to `vgr`. Open `match.html` locally to explore the timeline.

```sh
vgr "replays/match.0.vgr" -o "reports/match.json"
vgr "replays/match.0.vgr" --format timeline-html -o "reports/match.html"
```

Run `vgr --help` for options. The same `--help` flag works with `vgr-batch`, `vgr-index`,
`vgr-compare` and `vgr-review`. See the [offline guide](vg/docs/PRODUCT_RELIABILITY.md)
for examples using the Python modules.

## Privacy and license

The viewer processes files in memory on this device and uses match-local aliases by default.
Keep the port private. CLI reports can include player names and local file paths.
Check them before sharing. Only use recordings you have permission to inspect.

The [MIT license](LICENSE) covers the project's original software. This is an unofficial tool.
Rights to third-party game content, trademarks and the item and hero reference data
are outside that grant. Redistribution rights for the reference data remain unverified.

[Viewer guide (Korean)](vg/docs/LOCAL_SCOREBOARD.md) · [Time queries](vg/docs/PLAYER_STATE_TIME_QUERY.md) ·
[Timeline](vg/docs/MATCH_TIMELINE.md) · [Screen comparisons](vg/docs/FINAL_SCREEN_COMPARISON.md) ·
[Research and original technical guide](README.research.md) · [Decoder support](vg/docs/decoder_v2/README.md)
