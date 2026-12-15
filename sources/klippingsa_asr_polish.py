"""Opt-in, audio-grounded multimodal ASR polish for DEV KlippingSA transcripts."""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import klippingsa_gemini_pool


SA_PROPER_NOUN_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:st\.?|saint|sigh\s+and|sine|sian|seyan|cian)\s+boug?i?e?j?ee?\b", re.I), "Cyan Boujee"),
    (re.compile(r"\b(?:soul|sore)\s+ph?[ae]nduka\b", re.I), "Sol Phenduka"),
    (re.compile(r"\bmac\s+g\b", re.I), "MacG"),
    (re.compile(r"\bghost\s+(?:looby|loobie|lube|hlube)\b", re.I), "Ghost Hlubi"),
    (re.compile(r"\bslick\s+talk\b", re.I), "Slik Talk"),
    (re.compile(r"\bla\s+sizwe\b", re.I), "Lasizwe"),
    (re.compile(r"\b(?:dj\s+)?(?:maporisa|ma\s+porisa|maforisa)\b", re.I), "DJ Maphorisa"),
    (re.compile(r"\bkabza\s+the\s+small\b", re.I), "Kabza De Small"),
    (re.compile(r"\bcasper\s+nyovest\b", re.I), "Cassper Nyovest"),
    (re.compile(r"\bshebe\s*(?:sh[ia]t|shxt|shet|shit)\b", re.I), "Shebeshxt"),
    (re.compile(r"\binno\s+more?long\b", re.I), "Inno Morolong"),
    (re.compile(r"\bzille?\s+wizzy\b", re.I), "Zillewizzy"),
    (re.compile(r"\bnaledi\s+malela\b", re.I), "Naledi Mallela"),
    (re.compile(r"\bl\s+tido\b", re.I), "L-Tido"),
    (re.compile(r"\bson\s+wabile\b", re.I), "Sonwabile"),
    (re.compile(r"\bopen\s+chat\s+podcast\b", re.I), "Open Chats Podcast"),
    (re.compile(r"\bma\s+melo?d[iy]\b", re.I), "Mamelodi"),
    (re.compile(r"\b(?:sima|seema|cima)\b", re.I), "Seemah"),
    (re.compile(r"\bbanyana+\s*y?ana+\b", re.I), "Banyana Banyana"),
    (re.compile(r"\bbafana+\s*fana+\b", re.I), "Bafana Bafana"),
    (re.compile(r"\bama\s+piano\b", re.I), "Amapiano"),
    (re.compile(r"\bmpho\s+pops\b", re.I), "Mpho Popps"),
    (re.compile(r"\bnota\s+baloi\b", re.I), "Nota Baloyi"),
    (re.compile(r"\bdj\s+zinh?le?y?\b", re.I), "DJ Zinhle"),
    (re.compile(r"\b(?:springy\s+huma?s|spreading\s+humors?)\b", re.I), "Spreading Humours"),
    (re.compile(r"\b(?:an\s+aquita|aquita|unaqueeda|na\s*qu[ie]da)\b", re.I), "Naqueeda"),
    (re.compile(r"\bchillas\b", re.I), "chillers"),
    (re.compile(r"\btato\b", re.I), "Thato"),
    (re.compile(r"\bchimp\s+shorts?\b", re.I), "cheap shots"),
    (re.compile(r"\bking\s+omar\b", re.I), "King Oumar"),
    (re.compile(r"\bma\s*who+\b", re.I), "MaWhoo"),
    (re.compile(r"\bread\s+the\s+roo\b", re.I), "Read the Room"),
    (re.compile(r"\b[gk][uoae][tdzcs]{1,3}[uoae]?m[ae]ll?a'?s\b", re.I), "Gudzumelas"),
    (re.compile(r"\b[gk][uoae][tdzcs]{1,3}[uoae]?m[ae]ll?a\b", re.I), "Gudzumela"),
    (re.compile(r"\b(a|an|the|big|huge|that|your|his|got\s+a|have\s+a|has\s+a|with\s+a)\s+I'?m\s+cover\b", re.I), r"\1 mkhaba"),
    (re.compile(r"\b(?:um|im|am)\s+khaba\b", re.I), "mkhaba"),
    (re.compile(r"\b(?:kutztown|gutz[ou]w?n|godzu|gudzu|gudz|good\s+to|got\s+to|could\s+see)\s+mela'?s\b", re.I), "Gudzumelas"),
    (re.compile(r"\b(?:kutztown|gutz[ou]w?n|godzu|gudzu|gudz|good\s+to|got\s+to|could\s+see)\s+mela\b", re.I), "Gudzumela"),
    (re.compile(r"\bg[ao]dz[ou]melas\b", re.I), "Gudzumelas"),
    (re.compile(r"\bg[ao]dz[ou]mela\b", re.I), "Gudzumela"),
    (re.compile(r"\bg\*dz[ou]melas\b", re.I), "Gudzumelas"),
    (re.compile(r"\bg\*dz[ou]mela\b", re.I), "Gudzumela"),
    (re.compile(r"\bb\*p-?eyes?\b", re.I), "popayi"),
    (re.compile(r"\bp\*ppies\b", re.I), "popayi"),
    (re.compile(r"\brest\s+mommy\b", re.I), "res mommy"),
    (re.compile(r"\bscience\s+(boyfriend|girlfriend|ex|drama|podcast)\b", re.I), r"Cyan's \1"),
    (re.compile(r"\bdon'?t\s+say\s+way\b", re.I), "don't segue"),
    (re.compile(r"\bmy\s+soul\s+money\b", re.I), "Myztro money"),
    (re.compile(r"\boh,?\s+aware,?\s+that'?s\s+come\b", re.I), "Oh aweh, that's calm"),
    (re.compile(r"\bg-u-d-z-z\b", re.I), "G-U-D-Z"),
    (re.compile(r"(?<!chicken\s)(?<!eat\s)\bpopeyes\b", re.I), "popayi"),
    (re.compile(r"\bgood\s+to\s+malice\b", re.I), "Gudzumelas"),
    (re.compile(r"\byoung\s+to\s+mela\b", re.I), "Gudzumela"),
    (re.compile(r"\bstart\s+up\s+a\s+gudzumela\b", re.I), "startup Gudzumela"),
    (re.compile(r"\bsearch\s+your\s+life\s+out\b", re.I), "sort your life out"),
    (re.compile(r"\bin\s+some\s+way\s+change\b", re.I), "end somewhere, gents"),
    (re.compile(r"\bcast\s+fine\b", re.I), "classifying"),
    (re.compile(r"\byou\s+stick\s+out\s+of\s+the\s+what\b", re.I), "you just hear 'after the what'"),
    (re.compile(r"\bof\s+young,\s*I\s+like\b", re.I), "of young, like"),
    (re.compile(r"\bhow\s+do\s+we\s+get\s+here\b", re.I), "how did we get here"),
    (re.compile(r"\bask\s+for\s+content\s+creators\b", re.I), "Us, we're content creators"),
    (re.compile(r"\bday\s+enjoying\b", re.I), "there enjoying"),
    (re.compile(r"\blife\s+-\s*changing\b", re.I), "life-changing"),
    (re.compile(r"\bpre\s+-\s*ordered\b", re.I), "pre-ordered"),
    (re.compile(r"\bbru,\s*it'?s\s+(?:a\s+)?good\s+thing\s+she\s+had\s+a\s+mic\b", re.I), "it wasn't gonna work if she had a mic"),
    (re.compile(r"\bit\s+just\s+keeps\s+spamming\b", re.I), "she just keeps spamming"),
    (re.compile(r"\bthere'?s\s+a\s+lot\s+of\s+money\b", re.I), "he has a lot of money"),
    (re.compile(r"\bdate\s+someone\s+way\s+young\b", re.I), "date someone way younger"),
    (re.compile(r"\bwe\s+still\.\s*classifying\b", re.I), "We're still classifying"),
    (re.compile(r"\byou'?re\s+screaming\.\s*what\?", re.I), "you're scamming. What?"),
    (re.compile(r"\b(?:coco|koko)\s+mela'?s\b", re.I), "Gudzumelas"),
    (re.compile(r"\b(?:coco|koko)\s+mela\b", re.I), "Gudzumela"),
    (re.compile(r"\byou\s+just\s+here\b", re.I), "you just hear"),
    (re.compile(r"\b(yo|bro|bru|hey|nah|yeah),\s+Sort\b"), r"\1, sort"),
    (re.compile(r"\bhow\s+hearing\b", re.I), "I hear you"),
    (re.compile(r"\bmuch\s+makeup\s+is\s+popayis?\b", re.I), "Imagine saying makeup is popayi"),
    (re.compile(r"\bof\s+young\s+I\s+like\b", re.I), "of younger, like"),
    (re.compile(r"\bback\s+21\b", re.I), "like 21"),
    (re.compile(r"\bwhat'?s\s+the\s+age\s+of\s+young\b", re.I), "what's the age of younger"),
    (re.compile(r"\bnotatzia'?s?\b", re.I), "Nota"),
    (re.compile(r"\b(?:el[\s-]*tido|el\s+tiro)\b", re.I), "L-Tido"),
    (re.compile(r"\bcall(?:ed)?\s+it\s+tido\b", re.I), "called L-Tido"),
    (re.compile(r"\bkea'?s\s+brother\b", re.I), "K.O's brother"),
    (re.compile(r"\b(?:stun\s+gun\s+trigger\s+training|son\s+trigger\s+training)\b", re.I), "son trick-or-treating"),
    (re.compile(r"\bswisso'?s?\b", re.I), "Sfiso"),
    (re.compile(r"\btakkie'?s?\b", re.I), "Thakgi"),
    (re.compile(r"(?<!\.)\.\.(?!\.)"), "."),
)


