"""Exercise the built wheel, not imports from the source checkout."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import venv
import zipfile

from tests.test_product_quickstart import make_fixture
from tests.test_screen_evidence import case, manifest


ROOT = Path(__file__).resolve().parents[1]


SCOREBOARD_SMOKE = r"""
import http.client, json, pathlib, re, struct, sys, threading
from vg.scoreboard.server import LocalServer

recording = pathlib.Path(sys.argv[1]).read_bytes()
manifest = json.dumps([None, False, [["demo.0.vgr", len(recording)]]]).encode()
body = struct.pack(">I", len(manifest)) + manifest + recording
with LocalServer() as server:
    thread = threading.Thread(target=server.serve_forever, args=(0.01,))
    thread.start()
    try:
        client = http.client.HTTPConnection(*server.server_address, timeout=30)
        client.request("GET", "/")
        page = client.getresponse().read()
        token = re.search(rb'name="vgr-session" content="([^"]+)"', page).group(1).decode()
        client.request("POST", "/api/scoreboard", body, {
            "Content-Type": "application/vnd.vgr.scoreboard",
            "Origin": server.url, "X-VGR-Session": token})
        response = client.getresponse()
        game = json.loads(response.read())
        client.close()
        assert response.status == 200 and game["team_size"] == 3
        assert [s["kills"] for s in game["teams"]] == [4, 13]
        assert game["winner"] is None and game["teams"][0]["players"][0]["name"] is None
    finally:
        server.shutdown()
        thread.join()
