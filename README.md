# Vainglory Replay Decoder

Inspect Vainglory replay files offline. Recover recorded player state, including heroes,
kills/deaths/assists (K/D/A), scoreboard creep score (CS), item holdings and gold, and
explore an interactive match timeline. No game client or network connection is required
for the decoder. This is an independent, early-stage research project, not an official
Vainglory service.

## Install and run

Requires Python 3.12 or newer. The offline commands have no third-party runtime dependencies.

From a checkout:

```sh
python -m pip install .
vgr --help
```

### Open a scoreboard in your browser

```sh
vgr-web
```

Select or drop **all** the `.vgr` parts of one match together. The Korean viewer opens
on this device only, uses player aliases by default and offers a synthetic example.
Choose the last recorded state or a supported game time. Scores describe observations.
Winner and exact end time stay unconfirmed. Press Ctrl+C in the terminal to stop.
See the [점수판 사용법 / local viewer guide](vg/docs/LOCAL_SCOREBOARD.md) for file limits,
privacy and troubleshooting.

### Save a report from the command line

Keep the `.0.vgr` and all numbered siblings of a match together. Save results to a separate,
existing directory:

```sh
vgr "replays/match.0.vgr" -o "reports/match.json"
vgr "replays/match.0.vgr" --format timeline-html -o "reports/match.html"
```

Open the generated HTML in a browser to navigate replay events. The report is local;
do not share it unless you have permission to disclose the player information.

| Task | Command |
| --- | --- |
| Inspect game time 10:00 | `vgr "replays/match.0.vgr" --at-game-time 600` |
| Explore player growth | `vgr "replays/match.0.vgr" --format growth-html` |
| Decode multiple recordings | `vgr-batch "replays" --format state-json` |
| Compare matches | `vgr-compare --help` |
| Review independent screen evidence | `vgr-review --help` |
| Build a replay index | `vgr-index --help` |

The original module commands remain supported (for example,
`python -m vg.decoder_v2.decode_match --help`).

## What the output means

* The default JSON is the `decoder_v2.player_state.v3` contract, a recorded-state
  reconstruction, not an independently confirmed final score.
* Missing values stay null. A measured zero is not null. Inspect field provenance
  and `support_status`; not every client or recording is known to be supported.
* Winner, final eligibility and exact results are not inferred from incomplete evidence.
  See the [eligibility contract](vg/docs/DEFINITIVE_ANALYSIS_ELIGIBILITY.md) and
  [screen comparison guide](vg/docs/FINAL_SCREEN_COMPARISON.md).

## Guides and development

- [Offline quickstart and verification](vg/docs/PRODUCT_RELIABILITY.md)
- [Timed player queries](vg/docs/PLAYER_STATE_TIME_QUERY.md) · [Timeline](vg/docs/MATCH_TIMELINE.md)
- [Research reference and original detailed guide](README.research.md)
- [Decoder capability matrix](vg/docs/decoder_v2/README.md) · [Korean research dictionary](vg/docs/re_dictionary/INDEX.ko.md)

The repository retains the original research documentation. Installed distributions
do not bundle the research archive, raw replay files, screenshots, client assets, or
private truth data. Research tools and optional native/Windows capture dependencies are
not part of the supported offline CLI installation contract. The historical guide and
841 research files remain in the checkout; they are deliberately not reorganized in this
packaging step. Further separation should follow the import dependency graph, preserving
module compatibility, evidence hashes, and existing links.

Run the regression suite in a checkout with Python 3.12+ and Node.js 18+:

```sh
python -X utf8 -B -m unittest discover -s tests -q
```

## License

[MIT](LICENSE) for the project's original software. Vainglory assets, game code and
trademarks are not licensed by this project.