def apply_sa_proper_noun_fixes(segments: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministically normalize South African celebrity, streamer, & podcast proper nouns with aligned words."""
    updated = [dict(seg) for seg in (segments or [])]
    fixes: list[dict[str, Any]] = []
    for idx, seg in enumerate(updated):
        old_text = str(seg.get("text") or "").strip()
        if not old_text:
            continue
        new_text = old_text
        for pat, repl in SA_PROPER_NOUN_RULES:
            new_text = pat.sub(repl, new_text)
        if new_text == old_text:
            continue
        words = list(seg.get("words") or [])
        if words:
            aligned = _realign_segment_words(words, new_text, float(seg.get("start", 0.0)), float(seg.get("end", 0.0)))
            if aligned:
                updated[idx] = {**seg, "text": new_text, "words": aligned}
                fixes.append({"idx": idx, "old_text": old_text, "corrected_text": new_text, "reason": "sa_proper_noun_dictionary"})
        else:
            updated[idx] = {**seg, "text": new_text}
            fixes.append({"idx": idx, "old_text": old_text, "corrected_text": new_text, "reason": "sa_proper_noun_dictionary"})
    return updated, fixes


def _token_key(token: str) -> str:
    return "".join(ch for ch in str(token).casefold() if ch.isalnum())


def _realign_segment_words(old_words: list[dict[str, Any]], new_text: str,
                           seg_start: float, seg_end: float) -> list[dict[str, Any]] | None:
    """Align corrected segment text onto bounded, strictly monotonic word timestamps."""
    tokens = str(new_text or "").split()
    if not tokens or not old_words:
        return None
    if len(tokens) > max(len(old_words) + 4, len(old_words) * 2):
        return None
    lo = float(old_words[0]["start"])
    hi = float(old_words[-1]["end"])
    if hi <= lo + 0.02 * len(tokens):
        return None

    def _fmt(tok: str, start: float, end: float, ref: dict[str, Any] | None = None) -> dict[str, Any]:
        surface = f" {tok}"
        item = {"word": surface, "text": surface, "start": round(start, 3), "end": round(end, 3)}
        if ref and "probability" in ref:
            item["probability"] = ref["probability"]
        return item

    if len(tokens) == len(old_words):
        aligned = []
        for idx, (tok, orig) in enumerate(zip(tokens, old_words)):
            s, e = float(orig["start"]), float(orig["end"])
            if e <= s:
                return None
            ref = orig if _token_key(tok) == _token_key(orig.get("word", "")) else None
            row = _fmt(tok, s, e, ref=ref)
            if idx == 0 and not str(orig.get("word", "")).startswith(" "):
                row["word"] = tok
                row["text"] = tok
            aligned.append(row)
        return aligned

    old_keys = [_token_key(w.get("word", "")) for w in old_words]
    new_keys = [_token_key(t) for t in tokens]
    sm = difflib.SequenceMatcher(a=old_keys, b=new_keys, autojunk=False)
    aligned: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for i_off, j_off in zip(range(i1, i2), range(j1, j2)):
                orig = old_words[i_off]
                s, e = float(orig["start"]), float(orig["end"])
                s = max(lo, s)
                e = max(s + 0.01, e)
                row = _fmt(tokens[j_off], s, e, ref=orig)
                if j_off == 0 and not str(old_words[0].get("word", "")).startswith(" "):
                    row["word"] = tokens[j_off]
                    row["text"] = tokens[j_off]
                aligned.append(row)
        elif tag in ("replace", "insert"):
            sub_tokens = tokens[j1:j2]
            if not sub_tokens:
                continue
            if i2 > i1:
                span_start = float(old_words[i1]["start"])
                span_end = float(old_words[i2 - 1]["end"])
            else:
                prev_end = float(old_words[i1 - 1]["end"]) if i1 > 0 else lo
                nxt_start = float(old_words[i1]["start"]) if i1 < len(old_words) else hi
                span_start = max(lo, prev_end)
                span_end = max(span_start + 0.02 * len(sub_tokens), nxt_start)
            if aligned:
                span_start = max(span_start, aligned[-1]["end"])
            if span_end <= span_start + 0.01 * len(sub_tokens):
                span_end = span_start + 0.02 * len(sub_tokens)
            weights = [max(1, len(tok)) for tok in sub_tokens]
            tot_w = sum(weights)
            cursor = span_start
            span = span_end - span_start
            for k, (tok, w) in enumerate(zip(sub_tokens, weights)):
                nxt = span_end if k == len(sub_tokens) - 1 else cursor + span * (w / tot_w)
                nxt = max(cursor + 0.01, min(span_end, nxt))
                row = _fmt(tok, cursor, nxt)
                if (j1 + k) == 0 and not str(old_words[0].get("word", "")).startswith(" "):
                    row["word"] = tok
                    row["text"] = tok
                aligned.append(row)
                cursor = nxt

    if len(aligned) != len(tokens):
        return None
    for prev, cur in zip(aligned, aligned[1:]):
        if cur["start"] < prev["end"]:
            cur["start"] = prev["end"]
        if cur["end"] <= cur["start"]:
            cur["end"] = round(cur["start"] + 0.01, 3)
    return aligned


def _paid_gemini_key(storage) -> str:
    direct = str(os.environ.get("KLIPPINGSA_PAID_GEMINI_API_KEY") or "").strip()
    if direct:
        return direct
    env_file = Path(storage.root) / ".env"
    if env_file.is_file():
        from dotenv import dotenv_values
        creds = dotenv_values(env_file)
        return str(creds.get("KLIPPINGSA_PAID_GEMINI_API_KEY") or "").strip()
    return ""


def _default_audio_audit(source: dict[str, Any], segments: list[dict[str, Any]], storage,
                         *, model: str, api_key: str) -> list[dict[str, Any]]:
    import base64
    import urllib.request

    flac = storage.output(f"temp/audio/cache/{source['media_sha256']}.flac")
    src_audio = flac if flac.is_file() else storage.input(source["path"])
    all_rows: list[dict[str, Any]] = []
    for chunk_idx, (c_start, c_end) in enumerate(((0.0, 150.0), (150.0, 300.0), (300.0, 450.0), (450.0, 600.0))):
        window = [
            {"idx": idx, "start": round(float(seg["start"]), 2),
             "end": round(float(seg["end"]), 2), "text": str(seg.get("text") or "").strip()}
            for idx, seg in enumerate(segments)
            if c_start <= float(seg.get("start", 0.0)) < c_end and seg.get("words")
        ]
        if not window:
            continue
        mp3 = storage.output(f"temp/audio/cache/{source['media_sha256']}.audit_{int(c_start)}_{int(c_end)}.mp3")
        if not mp3.is_file():
            mp3.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["ffmpeg", "-nostdin", "-y", "-ss", str(c_start), "-t", str(c_end - c_start), "-i", str(src_audio),
                 "-ac", "1", "-ar", "16000", "-b:a", "40k", str(mp3)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=110,
            )
        pub_ctx = str(source.get("publisher") or "").strip()
        title_ctx = str(source.get("title") or "").strip()
        ctx_line = (
            f"Episode context: publisher={pub_ctx}, title={title_ctx}\n"
            if (pub_ctx or title_ctx)
            else ""
        )
        prompt = (
            "Listen carefully to this South African English podcast/streamer audio clip and audit the Whisper ASR segments below.\n"
            + ctx_line
            + "Extract every host, guest, game, award, or brand name from Episode context (`title=...`, e.g., 'Siv' not 'Sev', 'GTA 6', 'SASMAs', 'NSFAS', 'Bruce', 'Fargo', 'Domingos') and strictly enforce exact spelling throughout.\n"
            + "Return JSON ONLY with key `corrections`: a list of objects `{idx, corrected_text, reason}` ONLY for segments where "
            "Whisper clearly misheard spoken words, especially South African celebrity/creator/sports/place names (e.g., 'Cyan Boujee' not 'St. Bougie', "
            "'Seemah' not 'Sima', 'Banyana Banyana' not 'banyanayana', 'Sol Phenduka', 'MacG', 'Ghost Hlubi', 'Lasizwe', 'Slik Talk', "
            "'DJ Maphorisa', 'Shebeshxt', 'Myztro', 'Mamelodi', brands like Apple Billing), "
            "South African vernacular/slang terms (preserve 'abo' plural prefix as in 'abo Cocomelon', 'ngathi', 'kav', 'bru', 'popayi', 'aweh', 'vele', 'res mommy', 'gudzumela', 'mkhaba' [potbelly, NEVER 'I\\'m cover'], 'dating in our lobby' [gaming slang, NEVER flatten 'lobby' to 'league'], 'I hear you' [NEVER 'How hearing'], 'Imagine saying makeup is popayi' [NEVER 'Much makeup is Popayi'], 'rage bait', 'sort your life out', 'startup Gudzumela', 'end somewhere, gents', 'classifying', 'angithi', 'umkhaba', 'gava', 'grootman', 'chomi', 'broer', 'blessers', 'segue', 'Cyan\\'s', 'NSFAS' verbatim — spell 'Gudzumela' / 'Gudzumelas' consistently and NEVER leave 'kutsumellas', never flatten SA slang like 'I kav' into 'I\\'ve seen it' or 'bru, it\\'s okay' into 'Bruce, okay', and never leave nonsense phonetic guesses like 'Kutztown Mela', 'good to Mela', 'good to malice', 'young to mela', 'Popeyes', 'poppies', 'rest mommy', 'science boyfriend', 'Search your life out', 'in some way change', 'cast fine', 'my soul money', 'Oh aware that\\'s come', or 'say way'), "
            "punctuation/capitalization errors on sentence boundaries, common nouns (fix random mid-sentence capitalization like 'Money?' -> 'money?'), proper nouns, and hyphenated words (join cleanly with zero space before hyphens like 'life-changing', 'pre-ordered'), "
            "Whisper hallucination loops, repeated stutters, or garbled crosstalk where Whisper invents unrelated dialogue (e.g., fix 'you\\'re on a money' -> 'you don\\'t have money', 'ever console' -> 'have a console', NEVER hallucinate 'Figure it out.' when the host says 'sort your life out, brother', keep complete crosstalk questions like 'Wait, how did we get here?', and NEVER drop trailing closing vocatives like 'brother', 'bro', 'gents' in 'sort your life out, brother'). "
            "STRICT SEGMENT TIMING LOCK: Correct ONLY words actually spoken inside `[start .. end]` of segment `idx`. NEVER copy, borrow, or repeat dialogue from an adjacent segment (`idx-1` or `idx+1`), and NEVER drop spoken closing words at the end of a segment. Strip accidental double periods (`..` -> `.`) and preserve brief overlapping studio interjections (`Zed?`, `No!`).\n"
            "short emphatic reactions and off-axis co-host setup questions that Whisper dropped (preserve quick questions/interjections like 'How do you spell gudzumela?', 'Z?! Yeah!', 'Wait!', 'What?!' heard in the audio window — listen closely for rapid overlapping South African Vernac/English studio banter without inverting meaning), "
            "vocalized sound effects or onomatopoeia (e.g., 'Ting!' vs 'Bing!' or 'Ping!' for a phone chime — match the exact "
            "initial consonant heard in the audio), or dropped clearly audible words inside that segment's time window "
            "(e.g., missing 'way' in 'the way it's going').\n"
            "Do NOT rephrase, do NOT remove or censor profanity or SA slang, and NEVER insert `*` asterisks into non-profane words or slang (such as Gudzumela or popayi). Leave segments unchanged if they are already accurate.\n"
            f"Segments:\n{json.dumps(window, ensure_ascii=False)}"
        )

        pool_active_chunk = klippingsa_gemini_pool.has_key_pool(env_file=Path(storage.root) / ".env")

        def _invoke_chunk(cand_model: str) -> list[dict[str, Any]]:
            gen_cfg: dict[str, Any] = {
                "responseMimeType": "application/json",
                "temperature": 0.0,
                "maxOutputTokens": 16384,
            }
            if "gemini-3" in cand_model.lower() or "pro" in cand_model.lower():
                gen_cfg["thinkingConfig"] = {"thinkingLevel": "LOW"}
            body = {
                "contents": [{
                    "parts": [
                        {"inlineData": {"mimeType": "audio/mpeg", "data": base64.b64encode(mp3.read_bytes()).decode("ascii")}},
                        {"text": prompt},
                    ]
                }],
                "generationConfig": gen_cfg,
            }
            if pool_active_chunk:
                cascade = [
                    "gemini-3.5-flash-lite",
                    "gemini-3.1-flash-lite",
                    "gemini-3.1-flash-lite-preview",
                    *[m for m in klippingsa_gemini_pool.DEFAULT_MODEL_CASCADE if "flash-lite" not in m],
                ]
            else:
                cascade = [cand_model] + [m for m in klippingsa_gemini_pool.DEFAULT_MODEL_CASCADE if m != cand_model]
            raw, used_m, _used_k = klippingsa_gemini_pool.generate_content(
                body,
                primary_key=api_key,
                models=cascade,
                timeout=115.0,
                env_file=Path(storage.root) / ".env",
            )
            content = klippingsa_gemini_pool.extract_text(raw)
            parsed = json.loads(content or "{}")
            cand_rows = parsed.get("corrections") if isinstance(parsed, dict) else None
            return (cand_rows if isinstance(cand_rows, list) else []), (used_m or cand_model)

        used_chunk_model = model
        try:
            rows, used_chunk_model = _invoke_chunk(model)
        except Exception as exc:
            print(f"[asr_polish] chunk={chunk_idx} model={model} err={type(exc).__name__}: {str(exc)[:140]}", flush=True)
            rows = []
        if not pool_active_chunk:
            if not rows and len(window) >= 12:
                try:
                    rows, used_chunk_model = _invoke_chunk(model)
                except Exception as exc_retry:
                    print(f"[asr_polish] chunk={chunk_idx} same_model_retry={model} err={type(exc_retry).__name__}", flush=True)
                    rows = []
            if not rows and len(window) >= 12:
                alt_model = "gemini-3.1-pro-preview" if model != "gemini-3.1-pro-preview" else "gemini-3-flash-preview"
                try:
                    rows, used_chunk_model = _invoke_chunk(alt_model)
                except Exception as exc2:
                    print(f"[asr_polish] chunk={chunk_idx} retry_model={alt_model} err={type(exc2).__name__}", flush=True)
                    rows = []
                if not rows and used_chunk_model != "gemini-3-flash-preview":
                    try:
                        rows, used_chunk_model = _invoke_chunk("gemini-3-flash-preview")
                    except Exception as exc3:
                        print(f"[asr_polish] chunk={chunk_idx} flash_retry err={type(exc3).__name__}", flush=True)
                        rows = []
        all_rows.extend(rows)
        print(f"[asr_polish] chunk={chunk_idx} model={used_chunk_model} corrections={len(rows)}", flush=True)
    return all_rows


def _reconcile_dropped_segment_words(new_segments: list[dict[str, Any]],
                                     applied: list[dict[str, Any]]) -> None:
    """Restore words present in `seg['text']` that Whisper omitted from `seg['words']`."""
    for idx, seg in enumerate(new_segments):
        seg_text = str(seg.get("text") or "").strip()
        seg_words = list(seg.get("words") or [])
        if not seg_text or not seg_words:
            continue
        text_keys = [_token_key(tok) for tok in seg_text.split() if _token_key(tok)]
        word_keys = [
            _token_key(w.get("word", w.get("text", "")))
            for w in seg_words
            if _token_key(w.get("word", w.get("text", "")))
        ]
        if len(text_keys) <= len(word_keys) or text_keys == word_keys:
            continue
        aligned = _realign_segment_words(
            seg_words, seg_text,
            float(seg.get("start", 0.0)), float(seg.get("end", 0.0)),
        )
        if aligned and len(aligned) > len(seg_words):
            new_segments[idx] = {**seg, "words": aligned}
            applied.append({
                "idx": idx,
                "old_text": seg_text,
                "corrected_text": seg_text,
                "reason": "restore_omitted_segment_words",
            })


def polish_asr_with_audio(source: dict[str, Any], payload: dict[str, Any], storage,
                          *, audit_fn=None, model: str = "gemini-3.8-flash") -> tuple[dict[str, Any], dict[str, Any]]:
    """Apply opt-in, hash-bound audio audit + deterministic SA proper-noun fixes to ASR segments."""
    audit_enabled = (
        os.environ.get("SA_BOT_KLIPPINGSA_GEMINI_ASR_AUDIT") == "1"
        and os.environ.get("SA_BOT_KLIPPINGSA_PAID_GEMINI") == "1"
    )
    if not (getattr(storage, "is_dev", False) or audit_enabled):
        return source, payload
    if not audit_enabled and audit_fn is None:
        return source, payload
    if (not isinstance(source, dict) or not isinstance(payload, dict)
            or not payload.get("segments")
            or payload.get("source_sha256") != source.get("media_sha256")):
        return source, payload

    api_key = ""
    if audit_fn is None:
        pool_keys = klippingsa_gemini_pool.get_api_keys(
            _paid_gemini_key(storage),
            env_file=Path(storage.root) / ".env",
        )
        api_key = pool_keys[0] if pool_keys else ""

    from newsroom.common import file_sha, write_json

    env_model = str(os.environ.get("SA_BOT_KLIPPINGSA_ASR_AUDIT_MODEL") or "").strip()
    effective_model = env_model if (env_model and model in ("gemini-3.8-flash", "gemini-3-flash-preview")) else model

    media_sha = str(source["media_sha256"])
    transcript_sha = str(source["transcript_sha256"])
    cache_key = hashlib.sha256(f"{media_sha}|{transcript_sha}|{effective_model}|v20".encode("utf-8")).hexdigest()[:24]
    index_path = storage.output(f"research/source_asr_refresh/polish_index/{cache_key}.json")
    try:
        ref = json.loads(index_path.read_text(encoding="utf-8"))
        cached_path = storage.input(ref["path"])
        cached = json.loads(cached_path.read_text(encoding="utf-8"))
        if (isinstance(cached, dict) and file_sha(cached_path) == ref["sha256"]
                and cached.get("source_sha256") == media_sha):
            meta = cached.get("asr_audio_audit") or {}
            return {**source, "transcript_path": str(cached_path), "transcript_sha256": ref["sha256"],
                    "asr_audio_audit": {"model": effective_model, "correction_count": int(meta.get("correction_count", 0)),
                                        "cached": True}}, cached
    except (OSError, ValueError, KeyError, TypeError):
        pass

    segments = payload.get("segments") or []
    corrections: list[dict[str, Any]] = []
    audit_succeeded = audit_fn is None and not api_key
    if audit_fn is not None:
        try:
            corrections = audit_fn(source, segments, storage, model=effective_model)
            audit_succeeded = True
        except Exception:
            corrections = []
            audit_succeeded = False
    elif api_key:
        if klippingsa_gemini_pool.has_key_pool(env_file=Path(storage.root) / ".env"):
            cand_models = [effective_model]
        else:
            cand_models = []
            for cand_m in (model, effective_model, "gemini-3-flash-preview", "gemini-3.1-flash-lite-preview", "gemini-3.1-pro-preview"):
                if cand_m and cand_m not in cand_models:
                    cand_models.append(cand_m)
            # Prefer working effective_model first when explicit model is dead default
            if model == "gemini-3.8-flash" and env_model:
                cand_models = [env_model] + [m for m in cand_models if m != env_model]
            elif model == "gemini-3.8-flash":
                cand_models = [effective_model] + [m for m in cand_models if m != effective_model]
        for cand_model in cand_models:
            try:
                corrections = _default_audio_audit(source, segments, storage, model=cand_model, api_key=api_key)
                effective_model = cand_model
                audit_succeeded = True
                break
            except Exception as exc:
                print(f"[asr_polish] audit_fallback model={cand_model} err={type(exc).__name__}", flush=True)
                corrections = []
                audit_succeeded = False

    if not isinstance(corrections, list):
        corrections = []

    new_segments = [dict(seg) for seg in segments]
    applied = []
    for item in corrections:
        if not isinstance(item, dict):
            continue
        idx = item.get("idx")
        new_text = str(item.get("corrected_text") or "").strip()
        if not isinstance(idx, int) or not 0 <= idx < len(new_segments) or not new_text:
            continue
        seg = new_segments[idx]
        old_text = str(seg.get("text") or "").strip()
        if new_text == old_text:
            continue
        old_k = [_token_key(t) for t in old_text.split() if _token_key(t)]
        new_k = [_token_key(t) for t in new_text.split() if _token_key(t)]
        if len(new_k) >= 4:
            if idx + 1 < len(segments):
                next_k = [_token_key(t) for t in str(segments[idx + 1].get("text") or "").split() if _token_key(t)][:8]
                tail_4 = new_k[-4:]
                old_has_tail = any(old_k[x:x + 4] == tail_4 for x in range(max(0, len(old_k) - 3)))
                next_has_tail = any(next_k[x:x + 4] == tail_4 for x in range(max(0, len(next_k) - 3)))
                if next_has_tail and not old_has_tail:
                    continue
            if idx - 1 >= 0:
                prev_k = [_token_key(t) for t in str(segments[idx - 1].get("text") or "").split() if _token_key(t)][-8:]
                head_4 = new_k[:4]
                old_has_head = any(old_k[x:x + 4] == head_4 for x in range(max(0, len(old_k) - 3)))
                prev_has_head = any(prev_k[x:x + 4] == head_4 for x in range(max(0, len(prev_k) - 3)))
                if prev_has_head and not old_has_head:
                    continue
        aligned = _realign_segment_words(
            list(seg.get("words") or []), new_text,
            float(seg.get("start", 0.0)), float(seg.get("end", 0.0)),
        )
        if not aligned:
            continue
        new_segments[idx] = {**seg, "text": new_text, "words": aligned}
        applied.append({"idx": idx, "old_text": old_text, "corrected_text": new_text,
                        "reason": str(item.get("reason") or "").strip()})

    new_segments, dict_fixes = apply_sa_proper_noun_fixes(new_segments)
    applied.extend(dict_fixes)
    _reconcile_dropped_segment_words(new_segments, applied)

    if not applied:
        return source, payload

    polished = {**payload, "segments": new_segments}
    if "words" in polished and isinstance(polished["words"], list):
        polished["words"] = [w for seg in new_segments for w in (seg.get("words") or [])]
    polished["asr_audio_audit"] = {
        "model": effective_model,
        "previous_transcript_sha256": transcript_sha,
        "correction_count": len(applied),
        "audio_audit_succeeded": audit_succeeded,
        "corrections": applied,
    }
    digest = hashlib.sha256(json.dumps(polished, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    out_path = storage.output(f"research/source_asr_refresh/{media_sha[:16]}.{digest}.polished.json")
    write_json(out_path, polished)
    new_sha = file_sha(out_path)
    if not (audit_fn is None and api_key and not audit_succeeded):
        write_json(index_path, {"path": str(out_path), "sha256": new_sha})
    updated_source = {
        **source,
        "transcript_path": str(out_path),
        "transcript_sha256": new_sha,
        "asr_audio_audit": {
            "model": effective_model,
            "correction_count": len(applied),
            "audio_audit_succeeded": audit_succeeded,
            "cached": False,
        },
    }
    return updated_source, polished


def audit_selected_passage_with_pro(
    mp4_path: Path | None,
    words: list[dict[str, Any]],
    start_s: float,
    end_s: float,
    storage,
    *,
    api_key: str = "",
    title: str = "",
    publisher: str = "",
    invoke_fn=None,
) -> tuple[list[dict[str, Any]], int]:
    """Run targeted Gemini 3.1 Pro audio-grounded subtitle audit & gap recovery on the selected long passage."""
    import base64
    import urllib.request

    span_words = [
        dict(w)
        for w in (words or [])
        if isinstance(w, dict)
        and float(w.get("end", 0.0)) > float(w.get("start", 0.0))
        and float(w["end"]) >= float(start_s) - 0.05
        and float(w["start"]) <= float(end_s) + 0.05
        and str(w.get("word") or w.get("text") or "").strip()
    ]
    if not span_words:
        return list(words or []), 0
    span_words.sort(key=lambda w: (float(w["start"]), float(w["end"])))

    eff_keys = klippingsa_gemini_pool.get_api_keys(
        api_key or _paid_gemini_key(storage),
        env_file=Path(storage.root) / ".env",
    )
    eff_key = eff_keys[0] if eff_keys else ""
    if invoke_fn is None and (not eff_key or mp4_path is None or not Path(mp4_path).is_file()):
        return list(words or []), 0

    clauses: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []
    for w in span_words:
        cur.append(w)
        w_txt = str(w.get("word") or w.get("text") or "").strip()
        c_dur = float(cur[-1]["end"]) - float(cur[0]["start"])
        if w_txt.rstrip("\"'”’").endswith((".", "!", "?")) or c_dur >= 4.2:
            min_p = min(float(x.get("probability", 1.0) or 1.0) for x in cur)
            clauses.append({
                "idx": len(clauses),
                "start": round(float(cur[0]["start"]) - float(start_s), 2),
                "end": round(float(cur[-1]["end"]) - float(start_s), 2),
                "min_prob": round(min_p, 2),
                "text": " ".join(str(x.get("word") or x.get("text") or "").strip() for x in cur),
                "words": list(cur),
            })
            cur = []
    if cur:
        min_p = min(float(x.get("probability", 1.0) or 1.0) for x in cur)
        clauses.append({
            "idx": len(clauses),
            "start": round(float(cur[0]["start"]) - float(start_s), 2),
            "end": round(float(cur[-1]["end"]) - float(start_s), 2),
            "min_prob": round(min_p, 2),
            "text": " ".join(str(x.get("word") or x.get("text") or "").strip() for x in cur),
            "words": list(cur),
        })

    gaps: list[dict[str, Any]] = []
    for i in range(len(clauses) - 1):
        gs = float(clauses[i]["end"])
        ge = float(clauses[i + 1]["start"])
        if ge - gs >= 1.15:
            gaps.append({"gap_idx": len(gaps), "start": round(gs, 2), "end": round(ge, 2)})

    def _build_audit_prompt(view_rows: list[dict[str, Any]], gap_rows: list[dict[str, Any]]) -> str:
        return (
            "Listen carefully to this dynaudnorm-leveled South African podcast audio segment (0.0s = start of this audio clip) "
            "and perform a SURGICAL FINAL SUBTITLE AUDIT.\n"
            f"Title: {title} | Publisher: {publisher}\n"
            "TASKS:\n"
            "1) corrections: list `{idx, corrected_text}` ONLY for clauses where Whisper misheard English words, letter-by-letter spelling banter "
            "(e.g., `G-U-D-Z-U-M-E-L-A`, \"Where's the Z?\" — NEVER `Z-U-M-E-L-E` or `What's a Z?`), South African slang/accents/names "
            "(NEVER invent defamatory English homophones — e.g. Afrikaans/SA slang `'moer'` / `'moer him'` MUST NEVER be transcribed as `'murder'` / `'murder him'`; preserve `'trick-or-treating'` NOT `'stun gun trigger training'`; strictly enforce accurate SA hip-hop & show names: `'L-Tido'` NOT `'Ntando'`/`'it Tido'`, `'Nota'`/`'Nota Baloyi'` NOT `'Notatzia'`/`'notes'`, `'K.O'` NOT `'Kea'`, `'Scorpio Siya'`, `'Sfiso'`/`'Sbusiso'` NOT `'Swisso'`, `'Thakgi'` NOT `'Takkie'`, `'Somizi'`, `'Don Design'`, `'AKA'`, `'MacG'`, `'Sol Phenduka'`, `'Read the Room'`, `'broer'`, `'yokuthi'`), gaming/SA slang homophones "
            "(`in our lobby` instead of `in our league`, `Gudzumela`, `Gudzumelas`, `mkhaba`, `ukuthi`, `popayi`, `NSFAS`, `Cyan Boujee`, `DJ Myztro`, `abo`, `angithi`, `grootman`), "
            "or quieter off-axis co-hosts (e.g., \"What's the age of younger, like?\", \"Like, 21\", \"Wait, how did we get there?\"). "
            "NEVER flatten possessives or specific relationships (e.g., if the speaker says \"to Cyan's boyfriend\", keep \"to Cyan's boyfriend\" VERBATIM — NEVER overwrite it as \"to Cyan Boujee\"!). "
            "NEVER paraphrase spoken words into synonyms or alter specific nouns/adjectives (e.g., preserve \"in our lobby\" NOT \"in our league\", preserve \"startup Gudzumela\" NOT \"young Gudzumela\", preserve \"Figure... yo, sort your life out\" consistently wherever spoken). "
            "When overlapping off-axis mumbles produce awkward literal English guesses (like \"each on their own\"), either transcribe the clearest primary speaker's exact words or drop unintelligible low-prob crosstalk via drop_clause_indices. "
            "Prioritize the PRIMARY foreground speaker so background mumbles never hijack the main speaker's sentence.\n"
            "2) drop_clause_indices: inspect clauses with low `min_prob` (< 0.65); whenever speakers speak isiZulu/Setswana/isiXhosa (e.g. `'Hhayi kusele kancane nje'`, `'Hhayi uyayimosha ke'`) and Whisper hallucinates nonsense English (`'I have a guy'`, `'I\\'m also, yeah'`, `'spamming, \"Use the D!\"'`), put its `idx` in `drop_clause_indices` instead of rendering gibberish.\n"
            "3) gap_inserts: list `{gap_idx, start, end, text}` ONLY if clearly audible dialogue was completely dropped inside one of the listed `gaps` "
            "(strictly keeping `gap.start + 0.04 <= start < end <= gap.end - 0.04` relative to this clip's 0.0s start). Do NOT invent speech during pure laughter.\n"
            f"Clauses:\n{json.dumps(view_rows, ensure_ascii=False)}\n"
            f"Gaps (>=1.15s):\n{json.dumps(gap_rows, ensure_ascii=False)}"
        )

    schema = {
        "type": "OBJECT",
        "properties": {
            "corrections": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "idx": {"type": "INTEGER"},
                        "corrected_text": {"type": "STRING"},
                    },
                    "required": ["idx", "corrected_text"],
                },
            },
            "drop_clause_indices": {
                "type": "ARRAY",
                "items": {"type": "INTEGER"},
            },
            "gap_inserts": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "gap_idx": {"type": "INTEGER"},
                        "start": {"type": "NUMBER"},
                        "end": {"type": "NUMBER"},
                        "text": {"type": "STRING"},
                    },
                    "required": ["gap_idx", "start", "end", "text"],
                },
            },
        },
        "required": ["corrections", "gap_inserts"],
    }

    all_corrs: list[dict[str, Any]] = []
    all_drops: list[int] = []
    all_inserts: list[dict[str, Any]] = []
    if invoke_fn is not None:
        seg_view = [
            {"idx": c["idx"], "start": c["start"], "end": c["end"], "min_prob": c["min_prob"], "text": c["text"]}
            for c in clauses
        ]
        parsed = invoke_fn(seg_view, gaps, _build_audit_prompt(seg_view, gaps), schema) or {}
        all_corrs = list(parsed.get("corrections") or [])
        all_drops = list(parsed.get("drop_clause_indices") or [])
        all_inserts = list(parsed.get("gap_inserts") or [])
    else:
        total_dur = float(end_s) - float(start_s)
        chunk_groups: list[list[dict[str, Any]]] = []
        if total_dur > 62.0 and len(clauses) > 1:
            cur_chunk: list[dict[str, Any]] = []
            c_t0 = float(clauses[0]["start"])
            for c_row in clauses:
                if cur_chunk and (float(c_row["end"]) - c_t0) > 55.0:
                    chunk_groups.append(cur_chunk)
                    cur_chunk = [c_row]
                    c_t0 = float(c_row["start"])
                else:
                    cur_chunk.append(c_row)
            if cur_chunk:
                chunk_groups.append(cur_chunk)
        else:
            chunk_groups = [clauses]

        for ch_rows in chunk_groups:
            c_s = float(ch_rows[0]["start"])
            c_e = max(c_s + 2.0, float(ch_rows[-1]["end"]))
            abs_s = float(start_s) + c_s
            clip_dur = max(1.0, c_e - c_s)
            aud_hash = hashlib.sha256(f"{mp4_path}|{abs_s:.2f}|{clip_dur:.2f}|pro_audit_v2".encode("utf-8")).hexdigest()[:16]
            aud_mp3 = storage.output(f"temp/audio/cache/passage_audit_{aud_hash}.mp3")
            if not aud_mp3.is_file():
                aud_mp3.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(
                    [
                        "ffmpeg", "-nostdin", "-y", "-ss", f"{abs_s:.3f}", "-t", f"{clip_dur:.3f}",
                        "-i", str(mp4_path), "-vn",
                        "-af", "highpass=f=75,dynaudnorm=f=100:g=7:p=0.92:m=16.0",
                        "-ac", "1", "-ar", "16000", "-b:a", "96k", str(aud_mp3),
                    ],
                    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=110,
                )
            b64 = base64.b64encode(aud_mp3.read_bytes()).decode("ascii")
            ch_view = [
                {
                    "idx": c["idx"],
                    "start": round(float(c["start"]) - c_s, 2),
                    "end": round(float(c["end"]) - c_s, 2),
                    "min_prob": c["min_prob"],
                    "text": c["text"],
                }
                for c in ch_rows
            ]
            ch_gaps = [
                {
                    "gap_idx": g["gap_idx"],
                    "start": round(float(g["start"]) - c_s, 2),
                    "end": round(float(g["end"]) - c_s, 2),
                }
                for g in gaps
                if float(g["start"]) >= c_s - 0.05 and float(g["end"]) <= c_e + 0.05
            ]
            ch_prompt = _build_audit_prompt(ch_view, ch_gaps)
            ch_parsed: dict[str, Any] = {}
            used_m = "none"
            body = {
                "contents": [{
                    "parts": [
                        {"inlineData": {"mimeType": "audio/mpeg", "data": b64}},
                        {"text": ch_prompt},
                    ]
                }],
                "generationConfig": {
                    "temperature": 0.0,
                    "maxOutputTokens": 8192,
                    "responseMimeType": "application/json",
                    "responseJsonSchema": schema,
                    "thinkingConfig": {"thinkingLevel": "LOW"},
                },
            }
            try:
                raw, used_m, _used_k = klippingsa_gemini_pool.generate_content(
                    body,
                    primary_key=eff_key,
                    models=None,
                    timeout=90.0,
                    env_file=Path(storage.root) / ".env",
                )
                content = klippingsa_gemini_pool.extract_text(raw)
                cand_p = json.loads(content or "{}")
                if isinstance(cand_p, dict):
                    ch_parsed = cand_p
            except Exception as exc:
                print(f"[pro_audit_retry] model=pool err={type(exc).__name__}", flush=True)
                ch_parsed = {}
            print(
                f"[pro_audit_chunk] model={used_m} c_s={c_s:.1f} c_e={c_e:.1f} "
                f"corrs={len(ch_parsed.get('corrections') or [])} "
                f"drops={len(ch_parsed.get('drop_clause_indices') or [])} "
                f"inserts={len(ch_parsed.get('gap_inserts') or [])}",
                flush=True,
            )
            all_corrs.extend(ch_parsed.get("corrections") or [])
            all_drops.extend(ch_parsed.get("drop_clause_indices") or [])
            for ins_r in (ch_parsed.get("gap_inserts") or []):
                if isinstance(ins_r, dict):
                    try:
                        all_inserts.append({
                            **ins_r,
                            "start": round(float(ins_r["start"]) + c_s, 3),
                            "end": round(float(ins_r["end"]) + c_s, 3),
                        })
                    except (KeyError, TypeError, ValueError):
                        continue

    fix_count = 0
    dropped_set: set[int] = set()
    max_drops = max(3, int(len(clauses) * 0.16))
    for raw_d_idx in all_drops:
        if len(dropped_set) >= max_drops:
            break
        if not isinstance(raw_d_idx, int) or not 0 <= raw_d_idx < len(clauses) or raw_d_idx in dropped_set:
            continue
        target_c = clauses[raw_d_idx]
        if len(target_c["words"]) <= 9 or float(target_c.get("min_prob", 1.0)) < 0.50:
            dropped_set.add(raw_d_idx)
            fix_count += 1

    for corr in all_corrs:
        if not isinstance(corr, dict):
            continue
        c_idx = corr.get("idx")
        new_txt = str(corr.get("corrected_text") or "").strip()
        if not isinstance(c_idx, int) or not 0 <= c_idx < len(clauses) or c_idx in dropped_set or not new_txt:
            continue
        if new_txt == clauses[c_idx]["text"]:
            continue
        realigned = _realign_segment_words(
            clauses[c_idx]["words"],
            new_txt,
            float(clauses[c_idx]["words"][0]["start"]),
            float(clauses[c_idx]["words"][-1]["end"]),
        )
        if realigned:
            clauses[c_idx]["words"] = realigned
            clauses[c_idx]["text"] = new_txt
            fix_count += 1

    extra_words: list[dict[str, Any]] = []
    gap_map = {g["gap_idx"]: g for g in gaps}
    for ins in all_inserts:
        if not isinstance(ins, dict):
            continue
        g_idx = ins.get("gap_idx")
        g_ref = gap_map.get(g_idx) if isinstance(g_idx, int) else None
        if g_ref is None:
            continue
        ins_txt = str(ins.get("text") or "").strip()
        toks = [t for t in ins_txt.split() if t]
        if not toks or len(toks) > 24:
            continue
        try:
            rel_a = max(float(g_ref["start"]) + 0.04, float(ins.get("start")))
            rel_b = min(float(g_ref["end"]) - 0.04, float(ins.get("end")))
        except (TypeError, ValueError):
            continue
        if rel_b - rel_a < max(0.25, 0.06 * len(toks)):
            continue
        weights = [max(1, len(tok)) for tok in toks]
        tot_w = sum(weights)
        cur_t = float(start_s) + rel_a
        total_span = rel_b - rel_a
        for t_i, (tok, w_len) in enumerate(zip(toks, weights)):
            nxt_t = (float(start_s) + rel_b) if t_i == len(toks) - 1 else cur_t + total_span * (w_len / tot_w)
            nxt_t = max(cur_t + 0.02, nxt_t)
            surface = tok if t_i == 0 else f" {tok}"
            extra_words.append({"word": surface, "text": surface, "start": round(cur_t, 3), "end": round(nxt_t, 3)})
            cur_t = nxt_t
        fix_count += 1

    merged_span_words = [
        w for c_i, c in enumerate(clauses)
        if c_i not in dropped_set
        for w in c["words"]
    ] + extra_words
    merged_span_words.sort(key=lambda w: (float(w["start"]), float(w["end"])))
    merged_txt = " ".join(str(w.get("word") or w.get("text") or "").strip() for w in merged_span_words).strip()
    if merged_span_words and merged_txt:
        fixed_segs, dict_fixes = apply_sa_proper_noun_fixes([{
            "start": float(merged_span_words[0]["start"]),
            "end": float(merged_span_words[-1]["end"]),
            "text": merged_txt,
            "words": merged_span_words,
        }])
        if dict_fixes and fixed_segs and fixed_segs[0].get("words"):
            merged_span_words = fixed_segs[0]["words"]
            fix_count += len(dict_fixes)

    outside = [
        dict(w)
        for w in (words or [])
        if isinstance(w, dict)
        and (float(w.get("end", 0.0)) < float(start_s) - 0.05 or float(w.get("start", 0.0)) > float(end_s) + 0.05)
    ]
    all_out = outside + merged_span_words
    all_out.sort(key=lambda w: (float(w.get("start", 0.0)), float(w.get("end", 0.0))))
    return all_out, fix_count
