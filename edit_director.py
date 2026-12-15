"""Conservative, cacheable edit-director planning and validation."""
from __future__ import annotations
import hashlib, json, re
from typing import Any, Iterable

ENTITY_TYPES = {"person", "brand", "place", "event", "doc"}
EFFECT_TYPES = {"punch_in", "push", "whip", "freeze_zoom", "shake", "flash", "speed_ramp", "highlight_box", "kinetic_text", "stat_pop", "date_stamp", "quote_card", "emoji_pop"}
SFX_TYPES = {"whoosh", "riser", "hit", "boom", "record_scratch", "pop", "ding", "shutter", "glitch", "swell"}
CARD_TYPES = {"lower_third", "chapter", "quote", "timeline"}
LEVELS = {"off", "light", "standard", "pro"}
SYSTEM_PROMPT = """You are a restrained senior video editor. Return JSON {\"beats\":[...]}. Each beat has beat_id,start_word,end_word,emphasis_words,entities,effects,sfx,cards. Use the supplied global word indices exactly; do not invent timestamps. Entity fields: name,type(person|brand|place|event|doc),label,role,image_query,importance(1-5),first_mention_word,public_status(public|private|unknown). Mark public only for clearly public figures/entities, private only for clearly private people, otherwise unknown; the asset resolver independently checks whether an unknown person has repeated exact-name public video references before any still is accepted. Labels must be neutral. Allegations are claims, never facts. Do not request Google Images or social-media photos; image_query provides search context for exact Wikimedia or public-video matching. Card types: lower_third,chapter,quote,timeline; <=7 words, <=2 lines. Each effect requires type,at_word,duration,intensity,reason; reason is new_entity,emphasis,punchline,topic_change,or reveal. Each SFX requires type and at_word. Be restrained; never cover faces, captions, hook, or platform UI. Research, narration, and EDL order must not change."""


