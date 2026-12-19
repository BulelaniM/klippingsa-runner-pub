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


def _probe_video_dimensions(video_path: Path) -> tuple[int, int]:
    """Probe width and height via ffprobe; return (0, 0) cleanly if unavailable."""
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height", "-of", "json", str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            data = json.loads(proc.stdout)
            streams = data.get("streams") or []
            if streams:
                w = int(streams[0].get("width") or 0)
                h = int(streams[0].get("height") or 0)
                if w > 0 and h > 0:
                    return w, h
    except Exception:
        pass
    return 0, 0


def _build_watchdog_proxy(video_path: Path, *, temp_dir: Path | None = None) -> tuple[Path, bool]:
    """Encode an orientation-aware crisp 480p 10fps 96kbps-audio proxy for watchdog inspection."""
    src = Path(video_path)
    src_w, src_h = _probe_video_dimensions(src)
    is_portrait = src_h > src_w > 0
    pw, ph = (480, 854) if is_portrait else (854, 480)
    out_dir = Path(temp_dir) if temp_dir is not None else Path(tempfile.gettempdir())
    out_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="klippingsa_wd_", suffix=".mp4", dir=str(out_dir))
    os.close(fd)
    proxy = Path(tmp_name)
    proc = subprocess.run(
        [
            "ffmpeg", "-nostdin", "-y", "-v", "error",
            "-i", str(src),
            "-vf", f"scale={pw}:{ph}:force_original_aspect_ratio=decrease,pad={pw}:{ph}:(ow-iw)/2:(oh-ih)/2:black",
            "-r", "10",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
            "-maxrate", "700k", "-bufsize", "1400k",
            "-c:a", "aac", "-b:a", "96k", "-ac", "1",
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


_SHORT_THESIS_NOUN_INVERSION_RE = re.compile(
    r"\b(?:MY|YOUR|HIS|HER|THEIR|OUR)\s+(?:IS|ARE|WAS|WERE)\b",
    re.IGNORECASE,
)
_SHORT_THESIS_BROKEN_PREFIX_RE = re.compile(
    r"^\s*(?:ENEMY|POVERTY|MONEY|LOVE|DRAMA|STORY|TRUTH|LIFE|TIME|ROAST)\s*[:•]",
    re.IGNORECASE,
)
_CHOPPED_HEADLINE_FRAGMENTS = frozenset({
    "THI", "THIN", "SEQUENC", "SEQUE", "SEQ", "PERSPECTI", "PERSPEC",
    "CORROBOR", "CORROBORAT", "CORROBORATI", "CONTRADIC", "CONTRADICT",
    "TIMEL", "TIMELI", "BACKST", "BACKSTO", "BREAKD", "BREAKDO",
    "RECEIP", "COMMENTA", "INVESTIG", "STORYLI", "REACTION", "AUDI",
})
_VALID_SHORT_TAIL_TOKENS = frozenset({
    "SA", "ZA", "X", "TV", "DJ", "PT", "VS", "UK", "US", "NO", "OK",
    "ON", "IN", "AT", "TO", "BY", "UP", "SO", "IT", "IS", "OF", "OR",
    "IF", "AS", "MY", "HE", "WE", "GO", "DO", "BE",
})
_FALLBACK_SA_ENTITIES: tuple[str, ...] = (
    "Nota Baloyi", "MacG", "Sol Phenduka", "Cyan Boujee", "Ghost Hlubi",
    "Shebeshxt", "Lasizwe", "Cassper Nyovest", "DJ Maphorisa", "Minnie Dlamini",
    "Bonang Matheba", "L-Tido", "Sonwabile", "Slik Talk", "Mpho Popps",
    "Berita", "DJ Zinhle", "Prince Kaybee", "Kabza De Small", "Pearl Thusi",
    "Banele Ndaba", "Steve Biko", "Steve Bantu Biko", "Brandy", "DJ Shimza",
    "Shimza", "Sjava", "Makhadzi", "Boity Thulo", "Boity", "Khanyi Mbau",
    "Kelly Khumalo", "Nadia Nakai", "Priddy Ugly", "Bontle Modiselle",
    "Mihlali Ndamase", "Tyla", "Nasty C", "A-Reece", "Emtee", "Big Zulu",
    "Kwesta", "Focalistic", "DBN Gogo", "Uncle Waffles", "Kelvin Momo",
    "Oscar Mbo", "Young Stunna", "Zee Nxumalo", "Robot Boii", "Sizwe Dhlomo",
    "Anele Mdoda", "Pabi Cooper", "Dineo Ranaka", "Thando Thabethe",
    "Gogo Maweni", "Faith Nketsi", "Ntsiki Mazwai", "Phil Mphela", "Seemah",
    "Yanda Woods", "Mohau", "Lamiez Holworthy", "Khuli Chana", "Black Coffee",
    "Enhle Mbali", "Lerato Kganyago", "Moozlie", "Kamo Mphela",
)


def run_deterministic_pre_watchdog_qa(
    *,
    is_short: bool,
    title: str = "",
    topic_anchor: str = "",
    transcript_text: str = "",
    cards_meta: list[dict[str, Any]] | None = None,
    short_framing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministic pre-watchdog QA catching cross-topic entity leaks, mid-word card clips, corrupt PNGs, and Short thesis inversions."""
    try:
        from klippingsa_receipts_engine import _KNOWN_SA_ENTITIES as _engine_entities
        known_entities = tuple(_engine_entities)
    except Exception:
        known_entities = _FALLBACK_SA_ENTITIES

    has_wrong_entity = False
    has_ui_collision = False
    has_bad_attr_tone = False
    findings: list[dict[str, Any]] = []
    failure_codes: list[str] = []
    repair_hint = "none"

    if is_short:
        thesis = ""
        if isinstance(short_framing, dict):
            thesis = str(short_framing.get("short_editorial_thesis") or "").strip()
        if thesis and (
            _SHORT_THESIS_NOUN_INVERSION_RE.search(thesis)
            or _SHORT_THESIS_BROKEN_PREFIX_RE.search(thesis)
        ):
            has_ui_collision = True
            has_bad_attr_tone = True
            repair_hint = "strip_inserts_and_rerender"
            findings.append({
                "timestamp_s": 0.0,
                "issue": f"Broken Short top thesis grammar/inversion detected: '{thesis}'.",
            })
    else:
        ctx_blob = f"{title} {topic_anchor} {transcript_text}".strip().casefold()
        for idx, card in enumerate(cards_meta or ()):
            if not isinstance(card, dict):
                continue
            trig = float(card.get("trigger_time_s", 0.0) or 0.0)
            head_raw = str(card.get("headline") or card.get("title") or "").strip()
            body_raw = str(card.get("body") or card.get("text") or "").strip()
            card_blob = f"{head_raw} {body_raw}".casefold()

            if ctx_blob and card_blob.strip():
                for ent in known_entities:
                    e_low = ent.casefold()
                    if (
                        len(e_low) >= 4
                        and re.search(rf"\b{re.escape(e_low)}\b", card_blob)
                        and not re.search(rf"\b{re.escape(e_low)}\b", ctx_blob)
                    ):
                        has_wrong_entity = True
                        repair_hint = "drop_bad_receipts_and_rerender"
                        findings.append({
                            "timestamp_s": round(trig, 2),
                            "issue": f"Cross-topic celebrity leak '{ent}' in card #{idx + 1}: '{head_raw or body_raw[:60]}'.",
                        })
                        break

            if head_raw:
                last_tok = re.split(r"\s+", head_raw.strip())[-1] if head_raw.strip() else ""
                last_alpha = re.sub(r"[^A-Za-z0-9]", "", last_tok).upper()
                trailing_punct = bool(re.search(r"[:\-•,;]\s*$", head_raw))
                chopped_frag = last_alpha in _CHOPPED_HEADLINE_FRAGMENTS
                suspicious_stub = (
                    len(head_raw) >= 30
                    and len(last_alpha) in (1, 2)
                    and not last_alpha.isdigit()
                    and last_alpha not in _VALID_SHORT_TAIL_TOKENS
                )
                if trailing_punct or chopped_frag or suspicious_stub:
                    has_ui_collision = True
                    if repair_hint == "none":
                        repair_hint = "drop_bad_receipts_and_rerender"
                    findings.append({
                        "timestamp_s": round(trig, 2),
                        "issue": f"Truncated/mid-word card headline detected: '{head_raw}'.",
                    })

            c_path_str = str(card.get("card_path") or "").strip()
            if c_path_str:
                c_path = Path(c_path_str)
                bad_png = (not c_path.is_file()) or (c_path.stat().st_size < 64)
                if not bad_png:
                    try:
                        from PIL import Image
                        with Image.open(c_path) as im_chk:
                            im_chk.verify()
                    except Exception:
                        bad_png = True
                if bad_png:
                    has_ui_collision = True
                    if repair_hint == "none":
                        repair_hint = "drop_bad_receipts_and_rerender"
                    findings.append({
                        "timestamp_s": round(trig, 2),
                        "issue": f"Missing or corrupt rendered card PNG: '{c_path_str}'.",
                    })

    if has_wrong_entity:
        failure_codes.append("WATCHDOG_WRONG_ENTITY_OR_RECEIPT")
    if has_ui_collision:
        failure_codes.append("WATCHDOG_UI_TRUNCATION_OR_COLLISION")
    if has_bad_attr_tone:
        failure_codes.append("WATCHDOG_BAD_ATTRIBUTION_OR_TONE")

    return {
        "passed": len(failure_codes) == 0,
        "has_wrong_entity_or_bad_receipt": has_wrong_entity,
        "has_truncated_ui_or_text_collision": has_ui_collision,
        "has_bad_attribution_or_tone_mismatch": has_bad_attr_tone,
        "repair_hint": repair_hint,
        "findings": findings[:8],
        "failure_codes": failure_codes,
    }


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
    cards_meta: list[dict[str, Any]] | None = None,
    topic_anchor: str = "",
    transcript_text: str = "",
    short_framing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run an independent adversarial cold-viewer, YPP Reused Content, & copyright/sponsor audit on the rendered MP4."""
    src_path = Path(video_path)
    if not src_path.is_file():
        return {
            "passed": False,
            "approved": False,
            "watchability_score": 0,
            "receipts_quality_score": 0,
            "has_wrong_entity_or_bad_receipt": False,
            "has_truncated_ui_or_text_collision": False,
            "has_bad_attribution_or_tone_mismatch": False,
            "has_desynced_captions_or_midword_cut": False,
            "has_tts_mispronunciation_or_bad_crop": False,
            "repair_hint": "reject_clip",
            "learned_entity_mismatches": {},
            "learned_pronunciations": {},
            "learned_asr_corrections": {},
            "learned_editorial_rules": [],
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
                "ZERO voiceover/narration on Shorts is an INTENTIONAL KlippingSA editorial requirement — DO NOT penalize absence of voiceover. "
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
                "11) receipts_quality_score (integer 0-10): score graphic cards, B-roll/photo receipts, emojis/fonts, and overlay clarity (0-5 = sloppy/off-topic/broken tofu glyphs/wrong faces; 6-10 = clean/accurate).\n"
                "ADVERSARIAL QUALITY & ENTITY DEFECT GATES (set true + explain in findings + suggest learned fixes whenever spotted):\n"
                "12) has_wrong_entity_or_bad_receipt (boolean): true if ANY photo/cutout/badge/insert/card shows the wrong person/namesake (e.g. Shabba Ranks for SA Shabba, Prince Kaybee for Prince Akeem, random unidentified man, fake 'Account Verified' badge, generic stock protest), DUPLICATE cards/comments appearing more than once, OR unrelated clickbait YouTube flashback thumbnails (e.g. political/sports banners like THE DA OUTSMARTED or BOTSWANA on entertainment drama).\n"
                "13) has_truncated_ui_or_text_collision (boolean): true if card/banner text clips mid-word/box edge, contains '[]' tofu emojis, collides over embedded tweets/faces, shows double/stacked subtitles (burning KlippingSA body captions over burned-in source captions), OR displays broken top gold-tag grammar like 'ENEMY: MY IS POVERTY'.\n"
                "14) has_bad_attribution_or_tone_mismatch (boolean): true if show attribution or host identity is wrong (e.g. 'Spreading Humours' on a MacG Podcast and Chill/Roast clip, framing show host as an outsider, calling non-speaker Shabba the speaker), top thesis has broken noun inversion like 'ENEMY: MY IS POVERTY', tautology card repeats headline verbatim, or sensitive story has jokey 'FAIR OR CAP?' outro.\n"
                "15) has_desynced_captions_or_midword_cut (boolean): true if subtitles are out-of-sync, misspell SA names (e.g. Shaba vs Shabba, Juju vs Dudu, Melisa vs Moet), or audio starts/ends mid-thought or mid-word.\n"
                "16) has_tts_mispronunciation_or_bad_crop (boolean): true if 9:16 crop drifts onto empty desk/table logo instead of the active speaker's face (especially tail frames), shows 3-panel vertically tiled duplicate frames with white/black horizontal divider bars, or narrator/VO mispronounces SA names.\n"
                "17) watchability_score (integer 0-100): score harshly as a real Mzansi Shorts viewer (>=76 ONLY if sharp hook, clean framing on active speaker, synced accurate captions, accurate attribution/outro, and clean inserts).\n"
                "Required JSON keys: approved (boolean), watchability_score (integer), receipts_quality_score (integer 0-10), "
                "has_copyright_network_or_netflix_footage (boolean), has_copyrighted_music_or_song_playback (boolean), "
                "has_clipper_hub_or_reupload_branding (boolean), reused_content_risk (boolean), fails_mute_test (boolean), "
                "max_uninterrupted_source_clip_s (number), has_minor_or_ad_suitability_risk (boolean), "
                "has_product_promo_or_sponsor_read (boolean), has_raw_youtuber_intro_or_off_topic_filler (boolean), "
                "title_matches_content (boolean), has_wrong_entity_or_bad_receipt (boolean), "
                "has_truncated_ui_or_text_collision (boolean), has_bad_attribution_or_tone_mismatch (boolean), "
                "has_desynced_captions_or_midword_cut (boolean), has_tts_mispronunciation_or_bad_crop (boolean), "
                "repair_hint (one of: 'none', 'drop_bad_receipts_and_rerender', 'resynthesize_tts_and_rerender', 'strip_inserts_and_rerender', 'reject_clip'), "
                "learned_entity_mismatches (object mapping entity->array of wrong subjects spotted), "
                "learned_pronunciations (object mapping word->phonetic spelling), "
                "learned_asr_corrections (object mapping wrong_caption->right_caption), "
                "learned_editorial_rules (array of short preventive rules), "
                "findings (array of {timestamp_s: number, issue: string}), summary (string <= 200 chars)."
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
                "11) receipts_quality_score (integer 0-10): score cutaway receipts, cutouts, tweet cards, and press snippets (0-5 if off-topic promo like Chillers Lager, wrong person like Shabba Ranks or random yellow-tie man, circular filler questions, tofu boxes, or colliding overlays; >=6 if accurate and grounded).\n"
                "ADVERSARIAL QUALITY & ENTITY DEFECT GATES (set true + explain + suggest learned fixes whenever spotted):\n"
                "12) has_wrong_entity_or_bad_receipt (boolean): true if ANY receipt/cutout/card shows the wrong person/namesake (Shabba Ranks for SA Shabba, Prince Kaybee for Prince Akeem, wrong Eddie Murphy headshot), unrelated SA celebrity names inside VIEWPOINT/ANGLE cards (e.g. Pearl Thusi inside a Brandy episode), DUPLICATE fan comments or duplicate slang/callout cards appearing twice in the video (WATCHDOG_WRONG_ENTITY_OR_RECEIPT), off-topic promo snippets, unrelated clickbait YouTube flashback thumbnails (e.g. 'THE DA OUTSMARTED EVERYONE!', 'BOTSWANA', political/sports banners on entertainment drama), fake 'Account Verified', or stock protest photos.\n"
                "13) has_truncated_ui_or_text_collision (boolean): true if Analyst Desk or callout card text clips on the right edge or chops mid-word/sentence (e.g. '5 THI', 'SEQUENC') or overflows its box, tweet cards have '[]' tofu emojis, cards collide over embedded tweets/faces, OR double/stacked subtitles appear.\n"
                "14) has_bad_attribution_or_tone_mismatch (boolean): true if publisher attribution is wrong, show hosts are misidentified/treated as outsiders (e.g. treating Read The Room host Phil Mphela as an outsider), or editorial cards ask empty circular questions.\n"
                "15) has_desynced_captions_or_midword_cut (boolean): true if captions desync, misspell SA names, or speakers are cut mid-sentence / mid-word before commentary bridge chapter breaks.\n"
                "16) has_tts_mispronunciation_or_bad_crop (boolean): true if host commentary TTS mispronounces SA names/titles (e.g. 'Mackie' for 'MacG', 'Whitney Y AI', 'leddy') or focus crops drift onto empty desk/miss speakers.\n"
                "17) watchability_score (integer 0-100): harsh score as a real Mzansi viewer clicking from Home/Browse "
                "(>=78 ONLY if sharp hook, zero promos, zero broadcast copyright footage, transformative multi-source/receipt breakdown with accurate entities & crisp TTS/captions, and receipts_quality_score >= 6).\n"
                "Required JSON keys: approved (boolean), watchability_score (integer), receipts_quality_score (integer 0-10), "
                "has_copyright_network_or_netflix_footage (boolean), has_copyrighted_music_or_song_playback (boolean), "
                "has_clipper_hub_or_reupload_branding (boolean), reused_content_risk (boolean), fails_mute_test (boolean), "
                "max_uninterrupted_source_clip_s (number), has_minor_or_ad_suitability_risk (boolean), "
                "has_product_promo_or_sponsor_read (boolean), has_raw_youtuber_intro_or_off_topic_filler (boolean), "
                "title_matches_content (boolean), has_wrong_entity_or_bad_receipt (boolean), "
                "has_truncated_ui_or_text_collision (boolean), has_bad_attribution_or_tone_mismatch (boolean), "
                "has_desynced_captions_or_midword_cut (boolean), has_tts_mispronunciation_or_bad_crop (boolean), "
                "repair_hint (one of: 'none', 'drop_bad_receipts_and_rerender', 'resynthesize_tts_and_rerender', 'strip_inserts_and_rerender', 'reject_clip'), "
                "learned_entity_mismatches (object mapping entity->array of wrong subjects), "
                "learned_pronunciations (object mapping word->phonetic), "
                "learned_asr_corrections (object mapping wrong_caption->right_caption), "
                "learned_editorial_rules (array of short preventive rules), "
                "findings (array of {timestamp_s: number, issue: string}), summary (string <= 200 chars)."
            )

        _WD_MODEL_ORDER = (
            "gemini-3.8-flash",
            "gemini-3.7-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash",
            "gemini-3-flash-preview",
            "gemini-2.5-flash",
        )

        pairs = klippingsa_gemini_pool.iter_active_pairs()
        has_non_lite_flash = any(
            "flash-lite" not in str(m or "").lower()
            and any(pref == str(m or "").strip().lower() for pref in _WD_MODEL_ORDER)
            for m, _k, _i in (pairs or ())
        )
        if not has_non_lite_flash and not os.environ.get("PYTEST_CURRENT_TEST"):
            cooldown_map = getattr(klippingsa_gemini_pool, "_COOLDOWN_MODEL_KEY", None)
            get_active_fn = getattr(klippingsa_gemini_pool, "get_active_api_keys", None)
            if isinstance(cooldown_map, dict) and callable(get_active_fn):
                active_keys = get_active_fn() or []
                now_wd = time.monotonic()
                shortest_wait: float | None = None
                for m_pref in _WD_MODEL_ORDER:
                    for k_chk in active_keys:
                        u_chk = float(cooldown_map.get((m_pref, k_chk), 0.0) or 0.0)
                        rem = u_chk - now_wd
                        if 0.0 < rem <= 25.0 and (shortest_wait is None or rem < shortest_wait):
                            shortest_wait = rem
                if shortest_wait is not None:
                    time.sleep(min(22.0, shortest_wait + 0.5))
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

        def _wd_pair_rank(row: tuple[str, str, int]) -> tuple[int, int]:
            m_low = str(row[0] or "").strip().lower()
            k_rank = 1 if (avoid_key and row[1] == avoid_key) else 0
            if "flash-lite" in m_low:
                return (7, k_rank)
            for m_idx, pref in enumerate(_WD_MODEL_ORDER):
                if m_low == pref:
                    return (m_idx, k_rank)
            if "flash" in m_low:
                return (6, k_rank)
            return (8, k_rank)

        pairs = sorted(pairs, key=_wd_pair_rank)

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
                gen_cfg["thinkingConfig"] = {"thinkingLevel": "MEDIUM"}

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
                "receipts_quality_score": 0,
                "has_wrong_entity_or_bad_receipt": False,
                "has_truncated_ui_or_text_collision": False,
                "has_bad_attribution_or_tone_mismatch": False,
                "has_desynced_captions_or_midword_cut": False,
                "has_tts_mispronunciation_or_bad_crop": False,
                "repair_hint": "none",
                "learned_entity_mismatches": {},
                "learned_pronunciations": {},
                "learned_asr_corrections": {},
                "learned_editorial_rules": [],
                "failure_codes": ["WATCHDOG_AUDIT_UNAVAILABLE"],
                "findings": [],
                "summary": "All external watchdog model/key attempts failed.",
                "model_used": None,
            }

        approved = bool(parsed_resp.get("approved") is True)
        score = int(parsed_resp.get("watchability_score") or 0)
        raw_rq = parsed_resp.get("receipts_quality_score")
        if raw_rq is not None:
            try:
                receipts_score = max(0, min(10, int(round(float(raw_rq)))))
            except (TypeError, ValueError):
                receipts_score = 0
        else:
            receipts_score = 8 if score >= 70 else 5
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
        has_wrong_entity = bool(parsed_resp.get("has_wrong_entity_or_bad_receipt") is True)
        has_ui_collision = bool(parsed_resp.get("has_truncated_ui_or_text_collision") is True)
        has_bad_attr_tone = bool(parsed_resp.get("has_bad_attribution_or_tone_mismatch") is True)
        has_desync_cut = bool(parsed_resp.get("has_desynced_captions_or_midword_cut") is True)
        has_tts_crop = bool(parsed_resp.get("has_tts_mispronunciation_or_bad_crop") is True)

        _valid_hints = {
            "none",
            "drop_bad_receipts_and_rerender",
            "resynthesize_tts_and_rerender",
            "strip_inserts_and_rerender",
            "reject_clip",
        }
        repair_hint = str(parsed_resp.get("repair_hint") or "none").strip().lower()
        if repair_hint not in _valid_hints:
            repair_hint = "none"
        raw_lem = parsed_resp.get("learned_entity_mismatches")
        learned_em = raw_lem if isinstance(raw_lem, (dict, list)) else {}
        raw_lp = parsed_resp.get("learned_pronunciations")
        learned_prons = raw_lp if isinstance(raw_lp, (dict, list)) else {}
        raw_lasr = parsed_resp.get("learned_asr_corrections")
        learned_asr = raw_lasr if isinstance(raw_lasr, (dict, list)) else {}
        raw_lrules = parsed_resp.get("learned_editorial_rules")
        learned_rules = [str(x).strip() for x in raw_lrules if str(x or "").strip()] if isinstance(raw_lrules, list) else []

        pre_qa = run_deterministic_pre_watchdog_qa(
            is_short=is_short_audit,
            title=title,
            topic_anchor=topic_anchor,
            transcript_text=transcript_text,
            cards_meta=cards_meta,
            short_framing=short_framing,
        )
        if not pre_qa["passed"]:
            if pre_qa["has_wrong_entity_or_bad_receipt"]:
                has_wrong_entity = True
            if pre_qa["has_truncated_ui_or_text_collision"]:
                has_ui_collision = True
            if pre_qa["has_bad_attribution_or_tone_mismatch"]:
                has_bad_attr_tone = True
            approved = False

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
        if has_wrong_entity:
            failure_codes.append("WATCHDOG_WRONG_ENTITY_OR_RECEIPT")
        if has_ui_collision:
            failure_codes.append("WATCHDOG_UI_TRUNCATION_OR_COLLISION")
        if has_bad_attr_tone:
            failure_codes.append("WATCHDOG_BAD_ATTRIBUTION_OR_TONE")
        if has_desync_cut:
            failure_codes.append("WATCHDOG_DESYNCED_CAPTIONS_OR_MIDWORD_CUT")
        if has_tts_crop:
            failure_codes.append("WATCHDOG_TTS_MISPRONUNCIATION_OR_BAD_CROP")
        min_score = 76 if is_short_audit else 78
        if score < min_score:
            failure_codes.append(f"WATCHDOG_LOW_WATCHABILITY_{score}")
        if raw_rq is not None and receipts_score < 6:
            failure_codes.append(f"WATCHDOG_LOW_RECEIPTS_QUALITY_{receipts_score}")
        if not approved and not failure_codes:
            failure_codes.append("WATCHDOG_NOT_APPROVED")

        if repair_hint == "none" and not pre_qa["passed"] and pre_qa.get("repair_hint") != "none":
            repair_hint = str(pre_qa["repair_hint"])
        if repair_hint == "none" and failure_codes:
            if has_wrong_entity or (raw_rq is not None and receipts_score < 6):
                repair_hint = "drop_bad_receipts_and_rerender"
            elif has_tts_crop:
                repair_hint = "resynthesize_tts_and_rerender"
            elif has_ui_collision:
                repair_hint = "strip_inserts_and_rerender"

        merged_findings = list(pre_qa.get("findings") or []) + list(parsed_resp.get("findings") or [])
        passed = bool(approved and score >= min_score and (raw_rq is None or receipts_score >= 6) and not failure_codes)
        return {
            "passed": passed,
            "approved": approved,
            "watchability_score": score,
            "receipts_quality_score": receipts_score,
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
            "has_wrong_entity_or_bad_receipt": has_wrong_entity,
            "has_truncated_ui_or_text_collision": has_ui_collision,
            "has_bad_attribution_or_tone_mismatch": has_bad_attr_tone,
            "has_desynced_captions_or_midword_cut": has_desync_cut,
            "has_tts_mispronunciation_or_bad_crop": has_tts_crop,
            "repair_hint": repair_hint,
            "learned_entity_mismatches": learned_em,
            "learned_pronunciations": learned_prons,
            "learned_asr_corrections": learned_asr,
            "learned_editorial_rules": learned_rules,
            "failure_codes": failure_codes,
            "findings": merged_findings[:8],
            "summary": str(parsed_resp.get("summary") or "")[:240],
            "model_used": used_model,
        }
    finally:
        save_proxy_dst = str(os.environ.get("KLIPPINGSA_SAVE_AUDIT_PROXY") or "").strip()
        if save_proxy_dst and proxy_path is not None and proxy_path.is_file():
            try:
                import shutil as _shutil

                dst_p = Path(save_proxy_dst)
                dst_p.parent.mkdir(parents=True, exist_ok=True)
                _shutil.copy2(str(proxy_path), str(dst_p))
            except Exception:
                pass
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
    topic_anchor: str = "",
    transcript_text: str = "",
    short_framing: dict[str, Any] | None = None,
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
        topic_anchor=topic_anchor,
        transcript_text=transcript_text,
        short_framing=short_framing,
    )
    if res.get("failure_codes") == ["WATCHDOG_AUDIT_UNAVAILABLE"]:
        return res
    short_codes = [
        c for c in (res.get("failure_codes") or [])
        if not c.startswith("WATCHDOG_UNINTERRUPTED_CLIP_TOO_LONG_")
        and not c.startswith("WATCHDOG_LOW_WATCHABILITY_")
    ]
    score = int(res.get("watchability_score") or 0)
    if score < 76:
        short_codes.append(f"WATCHDOG_LOW_WATCHABILITY_{score}")
    if not res.get("approved") and not short_codes:
        short_codes.append("WATCHDOG_NOT_APPROVED")
    return {
        **res,
        "failure_codes": short_codes,
        "passed": bool(res.get("approved") and score >= 76 and not short_codes),
    }
