import json
import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).parent


def run_bot(*args, timeout=35):
    env = os.environ.copy()
    proc = subprocess.run(
        [sys.executable, str(ROOT / "bot.py"), *map(str, args)],
        cwd=str(ROOT), capture_output=True, text=True, timeout=timeout, env=env,
    )
    return proc


def test_help_lists_opt_in_phase1_tools_without_version_downgrade():
    result = run_bot("--help")
    assert result.returncode == 0
    assert "Editorial Pro v7.5.1 commands" in result.stdout
    assert "style-check VIDEO" in result.stdout
    assert "edl-check EDL.json" in result.stdout


def test_edl_check_accepts_example():
    result = run_bot("edl-check", "edl_example_short.json")
    assert result.returncode == 0
    parsed = json.loads(result.stdout)
    assert parsed["valid"] is True
    assert parsed["errors"] == []


def test_edl_check_normalizes_to_a_separate_output_file(tmp_path):
    output = tmp_path / "normalized.json"
    result = run_bot(
        "edl-check", "edl_example_short.json", "--normalize", "--out", output
    )
    assert result.returncode == 0
    assert output.is_file()
    parsed_result = json.loads(result.stdout)
    assert parsed_result["valid"] is True
    normalized = json.loads(output.read_text(encoding="utf-8"))
    assert normalized["schema_version"] == "1.0.0"
