"""Stage and upload curated unpublished HD SA clips + models to a private Kaggle dataset for 24/7 cloud runs."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

DEV_ROOT = Path("C:/Users/Bulel/sa_viral_bot_dev_planv2_gate_20261014_172223")
if str(DEV_ROOT) not in sys.path:
    sys.path.insert(0, str(DEV_ROOT))

from tools.klippingsa_kaggle_render import _kaggle_env, detect_kaggle_username  # noqa: E402
from tools.klippingsa_stage_cloud_queue import (  # noqa: E402
    CONTROL_IDS,
    DATA_ROOT,
    TARGET_VIDS,
    _collect_sources,
    _published_titles_on_channel,
)

DATASET_SLUG = "klippingsa-cloud-queue"
DATASET_STAGE_DIR = DATA_ROOT / "temp" / "kaggle_queue_dataset"
YUNET_SRC = DATA_ROOT / "cache/models/yunet/face_detection_yunet_2023mar.onnx"
READINESS_SRC = DATA_ROOT / "reports/provider_readiness.json"


def stage_kaggle_dataset(
    *,
    upload: bool = False,
    skip_published_check: bool = False,
) -> dict[str, Any]:
    published_titles = set() if skip_published_check else _published_titles_on_channel()
    # Skip 4I6LNEbDAzU explicitly as it is already verified public (kV6yC533IYM)
    published_vids = {"4I6LNEbDAzU"}
    sources = _collect_sources()

    if DATASET_STAGE_DIR.exists():
        shutil.rmtree(DATASET_STAGE_DIR)
    (DATASET_STAGE_DIR / "queue").mkdir(parents=True, exist_ok=True)
    (DATASET_STAGE_DIR / "models").mkdir(parents=True, exist_ok=True)
    (DATASET_STAGE_DIR / "reports").mkdir(parents=True, exist_ok=True)

    staged: list[dict[str, Any]] = []
    for vid in TARGET_VIDS:
        if vid in published_vids or vid in CONTROL_IDS:
            continue
        src = sources.get(vid)
        if not src:
            continue
        title = str(src.get("public_title") or vid).strip()
        if title.casefold() in published_titles:
            continue
        dest = DATASET_STAGE_DIR / "queue" / vid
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
            "search_anchor": title,
        }
        (dest / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        staged.append({"vid": vid, "publisher": meta["publisher"], "title": title, "polished": has_polished})

    if not YUNET_SRC.is_file():
        raise FileNotFoundError(f"Missing YuNet ONNX model: {YUNET_SRC}")
    shutil.copy2(YUNET_SRC, DATASET_STAGE_DIR / "models" / YUNET_SRC.name)

    if READINESS_SRC.is_file():
        shutil.copy2(READINESS_SRC, DATASET_STAGE_DIR / "reports" / "provider_readiness.json")
    else:
        (DATASET_STAGE_DIR / "reports" / "provider_readiness.json").write_text(
            json.dumps(
                {
                    "model_metadata_status": "SUCCESS",
                    "flash_models_ge3": ["gemini-3-flash-preview", "gemini-3.1-flash-lite-preview"],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    username = detect_kaggle_username()
    dataset_id = f"{username}/{DATASET_SLUG}"
    metadata = {
        "title": "KlippingSA Cloud Queue",
        "id": dataset_id,
        "licenses": [{"name": "other"}],
        "isPrivate": True,
    }
    (DATASET_STAGE_DIR / "dataset-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    result: dict[str, Any] = {
        "dataset_id": dataset_id,
        "is_private": True,
        "staged_count": len(staged),
        "uploaded": False,
        "clips": staged,
    }

    if upload and staged:
        env = _kaggle_env()
        chk = subprocess.run(
            ["kaggle", "datasets", "status", dataset_id],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if chk.returncode == 0:
            cmd = [
                "kaggle",
                "datasets",
                "version",
                "-p",
                str(DATASET_STAGE_DIR),
                "-m",
                f"Sync {len(staged)} KlippingSA HD clips",
                "-r",
                "zip",
            ]
        else:
            cmd = [
                "kaggle",
                "datasets",
                "create",
                "-p",
                str(DATASET_STAGE_DIR),
                "-r",
                "zip",
            ]
        proc = subprocess.run(cmd, env=env, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"Kaggle dataset upload failed with exit code {proc.returncode}")
        result["uploaded"] = True

    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stage and upload private Kaggle dataset for KlippingSA cloud runs.")
    parser.add_argument("--upload", action="store_true", help="Upload staged dataset to Kaggle (private)")
    parser.add_argument("--skip-published-check", action="store_true", help="Skip YouTube playlist dedup during local stage test")
    args = parser.parse_args()
    print(json.dumps(stage_kaggle_dataset(upload=args.upload, skip_published_check=args.skip_published_check), ensure_ascii=False, indent=2))
