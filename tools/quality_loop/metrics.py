"""Deterministic metrics and gate evaluation for the quality loop.

Wraps the existing, proven offline tooling (`qc_gate`, `newsroom.audio_mastering`)
and adds the loop-specific measurements (jitter proxy, repeated-visual dHash,
cuts-per-minute, mid-word cuts, full decode). All ffmpeg/ffprobe interaction
goes through an injectable runner, so every function is testable offline:

    run_fn(cmd: Sequence[str]) -> (returncode, stdout, stderr)

stdout/stderr may be `str` or `bytes` per call; the rawvideo path uses bytes.
Pure check functions (value + limit -> PASS/FAIL) never touch the filesystem.

Gate keys map 1:1 to `loop_config.json` -> `deterministic_gates`.
No RunPod/Gemini calls. No `bot.py`/engine code is modified.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import qc_gate  # noqa: E402
from newsroom.audio_mastering import measure as _am_measure  # noqa: E402
from newsroom.audio_mastering import master as _am_master  # noqa: E402


DEFAULT_GATES = {
    "regression_check_coverage": 1.0,
    "loudness_lufs": {"target": -14.0, "tolerance": 1.0},
    "true_peak_dbtp_max": -1.5,
    "jitter_px_max": 0.08,
    "caption_overflow_max": 0,
    "black_or_frozen_frames_max": 0,
    "mid_word_cuts_max": 0,
    "cuts_per_minute": {"min": 2, "max": 10},
    "repeated_visuals_max": 0,
    "full_decode_required": True,
}

FREEZE_LONG_S = 0.80
FREEZE_SHORT_S = 0.40
SCENE_THRESHOLD = 0.4
DHASH_MAX_DIST = 10
SAMPLE_INTERVAL_S = 1.5
CUT_TOLERANCE_S = 0.15
MAX_CHARS_PER_LINE = 42


# ---------------------------------------------------------------------------
# runners
# ---------------------------------------------------------------------------

def default_run_fn(cmd, **_kwargs):
    p = subprocess.run(list(cmd), capture_output=True)
    return p.returncode, p.stdout or b"", p.stderr or b""


def _text(b):
    if b is None:
        return ""
    if isinstance(b, bytes):
        return b.decode("utf-8", "replace")
    return str(b)


def _am_adapter(run_fn):
    """audio_mastering runners expect text stdout/stderr; adapt bytes."""
    if run_fn is None:
        return None

    def wrapped(cmd, **kwargs):
        code, out, err = run_fn(cmd, **kwargs)
        return code, _text(out), _text(err)

    return wrapped


# ---------------------------------------------------------------------------
# pure gate checks (no I/O) -- unit-testable without ffmpeg
# ---------------------------------------------------------------------------

def check(ok, value, limit, note=None):
    out = {"status": "PASS" if ok else "FAIL", "value": value, "limit": limit}
    if note:
        out["note"] = note
    return out


def loudness_check(lufs, target=-14.0, tolerance=1.0):
    ok = lufs is not None and abs(float(lufs) - target) <= tolerance
    return check(ok, lufs, f"target={target},tolerance={tolerance}",
                 "outside loudness target" if not ok else None)


def true_peak_check(dbtp, max_dbtp=-1.5):
    ok = dbtp is not None and float(dbtp) <= max_dbtp
    return check(ok, dbtp, f"max={max_dbtp}", "true peak exceeds limit" if not ok else None)


def jitter_check(jitter_px, max_px=0.08):
    ok = jitter_px is not None and float(jitter_px) <= max_px
    return check(ok, jitter_px, f"max={max_px}", "frame jitter exceeds limit" if not ok else None)


def count_max_check(value, limit, what):
    ok = value is not None and int(value) <= int(limit)
    return check(ok, value, f"max={limit}", f"{what} exceeds limit" if not ok else None)


def cuts_per_minute_check(cpm, min_cpm=2, max_cpm=10):
    ok = cpm is not None and min_cpm <= float(cpm) <= max_cpm
    return check(ok, cpm, f"min={min_cpm},max={max_cpm}", "cut rate outside window" if not ok else None)


def coverage_check(ratio, floor=1.0):
    ok = ratio is not None and float(ratio) >= floor
    return check(ok, ratio, f"min={floor}", "regression coverage below floor" if not ok else None)


def full_decode_check(passed, required=True):
    ok = bool(passed) is bool(required)
    return check(ok, bool(passed), f"required={required}", "full decode failed" if not ok else None)


def evaluate_gates(report, gates=None):
    """Map a report's measured values onto the deterministic gates."""
    g = dict(DEFAULT_GATES)
    if gates:
        g.update(gates)
    out = {}
    out["regression_check_coverage"] = coverage_check(report.get("coverage_ratio"), g["regression_check_coverage"])
    loud = g["loudness_lufs"]
    out["loudness_lufs"] = loudness_check(report.get("integrated_lufs"), loud["target"], loud["tolerance"])
    out["true_peak_dbtp_max"] = true_peak_check(report.get("true_peak_dbtp"), g["true_peak_dbtp_max"])
    out["jitter_px_max"] = jitter_check(report.get("jitter_px"), g["jitter_px_max"])
    out["caption_overflow_max"] = count_max_check(report.get("caption_overflow"), g["caption_overflow_max"], "caption overflow")
    out["black_or_frozen_frames_max"] = count_max_check(report.get("frozen_frames"), g["black_or_frozen_frames_max"], "frozen frames")
    out["mid_word_cuts_max"] = count_max_check(report.get("mid_word_cuts"), g["mid_word_cuts_max"], "mid-word cuts")
    cp = g["cuts_per_minute"]
    out["cuts_per_minute"] = cuts_per_minute_check(report.get("cuts_per_minute"), cp["min"], cp["max"])
    out["repeated_visuals_max"] = count_max_check(report.get("repeated_visuals"), g["repeated_visuals_max"], "repeated visuals")
    out["full_decode_required"] = full_decode_check(report.get("full_decode_pass"), g["full_decode_required"])
    if report.get('quality_upgrade_enabled') or 'documentary_edl' in report:
        extra = evaluate_documentary_edl_metrics(report.get('documentary_edl') or {})
        out['documentary_edl_evidence'] = check(extra.get('status') == 'PASS', extra, 'PASS',
            ','.join(extra.get('faults', [])) or 'documentary EDL unverified')
    return out


