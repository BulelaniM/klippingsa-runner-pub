"""Sequential full production runner for R13 Principal-to-Worker Overhaul.

Produces all 3 channels sequentially with clean logging and error gating,
runs evidence pack generation, and verifies the full pytest regression suite.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Enforce safety environment variables
os.environ['SA_BOT_NO_UPLOAD'] = '1'
os.environ['SA_BOT_NO_PUBLISH'] = '1'
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'

import tools.produce_full_video as pfv

CHANNELS = ['klippingsa', 'cold_joburg', 'paper_trail']


def main() -> None:
    print("=================================================================")
    print("STARTING R13 PRODUCTION RUN FOR ALL 3 CHANNELS")
    print(f"Timestamp: {dt.datetime.now(dt.timezone.utc).isoformat()}")
    print(f"Channels: {CHANNELS}")
    print("=================================================================")

    out_root = ROOT / 'reports' / 'full_videos'
    out_root.mkdir(parents=True, exist_ok=True)

    results = {}
    for ch in CHANNELS:
        qa_path = out_root / ch / 'qa_report.json'
        vid_path = out_root / ch / 'full_episode.mp4'
        if qa_path.is_file() and vid_path.is_file():
            try:
                qa_data = json.loads(qa_path.read_text(encoding='utf-8'))
                if qa_data.get('status') == 'PASS' and qa_data.get('soundbite_count', 0) >= 5:
                    print(f"[{ch.upper()}] Existing verified render found (status=PASS, soundbites={qa_data.get('soundbite_count')}), skipping.")
                    results[ch] = {'status': 'PASS', 'qa_report': qa_data}
                    continue
            except Exception:
                pass
        t0 = time.time()
        print(f"\n[{ch.upper()}] Starting full production at {dt.datetime.now().strftime('%H:%M:%S')}...")
        res = pfv.produce_channel_episode(ROOT, ch, output_root=out_root)
        elapsed = time.time() - t0
        print(f"[{ch.upper()}] Finished in {elapsed/60:.1f}m - Status: {res.get('status')}")
        results[ch] = res
        if res.get('status') != 'PASS':
            print(f"FATAL: Production failed for {ch}: {res}")
            sys.exit(1)

    print("\n=================================================================")
    print("ALL 3 EPISODES PRODUCED WITH STATUS: PASS")
    print("Running tools/evidence_pack.py...")
    print("=================================================================")
    ev_cmd = [sys.executable, '-B', str(ROOT / 'tools' / 'evidence_pack.py'), '--videos-root', str(out_root)]
    ev_res = subprocess.run(ev_cmd, cwd=str(ROOT), capture_output=True, text=True, encoding='utf-8', errors='replace')
    print("EVIDENCE PACK STDOUT:\n" + ev_res.stdout)
    if ev_res.stderr:
        print("EVIDENCE PACK STDERR:\n" + ev_res.stderr)
    if ev_res.returncode != 0:
        print(f"FATAL: evidence_pack.py exited with code {ev_res.returncode}")
        sys.exit(ev_res.returncode)

    print("\n=================================================================")
    print("Running full pytest test suite...")
    print("=================================================================")
    test_cmd = [
        sys.executable, '-m', 'pytest',
        'tests/test_full_production_pipeline.py',
        'tests/test_channel_chatterbox.py',
        'tests/test_control_broadcast.py',
    ]
    test_res = subprocess.run(test_cmd, cwd=str(ROOT), capture_output=True, text=True, encoding='utf-8', errors='replace')
    print("PYTEST STDOUT:\n" + test_res.stdout)
    if test_res.stderr:
        print("PYTEST STDERR:\n" + test_res.stderr)
    if test_res.returncode != 0:
        print(f"FATAL: pytest exited with code {test_res.returncode}")
        sys.exit(test_res.returncode)

    # Save summary report
    summary = {
        'status': 'PASS',
        'completed_at': dt.datetime.now(dt.timezone.utc).isoformat(),
        'channels': {ch: results[ch]['qa_report'] for ch in CHANNELS},
    }
    summary_path = ROOT / 'reports' / 'r13_final_summary.json'
    summary_path.write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')

    print("\n=================================================================")
    print("R13_ORCHESTRATION_COMPLETE=ALL_PASS")
    print(f"Summary written to: {summary_path}")
    print("=================================================================")


if __name__ == '__main__':
    main()
