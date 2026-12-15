"""Read-only, hash-bound speech audit of soundbite windows in final MP4 audio."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import re
import subprocess
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHANNELS = ("paper_trail", "cold_joburg", "klippingsa", "klippingsa_short")
CTA = re.compile(r"\b(?:subscrib\w*|notification bell|turn on notifications|hit the bell|like and subscribe|follow us|follow me)\b", re.I)


def sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def duration(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        check=True, capture_output=True, text=True, timeout=30,
    )
    value = float(json.loads(result.stdout)["format"]["duration"])
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"Invalid measured duration: {path}")
    return value


def locate_windows(channel: str, videos_root: Path, window_map: Path | None = None) -> dict:
    video = videos_root / channel / ("short_episode.mp4" if channel.endswith("_short") else "full_episode.mp4")
    receipt = json.loads(video.with_suffix(".broadcast.json").read_text(encoding="utf-8"))
    video_sha = sha(video)
    if video_sha != receipt.get("sha256"):
        raise ValueError("FINAL_VIDEO_RECEIPT_HASH_MISMATCH")
    production = ROOT / "work" / "full_production" / channel
    edl_path = production / "full_edl.json"
    edl = json.loads(edl_path.read_text(encoding="utf-8"))
    clips = edl["clips"]
    segment_count = int(receipt["segments"])
    prior = None
    if len(clips) != segment_count:
        # A test/other run may replace the working EDL. An explicit, previously
        # recorded map may be used only when it binds to this exact final MP4.
        if window_map is not None:
            prior = json.loads(window_map.read_text(encoding="utf-8"))["channels"].get(channel)
        if (not prior or prior.get("video_sha256") != video_sha
                or prior.get("receipt_sha256") != video_sha
                or prior.get("part_count_expected") != segment_count):
            raise ValueError("FINAL_VIDEO_EDL_SEGMENT_COUNT_MISMATCH")
    prior_windows = {w["clip_index"]: w for w in prior["soundbites"]} if prior else {}
    timeline = 0.0
    windows = []
    for index in range(segment_count):
        part = production / "render_parts" / f"part_{index:03d}.mp4"
        part_duration = duration(part)
        if prior and index in prior_windows:
            old = prior_windows[index]
            if (abs(old["final_start_s"] - timeline) > 0.05
                    or abs(old["part_duration_s"] - part_duration) > 0.05):
                raise ValueError("PRIOR_WINDOW_MAP_PART_TIMELINE_MISMATCH")
            windows.append({
                "clip_index": index, "final_start_s": round(timeline, 6),
                "final_end_s": round(timeline + part_duration, 6),
                "part_duration_s": part_duration, "part_sha256": sha(part),
                "source": old["source"], "source_start_s": old["source_start_s"],
                "source_end_s": old["source_end_s"], "expected_quote": old.get("expected_quote", ""),
                "display_caption": old.get("display_caption"),
                "planner_verified_flag": old.get("verified_transcript_flag") is True,
            })
        elif not prior and clips[index].get("audio_mode") == "SOUNDBITE":
            clip = clips[index]
            windows.append({
                "clip_index": index, "final_start_s": round(timeline, 6),
                "final_end_s": round(timeline + part_duration, 6),
                "part_duration_s": part_duration, "part_sha256": sha(part),
                "source": clip["source"], "source_start_s": clip["source_start"],
                "source_end_s": clip["source_end"],
                "expected_quote": clip.get("source_transcript_quote") or clip.get("quote", ""),
                "display_caption": clip.get("caption_text") or None,
                "planner_verified_flag": clip.get("verified_transcript") is True,
            })
        timeline += part_duration
    final_duration = duration(video)
    padding = final_duration - timeline
    if abs(padding) > 3.0:
        raise ValueError(f"RENDER_PART_TIMELINE_MISMATCH: final-minus-parts={padding:.3f}s")
    return {"video": str(video), "video_sha256": video_sha, "receipt_hash_match": True,
            "current_edl_sha256": sha(edl_path), "current_edl_segment_count": len(clips),
            "timeline_binding": "prior_hash_bound_window_map" if prior else "current_edl",
            "prior_window_map_sha256": sha(window_map) if prior else None,
            "segment_count": segment_count,
            "measured_part_timeline_s": round(timeline, 6), "final_duration_s": final_duration,
            "final_minus_part_container_sum_s": round(padding, 6), "windows": windows}


def align_final_audio(result: dict, audio_root: Path, channel: str) -> None:
    """Locate actual soundbite audio after concat/AAC remux timestamp changes.

    Container-duration sums are only search estimates. Final mastering preserves
    the speech waveform, allowing a normalized audio match against each part.
    """
    import numpy as np
    from scipy.signal import correlate

    folder = audio_root / channel
    folder.mkdir(parents=True, exist_ok=True)

    def decode(path: Path, target: Path):
        subprocess.run(
            ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(path),
             "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(target)],
            check=True, capture_output=True, timeout=120,
        )
        with wave.open(str(target)) as stream:
            return np.frombuffer(stream.readframes(stream.getnframes()), dtype="<i2").astype(np.float32) / 32768

    final = decode(Path(result["video"]), folder / "_final_reference.wav")
    parts = ROOT / "work/full_production" / channel / "render_parts"
    for window in result["windows"]:
        index = window["clip_index"]
        reference = decode(parts / f"part_{index:03d}.mp4", folder / f"{index:03d}_part_reference.wav")
        trim = min(3200, len(reference) // 10)
        template = reference[trim:-trim].astype(np.float64)
        template -= template.mean()
        energy = float(np.dot(template, template))
        if len(template) < 8000 or energy <= 1e-9:
            raise ValueError("SOUNDBITE_REFERENCE_CANNOT_BE_ALIGNED")
        approximate_start = window["final_start_s"]
        start = max(0, int((approximate_start - 4) * 16000))
        end = min(len(final), int((window["final_end_s"] + 4) * 16000))
        search = final[start:end].astype(np.float64)
        if len(search) < len(template):
            raise ValueError("FINAL_AUDIO_ALIGNMENT_SEARCH_TOO_SHORT")
        correlation = correlate(search, template, mode="valid", method="fft")
        sums = np.concatenate(([0.0], np.cumsum(search)))
        squares = np.concatenate(([0.0], np.cumsum(search * search)))
        n = len(template)
        variances = squares[n:] - squares[:-n] - (sums[n:] - sums[:-n]) ** 2 / n
        scores = correlation / np.sqrt(np.maximum(variances, 1e-12) * energy)
        peak = int(np.argmax(scores))
        score = float(scores[peak])
        if not math.isfinite(score) or score < 0.75:
            raise ValueError(f"FINAL_AUDIO_ALIGNMENT_UNVERIFIED: clip {index}, score {score:.3f}")
        aligned_start = (start + peak - trim) / 16000
        aligned_end = aligned_start + len(reference) / 16000
        if aligned_start < -0.05 or aligned_end > len(final) / 16000 + 0.05:
            raise ValueError("FINAL_AUDIO_ALIGNMENT_OUTSIDE_RENDER")
        window.update({"estimated_container_start_s": approximate_start,
                       "audio_alignment_shift_s": round(aligned_start - approximate_start, 6),
                       "audio_alignment_score": round(score, 6),
                       "audio_alignment_verified": True,
                       "reference_audio_duration_s": len(reference) / 16000,
                       "final_start_s": round(max(0, aligned_start), 6),
                       "final_end_s": round(aligned_end, 6),
                       "part_duration_s": round(aligned_end - max(0, aligned_start), 6)})
    result["timing_method"] = "Normalized rendered-part audio correlation against decoded final AAC; container durations only seed the search."


def inspect_audio(model, channel: str, video: Path, window: dict, audio_root: Path) -> dict:
    import numpy as np
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    output = audio_root / channel / f"{window['clip_index']:03d}.wav"
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
         "-ss", str(window["final_start_s"]), "-i", str(video), "-t", str(window["part_duration_s"]),
         "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(output)],
        check=True, capture_output=True, timeout=60,
    )
    with wave.open(str(output)) as stream:
        if (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) != (1, 2, 16000):
            raise ValueError("EXTRACTED_AUDIO_FORMAT_MISMATCH")
        samples = np.frombuffer(stream.readframes(stream.getnframes()), dtype="<i2").astype(np.float32) / 32768
    if not len(samples):
        raise ValueError("EMPTY_FINAL_AUDIO_WINDOW")
    rms = float(np.sqrt(np.mean(np.square(samples))))
    dbfs = round(20 * math.log10(rms), 2) if rms > 0 else -120.0
    spans = get_speech_timestamps(
        samples, VadOptions(min_speech_duration_ms=250, min_silence_duration_ms=200, speech_pad_ms=0),
        sampling_rate=16000,
    )
    lengths = [(span["end"] - span["start"]) / 16000 for span in spans]
    segments, info = model.transcribe(samples, beam_size=1, condition_on_previous_text=False, word_timestamps=True)
    segments = list(segments)
    text = " ".join(segment.text.strip() for segment in segments).strip()
    prompts = sorted(set(match.group(0).lower() for match in CTA.finditer(text)))
    flags = []
    if dbfs < -32:
        flags.append("BELOW_MINUS32_DBFS")
    if not spans or not text or text.strip(" .[]()").lower() in {"music", "silence", "applause"}:
        flags.append("SPEECH_UNVERIFIED")
    if info.language_probability < 0.5:
        flags.append("LOW_ASR_LANGUAGE_CONFIDENCE")
    if max(lengths, default=0) < 3:
        flags.append("UNDER_3S_CONTINUOUS_VAD_SPAN_REVIEW")
    if prompts:
        flags.append("PROMOTIONAL_CTA_RECOGNIZED")
    return {**window, "audio_path": str(output), "audio_sha256": sha(output),
            "audio_duration_s": round(len(samples) / 16000, 6), "rms_dbfs": dbfs,
            "vad_speech_duration_s": round(sum(lengths), 3),
            "vad_longest_continuous_speech_s": round(max(lengths, default=0), 3),
            "continuous_speech_at_least_3s": max(lengths, default=0) >= 3,
            "vad_settings": {"threshold": 0.5, "min_speech_duration_ms": 250,
                             "min_silence_duration_ms": 200, "speech_pad_ms": 0},
            "vad_spans": [{"start_s": s["start"] / 16000, "end_s": s["end"] / 16000} for s in spans],
            "whisper_text": text, "detected_language": info.language,
            "language_probability": round(info.language_probability, 4),
            "transcript_segments": [{"start_s": s.start, "end_s": s.end, "text": s.text,
                                     "no_speech_probability": s.no_speech_prob} for s in segments],
            "promotional_cta_matches": prompts, "flags": flags,
            "sentence_boundary_review": "MANUAL_AUDIOVISUAL_REVIEW_REQUIRED"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channels", nargs="+", choices=CHANNELS, default=list(CHANNELS))
    parser.add_argument("--videos-root", type=Path, default=ROOT / "reports/full_videos")
    parser.add_argument("--out", type=Path, default=ROOT / "reports/final_soundbite_audit.json")
    parser.add_argument("--audio-root", type=Path, default=ROOT / "work/final_soundbite_audio")
    parser.add_argument("--window-map", type=Path, help="Explicit prior map for an unchanged final video whose working EDL was replaced")
    args = parser.parse_args()
    from faster_whisper import WhisperModel

    model = WhisperModel("base", device="cpu", compute_type="int8", cpu_threads=2, local_files_only=True)
    report = {"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(), "model": "faster-whisper/base",
              "device": "cpu", "compute_type": "int8", "offline": True,
              "method": "Final MP4 SHA and segment identity verified; container estimates refined by normalized part-to-final audio correlation. Source transcripts are not substituted.",
              "status": "AUDITED_REVIEW_REQUIRED", "channels": {}}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    for channel in args.channels:
        result = locate_windows(channel, args.videos_root, args.window_map)
        align_final_audio(result, args.audio_root, channel)
        for index, window in enumerate(result["windows"]):
            result["windows"][index] = inspect_audio(model, channel, Path(result["video"]), window, args.audio_root)
            print(f"{channel}: audited soundbite {index + 1}/{len(result['windows'])}", flush=True)
        result["status"] = "AUDITED_REVIEW_REQUIRED"
        report["channels"][channel] = result
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    windows = [w for channel in report["channels"].values() for w in channel["windows"]]
    report["summary"] = {"windows": len(windows), "flagged_windows": sum(bool(w["flags"]) for w in windows),
                         "cta_matches": sum(len(w["promotional_cta_matches"]) for w in windows),
                         "below_minus32_dbfs": sum(w["rms_dbfs"] < -32 for w in windows),
                         "without_3s_continuous_speech": sum(not w["continuous_speech_at_least_3s"] for w in windows)}
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"]), flush=True)


if __name__ == "__main__":
    main()