def failed_gates(report):
    gates = report.get("gates") or evaluate_gates(report)
    return [k for k, v in gates.items() if v.get("status") != "PASS"]


# ---------------------------------------------------------------------------
# measurements (injectable run_fn)
# ---------------------------------------------------------------------------

def measure_probe(video, run_fn=None, ffprobe="ffprobe"):
    run = run_fn or default_run_fn
    code, out, err = run([ffprobe, "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=width,height,avg_frame_rate,codec_name",
                          "-show_entries", "format=duration", "-of", "json", str(video)])
    if code != 0:
        raise ValueError(f"FFPROBE_FAILED: {_text(err)[:300]}")
    d = json.loads(_text(out))
    stream = (d.get("streams") or [{}])[0]
    rate = stream.get("avg_frame_rate") or "0/1"
    num, _, den = rate.partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0.0
    return {
        "duration_s": round(float(d.get("format", {}).get("duration") or 0.0), 3),
        "width": int(stream.get("width") or 0),
        "height": int(stream.get("height") or 0),
        "fps": round(fps, 3),
        "codec": stream.get("codec_name"),
    }


def measure_frozen_frames(video, min_freeze_s=FREEZE_LONG_S, run_fn=None, ffmpeg="ffmpeg", fps=30.0):
    """Seconds of frozen image+audio via detect_freeze; converted to frame count."""
    run = run_fn or default_run_fn
    code, out, err = run([ffmpeg, "-v", "error", "-i", str(video),
                          "-vf", f"detect_freeze=d=0:{min_freeze_s}",
                          "-af", f"detect_freeze=d=0:{min_freeze_s}", "-f", "null", "-"])
    if code != 0:
        raise ValueError(f"FREEZE_MEASUREMENT_FAILED: {_text(err)[:300]}")
    totals = [float(m) for m in re.findall(r"freeze_total=([\d.]+)", _text(err))]
    seconds = max(totals) if totals else 0.0
    frames = int(round(seconds * (fps or 30.0)))
    return {"frozen_seconds": round(seconds, 3), "frozen_frames": frames, "min_freeze_s": min_freeze_s}


