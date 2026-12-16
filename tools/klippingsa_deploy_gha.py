"""Stage clean KlippingSA source repo, deploy private GitHub Actions runner, and sync encrypted secrets."""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

DEV_ROOT = Path("C:/Users/Bulel/sa_viral_bot_dev_planv2_gate_20261014_172223")
if str(DEV_ROOT) not in sys.path:
    sys.path.insert(0, str(DEV_ROOT))

from tools.klippingsa_kaggle_render import detect_kaggle_username  # noqa: E402

DATA_ROOT = Path("D:/SA_Viral_Bot/KlippingSA/story_first_refresh_20261117")
STAGE_REPO = DATA_ROOT / "temp" / "gha_deploy_repo"
DEFAULT_REPO_NAME = "klippingsa-runner-pub"
CHANNEL_ID = "UCJLbAuOveOzeMdN5Zq94SYg"
KAGGLE_DATASET_SLUG = "klippingsa-cloud-queue"

IGNORE_DIRS = frozenset({
    ".git",
    ".agents",
    ".autonomy",
    ".pytest_cache",
    "-o",
    "-v",
    "__pycache__",
    "v2_bravos_engine",
    "repair_backup_20261113",
    "SA_VIRAL_BOT_PLAN_V3_RELEASE_CANDIDATE_20261026",
    "clips_faces_out",
    "clips_out",
    "clips_run_out",
    "cloud_production",
    "clipper",
    "dossiers",
    "examples",
    "inputs",
    "logs",
    "docs",
    "out",
    "raw",
    "recipes",
    "render_v7",
    "review",
    "rollback",
    "scratch",
    "transcript",
    "vendor",
    "voices",
    "voice_references",
    "work",
    "reports",
    "tests",
    "downloads",
    "temp",
    "cache",
    "renders",
    "backups",
    "notebooks",
})

IGNORE_REL_PREFIXES = (
    "config/oauth",
    "config/_owner_local_billing_backup",
    "config/paper_trail_review",
    "assets/r7_media",
    "styles/voice_references",
)

IGNORE_FILE_GLOBS = (
    ".env",
    ".env*",
    "*.pyc",
    "*.pyo",
    "*.mp4",
    "*.mkv",
    "*.mov",
    "*.wav",
    "*.mp3",
    "*.zip",
    "*.exe",
    "*.dll",
    "*.local.*",
    "*.key",
    "*.key.*",
    "*.pub",
    "*.clixml",
    "client_secret*.json",
    "*token*.json",
    "*.jpg",
    "config.json.*",
    "paper_trail*",
    "colab_production_runner.py",
    "klippingsa_sync_yt_cookies.py",
    "klippingsa_channel_align.py",
    "*_handoff*.md",
    "HANDOFF*.md",
    "ANTIGRAVITY_*.md",
    "WEB_CHATGPT_*.md",
    "PLAN*.md",
)


def _should_skip(rel_posix: str, name: str, is_dir: bool) -> bool:
    if rel_posix.startswith("assets/klippingsa_brand/"):
        return False
    if is_dir and name in IGNORE_DIRS:
        return True
    for pref in IGNORE_REL_PREFIXES:
        if rel_posix == pref or rel_posix.startswith(pref + "/"):
            return True
    if not is_dir:
        for pat in IGNORE_FILE_GLOBS:
            if fnmatch.fnmatch(name.lower(), pat.lower()):
                return True
        if "/" not in rel_posix and name.lower().endswith(".png"):
            return True
    return False


