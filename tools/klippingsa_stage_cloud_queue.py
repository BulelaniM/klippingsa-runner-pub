"""Stage verified unpublished HD KlippingSA source clips for 24/7 cloud runs on dzeylam Modal."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

DEV_ROOT = Path("C:/Users/Bulel/sa_viral_bot_dev_planv2_gate_20261014_172223")
DATA_ROOT = Path("D:/SA_Viral_Bot/KlippingSA/story_first_refresh_20261117")
RESEARCH_ROOT = DATA_ROOT / "research"
STAGE_ROOT = DATA_ROOT / "temp" / "cloud_queue_stage"
CHANNEL_ID = "UCJLbAuOveOzeMdN5Zq94SYg"
CONTROL_IDS = frozenset({
    "9vgQmCDJwg4", "6zEA3mVrPTs", "-Mk-ZH2M-mw", "zPDA0reaxq4", "9EFgNYyIX98", "j3FGcyzpGx4",
})
TARGET_VIDS = (
    "4I6LNEbDAzU",
    "HYt37dTqJ30",
    "o6S8-8ZY-EE",
    "8lajDJ-RUmg",
    "6GQWG-wQcsA",
    "3DBL7Rn7wiQ",
    "uMKO9sKBTTk",
    "a5W5Ib4GpW4",
    "yGPzvi5Xa1c",
    "Q6yLPz3aw68",
    "S-1ZonDBKA4",
    "CTKt3zOt-jQ",
    "HVqQHZs5wtU",
    "c9HGaTcktpo",
    "oUjiKgaU1tM",
    "nZnAaflkCj8",
    "PmTLPeMWB5g",
)


def _published_titles_on_channel() -> set[str]:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    token_path = DEV_ROOT / "config/oauth/klippingsa/token.local.json"
    if not token_path.is_file():
        return set()
    info = json.loads(token_path.read_text("utf-8"))
    creds = Credentials.from_authorized_user_info(info)
    if not creds.valid and creds.refresh_token:
        creds.refresh(Request())
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    ch = yt.channels().list(part="id,contentDetails", mine=True).execute().get("items") or []
    if not ch or ch[0].get("id") != CHANNEL_ID:
        return set()
    uploads_id = ch[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    pl = yt.playlistItems().list(part="snippet", playlistId=uploads_id, maxResults=50).execute()
    return {
        str(it.get("snippet", {}).get("title") or "").strip().casefold()
        for it in (pl.get("items") or [])
        if str(it.get("snippet", {}).get("title") or "").strip()
    }


def _collect_sources() -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for p in sorted(RESEARCH_ROOT.rglob("*.json")):
        if p.name not in ("evidence.json", "source_evidence.json") and "evidence" not in p.name:
            continue
        try:
            payload = json.loads(p.read_text("utf-8"))
        except Exception:
            continue
        for src in (payload.get("sources") or []):
            vid = str(src.get("source_id") or "").strip()
            mp4 = Path(str(src.get("path") or ""))
            if vid not in TARGET_VIDS or vid in CONTROL_IDS or not mp4.is_file():
                continue
            tr_path = Path(str(src.get("transcript_path") or ""))
            score = (1 if tr_path.is_file() else 0, mp4.stat().st_size)
            prev = found.get(vid)
            if prev is None or score > prev["_score"]:
                found[vid] = {**src, "_mp4": mp4, "_tr": tr_path, "_score": score}
    return found


def stage_queue(*, upload: bool = False, profile: str = "dzeylam", only_vids: list[str] | None = None) -> list[dict[str, Any]]:
    published_titles = _published_titles_on_channel()
    sources = _collect_sources()
    selected_vids = [v for v in (only_vids or list(TARGET_VIDS)) if v in TARGET_VIDS]
    if STAGE_ROOT.exists():
        shutil.rmtree(STAGE_ROOT)
    STAGE_ROOT.mkdir(parents=True, exist_ok=True)

    staged: list[dict[str, Any]] = []
    for vid in selected_vids:
        src = sources.get(vid)
        if not src:
            continue
        title = str(src.get("public_title") or vid).strip()
        if title.casefold() in published_titles:
            continue
        dest = STAGE_ROOT / vid
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src["_mp4"], dest / f"{vid}.mp4")

        tr = src["_tr"]
        has_polished = False
        if isinstance(tr, Path) and tr.is_file():
            try:
                tr_data = json.loads(tr.read_text("utf-8"))
                if isinstance(tr_data, dict) and tr_data.get("segments"):
                    shutil.copy2(tr, dest / f"{vid}.polished.json")
                    has_polished = True
            except Exception:
                pass

        meta = {
            "source_id": vid,
            "url": str(src.get("url") or f"https://www.youtube.com/watch?v={vid}"),
            "publisher": str(src.get("publisher") or "MacG"),
            "publisher_id": src.get("publisher_id"),
            "public_title": title,
            "published": str(src.get("published") or ""),
            "published_at": str(src.get("published_at") or ""),
            "search_anchor": "MacG Sol subscription air fryer podcast" if vid == "4I6LNEbDAzU" else title,
        }
        (dest / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        staged.append({"vid": vid, "publisher": meta["publisher"], "title": title, "polished": has_polished})

    if upload and staged:
        if only_vids:
            for item in staged:
                vid = item["vid"]
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "modal",
                        "volume",
                        "put",
                        "--profile",
                        profile,
                        "-f",
                        "klippingsa-live-state",
                        str(STAGE_ROOT / vid),
                        f"/queue/{vid}",
                    ],
                    check=False,
                )
                if proc.returncode != 0:
                    raise RuntimeError(f"Modal volume put failed for {vid} with exit code {proc.returncode}")
        else:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "modal",
                    "volume",
                    "put",
                    "--profile",
                    profile,
                    "-f",
                    "klippingsa-live-state",
                    str(STAGE_ROOT),
                    "/queue",
                ],
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"Modal volume put failed with exit code {proc.returncode}")
    return staged


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stage and upload curated HD clips to KlippingSA cloud queue.")
    parser.add_argument("--upload", action="store_true", help="Upload staged clips to Modal volume klippingsa-live-state")
    parser.add_argument("--only-vids", default="", help="Comma-separated subset of TARGET_VIDS to stage/upload")
    parser.add_argument("--profile", default="dzeylam", help="Modal CLI profile (default: dzeylam)")
    args = parser.parse_args()
    vids = [v.strip() for v in args.only_vids.split(",") if v.strip()] if args.only_vids.strip() else None
    res = stage_queue(upload=args.upload, profile=args.profile, only_vids=vids)
    print(json.dumps({"staged_count": len(res), "uploaded": args.upload, "clips": res}, ensure_ascii=False, indent=2))
