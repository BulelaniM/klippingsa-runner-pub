"""Independent External Cold-Viewer & Copyright/Sponsor Watchdog for KlippingSA Long-Form renders."""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import klippingsa_gemini_pool


def _build_watchdog_proxy(video_path: Path, *, temp_dir: Path | None = None) -> tuple[Path, bool]:
    """Encode a compact 360p 12fps 64kbps-audio proxy for full-episode multimodal watchdog review."""
    src = Path(video_path)
    out_dir = Path(temp_dir) if temp_dir is not None else Path(tempfile.gettempdir())
    out_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="klippingsa_wd_", suffix=".mp4", dir=str(out_dir))
    os.close(fd)
    proxy = Path(tmp_name)
    proc = subprocess.run(
        [
            "ffmpeg", "-nostdin", "-y", "-v", "error",
            "-i", str(src),
            "-vf", "scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2:black",
            "-r", "12",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
            "-maxrate", "450k", "-bufsize", "900k",
            "-c:a", "aac", "-b:a", "64k", "-ac", "1",
            "-movflags", "+faststart",
            str(proxy),
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    if proc.returncode != 0 or not proxy.is_file() or proxy.stat().st_size < 10_000:
        proxy.unlink(missing_ok=True)
        err = (proc.stderr or proc.stdout or f"rc={proc.returncode}").strip()[:200]
        raise RuntimeError(f"WATCHDOG_PROXY_ENCODE_FAILED: {err}")
    return proxy, True


def _upload_proxy_resumable(proxy: Path, key: str) -> dict[str, Any] | None:
    """Upload MP4 proxy via Gemini Files API resumable upload and wait until ACTIVE."""
    p_bytes = proxy.read_bytes()
    s_req = urllib.request.Request(
        "https://generativelanguage.googleapis.com/upload/v1beta/files",
        data=json.dumps({"file": {"display_name": proxy.name}}).encode("utf-8"),
        headers={
            "x-goog-api-key": key,
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Length": str(len(p_bytes)),
            "X-Goog-Upload-Header-Content-Type": "video/mp4",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(s_req, timeout=45) as s_conn:
        up_url = s_conn.headers.get("X-Goog-Upload-URL") or s_conn.headers.get("x-goog-upload-url")
    if not up_url:
        return None
    u_req = urllib.request.Request(
        up_url,
        data=p_bytes,
        headers={
            "Content-Length": str(len(p_bytes)),
            "X-Goog-Upload-Offset": "0",
            "X-Goog-Upload-Command": "upload, finalize",
        },
        method="POST",
    )
    with urllib.request.urlopen(u_req, timeout=150) as u_conn:
        finfo = json.load(u_conn)
    fobj = finfo.get("file") or finfo
    fname = str(fobj.get("name") or "")
    for _ in range(30):
        if fobj.get("state") == "ACTIVE":
            return fobj
        if fobj.get("state") == "FAILED":
            return None
        time.sleep(2.0)
        p_req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/{fname}",
            headers={"x-goog-api-key": key},
        )
        with urllib.request.urlopen(p_req, timeout=20) as p_conn:
            fobj = json.load(p_conn)
    return None


def _cleanup_uploaded_files(uploaded_by_key: dict[str, dict[str, Any]]) -> None:
    for owner_key, fobj in uploaded_by_key.items():
        fname = fobj.get("name") if isinstance(fobj, dict) else None
        if not fname:
            continue
        try:
            d_req = urllib.request.Request(
                f"https://generativelanguage.googleapis.com/v1beta/{fname}",
                headers={"x-goog-api-key": owner_key},
                method="DELETE",
            )
            with urllib.request.urlopen(d_req, timeout=15):
                pass
        except Exception:
            pass


def audit_rendered_long_video(
    video_path: Path,
    *,
    title: str,
    publisher: str,
    source_titles: list[str] | None = None,
    story_mode: str = "",
    distinct_source_count: int = 1,
    temp_dir: Path | None = None,
    avoid_key: str | None = None,
) -> dict[str, Any]:
    """Run an independent adversarial cold-viewer, YPP Reused Content, & copyright/sponsor audit on the rendered MP4."""
    src_path = Path(video_path)
    if not src_path.is_file():
        return {
            "passed": False,
            "approved": False,
            "watchability_score": 0,
            "failure_codes": ["WATCHDOG_MISSING_VIDEO"],
            "findings": [],
            "summary": "Rendered video file does not exist.",
            "model_used": None,
        }

    proxy_path: Path | None = None
    owns_proxy = False
    uploaded_by_key: dict[str, dict[str, Any]] = {}
    try:
        proxy_path, owns_proxy = _build_watchdog_proxy(src_path, temp_dir=temp_dir)
        proxy_size = proxy_path.stat().st_size
        needs_upload = proxy_size > 9_000_000
        inline_b64: str | None = None

        is_short_audit = str(story_mode or "").strip().lower() == "short"
        src_ctx = "; ".join(str(t).strip() for t in (source_titles or []) if str(t).strip())[:300]
        if is_short_audit:
            prompt = (
                "You are a ruthless, independent South African YouTube Shorts Cold-Viewer, YPP Monetization Reviewer, & Copyright/Ad Auditor.\n"
                "You did NOT edit this 15-60s 9:16 Vertical Short and you must protect @klippingsa from YPP Reused Content, copyright strikes, Content ID claims, product promos, and off-topic dumps.\n"
                f"Published Short Title: {title}\n"
                f"Attributed Source Creator: {publisher}\n"
                + (f"Original Video Title: {src_ctx}\n" if src_ctx else "")
                + "\nWatch AND listen to the ENTIRE 9:16 Vertical Short from 0:00 to the very end and return JSON ONLY.\n"
                "IMPORTANT CONTEXT FOR 9:16 SHORTS: A vertical Short focuses on ONE single creator's hot take/moment and does NOT need multiple acts or multi-video cutaways. "
                "9:16 active speaker reframing + top editorial thesis hook & closing debate prompt + kinetic word-level captions + pop-up reaction/context graphic inserts count as ALLOWED transformative commentary.\n"
                "REJECT immediately (set boolean flag true and approved=false) ONLY if ANY of these occur:\n"
                "1) has_copyright_network_or_netflix_footage (boolean): True ONLY for copyrighted TV/streaming shows, soapies, movies, or official music videos (Netflix, Showmax, DStv, Mzansi Magic, Moja Love, 1Magic, e.tv, SABC). SA YouTube podcasts/streamers are ALLOWED.\n"
                "2) has_copyrighted_music_or_song_playback (boolean): True if >4s of commercial music, DJ mix, or singing plays continuously.\n"
                "3) has_clipper_hub_or_reupload_branding (boolean): True if third-party clipper watermarks/handles appear (Sip & Relax, Eish Trends TV, Daily Scoop, SA Streams, Rewind Streams, Glitch Africa).\n"
                "4) reused_content_risk (boolean): True ONLY if this is a raw unedited horizontal/vertical screen-recording dump lacking top editorial framing text, kinetic captions, and visual reaction/context inserts.\n"
                "5) fails_mute_test (boolean): True ONLY if muting audio leaves zero dynamic visual engagement (no kinetic captions, no top framing, no visual inserts/reframing).\n"
                "6) max_uninterrupted_source_clip_s (number): Always set to 0 for Shorts under 60s.\n"
                "7) has_minor_or_ad_suitability_risk (boolean): True for underage/minor exploitation, self-harm, or graphic violence.\n"
                "8) has_product_promo_or_sponsor_read (boolean): True if the creator pitches skincare/wigs/merch/promo codes.\n"
                "9) has_raw_youtuber_intro_or_off_topic_filler (boolean): True ONLY if it opens with 'Hey guys welcome back to my channel' or >8s dead silence/filler.\n"
                "10) title_matches_content (boolean): true if the spoken clip matches the Published Short Title hook (ignore '#Shorts' tag).\n"
                "11) watchability_score (integer 0-100): score as a real Mzansi Shorts viewer (>=70 if sharp hook immediately, clear captions, active framing + inserts, engaging debate/drama).\n"
                "Required JSON keys: approved (boolean), watchability_score (integer), "
                "has_copyright_network_or_netflix_footage (boolean), has_copyrighted_music_or_song_playback (boolean), "
                "has_clipper_hub_or_reupload_branding (boolean), reused_content_risk (boolean), fails_mute_test (boolean), "
                "max_uninterrupted_source_clip_s (number), has_minor_or_ad_suitability_risk (boolean), "
                "has_product_promo_or_sponsor_read (boolean), has_raw_youtuber_intro_or_off_topic_filler (boolean), "
                "title_matches_content (boolean), findings (array of {timestamp_s: number, issue: string}), summary (string <= 200 chars)."
            )
        else:
            mode_ctx = f"Story Mode: {story_mode} | Distinct Sources: {max(1, int(distinct_source_count or 1))}\n" if story_mode else ""
            prompt = (
                "You are a ruthless, independent South African YouTube Cold-Viewer, YPP Monetization Reviewer, & Copyright/Ad Auditor.\n"
                "You did NOT edit this video and you must protect the channel @klippingsa from YPP Reused Content rejection, "
                "Inauthentic Content flags, copyright strikes, Content ID claims, embarrassing product promos, and boring unwatchable dumps.\n"
                f"Published Title: {title}\n"
                f"Attributed Creators/Shows: {publisher}\n"
                + mode_ctx
                + (f"Source Clip Titles: {src_ctx}\n" if src_ctx else "")
                + "\nWatch AND listen to the ENTIRE attached video from 0:00 to the very end and return JSON ONLY:\n"
                "REJECT immediately (set boolean flag true and approved=false) if ANY of these occur ANYWHERE in the video:\n"
                "1) has_copyright_network_or_netflix_footage (boolean): Set true ONLY for copyrighted streaming/TV broadcast shows, "
                "soap operas, movies, trailers, or official music videos (Netflix, AfricaOnNetflix, Showmax, DStv, Mzansi Magic, Moja Love, 1Magic, e.tv, SABC, official music videos). "
                "South African YouTube podcasts, streamers, YouTuber commentary shows (e.g., Podcast and Chill / MacG, Spreading Humours, Open Chats, L-Tido, Penuel, Sonwabile, Read The Room), "
                "and brief 3-6 second movie-tinted FLASHBACK cutaways or X/Twitter/TikTok/Instagram reference clips are ALLOWED transformative commentary and MUST NOT be flagged as copyright network footage.\n"
                "2) has_copyrighted_music_or_song_playback (boolean): Set true if >4s of commercial copyrighted music, music video audio, DJ mix, or singing performance plays continuously (Content ID risk). Original subtle ambient/groove beds under speech are ALLOWED.\n"
                "3) has_clipper_hub_or_reupload_branding (boolean): Set true if third-party clipper/reupload channel watermarks, handles, or logos appear (e.g., Sip & Relax, Eish Trends TV, Daily Scoop, SA Streams, SA's Top Ghost, Rewind Streams, Glitch Africa).\n"
                "4) reused_content_risk (boolean): Set true if this fails YouTube 2025/2026 YPP Reused Content / Inauthentic Content policy — i.e. a continuous raw podcast/stream dump with minimal visual transformation, no multi-source synthesis/cutaways, and no analytical editorial framing.\n"
                "5) fails_mute_test (boolean): Set true if muting the audio and ignoring captions leaves a viewer watching an unedited single-source podcast/stream clip for long uninterrupted stretches without visual receipts, analytical cards, act transitions, or dynamic reframing.\n"
                "6) max_uninterrupted_source_clip_s (number): Estimate the longest continuous uninterrupted stretch in seconds of a single raw source video without a cutaway receipt, tweet/fan/editorial card, act transition card, or camera angle cut. Flag > 38 seconds.\n"
                "7) has_minor_or_ad_suitability_risk (boolean): Set true for underage/minor relationship exploitation claims (e.g. schoolgirls/Grade 11 engaged to older adults), self-harm/sleeping-pill overdose discussion, or graphic violence.\n"
                "8) has_product_promo_or_sponsor_read (boolean): ANY creator pitching, demonstrating, or holding skincare, hair, "
                "wigs, merch, or personal products; OR saying 'sponsored by', 'use my code', 'link in description', 'place your order', "
                "'WhatsApp me' before or during the episode.\n"
                "9) has_raw_youtuber_intro_or_off_topic_filler (boolean): ANY clip opening with raw 'Hey guys welcome back to my channel', "
                "vlog errands, incoherent gibberish, >25s dead boring filler, OR stitched clips talking about unrelated subjects.\n"
                "10) title_matches_content (boolean): true ONLY if the video actually delivers what the Published Title promises.\n"
                "11) watchability_score (integer 0-100): harsh score as a real Mzansi viewer clicking from Home/Browse "
                "(>=74 ONLY if sharp hook, zero promos, zero broadcast copyright footage, transformative multi-source/receipt breakdown, engaging drama/debate, clean pacing & captions; "
                "score < 55 for faceless robotic text-to-speech (TTS) narration over screen-recorded TikTok lives).\n"
                "Required JSON keys: approved (boolean), watchability_score (integer), "
                "has_copyright_network_or_netflix_footage (boolean), has_copyrighted_music_or_song_playback (boolean), "
                "has_clipper_hub_or_reupload_branding (boolean), reused_content_risk (boolean), fails_mute_test (boolean), "
                "max_uninterrupted_source_clip_s (number), has_minor_or_ad_suitability_risk (boolean), "
                "has_product_promo_or_sponsor_read (boolean), has_raw_youtuber_intro_or_off_topic_filler (boolean), "
                "title_matches_content (boolean), findings (array of {timestamp_s: number, issue: string}), summary (string <= 200 chars)."
            )

        pairs = klippingsa_gemini_pool.iter_active_pairs()
        if not pairs:
            return {
                "passed": False,
                "approved": False,
                "watchability_score": 0,
                "failure_codes": ["WATCHDOG_AUDIT_UNAVAILABLE"],
                "findings": [],
                "summary": "No active Gemini pool keys available for external watchdog audit.",
                "model_used": None,
            }

        if avoid_key:
            pairs = sorted(pairs, key=lambda row: 0 if row[1] != avoid_key else 1)

        n_keys = max(1, len(klippingsa_gemini_pool.get_api_keys()))
        parsed_resp: dict[str, Any] | None = None
        used_model: str | None = None

        for model, cur_key, k_idx in pairs:
            if not klippingsa_gemini_pool.is_pair_active(model, cur_key):
                continue
            vpart: dict[str, Any] | None = None
            if needs_upload:
                if cur_key not in uploaded_by_key:
                    try:
                        fobj = _upload_proxy_resumable(proxy_path, cur_key)
                        if fobj and fobj.get("uri"):
                            uploaded_by_key[cur_key] = fobj
                    except urllib.error.HTTPError as u_err:
                        if u_err.code in (401, 402, 403):
                            klippingsa_gemini_pool.mark_key_dead(cur_key)
                            continue
                    except Exception:
                        pass
                fobj_k = uploaded_by_key.get(cur_key)
                if fobj_k and fobj_k.get("uri"):
                    vpart = {"fileData": {"mimeType": "video/mp4", "fileUri": str(fobj_k["uri"])}}
                else:
                    klippingsa_gemini_pool.mark_pair_cooldown(model, cur_key, 60.0)
                    continue
            else:
                if inline_b64 is None:
                    inline_b64 = base64.b64encode(proxy_path.read_bytes()).decode("ascii")
                vpart = {"inlineData": {"mimeType": "video/mp4", "data": inline_b64}}

            gen_cfg: dict[str, Any] = {
                "temperature": 0.1,
                "maxOutputTokens": 2048,
                "responseMimeType": "application/json",
            }
            if model not in ("gemini-3.8-flash", "gemini-3.7-flash"):
                gen_cfg["thinkingConfig"] = {"thinkingLevel": "LOW"}

            req_timeout = 45.0 if model in ("gemini-3.8-flash", "gemini-3.7-flash") else 120.0
            body_obj = {
                "contents": [{"parts": [{"text": prompt}, vpart]}],
                "generationConfig": gen_cfg,
            }
            stripped_think = False
            for _attempt in range(2):
                req = urllib.request.Request(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    data=json.dumps(body_obj).encode("utf-8"),
                    headers={"Content-Type": "application/json", "x-goog-api-key": cur_key},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=req_timeout) as conn:
                        raw = json.load(conn)
                    txt = klippingsa_gemini_pool.extract_text(raw)
                    m_json = re.search(r"\{.*\}", txt, re.S) if txt else None
                    cand = json.loads(m_json.group(0) if m_json else txt)
                    if isinstance(cand, list) and len(cand) == 1 and isinstance(cand[0], dict):
                        cand = cand[0]
                    if not isinstance(cand, dict) or "watchability_score" not in cand:
                        raise ValueError("Invalid watchdog JSON shape")
                    parsed_resp = cand
                    used_model = model
                    klippingsa_gemini_pool.advance_rr(model, n_keys, used_index_1based=k_idx)
                    break
                except urllib.error.HTTPError as err:
                    if err.code == 400 and not stripped_think and "thinkingConfig" in body_obj.get("generationConfig", {}):
                        stripped_think = True
                        body_obj = {
                            "contents": body_obj["contents"],
                            "generationConfig": {k: v for k, v in body_obj["generationConfig"].items() if k != "thinkingConfig"},
                        }
                        continue
                    if err.code in (401, 402, 403):
                        klippingsa_gemini_pool.mark_key_dead(cur_key)
                    elif err.code == 404:
                        klippingsa_gemini_pool.mark_pair_cooldown(model, cur_key, 3600.0)
                    elif err.code == 429:
                        klippingsa_gemini_pool.mark_pair_cooldown(model, cur_key, 60.0)
                    else:
                        klippingsa_gemini_pool.mark_pair_cooldown(model, cur_key, 180.0)
                    break
                except (OSError, ValueError, TimeoutError):
                    klippingsa_gemini_pool.mark_pair_cooldown(model, cur_key, 180.0)
                    break
            if parsed_resp is not None:
                break

        if parsed_resp is None:
            return {
                "passed": False,
                "approved": False,
                "watchability_score": 0,
                "failure_codes": ["WATCHDOG_AUDIT_UNAVAILABLE"],
                "findings": [],
                "summary": "All external watchdog model/key attempts failed.",
                "model_used": None,
            }

        approved = bool(parsed_resp.get("approved") is True)
        score = int(parsed_resp.get("watchability_score") or 0)
        has_copy = bool(parsed_resp.get("has_copyright_network_or_netflix_footage") is True)
        has_music = bool(parsed_resp.get("has_copyrighted_music_or_song_playback") is True)
        has_clipper_brand = bool(parsed_resp.get("has_clipper_hub_or_reupload_branding") is True)
        reused_risk = bool(parsed_resp.get("reused_content_risk") is True)
        fails_mute = bool(parsed_resp.get("fails_mute_test") is True)
        try:
            max_uninterrupted = float(parsed_resp.get("max_uninterrupted_source_clip_s") or 0.0)
        except (TypeError, ValueError):
            max_uninterrupted = 0.0
        has_ad_risk = bool(parsed_resp.get("has_minor_or_ad_suitability_risk") is True)
        has_promo = bool(parsed_resp.get("has_product_promo_or_sponsor_read") is True)
        has_intro = bool(parsed_resp.get("has_raw_youtuber_intro_or_off_topic_filler") is True)
        title_ok = bool(parsed_resp.get("title_matches_content") is not False)

        failure_codes: list[str] = []
        if has_copy:
            failure_codes.append("WATCHDOG_COPYRIGHT_NETWORK_FOOTAGE")
        if has_music:
            failure_codes.append("WATCHDOG_COPYRIGHTED_MUSIC")
        if has_clipper_brand:
            failure_codes.append("WATCHDOG_CLIPPER_HUB_BRANDING")
        if reused_risk:
            failure_codes.append("WATCHDOG_REUSED_CONTENT_RISK")
        if fails_mute:
            failure_codes.append("WATCHDOG_FAILS_MUTE_TEST")
        if max_uninterrupted > 38.0:
            failure_codes.append(f"WATCHDOG_UNINTERRUPTED_CLIP_TOO_LONG_{int(round(max_uninterrupted))}S")
        if has_ad_risk:
            failure_codes.append("WATCHDOG_AD_SUITABILITY_RISK")
        if has_promo:
            failure_codes.append("WATCHDOG_PRODUCT_PROMO_OR_SPONSOR")
        if has_intro:
            failure_codes.append("WATCHDOG_RAW_INTRO_OR_FILLER")
        if not title_ok:
            failure_codes.append("WATCHDOG_TITLE_MISMATCH")
        if score < 74:
            failure_codes.append(f"WATCHDOG_LOW_WATCHABILITY_{score}")
        if not approved and not failure_codes:
            failure_codes.append("WATCHDOG_NOT_APPROVED")

        passed = bool(approved and score >= 74 and not failure_codes)
        return {
            "passed": passed,
            "approved": approved,
            "watchability_score": score,
            "has_copyright_network_or_netflix_footage": has_copy,
            "has_copyrighted_music_or_song_playback": has_music,
            "has_clipper_hub_or_reupload_branding": has_clipper_brand,
            "reused_content_risk": reused_risk,
            "fails_mute_test": fails_mute,
            "max_uninterrupted_source_clip_s": round(max_uninterrupted, 2),
            "has_minor_or_ad_suitability_risk": has_ad_risk,
            "has_product_promo_or_sponsor_read": has_promo,
            "has_raw_youtuber_intro_or_off_topic_filler": has_intro,
            "title_matches_content": title_ok,
            "failure_codes": failure_codes,
            "findings": list(parsed_resp.get("findings") or [])[:8],
            "summary": str(parsed_resp.get("summary") or "")[:240],
            "model_used": used_model,
        }
    finally:
        _cleanup_uploaded_files(uploaded_by_key)
        if owns_proxy and proxy_path is not None:
            proxy_path.unlink(missing_ok=True)


def evaluate_ypp_structural_compliance(
    *,
    total_duration_s: float,
    distinct_source_ids: list[str] | set[str],
    video_receipts: list[dict[str, Any]] | None = None,
    social_cards: list[dict[str, Any]] | None = None,
    person_cutouts: list[dict[str, Any]] | None = None,
    emphasis_zoom_windows: list[dict[str, Any]] | None = None,
    segments: list[dict[str, Any]] | None = None,
    has_spoken_commentary: bool | None = None,
    max_uninterrupted_s: float = 38.0,
    min_transformative_overlays: int = 2,
) -> dict[str, Any]:
    """Deterministic pre-render/pre-upload YPP Reused Content & Mute-Test structural gate."""
    dur = max(0.0, float(total_duration_s or 0.0))
    primary_sources = {str(s).strip() for s in (distinct_source_ids or ()) if str(s).strip()}
    ext_receipt_sources: set[str] = set()
    intervals: list[tuple[float, float]] = []

    spoken_commentary = bool(has_spoken_commentary)
    seg_cursor = 0.0
    for seg in (segments or ()):
        if not isinstance(seg, dict):
            continue
        if seg.get("narration_path") or seg.get("narration_text"):
            spoken_commentary = True
        os_t = seg.get("output_start")
        oe_t = seg.get("output_end")
        if isinstance(os_t, (int, float)) and isinstance(oe_t, (int, float)) and float(oe_t) > float(os_t):
            s_cur, e_cur = float(os_t), float(oe_t)
            seg_cursor = max(seg_cursor, e_cur)
        else:
            seg_d = 0.0
            n_p = seg.get("narration_path")
            if n_p and Path(str(n_p)).is_file():
                try:
                    import wave
                    with wave.open(str(n_p), "rb") as _wf:
                        seg_d = float(_wf.getnframes()) / max(1.0, float(_wf.getframerate()))
                except Exception:
                    seg_d = 0.0
            if seg_d <= 0.1:
                try:
                    seg_d = max(0.0, float(seg.get("source_end") or 0.0) - float(seg.get("source_start") or 0.0))
                except (TypeError, ValueError):
                    seg_d = 0.0
            s_cur, e_cur = seg_cursor, min(dur, seg_cursor + seg_d)
            seg_cursor = e_cur
        if e_cur > s_cur:
            # Boundary transitions (cold open / act switches) act as structural visual breaks
            intervals.append((max(0.0, s_cur), min(dur, s_cur + 2.0)))
            if seg.get("narration_path") or seg.get("is_commentary_bridge"):
                intervals.append((max(0.0, s_cur), min(dur, e_cur)))

    for vr in (video_receipts or ()):
        if not isinstance(vr, dict):
            continue
        s0 = float(vr.get("start") if vr.get("start") is not None else (vr.get("trigger_time_s") or 0.0))
        d0 = max(1.0, float(vr.get("duration_s") or 4.5))
        e0 = float(vr.get("end") if vr.get("end") is not None else (s0 + d0))
        if e0 > s0:
            intervals.append((max(0.0, s0), min(dur, e0)))
        svid = str(
            vr.get("source_video_id")
            or vr.get("source_url")
            or vr.get("source_channel")
            or vr.get("id")
            or ""
        ).strip()
        if svid and svid not in primary_sources:
            ext_receipt_sources.add(svid)

    editorial_count = 0
    for sc in (social_cards or ()):
        if not isinstance(sc, dict):
            continue
        s0 = float(sc.get("trigger_time_s") or 0.0)
        d0 = max(1.0, float(sc.get("duration_s") or 4.2))
        intervals.append((max(0.0, s0), min(dur, s0 + d0)))
        ck = str(sc.get("card_kind") or "").strip()
        if ck in ("editorial_callout", "context_callout", "tweet_receipt", "fan_comment"):
            editorial_count += 1

    for pc in (person_cutouts or ()):
        if not isinstance(pc, dict):
            continue
        s0 = float(pc.get("trigger_time_s") or 0.0)
        d0 = max(1.0, float(pc.get("duration_s") or 3.0))
        intervals.append((max(0.0, s0), min(dur, s0 + d0)))

    # Digital zoom pulses (emphasis_zoom_windows) do NOT count as breaking uninterrupted raw footage
    # under YPP Reused Content / Mute Test evaluation.
    zoom_count = sum(1 for zw in (emphasis_zoom_windows or ()) if isinstance(zw, dict))

    intervals.sort(key=lambda pair: (pair[0], pair[1]))
    merged: list[list[float]] = []
    for s0, e0 in intervals:
        if e0 <= s0:
            continue
        if merged and s0 <= merged[-1][1] + 0.5:
            merged[-1][1] = max(merged[-1][1], e0)
        else:
            merged.append([s0, e0])

    max_gap = 0.0
    cursor = 0.0
    for s0, e0 in merged:
        if s0 > cursor:
            max_gap = max(max_gap, s0 - cursor)
        cursor = max(cursor, e0)
    if dur > cursor:
        max_gap = max(max_gap, dur - cursor)

    transformative_ops = len(video_receipts or ()) + editorial_count + len(person_cutouts or ())
    reasons: list[str] = []
    if len(primary_sources) < 2 and not spoken_commentary and len(ext_receipt_sources) < 2:
        reasons.append("YPP_SINGLE_SOURCE_REUSED_RISK")
    if dur >= 90.0 and transformative_ops < min_transformative_overlays:
        reasons.append(f"YPP_INSUFFICIENT_EDITORIAL_TRANSFORMATION_{transformative_ops}")
    if dur >= 90.0 and max_gap > max_uninterrupted_s:
        reasons.append(f"YPP_UNINTERRUPTED_CLIP_TOO_LONG_{int(round(max_gap))}S")

    return {
        "passed": len(reasons) == 0,
        "reasons": reasons,
        "distinct_primary_sources": len(primary_sources),
        "distinct_external_sources": len(ext_receipt_sources),
        "has_spoken_commentary": spoken_commentary,
        "transformative_ops": transformative_ops,
        "emphasis_zoom_count": zoom_count,
        "max_uninterrupted_gap_s": round(max_gap, 2),
    }


def audit_rendered_short_video(
    rendered_path: Path,
    *,
    title: str,
    publisher: str,
    source_title: str = "",
    temp_dir: Path | None = None,
    avoid_key: str | None = None,
) -> dict[str, Any]:
    """Audit a rendered 9:16 Short via the external Gemini watchdog for commercial music, minor/ad suitability, and YPP risk."""
    res = audit_rendered_long_video(
        rendered_path,
        title=title,
        publisher=publisher,
        source_titles=[source_title] if source_title else None,
        story_mode="short",
        distinct_source_count=1,
        temp_dir=temp_dir,
        avoid_key=avoid_key,
    )
    if res.get("failure_codes") == ["WATCHDOG_AUDIT_UNAVAILABLE"]:
        return res
    short_codes = [
        c for c in (res.get("failure_codes") or [])
        if not c.startswith("WATCHDOG_UNINTERRUPTED_CLIP_TOO_LONG_")
        and not c.startswith("WATCHDOG_LOW_WATCHABILITY_")
    ]
    score = int(res.get("watchability_score") or 0)
    if score < 70:
        short_codes.append(f"WATCHDOG_LOW_WATCHABILITY_{score}")
    if not res.get("approved") and not short_codes:
        short_codes.append("WATCHDOG_NOT_APPROVED")
    return {
        **res,
        "failure_codes": short_codes,
        "passed": bool(res.get("approved") and score >= 70 and not short_codes),
    }
