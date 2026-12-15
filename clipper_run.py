"""Run the KlippingSA clipper with its configured provider chain and quota store."""
import argparse
import json
from pathlib import Path

from clipper import pipeline, settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", required=True)
    parser.add_argument("--transcript", default="transcript.json")
    parser.add_argument("--rights", default="OWN")
    parser.add_argument("--url", default="https://example.com")
    parser.add_argument("--title", default="Test")
    parser.add_argument("--out", default="clips_llm_out")
    parser.add_argument("--quota-store", default="clipper_quota.json")
    args = parser.parse_args()

    transcript_path = Path(args.transcript)
    transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
    providers = settings.build_providers()
    store = settings.build_store(args.quota_store)
    manifest = pipeline.run(
        args.video,
        transcript["words"],
        args.rights,
        args.url,
        args.title,
        args.out,
        providers=providers,
        store=store,
        use_faces=True,
    )
    print(json.dumps({
        "llm_provider": manifest.get("llm_provider"),
        "log": manifest.get("log", []),
        "clips": len(manifest.get("clips", [])),
        "failed": len(manifest.get("failed", [])),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