def measure_jitter_px(video, run_fn=None, ffmpeg="ffmpeg", fps=30.0):
    """Temporal jitter proxy: stdev of decoded frame-interval deviations from
    1/fps, expressed in equivalent frame rows (px). Catches non-integer-frame
    concat boundaries that produce playback jitter. Deterministic, cheap."""
    run = run_fn or default_run_fn
    code, out, err = run([ffmpeg, "-v", "info", "-i", str(video),
                          "-vf", "showinfo", "-f", "null", "-"])
    if code != 0:
        raise ValueError(f"JITTER_MEASUREMENT_FAILED: {_text(err)[:300]}")
    pts = [float(m) for m in re.findall(r"pts_time=([\d.]+)", _text(err))]
    if len(pts) < 3:
        return {"jitter_px": 0.0, "frames": len(pts)}
    ideal = 1.0 / (fps or 30.0)
    dev = [abs(b - a - ideal) for a, b in zip(pts, pts[1:]) if b >= a]
    if not dev:
        return {"jitter_px": 0.0, "frames": len(pts)}
    mean = sum(dev) / len(dev)
    var = sum((x - mean) ** 2 for x in dev) / len(dev)
    jitter_s = math.sqrt(var)
    return {"jitter_px": round(jitter_s * (fps or 30.0), 6), "frames": len(pts)}


def measure_scene_changes(video, run_fn=None, ffmpeg="ffmpeg", duration_s=None):
    """Scene-change timestamps (cuts) and cuts-per-minute."""
    run = run_fn or default_run_fn
    code, out, err = run([ffmpeg, "-v", "info", "-i", str(video),
                          "-vf", f"select='gt(scene,{SCENE_THRESHOLD})',showinfo",
                          "-f", "null", "-"])
    if code != 0:
        raise ValueError(f"SCENE_MEASUREMENT_FAILED: {_text(err)[:300]}")
    text = _text(err)
    hits = [float(m) for m in re.findall(r"showinfo[^\n]*?pts_time=([\d.]+)", text)]
    cpm = round(len(hits) / duration_s * 60.0, 2) if (duration_s and duration_s > 0) else None
    return {"scene_changes": len(hits), "cut_times": hits, "cuts_per_minute": cpm}


def _dhash(raw, w=9, h=8):
    bits = 0
    for y in range(h):
        row = y * w
        for x in range(w - 1):
            bits = (bits << 1) | (1 if raw[row + x] > raw[row + x + 1] else 0)
    return bits


def _hamming(a, b):
    return bin(a ^ b).count("1")


