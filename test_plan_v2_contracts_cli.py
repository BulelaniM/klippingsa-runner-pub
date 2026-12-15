import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples" / "plan_v2"


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "plan_v2_contracts.py"), *map(str, args)],
                          cwd=ROOT, text=True, capture_output=True, timeout=20)


def bundle_args():
    return ["validate-bundle", "--storygraph", EXAMPLES / "storygraph.json",
            "--claim-ledger", EXAMPLES / "claim_ledger.json", "--asset-manifest", EXAMPLES / "asset_manifest.json",
            "--edl", EXAMPLES / "edl_timeline.json", "--base-dir", ROOT]


def test_cli_validates_synthetic_bundle():
    r = run(*bundle_args())
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["valid"] is True


def test_cli_validates_model_payload_against_registry():
    r = run(*bundle_args(), "--model-payload", EXAMPLES / "model_director_payload.json")
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["errors"] == []


def test_cli_rejects_cross_document_unknown_beat(tmp_path):
    edl = json.loads((EXAMPLES / "edl_timeline.json").read_text(encoding="utf-8"))
    edl["events"][0]["beat_id"] = "B_NOT_IN_STORY"
    bad = tmp_path / "bad_edl.json"
    bad.write_text(json.dumps(edl), encoding="utf-8")
    args = bundle_args()
    args[args.index("--edl") + 1] = bad
    r = run(*args)
    assert r.returncode == 1
    assert "unknown beat" in r.stdout


def test_cli_resolves_word_timecodes_deterministically():
    r = run("resolve-word-range", "--word-timings", EXAMPLES / "word_timings.json",
            "--start-word", 0, "--end-word", 4, "--source-duration", 20)
    assert r.returncode == 0, r.stdout + r.stderr
    result = json.loads(r.stdout)
    assert result["source_start_s"] == 0.1
    assert result["source_end_s"] == 1.55
    assert result["resolved_by_code"] is True