def stage_clean_repo() -> dict[str, Any]:
    def _on_rm_err(func, path, _exc_info):
        try:
            os.chmod(path, 0o700)
            func(path)
        except OSError:
            pass

    if STAGE_REPO.exists():
        shutil.rmtree(STAGE_REPO, onerror=_on_rm_err)
    STAGE_REPO.mkdir(parents=True, exist_ok=True)

    copied_files = 0
    total_bytes = 0
    for root, dirs, files in os.walk(DEV_ROOT):
        root_path = Path(root)
        rel_dir = "" if root_path == DEV_ROOT else root_path.relative_to(DEV_ROOT).as_posix()
        kept_dirs: list[str] = []
        for d in sorted(dirs):
            rel_sub = f"{rel_dir}/{d}" if rel_dir else d
            if not _should_skip(rel_sub, d, True):
                kept_dirs.append(d)
        dirs[:] = kept_dirs

        for f in sorted(files):
            rel_file = f"{rel_dir}/{f}" if rel_dir else f
            if _should_skip(rel_file, f, False):
                continue
            src = root_path / f
            dst = STAGE_REPO / rel_file
            dst.parent.mkdir(parents=True, exist_ok=True)
            if rel_file == "config.json":
                cfg_obj = json.loads(src.read_text("utf-8"))

                def _redact_cfg(node: Any) -> Any:
                    if isinstance(node, dict):
                        out: dict[str, Any] = {}
                        for k, v in node.items():
                            kl = str(k).lower()
                            if any(tok in kl for tok in ("api_key", "speech_key", "secret", "token", "password")):
                                out[k] = "" if isinstance(v, str) else None
                            else:
                                out[k] = _redact_cfg(v)
                        return out
                    if isinstance(node, list):
                        return [_redact_cfg(x) for x in node]
                    return node

                dst.write_text(json.dumps(_redact_cfg(cfg_obj), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                copied_files += 1
                total_bytes += dst.stat().st_size
                continue
            shutil.copy2(src, dst)
            copied_files += 1
            total_bytes += src.stat().st_size

    wf_src = DEV_ROOT / "tools/klippingsa_gha_workflow.yml"
    wf_dst = STAGE_REPO / ".github/workflows/klippingsa-cloud-live.yml"
    wf_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(wf_src, wf_dst)
    copied_files += 1

    long_wf_src = DEV_ROOT / "tools/klippingsa_gha_long_workflow.yml"
    if long_wf_src.is_file():
        long_wf_dst = STAGE_REPO / ".github/workflows/klippingsa-long-live.yml"
        shutil.copy2(long_wf_src, long_wf_dst)
        copied_files += 1

    # Guardrail check: ensure zero credential/secret artifacts or token patterns entered STAGE_REPO
    import re as _re

    _secret_rx = _re.compile(
        "("
        + "AI" + r"za[0-9A-Za-z_-]{10,}"
        + "|" + "AQ" + r"\.Ab[0-9A-Za-z._-]+"
        + "|" + "gsk" + r"_[0-9A-Za-z_-]{8,}"
        + "|" + "ya29" + r"\.[0-9A-Za-z._-]+"
        + "|" + "GOCSPX" + r"-[0-9A-Za-z_-]+"
        + "|" + "KGAT" + r"_[0-9A-Za-z]{10,}"
        + "|" + r"BEGIN [A-Z ]*PRIVATE KEY"
        + "|" + "bulelani59" + r"@gmail\.com"
        + "|" + "klipza5" + r"@gmail\.com"
        + "|" + "Mx" + "uma"
        + "|" + "Drum" + "stick"
        + "|" + "0768" + "481752"
        + ")"
    )
    for p in STAGE_REPO.rglob("*"):
        if not p.is_file():
            continue
        low = p.name.lower()
        rel = p.relative_to(STAGE_REPO).as_posix().lower()
        if (
            low.startswith(".env")
            or low.startswith("config.json.")
            or low.endswith(".wav")
            or "client_secret" in low
            or "token.local" in low
            or "voice_references" in rel
            or rel.startswith("config/oauth")
        ):
            raise RuntimeError(f"Blocked sensitive file found in staged repo: {rel}")
        if p.suffix.lower() in {".py", ".yml", ".yaml", ".json", ".md", ".txt", ".sh", ".ps1", ".toml", ".ini", ".cfg"}:
            txt = p.read_text("utf-8", errors="replace")
            if _secret_rx.search(txt):
                raise RuntimeError(f"Blocked secret/PII pattern found in staged repo file: {rel}")

    return {"stage_dir": str(STAGE_REPO), "files": copied_files, "size_mb": round(total_bytes / (1024 * 1024), 2)}


def _collect_secrets() -> dict[str, str]:
    creds = dotenv_values(DEV_ROOT / ".env")
    secrets_map: dict[str, str] = {}
    for k in ("KLIPPINGSA_PAID_GEMINI_API_KEY", "GEMINI_API_KEY", "KLIPPINGSA_GEMINI_KEY_POOL", "GROQ_API_KEY", "KAGGLE_API_TOKEN"):
        val = str(creds.get(k) or os.environ.get(k) or "").strip()
        if val:
            secrets_map[k] = val

    kaggle_user = str(creds.get("KAGGLE_USERNAME") or os.environ.get("KAGGLE_USERNAME") or "").strip()
    if not kaggle_user:
        kaggle_user = detect_kaggle_username()
    secrets_map["KAGGLE_USERNAME"] = kaggle_user
    secrets_map["KLIPPINGSA_KAGGLE_QUEUE_DATASET"] = f"{kaggle_user}/{KAGGLE_DATASET_SLUG}"
    secrets_map["KLIPPINGSA_CHANNEL_ID"] = CHANNEL_ID

    tok_path = DEV_ROOT / "config/oauth/klippingsa/token.local.json"
    if not tok_path.is_file():
        raise FileNotFoundError(f"Missing YouTube OAuth token: {tok_path}")
    secrets_map["KLIPPINGSA_YT_TOKEN_JSON"] = tok_path.read_text("utf-8").strip()

    cs_path = DEV_ROOT / "client_secret.json"
    if cs_path.is_file():
        secrets_map["KLIPPINGSA_YT_CLIENT_SECRET_JSON"] = cs_path.read_text("utf-8").strip()
    return secrets_map


def _gh_bin() -> str:
    found = shutil.which("gh")
    if found:
        return found
    win_default = Path("C:/Program Files/GitHub CLI/gh.exe")
    return str(win_default) if win_default.is_file() else "gh"


def deploy_github(
    *,
    repo_name: str = DEFAULT_REPO_NAME,
    stage_only: bool = False,
    verify_dry_run: bool = False,
    public: bool = False,
) -> dict[str, Any]:
    if public and repo_name == "klippingsa-cloud-live":
        raise RuntimeError("REFUSING_TO_MAKE_LEGACY_CLOUD_LIVE_PUBLIC")
    staged = stage_clean_repo()
    if stage_only:
        return {"status": "STAGED_ONLY", **staged}

    gh = _gh_bin()
    auth = subprocess.run([gh, "auth", "status"], capture_output=True, text=True, check=False)
    if auth.returncode != 0:
        raise RuntimeError(f"GITHUB_CLI_NOT_LOGGED_IN: run '{gh} auth login' first.")

    owner_proc = subprocess.run([gh, "api", "user", "--jq", ".login"], capture_output=True, text=True, check=True)
    owner = owner_proc.stdout.strip()
    repo_slug = f"{owner}/{repo_name}"

    view = subprocess.run([gh, "repo", "view", repo_slug], capture_output=True, text=True, check=False)
    if view.returncode != 0:
        vis_flag = "--public" if public else "--private"
        subprocess.run(
            [gh, "repo", "create", repo_slug, vis_flag, "--description", "KlippingSA 24/7 Cloud Runner"],
            check=True,
        )

    url_proc = subprocess.run([gh, "repo", "view", repo_slug, "--json", "url", "--jq", ".url"], capture_output=True, text=True, check=True)
    repo_url = url_proc.stdout.strip()

    def _on_rm_err(func, path, _exc_info):
        try:
            os.chmod(path, 0o700)
            func(path)
        except OSError:
            pass

    def _git(*args: str, cwd: Path = STAGE_REPO, quiet: bool = False) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-c", f"safe.directory={cwd.as_posix()}", *args],
            cwd=cwd,
            check=True,
            text=True,
            capture_output=quiet,
        )

    subprocess.run([gh, "auth", "setup-git"], cwd=STAGE_REPO, check=True)
    if view.returncode == 0:
        git_tmp = STAGE_REPO.parent / "gha_deploy_git_tmp"
        if git_tmp.exists():
            shutil.rmtree(git_tmp, onerror=_on_rm_err)
        subprocess.run(
            ["git", "clone", "--depth", "1", "--branch", "main", f"https://github.com/{repo_slug}.git", str(git_tmp)],
            check=True,
            capture_output=True,
            text=True,
        )
        dst_git = STAGE_REPO / ".git"
        if dst_git.exists():
            shutil.rmtree(dst_git, onerror=_on_rm_err)
        shutil.move(str(git_tmp / ".git"), str(dst_git))
        shutil.rmtree(git_tmp, onerror=_on_rm_err)
        _git("config", "user.name", owner)
        _git("config", "user.email", f"{owner}@users.noreply.github.com")
        _git("add", "-A")
        brand_tracked = set(_git("ls-files", "assets/klippingsa_brand", quiet=True).stdout.splitlines())
        required_brand = {
            "assets/klippingsa_brand/klippingsa_wordmark.png",
            "assets/klippingsa_brand/klippingsa_outro_long.mp4",
            "assets/klippingsa_brand/klippingsa_music_bed.m4a",
        }
        missing_brand = sorted(required_brand - brand_tracked)
        if missing_brand:
            raise RuntimeError(f"Brand assets missing from git staging: {missing_brand}")
        status_proc = _git("status", "--porcelain", quiet=True)
        if status_proc.stdout.strip():
            _git("commit", "-m", "Update KlippingSA 24/7 cloud runner", quiet=True)
            _git("push", "-u", "origin", "main")
    else:
        _git("init", "-b", "main", quiet=True)
        _git("config", "user.name", owner)
        _git("config", "user.email", f"{owner}@users.noreply.github.com")
        _git("add", "-A")
        _git("commit", "-m", "Deploy KlippingSA 24/7 cloud runner", quiet=True)
        _git("remote", "add", "origin", f"https://github.com/{repo_slug}.git")
        _git("push", "-u", "origin", "main")

    subprocess.run(
        [gh, "workflow", "enable", "klippingsa-cloud-live.yml", "--repo", repo_slug],
        check=False,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [gh, "workflow", "enable", "klippingsa-long-live.yml", "--repo", repo_slug],
        check=False,
        capture_output=True,
        text=True,
    )

    secrets_map = _collect_secrets()
    for name, value in secrets_map.items():
        proc = subprocess.run(
            [gh, "secret", "set", name, "--repo", repo_slug],
            input=value,
            text=True,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Failed setting GitHub secret {name}: rc={proc.returncode}")
    secrets_map.clear()

    result: dict[str, Any] = {
        "status": "DEPLOYED",
        "repo": repo_slug,
        "repo_url": repo_url,
        "actions_url": f"{repo_url}/actions",
        "schedule_sast": "2 Shorts/day max (6h cooldown, 08:00 UTC quota reset) at 10:17 & 17:17 SAST (08:17 & 15:17 UTC)",
        "schedule_long_sast": "2 Long/day v3 max (6h cooldown, 08:00 UTC quota reset) at 13:23 & 21:23 SAST (11:23 & 19:23 UTC)",
        **staged,
    }

    if verify_dry_run:
        subprocess.run(
            [gh, "workflow", "run", "klippingsa-cloud-live.yml", "--repo", repo_slug, "-f", "dry_run=true"],
            check=True,
        )
        time.sleep(5)
        runs_proc = subprocess.run(
            [gh, "run", "list", "--repo", repo_slug, "--workflow", "klippingsa-cloud-live.yml", "--limit", "1", "--json", "databaseId,status,url"],
            capture_output=True,
            text=True,
            check=True,
        )
        result["triggered_run"] = json.loads(runs_proc.stdout)

    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stage and deploy KlippingSA 24/7 cloud runner to GitHub Actions.")
    parser.add_argument("--repo", default=DEFAULT_REPO_NAME, help="GitHub target repository name")
    parser.add_argument("--public", action="store_true", help="Create target repo as public after 0-secret/0-PII staging check")
    parser.add_argument("--stage-only", action="store_true", help="Stage isolated repo locally without pushing")
    parser.add_argument("--verify-dry-run", action="store_true", help="Trigger an initial dry_run GitHub Actions verification")
    args = parser.parse_args()
    print(
        json.dumps(
            deploy_github(
                repo_name=args.repo,
                stage_only=args.stage_only,
                verify_dry_run=args.verify_dry_run,
                public=bool(args.public),
            ),
            indent=2,
        )
    )