"""


def check_installed_module(env_root: Path, imported: Path, expected: bytes) -> None:
    # A runner's temporary path and Python's module location can use different
    # spellings for the same directory. Resolve both, including the final file.
    root = env_root.resolve(strict=True)
    actual = imported.resolve(strict=True)
    assert actual.is_relative_to(root), "Module was imported from outside the fresh environment"
    assert actual.read_bytes() == expected, "Installed module differs from the wheel"


def run(wheel: Path) -> None:
    # Inspect the exact wheel before installing it. Do not ship protected/private inputs.
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        modules = {name: archive.read(name.replace('.', '/') + '.py')
                   for name in ('vg.decoder_v2.decode_match', 'vg.scoreboard.server')}
        assert "vg/core/native_inventory_definitions.json" in names
        assert "vg/core/native_roster_definitions.json" in names
        # Use an explicit boundary even when building from a previously used tree.
        assert len(archive.namelist()) == len(names)
        for name in names:
            if name.startswith("vg/"):
                assert name.startswith(("vg/core/", "vg/analysis/", "vg/decoder_v2/", "vg/scoreboard/"))
                assert (ROOT / name).read_bytes() == archive.read(name), name
        assert "vg/core/vgr_watcher.py" not in names
        assert "vg/analysis/batch_report.py" not in names
        assert "vg/decoder_v2/timeline_assets/page.html" in names
        assert "vg/decoder_v2/comparison_assets/viewer.js" in names
        assert "vg/decoder_v2/evidence_assets/label.css" in names
        for asset in ("index.html", "board.css", "board.js", "example.json"):
            assert "vg/scoreboard/assets/" + asset in names
        assert "vg/scoreboard/worker.py" in names
        assert any(name.endswith(".dist-info/licenses/LICENSE") for name in names)
        assert not any(name.startswith(("vg/docs/", "vg/data/", "vg/output/", "tests/"))
                       or name.lower().endswith((".vgr", ".exe", ".dll", ".png"))
                       for name in names)

    with tempfile.TemporaryDirectory(prefix="vgr installed ") as tmp:
        cwd = Path(tmp).resolve(strict=True)
        assert not cwd.is_relative_to(ROOT), "Smoke must run outside checkout"
        replay_root = cwd / "synthetic fixture"
        make_fixture(replay_root)
        replay = replay_root / "replays/demo.0.vgr"
        before = hashlib.sha256(replay.read_bytes()).hexdigest()

        env_root = cwd / "venv"
        venv.EnvBuilder(with_pip=True).create(env_root)
        scripts = env_root / ("Scripts" if os.name == "nt" else "bin")
        python = scripts / ("python.exe" if os.name == "nt" else "python")
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
        env["PYTHONUTF8"] = "1"

        def check(*args: str | Path) -> subprocess.CompletedProcess:
            result = subprocess.run([str(a) for a in args], cwd=cwd, env=env,
                                    capture_output=True, text=True, encoding="utf-8",
                                    timeout=120)
            assert result.returncode == 0, (
                f"{args}: {result.returncode}\n{result.stdout}\n{result.stderr}"
            )
            return result

        check(python, "-m", "pip", "install", "--no-index", "--no-deps", wheel)
        for module, expected in modules.items():
            result = check(python, "-c", f"import {module} as m; print(m.__file__)")
            check_installed_module(env_root, Path(result.stdout.strip()), expected)

        def cli(name: str) -> Path:
            return scripts / (name + ".exe" if os.name == "nt" else name)

        for command in ("vgr", "vgr-batch", "vgr-index", "vgr-compare", "vgr-review", "vgr-web", "vgr-history"):
            assert "usage:" in check(cli(command), "--help").stdout.lower()

        state_path = replay_root / "reports/state.json"
        check(cli("vgr"), replay, "-o", state_path)
        state = json.loads(state_path.read_text(encoding="utf-8"))
        assert state["schema_version"] == "decoder_v2.player_state.v3"
        assert state["support_status"] == "supported"
        player = state["players"][0]
        assert (player["name"], player["hero_name"], player["kills"], player["deaths"],
                player["assists"], player["minion_kills"]) == ("PlayerOne", "Ringo", 6, 2, 3, 100)
        assert not state["definitive_analysis"]["eligible"]
        for format in ("timeline-html", "flow-html", "growth-html"):
            path = replay_root / f"reports/{format}.html"
            check(cli("vgr"), replay, "--format", format, "-o", path)
            assert "<html" in path.read_text(encoding="utf-8").lower()
        legacy_path = replay_root / "reports/module-state.json"
        check(python, "-m", "vg.decoder_v2.decode_match", replay, "-o", legacy_path)
        assert json.loads(legacy_path.read_text(encoding="utf-8")) == state
        for command, path in (("vgr-batch", "batch.json"), ("vgr-index", "index.json")):
            check(cli(command), replay_root / "replays", "-o", replay_root / "reports" / path)
            assert (replay_root / "reports" / path).is_file()
        check(cli("vgr-compare"), replay_root / "replays", "--format", "zip", "-o",
              replay_root / "reports/compare.zip")
        with zipfile.ZipFile(replay_root / "reports/compare.zip") as comparison:
            assert "index.html" in comparison.namelist()
        review_root = cwd / "synthetic review"
        review_root.mkdir()
        review_replay, observation = case(review_root)
        original = review_replay.read_bytes()
        check(python, "-I", "-B", "-c", SCOREBOARD_SMOKE, review_replay)
        assert review_replay.read_bytes() == original
        # Resolve the UI assets from the installed package, outside the checkout.
        def module(name, *args):
            return check(python, "-I", "-B", "-m", "vg.decoder_v2." + name, *args)

        def html(name, *args):
            output = cwd / (name + ".html")
            module(*args, "-o", output)
            assert "<html" in output.read_text(encoding="utf-8").lower(), name

        html("history", "match_history", review_replay, "--format", "html")
        recovered = cwd / "recovered.html"
        result = json.loads(check(cli("vgr-history"), "recover", review_replay, "--reviewed-export",
                                  "--db", cwd / "recover.db", "--spool", cwd / "copies", "-o", recovered).stdout)
        assert result["source_check"] == "manual_review_only" and result["counts"]["included"] == 1
        assert recovered.is_file()
        bundle = cwd / "history.zip"
        module("match_history", review_replay, "--format", "zip", "-o", bundle)
        with zipfile.ZipFile(bundle) as reports:
            assert reports.testzip() is None and any(n.endswith(".html") for n in reports.namelist())
        database = cwd / "synthetic.sqlite3"
        imported = json.loads(module("history_db", "ingest", "--db", database, review_replay).stdout)
        assert imported["inserted"] == 1
        repeated = json.loads(module("history_db", "ingest", "--db", database, review_replay).stdout)
        assert repeated["inserted"] == 0
        module("history_db", "verify", "--db", database)
        for action in ("export", "heroes"):
            html(action, "history_db", action, "--db", database, "--format", "html")
        assert review_replay.read_bytes() == original
        assert json.loads(module("inspect_records", review_replay).stdout)
        html("inspector", "inspect_records", review_replay, "--format", "html")
        for options in (("--verify",), ("--record", "0", "--combat-evidence", "--compact-refs", "--verify"),
                        ("--section", "0", "--timer-evidence")):
            assert json.loads(module("record_playback", review_replay, *options).stdout)
        html("cursor", "record_playback", review_replay, "--verify", "--html")
        html("viewer", "record_playback.viewer", review_replay, "--verify")
        check(cli("vgr-viewer"), review_replay, "-o", cwd / "viewer-cli.html")
        assert (cwd / "viewer-cli.html").is_file()
        assert review_replay.read_bytes() == original
        observations = manifest(review_root, observation)
        review_archive = review_root / "review.zip"
        check(cli("vgr-review"), review_replay, "--observations", observations,
              "--screens", review_root / "screens", "--format", "zip", "-o", review_archive)
        with zipfile.ZipFile(review_archive) as review:
            assert "index.html" in review.namelist()
        assert hashlib.sha256(replay.read_bytes()).hexdigest() == before
        print("Installed wheel smoke passed: CLI, module compatibility, state, HTML, "
              "batch/index/comparison/evidence, local scoreboard, input unchanged.")


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(strict=True))
