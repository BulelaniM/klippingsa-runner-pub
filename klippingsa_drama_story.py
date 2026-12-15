"""Compile an attributed two-person research ledger before editing or synthesis."""

from datetime import date, timedelta
import re
from urllib.parse import urlsplit


def research_queries(participants, through):
    """Give the researcher separate origin, opposing-account and recent searches."""
    first, second = participants
    pair = f'"{first}" "{second}"'
    previous = through - timedelta(days=7)
    tomorrow = through + timedelta(days=1)
    return {
        "origin": [f"{pair} first incident original clip origin",
                   f"{pair} original podcast post before public dispute"],
        "accounts": [f'"{speaker}" responds to "{other}" podcast interview original'
                     for speaker, other in ((first, second), (second, first))],
        "recent": [f"{pair} response follow-up site:{platform} after:{previous} before:{tomorrow}"
                   for platform in ("youtube.com", "x.com", "instagram.com", "tiktok.com")],
    }


def delivery(line):
    """Split editorial cues into voiced phrases and explicit delivery settings."""
    parts = re.split(r"(\[beat\]|\[punch\]|\[quick\])", line)
    cue = "natural"
    phrases = []
    for part in parts:
        if part in ("[beat]", "[punch]", "[quick]"):
            cue = part[1:-1]
        elif part.strip():
            phrases.append({"text": part.strip(), "pause_before_ms": 240 if cue in ("beat", "punch") else 0,
                            "tempo": {"punch": .93, "quick": 1.07}.get(cue, 1),
                            "exaggeration": {"punch": .58, "quick": .54}.get(cue, .55)})
            cue = "natural"
    return phrases


def compile_story(research):
    if research.get("channel") != "klippingsa":
        raise ValueError("Explicit KlippingSA channel required")
    people = research["participants"]
    if len(people) != 2 or len(set(people)) != 2:
        raise ValueError("Two distinct participants required")
    coverage = research["recent_search"]
    end = date.fromisoformat(coverage["through"])
    start = end - timedelta(days=6)
    if date.fromisoformat(coverage["from"]) != start or not coverage.get("queries"):
        raise ValueError("Record a separate seven-day search and its queries")
    events = sorted(research["events"], key=lambda row: (row["date"] is not None, row["date"] or ""))
    if len({row["id"] for row in events}) != len(events):
        raise ValueError("Duplicate event identifier")
    issues, script, used, sides = [], [], set(), set()
    included_events = set()
    for event in events:
        day = date.fromisoformat(event["date"]) if event["date"] else None
        url = urlsplit(event["source_url"])
        if url.scheme != "https" or not url.hostname or not event.get("attribution"):
            raise ValueError("Every event requires an attributable HTTPS source")
        if day and day > end:
            raise ValueError("Event falls after the research cutoff")
        clips = event.get("clips", [])
        if not event.get("included"):
            continue
        if not set(event["who"]).intersection(people):
            issues.append(f"{event['id']} has no attributed participant")
        if day is None or event.get("clip_available") is not True:
            issues.append(f"{event['id']} needs a published date and available clip")
        if not clips:
            issues.append(f"{event['id']} has no selected clip")
        for clip in clips:
            setup = delivery(clip.get("setup", ""))
            if not setup or not clip.get("source_id") or not clip.get("id") or not clip.get("attribution"):
                issues.append(f"{event['id']} has a clip without context or attribution")
                continue
            if clip["id"] in used:
                raise ValueError("Duplicate clip identifier")
            used.add(clip["id"])
            script.append({"event_id": event["id"], "setup": setup, "clip": clip})
            included_events.add(event["id"])
            sides.update(event["who"])
    sparks = {event["id"] for event in events if event["role"] == "spark"
              and event.get("origin_verified") is True and event["id"] in included_events}
    if not sparks:
        issues.append("No verified spark clip. Identify the original incident or mark the origin gap.")
    elif script[0]["event_id"] not in sparks:
        issues.append("The first source clip must show the verified spark.")
    if not set(people).issubset(sides):
        issues.append("Include attributable material from both participants.")
    recent = [e for e in events if e["date"] and start <= date.fromisoformat(e["date"]) <= end
              and e.get("new_development") is True]
    if recent and recent[-1]["id"] not in included_events:
        issues.append("The latest identified development has no selected clip.")
    elif not recent and coverage.get("outcome") != "none_found":
        issues.append("Latest update search is incomplete.")
    return {"channel": "klippingsa", "status": "HOLD" if issues else "PASS",
            "participants": people, "recent_search": coverage,
            "events": events, "script": script, "issues": issues,
            "latest_update": recent[-1]["id"] if recent else None}


def check_render_manifest(plan, manifest):
    """Check that each long-form source clip actually follows its voiced setup."""
    issues = list(plan["issues"])
    expected = plan["script"]
    sources = {source["source_id"]: source for source in manifest.get("sources", [])}
    long_projects = [p for p in manifest.get("projects", []) if p["kind"] == "long"]
    if not long_projects:
        issues.append("A chronological long edit is required.")
    for project in long_projects:
        pairs = []
        segments = project["segments"]
        for index, clip in enumerate(segments):
            if clip.get("narration_path"):
                continue
            setup = segments[index - 1] if index else {}
            text = setup.get("narration_text", "") if setup.get("narration_path") else ""
            pairs.append((clip["id"], clip.get("source_id"), text))
        wanted = [(row["clip"]["id"], row["clip"]["source_id"],
                   " ".join(phrase["text"] for phrase in row["setup"])) for row in expected]
        if pairs != wanted or any(source_id not in sources or not sources[source_id].get("original_url")
                                  for _, source_id, _ in pairs):
            issues.append("Long edit must match the chronological clips and their immediately preceding voiced setups.")
    return issues


if __name__ == "__main__":
    import argparse
    import json
    from klippingsa_story_paths import Storage

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--participants", nargs=2, help="Print research queries for a new story")
    parser.add_argument("--through", type=date.fromisoformat, default=date.today())
    parser.add_argument("--research")
    parser.add_argument("--output")
    args = parser.parse_args()
    if args.participants:
        print(json.dumps(research_queries(args.participants, args.through), indent=2))
        raise SystemExit(0)
    if not args.research or not args.output:
        parser.error("--research and --output are required to compile a timeline")
    storage = Storage().configure_environment()
    plan = compile_story(json.loads(storage.input(args.research).read_text(encoding="utf-8")))
    target = storage.output(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"status": plan["status"], "issues": plan["issues"], "path": str(target)}))