def measure_repeated_visuals(video, sample_interval_s=SAMPLE_INTERVAL_S,
                             max_dist=DHASH_MAX_DIST, run_fn=None, ffmpeg="ffmpeg", duration_s=None):
    """Consecutive dHash (9x8) samples with hamming <= max_dist are counted as
    repeated/stuck visuals. Deterministic, offline, cheap."""
    run = run_fn or default_run_fn
    duration = duration_s if duration_s and duration_s > 0 else 30.0
    stamps = [round(i * sample_interval_s, 3) for i in range(int(duration // sample_interval_s) + 1)]
    hashes = []
    for t in stamps:
        code, out, err = run([ffmpeg, "-v", "error", "-ss", f"{t:.3f}", "-i", str(video),
                              "-frames:v", "1", "-vf", "scale=9:8", "-f", "rawvideo", "-pix_fmt", "gray", "-"])
        if code != 0 or len(out) < 72:
            continue
        hashes.append(_dhash(out[:72]))
    repeated = sum(1 for i in range(len(hashes) - 1) if _hamming(hashes[i], hashes[i + 1]) <= max_dist)
    return {"sampled_frames": len(hashes), "repeated_visuals": repeated, "max_dist": max_dist}


def count_mid_word_cuts(caption_file, cut_times, tolerance_s=CUT_TOLERANCE_S):
    """A cut landing strictly inside an active caption line (beyond edge
    tolerance) interrupts reading -- counted as a mid-word/mid-line cut."""
    if not caption_file:
        return 0
    n = 0
    for line in qc_gate.parse_ass(str(caption_file)):
        s, e = line["start"], line["end"]
        if any(s + tolerance_s < t < e - tolerance_s for t in cut_times):
            n += 1
    return n


def count_caption_overflow(caption_file, max_chars_per_line=MAX_CHARS_PER_LINE):
    """Caption lines whose longest visual segment (split on \\N / \\h, style
    tags stripped) exceeds the line budget -- will overflow the safe area."""
    if not caption_file:
        return 0
    n = 0
    for line in qc_gate.parse_ass(str(caption_file)):
        segs = re.split(r"\\[Nh]", line["text"])
        longest = max((len(re.sub(r"\{[^}]*\}", "", s)) for s in segs), default=0)
        if longest > max_chars_per_line:
            n += 1
    return n


def run_full_decode(video, run_fn=None, ffmpeg="ffmpeg", ffprobe="ffprobe"):
    code1, _o1, err1 = (run_fn or default_run_fn)([ffmpeg, "-v", "error", "-xerror",
                                                   "-i", str(video), "-f", "null", "-"])
    code2, _o2, err2 = (run_fn or default_run_fn)([ffprobe, "-v", "error", "-select_streams", "v:0",
                                                   "-count_frames", "-show_entries", "stream=nb_read_frames",
                                                   "-of", "json", str(video)])
    ok = code1 == 0 and code2 == 0
    return {"full_decode_pass": bool(ok), "ffmpeg_rc": code1, "ffprobe_rc": code2,
            "decode_error": "" if ok else _text(err1 or err2)[:300]}


def measure_loudness(video, run_fn=None, ffmpeg="ffmpeg", target=-14.0, peak=-1.5):
    """EBU R128 integrated LUFS + true peak via the proven audio_mastering.measure."""
    return _am_measure(video, ffmpeg=ffmpeg, run_fn=_am_adapter(run_fn), target=target, peak=peak)


def master_audio(video, enabled=False, run_fn=None, ffmpeg="ffmpeg", ffprobe="ffprobe",
                 target=-14.0, peak=-1.5, tolerance=1.0):
    """Two-pass loudness mastering. DEFAULT OFF -- owner approval required.
    Raises ValueError('FINAL_MIX_OUTSIDE_TARGETS_ORIGINAL_RETAINED') on failure;
    the original file is always retained."""
    if not enabled:
        return {"status": "disabled", "reason": "OWNER_AUDIO_MASTERING_APPROVAL_REQUIRED"}
    return _am_master(video, enabled=True, ffmpeg=ffmpeg, ffprobe=ffprobe,
                      target=target, peak=peak, tolerance=tolerance, run_fn=_am_adapter(run_fn))


# ---------------------------------------------------------------------------
# report assembly
# ---------------------------------------------------------------------------

def build_report(video, *, short=False, coverage_ratio=None, caption_file=None,
                 run_fn=None, ffmpeg="ffmpeg", ffprobe="ffprobe",
                 gates=None, max_chars_per_line=MAX_CHARS_PER_LINE,
                 sample_interval_s=SAMPLE_INTERVAL_S):
    """Full deterministic report: measured values + gate results + PASS/FAIL."""
    video = str(video)
    report = {"video": Path(video).name, "short": bool(short),
              "coverage_ratio": coverage_ratio}
    probe = measure_probe(video, run_fn=run_fn, ffprobe=ffprobe)
    report["probe"] = probe
    duration = probe["duration_s"]
    if duration <= 0:
        report["error"] = "PROBE_NO_DURATION"
        report["gates"] = evaluate_gates(report, gates)
        report["status"] = "FAIL"
        return report

    loud = measure_loudness(video, run_fn=run_fn, ffmpeg=ffmpeg)
    report["integrated_lufs"] = round(loud["input_i"], 2)
    report["true_peak_dbtp"] = round(loud["input_tp"], 2)

    min_freeze = FREEZE_SHORT_S if short else FREEZE_LONG_S
    fr = measure_frozen_frames(video, min_freeze_s=min_freeze, run_fn=run_fn, ffmpeg=ffmpeg, fps=probe["fps"])
    report["frozen_frames"] = fr["frozen_frames"]
    report["frozen_seconds"] = fr["frozen_seconds"]

    report["jitter_px"] = measure_jitter_px(video, run_fn=run_fn, ffmpeg=ffmpeg, fps=probe["fps"])["jitter_px"]

    scene = measure_scene_changes(video, run_fn=run_fn, ffmpeg=ffmpeg, duration_s=duration)
    report["scene_changes"] = scene["scene_changes"]
    report["cuts_per_minute"] = scene["cuts_per_minute"]

    rep = measure_repeated_visuals(video, sample_interval_s=sample_interval_s,
                                   run_fn=run_fn, ffmpeg=ffmpeg, duration_s=duration)
    report["repeated_visuals"] = rep["repeated_visuals"]
    report["sampled_frames"] = rep["sampled_frames"]

    report["caption_overflow"] = count_caption_overflow(caption_file, max_chars_per_line)
    report["mid_word_cuts"] = count_mid_word_cuts(caption_file, scene["cut_times"])

    report.update(run_full_decode(video, run_fn=run_fn, ffmpeg=ffmpeg, ffprobe=ffprobe))

    report["gates"] = evaluate_gates(report, gates)
    report["status"] = "PASS" if all(v["status"] == "PASS" for v in report["gates"].values()) else "FAIL"
    return report


def evaluate_documentary_edl_metrics(edl):
    """Additional EDL-bound release gate: absent proof returns UNVERIFIED."""
    from documentary_quality import edl_quality_metrics
    return edl_quality_metrics(edl)
