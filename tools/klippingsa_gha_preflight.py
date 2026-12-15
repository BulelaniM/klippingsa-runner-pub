"""Fast 3-unit YouTube Data API quota-day and cooldown preflight gate for GitHub Actions."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any

DEFAULT_CHANNEL_ID = "UCJLbAuOveOzeMdN5Zq94SYg"
LONG_MIN_SECONDS = 180.0


def _ensure_utc(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def _parse_iso_utc(raw: str) -> dt.datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return _ensure_utc(parsed)


def _latest_yt_quota_reset_utc(now_utc: dt.datetime) -> dt.datetime:
    """Return the most recent YouTube API daily quota reset (08:00 UTC / 10:00 SAST)."""
    now = _ensure_utc(now_utc)
    today_reset = now.replace(hour=8, minute=0, second=0, microsecond=0)
    if now >= today_reset:
        return today_reset
    return today_reset - dt.timedelta(days=1)


def _matches_kind(duration_seconds: float, kind: str) -> bool:
    if kind == "long":
        return duration_seconds > LONG_MIN_SECONDS
    if kind == "short":
        return 0.0 < duration_seconds <= LONG_MIN_SECONDS
    raise ValueError(f"Unsupported kind: {kind!r}")


def _evaluate_quota_gate(
    pub_records: list[dict[str, Any]],
    now_utc: dt.datetime,
    *,
    kind: str,
    min_gap_hours: float,
    max_per_day: int,
) -> dict[str, Any]:
    """Decide whether a cloud upload run should proceed based on YouTube quota-day cap and cooldown."""
    now = _ensure_utc(now_utc)
    reset_utc = _latest_yt_quota_reset_utc(now)

    today_count = 0
    latest_pub: dt.datetime | None = None

    for rec in pub_records:
        try:
            dur = float(rec.get("duration_seconds") or 0.0)
        except (TypeError, ValueError):
            dur = 0.0
        if not _matches_kind(dur, kind):
            continue

        pub_dt = _parse_iso_utc(str(rec.get("published_at") or ""))
        if pub_dt is None:
            continue

        if pub_dt >= reset_utc:
            today_count += 1
        if latest_pub is None or pub_dt > latest_pub:
            latest_pub = pub_dt

    hours_since_last: float | None = None
    if latest_pub is not None:
        hours_since_last = max(0.0, (now - latest_pub).total_seconds() / 3600.0)

    if today_count >= max_per_day:
        should_run = False
        reason = "daily_cap_reached"
    elif hours_since_last is not None and hours_since_last < min_gap_hours:
        should_run = False
        reason = "cooldown_active"
    else:
        should_run = True
        reason = "ok"

    return {
        "should_run": should_run,
        "reason": reason,
        "kind": kind,
        "today_count": today_count,
        "max_per_day": max_per_day,
        "min_gap_hours": min_gap_hours,
        "hours_since_last": round(hours_since_last, 2) if hours_since_last is not None else None,
        "reset_utc": reset_utc.isoformat(),
    }


def _fetch_recent_public_records(raw_token: str, channel_id: str) -> list[dict[str, Any]]:
    """Fetch up to 25 recent public uploads using 3 YouTube Data API units."""
    import isodate
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    token_info = json.loads(raw_token)
    creds = Credentials.from_authorized_user_info(token_info)
    if not creds.valid and creds.refresh_token:
        creds.refresh(Request())

    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    ch_resp = yt.channels().list(part="contentDetails", id=channel_id).execute()
    ch_items = ch_resp.get("items") or []
    if not ch_items:
        return []
    uploads_id = ch_items[0]["contentDetails"]["relatedPlaylists"]["uploads"]

    pl_resp = yt.playlistItems().list(
        part="contentDetails,snippet,status",
        playlistId=uploads_id,
        maxResults=25,
    ).execute()
    pub_by_vid: dict[str, str] = {}
    for item in pl_resp.get("items") or []:
        privacy = ((item.get("status") or {}).get("privacyStatus") or "").lower()
        if privacy != "public":
            continue
        content_details = item.get("contentDetails") or {}
        snippet = item.get("snippet") or {}
        vid = str(content_details.get("videoId") or "").strip()
        pub_at = str(content_details.get("videoPublishedAt") or snippet.get("publishedAt") or "").strip()
        if vid and pub_at:
            pub_by_vid[vid] = pub_at

    if not pub_by_vid:
        return []

    vids_resp = yt.videos().list(part="contentDetails", id=",".join(pub_by_vid.keys())).execute()
    records: list[dict[str, Any]] = []
    for row in vids_resp.get("items") or []:
        vid = str(row.get("id") or "").strip()
        iso_dur = str((row.get("contentDetails") or {}).get("duration") or "")
        if not vid or not iso_dur:
            continue
        dur_seconds = float(isodate.parse_duration(iso_dur).total_seconds())
        records.append(
            {
                "video_id": vid,
                "published_at": pub_by_vid.get(vid, ""),
                "duration_seconds": dur_seconds,
            }
        )
    return records


def _check_youtube_live(
    *,
    kind: str,
    min_gap_hours: float,
    max_per_day: int,
    force: bool = False,
    now_utc: dt.datetime | None = None,
) -> dict[str, Any]:
    """Run the live preflight check, failing open if credentials or API lookup fail."""
    now = _ensure_utc(now_utc or dt.datetime.now(dt.timezone.utc))
    if force:
        return {
            "should_run": True,
            "reason": "forced",
            "kind": kind,
            "today_count": None,
            "max_per_day": max_per_day,
            "min_gap_hours": min_gap_hours,
            "hours_since_last": None,
            "reset_utc": _latest_yt_quota_reset_utc(now).isoformat(),
        }

    raw_token = os.environ.get("KLIPPINGSA_YT_TOKEN_JSON", "").strip()
    channel_id = os.environ.get("KLIPPINGSA_CHANNEL_ID", DEFAULT_CHANNEL_ID).strip() or DEFAULT_CHANNEL_ID
    if not raw_token:
        return {
            "should_run": True,
            "reason": "missing_token_fail_open",
            "kind": kind,
            "today_count": None,
            "max_per_day": max_per_day,
            "min_gap_hours": min_gap_hours,
            "hours_since_last": None,
            "reset_utc": _latest_yt_quota_reset_utc(now).isoformat(),
        }

    try:
        records = _fetch_recent_public_records(raw_token, channel_id)
        return _evaluate_quota_gate(
            records,
            now,
            kind=kind,
            min_gap_hours=min_gap_hours,
            max_per_day=max_per_day,
        )
    except Exception as exc:
        return {
            "should_run": True,
            "reason": f"error_fail_open:{type(exc).__name__}",
            "kind": kind,
            "today_count": None,
            "max_per_day": max_per_day,
            "min_gap_hours": min_gap_hours,
            "hours_since_last": None,
            "reset_utc": _latest_yt_quota_reset_utc(now).isoformat(),
        }


def _write_github_output(github_output: str, result: dict[str, Any]) -> None:
    if not github_output:
        return
    out_path = Path(github_output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    should_val = "true" if result.get("should_run") else "false"
    lines = [
        f"should_run={should_val}\n",
        f"reason={result.get('reason', 'unknown')}\n",
    ]
    with out_path.open("a", encoding="utf-8") as fh:
        fh.writelines(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="YouTube quota-day preflight check for KlippingSA.")
    parser.add_argument("--kind", choices=("long", "short"), required=True)
    parser.add_argument("--min-gap-hours", type=float, default=6.0)
    parser.add_argument("--max-per-day", type=int, default=2)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT", ""))
    args = parser.parse_args(argv)

    result = _check_youtube_live(
        kind=args.kind,
        min_gap_hours=args.min_gap_hours,
        max_per_day=args.max_per_day,
        force=args.force,
    )
    _write_github_output(args.github_output, result)
    print(
        "[preflight] "
        f"kind={result['kind']} should_run={result['should_run']} reason={result['reason']} "
        f"today={result['today_count']}/{result['max_per_day']} "
        f"hours_since={result['hours_since_last']} min_gap={result['min_gap_hours']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
