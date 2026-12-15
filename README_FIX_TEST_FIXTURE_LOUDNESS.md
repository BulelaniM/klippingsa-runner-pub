# Test-only fixture loudness fix for KlippingSA v7.5.1

## Why this failed

`test_real_media_integrity_check` generated a synthetic sine track at about `-21.8 LUFS`. The current test run has Plan V2 short-form audio QA enabled, with an accepted range of approximately `-14 to -11 LUFS`. The test expects no critical failures, so the fixture itself violates the active audio policy before the media-integrity assertions can be tested.

This is a test-fixture issue, not a reason to weaken the production QA loudness gate.

## Fix

The PowerShell patch inserts `"-af", "volume=9dB",` into the FFmpeg command in `test_real_media_integrity_check` only. A local FFmpeg check measured this generated fixture at `-12.8 LUFS` and `-8.9 dBFS` true peak, which is inside the stated loudness range and below the true-peak ceiling. The script creates a timestamped backup and does not change `bot.py`, `config.json`, `.env`, story plans or media.

## Apply

Run this from the project root (preferably a backed-up development copy):

```powershell
powershell -ExecutionPolicy Bypass -File .\FIX_TEST_FIXTURE_LOUDNESS.ps1
```

Then validate:

```powershell
python -m py_compile test_bot_editorial_pro.py
python -m pytest -q test_bot_editorial_pro.py::EditorialProTests::test_real_media_integrity_check
python -m pytest -q test_editorial_vision_collision.py test_plan_v2_quality_policy.py test_bot_editorial_pro.py -k "not render_and_cache_reuse_with_local_fixture"
```

The patch is idempotent: if the `volume=9dB` filter is already present in this test method, it exits without changing the file.