def _text(value: Any, limit: int = 180) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _norm(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").lower()))


def _index(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        n = int(value)
        return n if n >= 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def level_for_format(config: dict, kind: str) -> str:
    # A per-format override wins; otherwise a user-supplied global edit_level wins.
    # With neither configured, long-form defaults to standard and Shorts to pro.
    per_key = "edit_level_short" if kind == "short" else "edit_level_long"
    raw = config.get(per_key)
    if raw is None or str(raw).strip() == "": raw = config.get("edit_level")
    default = "pro" if kind == "short" else "standard"
    level = str(raw).lower().strip() if raw is not None and str(raw).strip() else default
    return level if level in LEVELS else default


def cache_key(items: Iterable[dict], kind: str, level: str, style: dict | None = None) -> str:
    fields = ("k", "vid", "s", "e", "chapter", "speaker", "transcript_excerpt", "editorial_summary", "text")
    raw = json.dumps({"items": [{k: it.get(k) for k in fields} for it in items], "kind": kind,
                      "level": level, "style": style or {}, "schema": 1},
                     sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def snap_time_to_word_boundary(value: float, words: Iterable[dict], tolerance: float = 0.04) -> float | None:
    """Snap only if the requested point is within 40 ms of an existing word edge."""
    try:
        target = float(value); tol = max(0.0, min(0.04, float(tolerance)))
    except (TypeError, ValueError):
        return None
    points = []
    for word in words or []:
        for key in ("start", "end"):
            try: points.append((abs(float(word[key]) - target), float(word[key])))
            except (KeyError, TypeError, ValueError): pass
    if not points: return None
    distance, point = min(points)
    return point if distance <= tol + 1e-9 else None


def _neutral_role(role: str) -> str:
    s = _text(role, 80)
    return "" if re.search(r"\b(criminal|fraudster|thief|liar|guilty|abuser|scammer|corrupt)\b", s, re.I) else s


def validate_directive(raw: Any, words: list[dict], segments: list[dict], kind: str,
                       level: str = "standard", config: dict | None = None) -> dict:
    """Validate/clamp the model output; malformed suggestions become no-op suggestions."""
    if isinstance(raw, str):
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.I).strip()
        try: raw = json.loads(cleaned)
        except json.JSONDecodeError: return {"beats": [], "kind": kind, "level": level}
    if not isinstance(raw, dict) or not isinstance(raw.get("beats", []), list):
        return {"beats": [], "kind": kind, "level": level}
    word_by = {int(w["index"]): w for w in words if _index(w.get("index")) is not None}
    valid_indices = set(word_by)
    seg_by = {str(s.get("beat_id")): s for s in segments}
    corpus_tokens = set(_norm(" ".join(str(w.get("text", "")) for w in words)).split())
    entity_limit = {"off": 0, "light": 1, "standard": 3, "pro": 5}.get(level, 3)
    beats, total_entities, first_times = [], 0, {}
    last_effect_time, last_effect_type = -1e9, None
    accepted_sfx_times: list[float] = []
    for b in raw.get("beats", []):
        if not isinstance(b, dict): continue
        bid = str(b.get("beat_id", ""))
        if bid not in seg_by: continue
        start_i, end_i = _index(b.get("start_word")), _index(b.get("end_word"))
        if start_i not in valid_indices or end_i not in valid_indices or end_i < start_i:
            start_i, end_i = seg_by[bid].get("word_start_index"), seg_by[bid].get("word_end_index")
        if start_i not in valid_indices or end_i not in valid_indices or end_i < start_i: continue
        entities = []
        for e in b.get("entities", []) if isinstance(b.get("entities"), list) else []:
            if not isinstance(e, dict) or total_entities >= entity_limit: continue
            name = _text(e.get("name"), 80); typ = str(e.get("type", "")).lower().strip()
            first = _index(e.get("first_mention_word"))
            try: importance = max(1, min(5, int(e.get("importance", 3))))
            except (ValueError, TypeError): importance = 3
            public_status = str(e.get("public_status", "unknown")).lower().strip()
            if public_status not in {"public", "private", "unknown"}: public_status = "unknown"
            if not name or typ not in ENTITY_TYPES or first not in valid_indices or importance < 3: continue
            tokens = [t for t in _norm(name).split() if len(t) >= 3]
            near = _norm(" ".join(str(word_by.get(i, {}).get("text", "")) for i in range(max(0, first-4), first+5))).split()
            if not tokens or not any(t in corpus_tokens for t in tokens) or not any(t in near for t in tokens): continue
            name_key = _norm(name)
            mention_time = float(word_by[first].get("timeline_time", word_by[first].get("start", 0)))
            if name_key in first_times and mention_time - first_times[name_key] < 60: continue
            first_times[name_key] = mention_time
            entities.append({"name": name, "type": typ, "label": _text(e.get("label") or name, 72),
                             "role": _neutral_role(e.get("role", "")), "image_query": _text(e.get("image_query") or name, 120),
                             "importance": importance, "first_mention_word": first,
                             "public_status": public_status, "beat_id": bid})
            total_entities += 1
        cards = []
        for c in b.get("cards", []) if isinstance(b.get("cards"), list) else []:
            if not isinstance(c, dict): continue
            typ = str(c.get("type", "")).lower().strip(); txt = _text(c.get("text"), 100)
            if typ not in CARD_TYPES or not txt: continue
            txt = " ".join(txt.split()[:7])
            txt = re.sub(r"\b(fraudster|criminal|thief|guilty|scammer)\b", "allegation", txt, flags=re.I)
            cards.append({"type": typ, "text": txt})
            if len(cards) >= 2: break
        effects = []
        min_gap = 1.5 if kind == "short" else 10.0
        for fx in sorted((x for x in b.get("effects", []) if isinstance(x, dict)), key=lambda x: _index(x.get("at_word")) or 0):
            typ = str(fx.get("type", "")).lower().strip(); at = _index(fx.get("at_word")); reason = str(fx.get("reason", "")).lower().strip()
            if typ not in EFFECT_TYPES or at not in valid_indices or not start_i <= at <= end_i: continue
            if reason not in {"new_entity", "emphasis", "punchline", "topic_change", "reveal"}: continue
            at_time = float(word_by[at].get("timeline_time", word_by[at].get("start", 0)))
            if at_time - last_effect_time < min_gap or typ == last_effect_type: continue
            try: duration = max(0.15, min(4.0, float(fx.get("duration", 0.6))))
            except (TypeError, ValueError): duration = 0.6
            try: intensity = max(1, min(3, int(fx.get("intensity", 1))))
            except (TypeError, ValueError): intensity = 1
            effects.append({"type": typ, "at_word": at, "duration": duration, "intensity": intensity, "reason": reason})
            last_effect_time, last_effect_type = at_time, typ
        sfx = []
        for x in b.get("sfx", []) if isinstance(b.get("sfx"), list) else []:
            if not isinstance(x, dict): continue
            typ = str(x.get("type", "")).lower().strip(); at = _index(x.get("at_word"))
            if typ in SFX_TYPES and at in valid_indices and start_i <= at <= end_i:
                t = float(word_by[at].get("timeline_time", 0))
                if all(abs(t - old_t) >= 2.5 for old_t in accepted_sfx_times):
                    sfx.append({"type": typ, "at_word": at})
                    accepted_sfx_times.append(t)
        beats.append({"beat_id": bid, "start_word": start_i, "end_word": end_i,
                      "emphasis_words": sorted({x for x in (_index(v) for v in b.get("emphasis_words", [])) if x in valid_indices and start_i <= x <= end_i})[:10],
                      "entities": entities[:2], "effects": effects, "sfx": sfx, "cards": cards})
    return {"beats": beats, "validated_entity_count": total_entities, "kind": kind, "level": level}


def build_prompt(context: dict, kind: str, level: str, style: dict | None = None) -> str:
    compact = {"format": kind, "edit_level": level, "brand_style": style or {},
               "segments": context.get("segments", []), "words": context.get("words", []),
               "word_timing_note": context.get("word_timing_note", "")}
    return ("Create a restrained visual edit directive for this single output. Use global word indices exactly. "
            "Only emit entities mentioned in the transcript and clear speaker/chapter cards. For long-form first appearances, "
            "prefer a lower_third card with speaker name, role, source channel/title and date only when present in segment metadata. "
            "Never invent a role, source or date. Use public_status=unknown "
            "unless confidently public. Images may come from curated PNGs, attributed Wikimedia files, or exact-name public-video stills. "
            "Return JSON only; do not change research, scriptwriting, timing, or EDL order. CONTEXT JSON:\n" +
            json.dumps(compact, ensure_ascii=False, separators=(",", ":"), default=str))


def build_context(items: list[dict], kind: str, captions_fn, *, media_path_fn=None,
                  visual_probe_fn=None, word_provider_fn=None, max_words: int = 4500) -> dict:
    """Build one timestamped transcript context from EDL clip items."""
    segments, words, timeline = [], [], 0.0
    for ordinal, item in enumerate(items):
        if item.get('k')=='voiceover' and item.get('narration'):
            # Narration has no source-video subtitles. Expose the authored text
            # to the SAME director, marking interpolation honestly as estimated.
            bid=str(ordinal);text=str(item['narration']);tokens=text.split()
            duration=float(item.get('estimated_seconds') or len(tokens)/2.15)
            first=len(words)
            for j,token in enumerate(tokens):
                if len(words)>=max_words:break
                a=j*duration/max(1,len(tokens));b=(j+1)*duration/max(1,len(tokens))
                words.append({'index':len(words),'text':token,'start':round(a,3),'end':round(b,3),
                    'timeline_time':round(timeline+a,3),'beat_id':bid,'estimated':True})
            segments.append({'beat_id':bid,'vid':'narration:'+bid,'source_start':0,'source_end':duration,
                'chapter':item.get('chapter',''),'source_title':item.get('chapter',''),
                'text':text,'word_start_index':first,'word_end_index':len(words)-1,
                'narration_digest':hashlib.sha256(text.encode()).hexdigest(),'word_timing_quality':'narration_estimate'})
            timeline+=duration
            continue
        if item.get("k") != "clip" or not item.get("vid"): continue
        bid, vid = str(ordinal), str(item["vid"])
        try: lines = captions_fn(vid) or []
        except Exception: lines = []
        try: s, e = float(item.get("s", 0)), float(item.get("e", 0))
        except (ValueError, TypeError): continue
        clip_lines = [row for row in lines if len(row) >= 3 and float(row[1]) >= s-0.5 and float(row[0]) <= e+0.5]
        source_words, quality = None, "caption_estimate"
        if word_provider_fn and media_path_fn:
            try:
                wdata = word_provider_fn(vid, media_path_fn(vid), lines)
                if isinstance(wdata, dict): source_words, quality = wdata.get("words"), str(wdata.get("quality", "caption_estimate"))
            except Exception: pass
        if not source_words:
            source_words = []
            for row in clip_lines:
                try: a, b, text = float(row[0]), float(row[1]), str(row[2])
                except (TypeError, ValueError, IndexError): continue
                tokens = re.findall(r"\S+", text); weights = [max(1, len(re.sub(r"\W", "", t))) for t in tokens]
                total_weight = sum(weights) or len(tokens); cursor = a
                for j, (token, weight) in enumerate(zip(tokens, weights)):
                    finish = b if j == len(tokens)-1 else cursor + (b-a)*weight/total_weight
                    source_words.append({"start": cursor, "end": finish, "text": token, "estimated": True}); cursor = finish
            quality = "caption_estimate"
        selected = sorted([w for w in source_words if isinstance(w, dict) and float(w.get("end", 0)) > s and float(w.get("start", 0)) < e], key=lambda w: float(w.get("start", 0)))
        first_index, duration = len(words), max(0.0, e-s)
        seg = {"beat_id": bid, "vid": vid, "source_start": s, "source_end": e,
               "chapter": _text(item.get("chapter", ""), 90), "speaker": _text(item.get("speaker", ""), 80),
               "role": _text(item.get("role", ""), 60), "source_title": _text(item.get("source_title", ""), 160),
               "source_channel": _text(item.get("source_channel", ""), 100), "source_date": _text(item.get("source_date", ""), 40),
               "source_url": _text(item.get("source_url", ""), 250),
               "visual_info": {}, "timing_quality": quality, "word_start_index": None, "word_end_index": None,
               "timeline_start": round(timeline, 3), "duration": round(duration, 3),
               "text": _text(item.get("transcript_excerpt") or item.get("editorial_summary") or " ".join(str(w.get("text", "")) for w in selected), 2000)}
        if visual_probe_fn and media_path_fn:
            try: seg["visual_info"] = visual_probe_fn(media_path_fn(vid), s, e, kind) or {}
            except Exception: seg["visual_info"] = {"available": False, "note": "visual sampling unavailable"}
        for w in selected:
            if len(words) >= max_words: break
            try: a, b = float(w["start"]), float(w["end"])
            except (KeyError, ValueError, TypeError): continue
            if b <= a: continue
            words.append({"index": len(words), "text": _text(w.get("text"), 40), "start": round(a, 3), "end": round(b, 3),
                          "timeline_time": round(timeline + max(0, a-s), 3), "beat_id": bid,
                          "estimated": bool(w.get("estimated", quality != "word_aligned"))})
        if len(words) > first_index: seg["word_start_index"], seg["word_end_index"] = first_index, len(words)-1
        segments.append(seg); timeline += duration
        if len(words) >= max_words: break
    return {"segments": segments, "words": words,
            "word_timing_note": "word-aligned if the source cache says word_aligned; otherwise interpolated subtitle word estimates"}


def attach_visual_assignments(items: list[dict], context: dict, directive: dict, *, root,
                              asset_module, run_name: str = "", max_per_item: int = 2) -> tuple[list[dict], list[str]]:
    """Map validated entities/cards back to EDL clip items and register attributed assets."""
    copied = [dict(it) for it in items]
    for it in copied: it["_edit_graphics"] = []
    words_by = {int(w["index"]): w for w in context.get("words", []) if _index(w.get("index")) is not None}
    segments_by = {str(s.get("beat_id")): s for s in context.get("segments", [])}
    credits = []

    def add_graphic(index: int, graphic: dict):
        if index < 0 or index >= len(copied) or copied[index].get("k") != "clip": return
        target = copied[index]
        current = target.setdefault("_edit_graphics", [])
        if len(current) < max(1, min(2, int(max_per_item))): current.append(graphic)

    for beat in directive.get("beats", []):
        if not isinstance(beat, dict): continue
        for ent in beat.get("entities", []):
            if not isinstance(ent, dict): continue
            first = _index(ent.get("first_mention_word"))
            word = words_by.get(first) if first is not None else None
            if not word: continue
            try: target_index = int(word.get("beat_id", -1))
            except (ValueError, TypeError): continue
            target = copied[target_index] if 0 <= target_index < len(copied) else None
            if not target or target.get("k") != "clip": continue
            start_source = float(word.get("start", target.get("s", 0))) - 0.02
            item_start, item_end = float(target.get("s", 0)), float(target.get("e", 0))
            # Hold through the next sentence end if visible, otherwise 3 s; clamp to 2–4 s and clip end.
            same_beat = [w for w in context.get("words", []) if str(w.get("beat_id")) == str(word.get("beat_id")) and int(w.get("index", -1)) >= first]
            sentence_end = start_source + 3.0
            for sw in same_beat:
                if float(sw.get("end", 0)) <= start_source: continue
                if re.search(r"[.!?][\]\)'\"”’]*$", str(sw.get("text", ""))):
                    sentence_end = float(sw.get("end", sentence_end)); break
                if float(sw.get("start", 0)) - start_source >= 4.0: break
            duration = max(2.0, min(4.0, sentence_end - start_source))
            duration = min(duration, max(0.0, item_end - start_source))
            # Shorts' first 1.5 s are reserved for the hook. Do not cover it with a new picture/name tag.
            preroll = max(0.0, float(target.get("s", 0)) - 0.45)
            if duration < 1.4 or (str(directive.get("kind")) == "short" and start_source-preroll < 1.5):
                continue
            asset = asset_module.resolve_entity_asset(ent, root)
            if asset.get("kind") != "image" or not asset.get("path"):
                if ent.get("public_status") == "public" and ent.get("type") == "person":
                    asset_module.record_missing(ent, root, run_name=run_name)
            if asset.get("credit") and asset.get("source") in {"Wikimedia Commons", "public_video_frame", "source_video_frame"}:
                credits.append(str(asset["credit"]))
            speaker = str(target.get("speaker", "") or "")
            ent_tokens = set(_norm(str(ent.get("name", ""))).split())
            speaker_tokens = set(_norm(speaker).split())
            speaker_match = bool(ent_tokens and speaker_tokens and len(ent_tokens & speaker_tokens) >= min(1, len(ent_tokens)))
            add_graphic(target_index, {"graphic_type": "entity", "entity": ent, "asset": asset,
                                       "source_start": max(item_start, start_source), "source_end": min(item_end, start_source+duration),
                                       "speaker_name": speaker if speaker_match else "", "run_name": run_name})

        # Phase 1 supports compact lower thirds and chapter/quote panels as animated graphic overlays.
        start_word = _index(beat.get("start_word"))
        word = words_by.get(start_word) if start_word is not None else None
        if not word: continue
        try: target_index = int(word.get("beat_id", -1))
        except (TypeError, ValueError): continue
        target = copied[target_index] if 0 <= target_index < len(copied) else None
        if not target or target.get("k") != "clip": continue
        for card in beat.get("cards", []):
            if len(target.get("_edit_graphics", [])) >= max_per_item: break
            if not isinstance(card, dict): continue
            typ = str(card.get("type", ""))
            if typ not in {"lower_third", "chapter", "quote"}: continue
            start_source = float(word.get("start", target.get("s", 0))) - 0.02
            item_start, item_end = float(target.get("s", 0)), float(target.get("e", 0))
            if str(directive.get("kind")) == "short" and start_source - max(0.0, item_start-0.45) < 1.5: continue
            add_graphic(target_index, {"graphic_type": typ, "text": _text(card.get("text"), 100),
                                       "source_start": max(item_start, start_source),
                                       "source_end": min(item_end, max(start_source+2.2, start_source+0.1)),
                                       "run_name": run_name})
    return copied, list(dict.fromkeys(credits))

# Structured-output schema used by google-genai when Pydantic is installed (normal bot setup).
try:
    from pydantic import BaseModel, Field
    from typing import Literal
except Exception:  # offline/unit-only environments can still validate raw JSON
    EditDirective = None  # type: ignore[assignment,misc]
else:
    class DirectiveEntity(BaseModel):
        name: str
        type: Literal["person", "brand", "place", "event", "doc"]
        label: str = ""
        role: str = ""
        image_query: str = ""
        importance: int = 3
        first_mention_word: int
        public_status: Literal["public", "private", "unknown"] = "unknown"

    class DirectiveEffect(BaseModel):
        type: Literal["punch_in", "push", "whip", "freeze_zoom", "shake", "flash", "speed_ramp",
                      "highlight_box", "kinetic_text", "stat_pop", "date_stamp", "quote_card", "emoji_pop"]
        at_word: int
        duration: float = 0.6
        intensity: int = 1
        reason: Literal["new_entity", "emphasis", "punchline", "topic_change", "reveal"]

    class DirectiveSfx(BaseModel):
        type: Literal["whoosh", "riser", "hit", "boom", "record_scratch", "pop", "ding", "shutter", "glitch", "swell"]
        at_word: int

    class DirectiveCard(BaseModel):
        type: Literal["lower_third", "chapter", "quote", "timeline"]
        text: str

    class DirectiveBeat(BaseModel):
        beat_id: str
        start_word: int
        end_word: int
        emphasis_words: list[int] = Field(default_factory=list)
        entities: list[DirectiveEntity] = Field(default_factory=list)
        effects: list[DirectiveEffect] = Field(default_factory=list)
        sfx: list[DirectiveSfx] = Field(default_factory=list)
        cards: list[DirectiveCard] = Field(default_factory=list)

    class EditDirective(BaseModel):
        beats: list[DirectiveBeat] = Field(default_factory=list)
