"""Standalone 24/7 Cloud Runner for KlippingSA (GitHub Actions + Private Kaggle Queue, zero Modal/card needed)."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parent.parent
PERSIST_ROOT = Path(os.environ.get("KLIPPINGSA_PERSIST_ROOT", "/tmp/klippingsa_persist")).resolve()
WORK_ROOT = Path(os.environ.get("KLIPPINGSA_WORK_ROOT", "/tmp/klippingsa_work")).resolve()
CHANNEL_ID = os.environ.get("KLIPPINGSA_CHANNEL_ID", "UCJLbAuOveOzeMdN5Zq94SYg")
CONTROL_IDS = frozenset({
    "9vgQmCDJwg4", "6zEA3mVrPTs", "-Mk-ZH2M-mw", "zPDA0reaxq4", "9EFgNYyIX98", "j3FGcyzpGx4",
})
BLOCKED_CHANNEL_IDS = frozenset({
    "UCjzMxK80T1QVR7SbJ5iuC7Q",  # Glitch Africa Studios (Nigeria)
    "UCt-BrIcB7Df1MpkQqMn9ffA",  # IC Phoenix (UK/Nigeria)
})
BLOCKED_PUBLISHERS = frozenset({
    "glitch africa studios",
    "ic phoenix",
    "honest bunch",
    "glamoure",
    "umgosi entertainment",
    "mamgobhozi tv",
})
_CORPORATE_COPYRIGHT_PUB_RE = re.compile(
    r"(?:netflix|africaonnetflix|showmax|multichoice|dstv|mzansi\s*magic|mzansi\s*wethu|"
    r"mzansi\s*bioskop|1magic|moja\s*love|mojalove|honey\s*tv|kyknet|channel\s*o|bet\s*africa|mtv\s*base|"
    r"trace\s*(?:tv|urban|africa)|\bsabc\b|\be\.?tv\b|\benca\b|newzroom\s*afrika|"
    r"supersport|universal\s*music|sony\s*music|warner\s*music|\bumg\b|\bvevo\b|"
    r"prime\s*video|amazon\s*mgm|disney\s*(?:plus|\+|channel)?|\bhbo\b|paramount|"
    r"apple\s*tv|\bbbc\b|\bcnn\b|sky\s*news|al\s*jazeera)",
    re.IGNORECASE,
)
_CORPORATE_COPYRIGHT_TITLE_RE = re.compile(
    r"\b(?:official\s+(?:trailer|teaser|clip|music\s+video|audio|episode)|"
    r"full\s+(?:episode|movie)|now\s+streaming\s+on\s+(?:netflix|showmax|dstv|prime))\b",
    re.IGNORECASE,
)
CLIPPER_HUB_PUBLISHERS = frozenset({
    "sip & relax",
    "eish trends tv",
    "daily scoop",
    "sa streams",
    "sa's top ghost",
    "sa’s top ghost",
    "clipped sa",
    "mr clipper",
    "maclippa",
    "sa clips",
    "mzansi clips",
    "pod clips",
    "rewind streams",
    "rewind streams rsa",
    "clip plug",
    "klippingsa",
})
_CLIPPER_HUB_RE = re.compile(
    r"\b(?:sip\s*&\s*relax|eish\s*trends(?:\s*tv)?|daily\s*scoop|sa\s*streams|sa['’]?s\s*top\s*ghost|"
    r"clipped\s*sa|mr\s*clipper|maclippa|clippa\w*|sa\s*clips|mzansi\s*clips|pod\s*clips|"
    r"rewind\s*streams(?:\s*rsa)?|clip\s*plug|klippingsa|tiktok\s*compilation)\b",
    re.IGNORECASE,
)
_UNSAFE_YPP_TOPIC_RE = re.compile(
    r"\b(?:grade\s*(?:8|9|10|11|12)\b.{0,35}\b(?:engaged|dating|sugar\s*daddy|blesser|pregnant|4[0-9]\s*yo)|"
    r"(?:14|15|16|17)\s*(?:yr|year|yo)\b.{0,30}\b(?:engaged|dating|married|pregnant)|"
    r"sleeping\s+pills|overdose[sd]?|suicide|self[- ]harm|kill\s+myself|commit\s+suicide)\b",
    re.IGNORECASE,
)


def is_clipper_hub_source(publisher: str = "", title: str = "", channel_id: str = "") -> bool:
    """Return True if a source is a secondary clip-reupload/compilation hub (YPP Reused Content risk)."""
    cid = str(channel_id or "").strip()
    pub = re.sub(r"\s+", " ", str(publisher or "")).strip()
    ttl = re.sub(r"\s+", " ", str(title or "")).strip()
    if cid and cid in BLOCKED_CHANNEL_IDS:
        return True
    if pub and pub.casefold() in CLIPPER_HUB_PUBLISHERS:
        return True
    if pub and _CLIPPER_HUB_RE.search(pub):
        return True
    if ttl and _CLIPPER_HUB_RE.search(ttl):
        return True
    return False


def is_ypp_unsafe_topic(title: str = "") -> bool:
    """Return True if title indicates minor-exploitation or self-harm ad-suitability risk."""
    return bool(_UNSAFE_YPP_TOPIC_RE.search(str(title or "").strip()))


def is_corporate_copyright_source(publisher: str = "", title: str = "", channel_id: str = "") -> bool:
    """Return True if a source belongs to a corporate TV/streaming/music network with strike risk."""
    cid = str(channel_id or "").strip()
    pub = str(publisher or "").strip()
    ttl = str(title or "").strip()
    if cid and cid in BLOCKED_CHANNEL_IDS:
        return True
    if pub and pub.casefold() in BLOCKED_PUBLISHERS:
        return True
    if pub and _CORPORATE_COPYRIGHT_PUB_RE.search(pub):
        return True
    if ttl and _CORPORATE_COPYRIGHT_TITLE_RE.search(ttl):
        return True
    return False
FALLBACK_WATCHLIST: dict[str, dict[str, Any]] = {
    "Ghost Hlubi": {"channel_id": "UCF210wfiAt4jvfCxW4sSXaQ", "primary": True, "category": "streamer_youtuber"},
    "Lasizwe Dambuza": {"channel_id": "UCVbVao4QtBLarbX01DX9YRg", "primary": True, "category": "celebrity_youtuber"},
    "Sonwabile": {"channel_id": "UCA7zigOzo6dVDuyN7tp4e7g", "primary": True, "category": "streamer_youtuber"},
    "SLIK TALK": {"channel_id": "UCM3GYa4qsuFxdhIifNj1bBA", "primary": True, "category": "celebrity_drama"},
    "Boujee Space": {"channel_id": "UChxsQifCB4LdBY0kk_uyhcQ", "primary": True, "category": "celebrity_youtuber"},
    "Zillewizzy": {"channel_id": "UCPv91aucisw0ARRQvaTlmJw", "primary": True, "category": "streamer_youtuber"},
    "Naledi Mallela": {"channel_id": "UCJpo3s73jsS594aGvArP7sg", "primary": True, "category": "youtuber_drama"},
    "MacG": {"channel_id": "UC7BXdXFxVgMPKmBeDgx2QrQ", "primary": False, "category": "podcast_drama"},
    "Open Chats Podcast": {"channel_id": "UCu5Ycs3Zn_9qkr57sg_BOiA", "primary": False, "category": "streamer_podcast_drama"},
    "L-Tido": {"channel_id": "UCv36EOUNAx2_l_5lmunaWNA", "primary": False, "category": "podcast_drama"},
    "The Penuel Show": {"channel_id": "UCtdTwmNiROeEqmv_SGk513g", "primary": False, "category": "podcast_drama"},
}
_SA_CONTEXT_RE = re.compile(
    r"(?:south africa|\#southafrica\b|🇿🇦|\b(?:south african|mzansi|macg|sol phenduka|podcast and chill|l-tido|sonwabile|"
    r"johannesburg|joburg|cape town|soweto|pretoria|durban|ekasi|amapiano|mzansi magic|showmax|"
    r"big brother mzansi|uthando|metro fm|cyan boujee|boujee space|ghost hlubi|gps streams|"
    r"lasizwe|slik talk|naqueeda|seemah|zillewizzy|yanda woods|nota|shebeshxt|cassper|"
    r"black coffee|kabza|maphorisa|makhadzi|kelvin momo|kamo mphela|sjava|inno morolong|"
    r"tebogo thobejane|londie|somizi|mpho popps|open chats|upclose za|naledi mallela|"
    r"sasma|sama|mtho|lerato nxumalo|mpho wa badimo)\b)",
    re.IGNORECASE,
)
MAX_SHORT_AGE_DAYS = 7.0
_PARODY_PROMO_RE = re.compile(
    r"(?:#parody\b|\b(?:parody|spoof|official trailer|teaser|promo|livestream|"
    r"new episode|episode\s+(?:dropping|out|today|tonight|at\s+\d)|premiere|coming soon|tune in)\b)",
    re.IGNORECASE,
)
_NON_CLIP_TRENDING_RE = re.compile(
    r"(?:\b(?:shein haul|zara haul|weekly vlog|vlogmas|life lately|week in the life|unboxing|homemaking|"
    r"cooking|mental health break|official music video|official audio|lyrics|lyric video|full album|"
    r"amapiano mix|gwijo song|minecraft|roblox|gta\s*5|gta\s*6|gameplay walkthrough|efootball|dls27|"
    r"inyosi|nyala\s*o|nyalo\s*o|umkhokha|my\s+brother'?s\s+keeper|gqeberha\s*:\s*the\s+empire|"
    r"sibongile\s*&\s*the\s+dlaminis|isitha|ithonga|uzalo|skeem\s+saam|generations\s*:\s*the\s+legacy|gomora|"
    r"mzansi\s*magic|commission of inquiry|madlanga|superintendent|parliament|immigration|asylum|mayors crack down|"
    r"passport|crime scene|docket|sabc news|enca|newzroom afrika|daily updates za|daily cast news|"
    r"ramaphosa|malema|anc|eff|mk party|eskom|sars|izindaba|nuus|"
    r"springboks|wallabies|nations championship|rugby|rubgy|post-match|dying seconds|caf awards|"
    r"bafana|kaizer chiefs|orlando pirates|mamelodi sundowns|psl|premier league|champions league|"
    r"highlights|itv sport|forever sports|etzebeth|dupont|volcano)\b|\s-\s*topic$)",
    re.IGNORECASE,
)
_OFF_NICHE_GLOBAL_RE = re.compile(
    r"\b(?:epstein|conan|trump|biden|joe rogan|elon musk)\b",
    re.IGNORECASE,
)
_POLITICS_HARD_NEWS_RE = re.compile(
    r"\b(?:spoiling\s+(?:ballots?|votes?)|ballot\s+paper|voting\s+station|iec\s+elections?|"
    r"municipal\s+elections?|parliament(?:ary)?\s+debate|government\s+of\s+national\s+unity|"
    r"load\s*shedding|eskom\s+tariff|state\s+capture|zondo\s+commission|sars\s+tax|"
    r"budget\s+speech|finance\s+minister|municipal\s+budget)\b",
    re.IGNORECASE,
)
_INTERNATIONAL_NON_SA_RE = re.compile(
    r"(?:🇳🇬|\b(?:nigeria(?:ns?)?|naija|tinubu|peter obi|inec|naira|efcc|buhari|atiku|nollywood|"
    r"lagos|abuja|asake|rema|wizkid|burna boy|davido|blaqbonez|portable|gehgeh|honest bunch|"
    r"glitch africa|detty december|very dark man|vdm|peller|carter efe|shanks|bobrisky|"
    r"speed darlington|tunde ednut)\b)",
    re.IGNORECASE,
)
_GENERIC_DATING_BANTER_RE = re.compile(
    r"\b(?:tell\s+if\s+a\s+girl\s+is\s+a\s+virgin|is\s+she\s+a\s+virgin|body\s+count|"
    r"dating\s+advice|red\s+flags\s+in\s+(?:men|women)|why\s+men\s+cheat|why\s+women\s+cheat|"
    r"entitlement\s+from\s+girls|girl\s*culture|why\s+men\s+avoid\s+commitment|no\s+marriage\??!|"
    r"respecting\s+boundaries|modern\s+subscriptions|chose\s+a\s+phone\s+over\s+a\s+camera|"
    r"where'?s\s+the\s+proof.{0,12}cheating|content\s+creator\s+relationship\s+debate|"
    r"slay\s+queen\s+culture|unboxing\s+the\s+ultimate)\b",
    re.IGNORECASE,
)


def _load_watchlist() -> dict[str, dict[str, Any]]:
    import yaml

    path = APP_ROOT / "config/watchlist.yaml"
    if not path.is_file():
        return {k: dict(v) for k, v in FALLBACK_WATCHLIST.items()}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return {k: dict(v) for k, v in FALLBACK_WATCHLIST.items()}
    rows = data.get("youtube") if isinstance(data, dict) else None
    if not isinstance(rows, dict) or not rows:
        return {k: dict(v) for k, v in FALLBACK_WATCHLIST.items()}

    watchlist: dict[str, dict[str, Any]] = {}
    for name, row in rows.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(row, dict):
            continue
        cid = str(row.get("channel_id") or "").strip()
        if not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", cid):
            continue
        entry = dict(row)
        entry["channel_id"] = cid
        if cid in BLOCKED_CHANNEL_IDS or name.strip().casefold() in BLOCKED_PUBLISHERS or is_clipper_hub_source(name, "", cid):
            continue
        watchlist[name.strip()] = entry
    return watchlist or {k: dict(v) for k, v in FALLBACK_WATCHLIST.items()}


def _is_off_niche_title(title: str, *, require_sa_for_international: bool = False) -> bool:
    clean = str(title or "").strip()
    if not clean:
        return False
    if _PARODY_PROMO_RE.search(clean) or _POLITICS_HARD_NEWS_RE.search(clean):
        return True
    has_sa = bool(_SA_CONTEXT_RE.search(clean))
    if _GENERIC_DATING_BANTER_RE.search(clean) and not has_sa:
        return True
    if _OFF_NICHE_GLOBAL_RE.search(clean) and not has_sa:
        return True
    if _INTERNATIONAL_NON_SA_RE.search(clean) and not has_sa:
        return True
    if require_sa_for_international and not has_sa:
        return True
    return False


def _file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class _CloudStorage:
    """Linux container drop-in matching klippingsa_story_paths.Storage contracts on local NVMe."""

    def __init__(self, root: Path | str = APP_ROOT, data_root: Path | str | None = None):
        self.root = APP_ROOT.resolve()
        self.data_root = (WORK_ROOT if data_root is None else Path(data_root)).resolve()
        self.is_dev = True

    def input(self, value: Any, *, allow_code_refs: bool = False) -> Path:
        cand = Path(str(value))
        if not cand.is_absolute():
            code = self.root / cand
            cand = code if allow_code_refs and code.exists() else self.data_root / cand
        cand = cand.resolve()
        if cand.is_relative_to(self.data_root) or (allow_code_refs and cand.is_relative_to(self.root)):
            return cand
        raise ValueError(f"Path escapes cloud storage: {cand}")

    def output(self, value: Any) -> Path:
        return self.input(value, allow_code_refs=False)

    @property
    def temp_dir(self) -> Path:
        return self.output("temp")

    def ensure(self) -> "_CloudStorage":
        for name in ("downloads", "audio", "cache", "temp", "renders", "assets", "research", "reports", "state", "runs"):
            self.output(name).mkdir(parents=True, exist_ok=True)
        return self

    def configure_environment(self) -> "_CloudStorage":
        self.ensure()
        for name in ("TEMP", "TMP", "TMPDIR"):
            os.environ[name] = str(self.temp_dir)
        font_cache = self.output("cache/fontconfig")
        font_cache.mkdir(parents=True, exist_ok=True)
        font_conf = self.output("cache/fonts.conf")
        if os.name == "nt":
            from xml.sax.saxutils import escape

            font_conf.write_text(
                '<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>'
                '<dir>C:/Windows/Fonts</dir><cachedir>'
                + escape(str(font_cache).replace("\\", "/"))
                + "</cachedir></fontconfig>",
                encoding="utf-8",
            )
            os.environ["FONTCONFIG_FILE"] = str(font_conf)
            os.environ["FONTCONFIG_PATH"] = str(font_conf.parent)
        else:
            font_conf.write_text(
                '<?xml version="1.0"?>\n'
                '<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n'
                '<fontconfig>\n'
                '  <include ignore_missing="yes">/etc/fonts/fonts.conf</include>\n'
                '  <dir>/usr/share/fonts</dir>\n'
                f'  <cachedir>{font_cache}</cachedir>\n'
                '  <selectfont>\n'
                '    <rejectfont>\n'
                '      <pattern><patelt name="scalable"><bool>false</bool></patelt></pattern>\n'
                '    </rejectfont>\n'
                '  </selectfont>\n'
                '  <alias>\n'
                '    <family>Arial</family>\n'
                '    <prefer><family>Liberation Sans</family><family>DejaVu Sans</family></prefer>\n'
                '  </alias>\n'
                '</fontconfig>\n',
                encoding="utf-8",
            )
            os.environ["FONTCONFIG_FILE"] = str(font_conf)
            os.environ.pop("FONTCONFIG_PATH", None)
        os.environ["FC_CACHEDIR"] = str(font_cache)
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
        return self


def _resolve_kaggle_auth_headers() -> dict[str, str]:
    import base64

    token = str(os.environ.get("KAGGLE_API_TOKEN") or "").strip()
    user = str(os.environ.get("KAGGLE_USERNAME") or "").strip()
    key = str(os.environ.get("KAGGLE_KEY") or "").strip()
    cfg_dir = Path(os.environ.get("KAGGLE_CONFIG_DIR") or (Path.home() / ".kaggle"))
    if not token:
        tok_file = cfg_dir / "access_token"
        if tok_file.is_file():
            try:
                token = tok_file.read_text(encoding="utf-8").strip()
            except Exception:
                token = ""
    if not token and not (user and key):
        cfg_file = cfg_dir / "kaggle.json"
        if cfg_file.is_file():
            try:
                raw_cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
                if isinstance(raw_cfg, dict):
                    user = str(raw_cfg.get("username") or "").strip()
                    key = str(raw_cfg.get("key") or "").strip()
            except Exception:
                pass
    if token and (token.startswith("KGAT_") or not user):
        return {"Authorization": f"Bearer {token}"}
    if user and (key or token):
        cred = base64.b64encode(f"{user}:{key or token}".encode("utf-8")).decode("ascii")
        return {"Authorization": f"Basic {cred}"}
    return {}


def _list_kaggle_dataset_files(dataset_id: str, kaggle_bin: str) -> list[str]:
    import csv
    import io
    import urllib.parse
    import urllib.request

    files: list[str] = []
    seen: set[str] = set()

    def _add_path(raw: str) -> None:
        clean = str(raw or "").strip().lstrip("/").replace("\\", "/")
        if clean and clean not in seen and ".." not in Path(clean).parts:
            seen.add(clean)
            files.append(clean)

    if "/" in dataset_id:
        owner, slug = dataset_id.split("/", 1)
        headers = _resolve_kaggle_auth_headers()
        page_token = ""
        try:
            for _ in range(50):
                url = f"https://www.kaggle.com/api/v1/datasets/list/{urllib.parse.quote(owner)}/{urllib.parse.quote(slug)}?page_size=200"
                if page_token:
                    url += f"&page_token={urllib.parse.quote(page_token)}"
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=30) as resp:
                    payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(payload, list):
                    for item in payload:
                        if isinstance(item, dict):
                            _add_path(str(item.get("ref") or item.get("name") or item.get("fileName") or ""))
                        elif isinstance(item, str):
                            _add_path(item)
                    break
                if isinstance(payload, dict):
                    rows = payload.get("datasetFiles") or payload.get("files") or []
                    for item in rows:
                        if isinstance(item, dict):
                            _add_path(str(item.get("ref") or item.get("name") or item.get("fileName") or ""))
                    page_token = str(payload.get("nextPageToken") or "").strip()
                    if not page_token:
                        break
                else:
                    break
            if files:
                return files
        except Exception as list_exc:
            print(f"[cloud] kaggle REST file list fallback to CLI ({type(list_exc).__name__})", flush=True)

    cli_page_token = ""
    for _ in range(50):
        cmd = [kaggle_bin, "datasets", "files", "-v", "--page-size", "200"]
        if cli_page_token:
            cmd.extend(["--page-token", cli_page_token])
        cmd.append(dataset_id)
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0:
            err_f = (proc.stderr or proc.stdout or "").strip()[-400:]
            raise RuntimeError(f"Kaggle dataset file listing failed (rc={proc.returncode}): {err_f}")
        next_tok_found = ""
        raw_lines: list[str] = []
        for ln in (proc.stdout or "").splitlines():
            s_ln = ln.strip()
            if not s_ln:
                continue
            m_npt = re.match(r"^Next\s+Page\s+Token\s*[=:]\s*(\S+)", s_ln, re.I)
            if m_npt:
                cand_tok = m_npt.group(1).strip()
                if cand_tok.lower() not in {"none", "null"}:
                    next_tok_found = cand_tok
                continue
            raw_lines.append(ln)
        if raw_lines and "," in raw_lines[0]:
            reader = csv.DictReader(io.StringIO("\n".join(raw_lines)))
            for row in reader:
                _add_path(str(row.get("name") or row.get("ref") or ""))
        else:
            for ln in raw_lines:
                parts = ln.strip().split()
                if not parts:
                    continue
                cand = parts[0].strip()
                if cand.lower() in {"name", "ref"} or set(cand) <= {"-", "="}:
                    continue
                _add_path(cand)
        if not next_tok_found or next_tok_found == cli_page_token:
            break
        cli_page_token = next_tok_found
    return files


def _download_kaggle_dataset_per_file(dataset_id: str, persist: Path, kaggle_bin: str) -> int:
    import concurrent.futures
    import random
    import zipfile

    file_list = _list_kaggle_dataset_files(dataset_id, kaggle_bin)
    if not file_list:
        raise RuntimeError(f"Kaggle dataset {dataset_id} returned 0 files during per-file fallback")

    persist_res = persist.resolve()
    for rel_path in file_list:
        dp = (persist / rel_path).resolve()
        if persist_res in dp.parents:
            dp.parent.mkdir(parents=True, exist_ok=True)

    tmp_root = persist / ".kaggle_tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    failed_details: list[str] = []

    def _dl_one(idx: int, rel_path: str) -> tuple[bool, str]:
        dest_path = (persist / rel_path).resolve()
        if persist_res not in dest_path.parents:
            return False, f"{rel_path}: outside persist root"
        tmp_fdir = tmp_root / f"f_{idx}"
        try:
            proc_f = None
            last_err = ""
            rate_backoffs = (10.0, 22.0, 40.0)
            other_backoffs = (2.0, 5.0, 10.0)
            if idx > 0:
                time.sleep(0.3)
            for tries in range(4):
                shutil.rmtree(tmp_fdir, ignore_errors=True)
                tmp_fdir.mkdir(parents=True, exist_ok=True)
                proc_f = subprocess.run(
                    [kaggle_bin, "datasets", "download", "-d", dataset_id, "-f", rel_path, "-p", str(tmp_fdir), "--force"],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                if proc_f.returncode == 0:
                    break
                err_txt = (proc_f.stderr or proc_f.stdout or "").strip()
                last_err = f"rc={proc_f.returncode} {err_txt[:240]}"
                if tries < 3:
                    err_cf = err_txt.casefold()
                    is_rate_lim = (
                        "429" in err_txt
                        or "rate" in err_cf
                        or "too many" in err_cf
                        or "getdatasetmetadata" in err_cf
                    )
                    wait_s = (
                        rate_backoffs[tries] + random.uniform(0.5, 3.0)
                        if is_rate_lim
                        else other_backoffs[tries]
                    )
                    time.sleep(wait_s)
            if proc_f is None or proc_f.returncode != 0:
                return False, f"{rel_path}: {last_err or 'subprocess_failed'}"
            dl_candidates = [p for p in tmp_fdir.rglob("*") if p.is_file()]
            if not dl_candidates:
                return False, f"{rel_path}: rc=0 no_downloaded_file"
            base_name = Path(rel_path).name
            dl_file = next(
                (p for p in dl_candidates if p.name in {base_name, f"{base_name}.zip"}),
                dl_candidates[0],
            )
            if not rel_path.lower().endswith(".zip") and dl_file.suffix.lower() == ".zip" and zipfile.is_zipfile(dl_file):
                with zipfile.ZipFile(dl_file, "r") as zf:
                    members = [m for m in zf.infolist() if not m.is_dir()]
                    if not members:
                        return False, f"{rel_path}: empty_zip"
                    picked = next(
                        (m for m in members if m.filename.replace("\\", "/").lstrip("/") in {rel_path, base_name}),
                        members[0],
                    )
                    with zf.open(picked, "r") as src_f, open(dest_path, "wb") as dst_f:
                        shutil.copyfileobj(src_f, dst_f)
            else:
                if dest_path.exists():
                    dest_path.unlink()
                shutil.move(str(dl_file), str(dest_path))
            if not dest_path.is_file():
                return False, f"{rel_path}: dest_missing_after_move"
            return True, ""
        except Exception as exc:
            return False, f"{rel_path}: {type(exc).__name__}: {exc}"
        finally:
            shutil.rmtree(tmp_fdir, ignore_errors=True)

    downloaded = 0
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futs = {pool.submit(_dl_one, idx, rp): rp for idx, rp in enumerate(file_list)}
            for fut in concurrent.futures.as_completed(futs):
                rp = futs[fut]
                try:
                    ok, err_detail = fut.result()
                except Exception as fut_exc:
                    ok, err_detail = False, f"{rp}: {type(fut_exc).__name__}: {fut_exc}"
                if ok:
                    downloaded += 1
                else:
                    failed_details.append(err_detail)
                    print(f"[cloud] kaggle per-file error: {err_detail}", flush=True)
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    if failed_details or downloaded <= 0:
        raise RuntimeError(
            f"Kaggle per-file sync incomplete downloaded={downloaded}/{len(file_list)} failed={failed_details[:3]}"
        )
    print(f"[cloud] kaggle per-file sync complete files={downloaded} dataset={dataset_id}", flush=True)
    return downloaded


def _ensure_kaggle_queue_synced(persist: Path) -> None:
    import zipfile

    dataset_id = str(os.environ.get("KLIPPINGSA_KAGGLE_QUEUE_DATASET") or "").strip()
    if not dataset_id:
        return
    q_dir = persist / "queue"
    lq_dir = persist / "long_queue"
    sb_dir = persist / "story_bundles"
    yunet_file = persist / "models/face_detection_yunet_2023mar.onnx"
    if (
        q_dir.is_dir()
        and any(q_dir.glob("*/meta.json"))
        and (not lq_dir.exists() or lq_dir.is_dir())
        and (not (persist / "story_bundles.zip").is_file())
        and (not sb_dir.exists() or sb_dir.is_dir())
        and yunet_file.is_file()
    ):
        return
    print(f"[cloud] syncing Kaggle queue dataset={dataset_id}", flush=True)
    persist.mkdir(parents=True, exist_ok=True)
    kaggle_bin = shutil.which("kaggle") or "kaggle"
    proc = None
    err_k = ""
    for attempt_k in range(1, 3):
        proc = subprocess.run(
            [kaggle_bin, "datasets", "download", "-d", dataset_id, "-p", str(persist), "--unzip"],
            capture_output=True,
            text=True,
            timeout=300,
        )
        if proc.returncode == 0:
            break
        err_k = (proc.stderr or proc.stdout or "").strip()[-400:]
        if attempt_k < 2 and "404" in err_k:
            print(f"[cloud] kaggle sync retry {attempt_k}/2 after 404 (dataset building?)", flush=True)
            time.sleep(10)
            continue
        break
    if proc is None or proc.returncode != 0:
        mono_err = err_k or ((proc.stderr or proc.stdout or "").strip()[-400:] if proc is not None else "no_proc")
        print(f"[cloud] kaggle monolithic sync failed (rc={proc.returncode if proc is not None else -1}: {mono_err}); switching to per-file sync", flush=True)
        try:
            dl_cnt = _download_kaggle_dataset_per_file(dataset_id, persist, kaggle_bin)
        except Exception as per_exc:
            raise RuntimeError(
                f"Kaggle dataset sync failed (mono_rc={proc.returncode if proc is not None else -1}: {mono_err}; per_file={per_exc})"
            ) from per_exc
        if dl_cnt <= 0:
            raise RuntimeError(f"Kaggle dataset sync failed (mono_rc={proc.returncode if proc is not None else -1}: {mono_err}; per_file=0)")
    for sub in ("queue", "long_queue", "story_bundles", "models", "reports"):
        nested_zip = persist / f"{sub}.zip"
        if nested_zip.is_file():
            target_dir = persist / sub
            target_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(nested_zip, "r") as zf:
                zf.extractall(target_dir)
            nested_zip.unlink(missing_ok=True)
    q_cnt = len(list((persist / "queue").glob("*/meta.json"))) if (persist / "queue").is_dir() else 0
    lq_cnt = len(list((persist / "long_queue").glob("*/meta.json"))) if (persist / "long_queue").is_dir() else 0
    sb_cnt = len(list((persist / "story_bundles").glob("*/bundle.json"))) if (persist / "story_bundles").is_dir() else 0
    print(f"[cloud] kaggle sync ready queue_items={q_cnt} long_queue_items={lq_cnt} story_bundles={sb_cnt}", flush=True)


def _patch_cloud_runtime() -> _CloudStorage:
    if str(APP_ROOT) not in sys.path:
        sys.path.insert(0, str(APP_ROOT))
    os.chdir(APP_ROOT)

    cloud_env = {
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
        "SA_BOT_KLIPPINGSA_MODAL_RENDER": "0",
        "SA_BOT_KLIPPINGSA_KAGGLE_RENDER": "0",
        "SA_BOT_KLIPPINGSA_DAILY_POLICY": "0",
        "SA_BOT_KLIPPINGSA_SOURCE_DIALOGUE": "1",
        "SA_BOT_KLIPPINGSA_GROQ_ASR": "1",
        "SA_BOT_KLIPPINGSA_SOURCE_LED": "1",
        "SA_BOT_KLIPPINGSA_SOURCE_LED_FREE_LLM_AUTHORIZED": "1",
        "SA_BOT_KLIPPINGSA_MULTIMODAL_SELECT": "1",
        "SA_BOT_KLIPPINGSA_SELECT_MODEL": "gemini-3-flash-preview",
        "SA_BOT_KLIPPINGSA_GEMINI_ASR_AUDIT": "1",
        "SA_BOT_KLIPPINGSA_ASR_AUDIT_MODEL": "gemini-3-flash-preview",
        "GEMINI_MODEL": "gemini-3-flash-preview",
        "SA_BOT_KLIPPINGSA_PAID_GEMINI": "1",
        "SA_BOT_KLIPPINGSA_SPEAKER_FRAMING": "1",
        "SA_BOT_KLIPPINGSA_ACTIVE_SPEAKER_FRAMING": "1",
        "SA_BOT_KLIPPINGSA_NATIVE_PORTRAIT_PASSTHROUGH": "1",
        "SA_BOT_KLIPPINGSA_DESK_FREE_PORTRAIT": "1",
        "SA_BOT_KLIPPINGSA_FRAMING_BATCH_DECODE": "1",
        "SA_BOT_KLIPPINGSA_SMART_CAPTIONS": "1",
        "SA_BOT_KLIPPINGSA_VIRAL_CAPTION_STYLE": "1",
        "SA_BOT_KLIPPINGSA_CLEAN_HOOK_STARTS": "1",
        "SA_BOT_KLIPPINGSA_AUDIO_DIPS": "1",
        "SA_BOT_KLIPPINGSA_FULL_PROFANITY_DIPS": "1",
        "SA_BOT_KLIPPINGSA_VIRAL_INSERTS": "1",
        "SA_BOT_KLIPPINGSA_VIRAL_AUDIO_BED": "0",
        "SA_BOT_KLIPPINGSA_JUMP_CUT_SILENCES": "0",
        "SA_BOT_KLIPPINGSA_NO_STACK_PANES": "1",
        "SA_BOT_KLIPPINGSA_NO_SHORT_OBJECT_STICKERS": "1",
        "SA_BOT_KLIPPINGSA_FREE_AV_REVIEW": "1",
        "SA_BOT_KLIPPINGSA_HARSH_AV_GATE": "1",
        "SA_BOT_KLIPPINGSA_HARSH_AV_MIN_SCORE": "70",
        "SA_BOT_KLIPPINGSA_AV_REVIEW_MODEL": "gemini-3-flash-preview",
    }
    os.environ.update(cloud_env)

    for lock_key in (
        "SA_BOT_NO_UPLOAD",
        "SA_BOT_NO_PUBLISH",
        "SA_VIRAL_BOT_DISABLE_UPLOADS",
        "SA_VIRAL_BOT_NO_UPLOAD",
        "SA_VIRAL_BOT_NO_PUBLISH",
    ):
        os.environ.pop(lock_key, None)

    real_app = APP_ROOT.resolve()
    real_work = WORK_ROOT.resolve()
    real_work.mkdir(parents=True, exist_ok=True)
    PERSIST_ROOT.mkdir(parents=True, exist_ok=True)
    _ensure_kaggle_queue_synced(PERSIST_ROOT)

    storage = _CloudStorage(real_app, real_work).configure_environment()
    try:
        lib_match = subprocess.run(["fc-match", "Liberation Sans:bold"], capture_output=True, text=True, timeout=10)
        arial_match = subprocess.run(["fc-match", "Arial:bold"], capture_output=True, text=True, timeout=10)
        print(
            f"[cloud] font_check lib={lib_match.stdout.strip()!r} arial={arial_match.stdout.strip()!r}",
            flush=True,
        )
    except Exception as exc:
        print(f"[cloud] font_check err={type(exc).__name__}", flush=True)

    yunet_dst = storage.output("cache/models/yunet/face_detection_yunet_2023mar.onnx")
    if not yunet_dst.is_file():
        for cand in (
            PERSIST_ROOT / "models/face_detection_yunet_2023mar.onnx",
            PERSIST_ROOT / "cache/models/yunet/face_detection_yunet_2023mar.onnx",
        ):
            if cand.is_file():
                yunet_dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(cand, yunet_dst)
                break

    readiness_path = storage.output("reports/provider_readiness.json")
    if not readiness_path.is_file():
        readiness_path.parent.mkdir(parents=True, exist_ok=True)
        readiness_src = PERSIST_ROOT / "reports/provider_readiness.json"
        if readiness_src.is_file():
            shutil.copy2(readiness_src, readiness_path)
        else:
            readiness_path.write_text(
                json.dumps(
                    {
                        "model_metadata_status": "SUCCESS",
                        "flash_models_ge3": ["gemini-3-flash-preview", "gemini-3.1-flash-lite-preview"],
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

    import klippingsa_story_paths

    klippingsa_story_paths.DEV_ROOT = real_app
    klippingsa_story_paths.DATA_ROOT = real_work
    klippingsa_story_paths.PROD_ROOT = Path("/__cloud_no_prod__")
    klippingsa_story_paths.Storage = _CloudStorage
    klippingsa_story_paths.resolve_allowed = (
        lambda root, value, *, allow_code_refs=True: _CloudStorage(real_app, real_work).input(
            value, allow_code_refs=allow_code_refs
        )
    )

    import flow_check
    import klippingsa_av_reviewer
    import klippingsa_quality_loop
    import klippingsa_short_release
    import klippingsa_story_first
    import klippingsa_story_visuals
    import klippingsa_viral_inserts
    from sources import klippingsa_asr_polish, klippingsa_face_detection, klippingsa_source_led, klippingsa_trace_short
    from tools import klippingsa_kaggle_render, klippingsa_modal_render

    klippingsa_story_first.DEV_ROOT = real_app
    klippingsa_story_first.Storage = _CloudStorage
    klippingsa_story_visuals.Storage = _CloudStorage
    flow_check.Storage = _CloudStorage
    klippingsa_quality_loop.Storage = _CloudStorage
    klippingsa_short_release.Storage = _CloudStorage
    klippingsa_trace_short.Storage = _CloudStorage
    klippingsa_face_detection.DATA_ROOT = real_work
    klippingsa_modal_render.DEV_ROOT = real_app
    klippingsa_modal_render.DATA_ROOT = real_work
    klippingsa_kaggle_render.DEV_ROOT = real_app
    klippingsa_kaggle_render.DATA_ROOT = real_work

    if not getattr(_patch_cloud_runtime, "_traced", False):
        def _wrap_stage(mod, attr, label):
            orig = getattr(mod, attr, None)
            if not callable(orig):
                return
            def _wrapped(*args, **kwargs):
                st = time.monotonic()
                print(f"[cloud] >> {label}", flush=True)
                try:
                    return orig(*args, **kwargs)
                finally:
                    print(f"[cloud] << {label} elapsed={time.monotonic()-st:.1f}s", flush=True)
            setattr(mod, attr, _wrapped)

        _wrap_stage(klippingsa_asr_polish, "polish_asr_with_audio", "asr_polish")
        _wrap_stage(klippingsa_source_led, "source_pause_evidence", "pause_evidence")
        _wrap_stage(klippingsa_source_led, "select", "source_led_select")
        _wrap_stage(klippingsa_viral_inserts, "prepare_viral_inserts", "viral_inserts")
        _wrap_stage(klippingsa_story_first, "_render", "ffmpeg_render")
        _wrap_stage(klippingsa_quality_loop, "review_render", "review_render")
        _patch_cloud_runtime._traced = True

    return storage


def _youtube_client(persist: Path):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    vol_token = persist / "state/token.klippingsa.json"
    raw_token = vol_token.read_text("utf-8") if vol_token.is_file() else os.environ.get("KLIPPINGSA_YT_TOKEN_JSON", "")
    if not raw_token.strip():
        raise RuntimeError("KLIPPINGSA_YT_TOKEN_JSON missing from secrets/state")
    info = json.loads(raw_token)
    creds = Credentials.from_authorized_user_info(info)
    if not creds.valid and creds.refresh_token:
        creds.refresh(Request())
        vol_token.parent.mkdir(parents=True, exist_ok=True)
        vol_token.write_text(creds.to_json(), encoding="utf-8")

    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    ch_items = yt.channels().list(part="id,snippet,contentDetails", mine=True).execute().get("items") or []
    if len(ch_items) != 1 or ch_items[0].get("id") != CHANNEL_ID:
        raise RuntimeError(f"Channel identity mismatch: expected {CHANNEL_ID}, got {[c.get('id') for c in ch_items]}")
    return yt, creds, vol_token, ch_items[0]


def _already_published_sources(yt, ch_item: dict[str, Any], persist: Path) -> tuple[set[str], set[str]]:
    seen_titles: set[str] = set()
    seen_urls: set[str] = set()
    try:
        uploads_id = ch_item["contentDetails"]["relatedPlaylists"]["uploads"]
        page_token: str | None = None
        for _ in range(4):
            kwargs: dict[str, Any] = {"part": "snippet", "playlistId": uploads_id, "maxResults": 50}
            if page_token:
                kwargs["pageToken"] = page_token
            pl = yt.playlistItems().list(**kwargs).execute()
            for item in pl.get("items", []):
                snip = item.get("snippet") or {}
                title = str(snip.get("title") or "").strip().casefold()
                if title:
                    seen_titles.add(title)
                desc = str(snip.get("description") or "")
                for m in re.finditer(r"(?:watch\?v=|youtu\.be/)([A-Za-z0-9_-]{11})", desc):
                    seen_urls.add(f"https://www.youtube.com/watch?v={m.group(1)}")
            page_token = pl.get("nextPageToken")
            if not page_token:
                break
    except Exception:
        pass

    db_path = persist / "state/published_history.sqlite3"
    if db_path.is_file():
        with sqlite3.connect(db_path) as con:
            try:
                for (src_id,) in con.execute("SELECT DISTINCT source_id FROM published_history"):
                    s_val = str(src_id or "").strip()
                    if s_val:
                        seen_urls.add(s_val)
                        if re.fullmatch(r"[A-Za-z0-9_-]{11}", s_val):
                            seen_urls.add(f"https://www.youtube.com/watch?v={s_val}")
            except sqlite3.Error:
                pass
    return seen_urls, seen_titles


def _parse_iso_duration_seconds(raw: Any) -> float:
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", str(raw or "").strip())
    if not m:
        return 0.0
    hours, mins, secs = (float(g) if g is not None else 0.0 for g in m.groups())
    return hours * 3600.0 + mins * 60.0 + secs


def _hours_since_last_public_upload(yt, ch_item: dict[str, Any]) -> float | None:
    try:
        uploads_id = ch_item["contentDetails"]["relatedPlaylists"]["uploads"]
        pl = yt.playlistItems().list(part="contentDetails,snippet,status", playlistId=uploads_id, maxResults=10).execute()
        pub_items = [
            it for it in (pl.get("items") or [])
            if (it.get("status") or {}).get("privacyStatus") == "public"
            and (it.get("contentDetails") or {}).get("videoId")
        ]
        if not pub_items:
            return None
        vids = [it["contentDetails"]["videoId"] for it in pub_items]
        vrows = yt.videos().list(part="contentDetails", id=",".join(vids)).execute().get("items") or []
        durs = {
            vr["id"]: _parse_iso_duration_seconds((vr.get("contentDetails") or {}).get("duration"))
            for vr in vrows
        }
        for item in pub_items:
            vid = item["contentDetails"]["videoId"]
            if durs.get(vid, 0.0) > 180.0:
                continue
            pub_raw = str((item.get("snippet") or {}).get("publishedAt") or "").strip()
            if not pub_raw:
                continue
            pub_dt = dt.datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))
            return (dt.datetime.now(dt.timezone.utc) - pub_dt).total_seconds() / 3600.0
    except Exception:
        return None
    return None


def _discover_queued_candidates(
    persist: Path,
    *,
    seen_urls: set[str],
    seen_titles: set[str],
    seed_video_id: str | None = None,
) -> list[dict[str, Any]]:
    queue_root = persist / "queue"
    if not queue_root.is_dir():
        return []
    queued: list[dict[str, Any]] = []
    seen_vids: set[str] = set(CONTROL_IDS)
    for meta_path in sorted(queue_root.glob("*/meta.json")):
        try:
            meta = json.loads(meta_path.read_text("utf-8"))
        except Exception:
            continue
        vid = str(meta.get("source_id") or meta_path.parent.name).strip()
        mp4_path = meta_path.parent / f"{vid}.mp4"
        url = str(meta.get("url") or f"https://www.youtube.com/watch?v={vid}").strip()
        title = str(meta.get("public_title") or "").strip()
        pub_cid = str(meta.get("channel_id") or meta.get("publisher_id") or "").strip()
        pub_name = str(meta.get("publisher") or "").strip()
        is_seed = bool(seed_video_id and vid == seed_video_id)
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid)
            or not mp4_path.is_file()
            or vid in seen_vids
            or (not is_seed and url in seen_urls)
            or pub_cid in BLOCKED_CHANNEL_IDS
            or pub_name.casefold() in BLOCKED_PUBLISHERS
            or is_corporate_copyright_source(pub_name, title, pub_cid)
            or is_clipper_hub_source(pub_name, title, pub_cid)
            or (title and is_ypp_unsafe_topic(title))
            or (title and _is_off_niche_title(title))
            or (title and _NON_CLIP_TRENDING_RE.search(title))
            or (not is_seed and title and title.casefold() in seen_titles)
        ):
            continue
        pub_at_q = str(meta.get("published_at") or "").strip()
        if pub_at_q and not is_seed:
            try:
                q_age_days = (dt.datetime.now(dt.timezone.utc).timestamp() - dt.datetime.fromisoformat(pub_at_q.replace("Z", "+00:00")).timestamp()) / 86400.0
                if q_age_days > 10.0:
                    continue
            except Exception:
                pass
        seen_vids.add(vid)
        queued.append({
            "vid": vid,
            "search_anchor": str(meta.get("search_anchor") or title or vid),
            "publisher_hint": str(meta.get("publisher") or "MacG"),
            "channel_id": pub_cid,
            "title": title,
            "drama_score": int(meta.get("drama_score") or 60),
            "viral_heat": float(meta.get("viral_heat") or meta.get("views_per_hour") or 0.0),
            "allow_discovered_sa": bool(meta.get("allow_discovered_sa")),
            "source": "queue",
        })
    queued.sort(key=lambda c: (-int(c.get("drama_score", 60)), -float(c.get("viral_heat") or 0.0)))
    if seed_video_id:
        queued.sort(key=lambda c: 0 if c["vid"] == seed_video_id else 1)
    return queued


def _discover_sa_trending_shorts(
    yt,
    *,
    seen_urls: set[str],
    seen_titles: set[str],
    seen_vids: set[str],
    fire_topics: dict[str, Any] | None = None,
    max_results: int = 12,
) -> list[dict[str, Any]]:
    """Surface trending South African entertainment, YouTuber, celebrity, streamer, influencer & podcast Shorts."""
    import isodate

    now_ts = dt.datetime.now(dt.timezone.utc).timestamp()
    cand_items: list[dict[str, Any]] = []
    seen_local: set[str] = set(seen_vids)

    # Search live fire-topic SA entertainment / creator / streamer / celeb / podcast Shorts (last 7 days)
    search_fn = getattr(yt, "search", None)
    if callable(search_fn):
        raw_qs = [str(q).strip() for q in ((fire_topics or {}).get("search_queries") or []) if str(q).strip()]
        queries: list[str] = list(raw_qs[:4])
        for fb in (
            "South Africa celebrity influencer drama",
            "Mzansi YouTuber streamer beef responds",
            "South Africa entertainment drama speaks out",
        ):
            if len(queries) >= 4:
                break
            if fb not in queries:
                queries.append(fb)
        cutoff_iso = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        search_vids: list[str] = []
        for q in queries[:4]:
            for vd_mode, max_r in (("short", 6), ("medium", 4)):
                try:
                    s_resp = search_fn().list(
                        part="id",
                        q=q,
                        type="video",
                        regionCode="ZA",
                        relevanceLanguage="en",
                        order="viewCount",
                        videoDuration=vd_mode,
                        publishedAfter=cutoff_iso,
                        maxResults=max_r,
                    ).execute()
                    for it in s_resp.get("items") or []:
                        v_id = str((it.get("id") or {}).get("videoId") or "").strip()
                        if re.fullmatch(r"[A-Za-z0-9_-]{11}", v_id) and v_id not in seen_local:
                            seen_local.add(v_id)
                            search_vids.append(v_id)
                except Exception:
                    continue
        if search_vids:
            try:
                vid_resp = yt.videos().list(
                    part="contentDetails,snippet,statistics",
                    id=",".join(search_vids[:28]),
                ).execute()
                cand_items.extend(vid_resp.get("items") or [])
            except Exception:
                pass

    ch_countries: dict[str, str] = {}
    cand_cids = sorted({
        str((vr.get("snippet") or {}).get("channelId") or "").strip()
        for vr in cand_items
        if str((vr.get("snippet") or {}).get("channelId") or "").strip()
    })
    if cand_cids and callable(getattr(yt, "channels", None)):
        try:
            ch_resp = yt.channels().list(part="snippet", id=",".join(cand_cids[:50])).execute()
            for ch_it in ch_resp.get("items") or []:
                ch_id = str(ch_it.get("id") or "").strip()
                if ch_id:
                    ch_countries[ch_id] = str((ch_it.get("snippet") or {}).get("country") or "").strip().upper()
        except Exception:
            pass

    out: list[dict[str, Any]] = []
    for vr in cand_items:
        vid = str(vr.get("id") or "").strip()
        snip = vr.get("snippet") or {}
        stats = vr.get("statistics") or {}
        cid = str(snip.get("channelId") or "").strip()
        pub_title = str(snip.get("channelTitle") or "").strip()
        cat_id = str(snip.get("categoryId") or "").strip()
        ch_country = ch_countries.get(cid, "")
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid)
            or not cid
            or cid in BLOCKED_CHANNEL_IDS
            or (bool(ch_country) and ch_country != "ZA")
            or pub_title.casefold() in BLOCKED_PUBLISHERS
            or is_corporate_copyright_source(pub_title, str(snip.get("title") or ""), cid)
            or is_clipper_hub_source(pub_title, str(snip.get("title") or ""), cid)
            or cat_id in {"10", "17", "20", "25"}
            or str(snip.get("liveBroadcastContent") or "none") != "none"
        ):
            continue
        try:
            dur_iso = str((vr.get("contentDetails") or {}).get("duration") or "")
            dur = float(isodate.parse_duration(dur_iso).total_seconds())
        except Exception:
            continue
        title = str(snip.get("title") or "").strip()
        url = f"https://www.youtube.com/watch?v={vid}"
        has_sa_ctx = (ch_country == "ZA") or bool(_SA_CONTEXT_RE.search(f"{title} {pub_title}"))
        if (
            not (28.0 <= dur <= 240.0)
            or url in seen_urls
            or not title
            or title.casefold() in seen_titles
            or is_ypp_unsafe_topic(title)
            or _is_off_niche_title(title, require_sa_for_international=False)
            or not has_sa_ctx
            or bool(_NON_CLIP_TRENDING_RE.search(title))
            or bool(_NON_CLIP_TRENDING_RE.search(pub_title))
        ):
            continue
        view_cnt = int(stats.get("viewCount") or 0)
        comment_cnt = int(stats.get("commentCount") or 0)
        pub_at = str(snip.get("publishedAt") or "").strip()
        try:
            age_h = max(2.0, (now_ts - dt.datetime.fromisoformat(pub_at.replace("Z", "+00:00")).timestamp()) / 3600.0) if pub_at else 72.0
        except Exception:
            age_h = 72.0
        if pub_at and age_h > MAX_SHORT_AGE_DAYS * 24.0:
            continue
        vph = view_cnt / age_h
        if view_cnt < 5000 and vph < 250.0:
            continue
        viral_heat = vph * (1.0 + min(2.0, ((comment_cnt * 1000.0) / max(1000.0, view_cnt)) / 5.0))
        seen_vids.add(vid)
        out.append({
            "vid": vid,
            "search_anchor": title,
            "publisher_hint": pub_title or "SA Trending",
            "channel_id": cid,
            "title": title,
            "published_at": pub_at,
            "primary": True,
            "view_count": view_cnt,
            "views_per_hour": round(vph, 2),
            "viral_heat": round(viral_heat, 2),
            "age_hours": round(age_h, 1),
            "ch_country": ch_country,
            "allow_discovered_sa": True,
            "source": "sa_trending_short",
        })
    out.sort(key=lambda r: float(r.get("viral_heat") or 0.0), reverse=True)
    return out[:max_results]


def _discover_fresh_candidates(
    yt,
    *,
    seen_urls: set[str],
    seen_titles: set[str],
    seed_video_id: str | None = None,
    max_candidates: int = 18,
    fire_topics: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    import isodate

    watchlist = _load_watchlist()
    candidates: list[dict[str, Any]] = []
    seen_vids: set[str] = set(CONTROL_IDS)

    if seed_video_id and seed_video_id not in seen_vids:
        seen_vids.add(seed_video_id)
        candidates.append({
            "vid": seed_video_id,
            "search_anchor": seed_video_id,
            "publisher_hint": "MacG",
            "channel_id": watchlist.get("MacG", {}).get("channel_id", "UC7BXdXFxVgMPKmBeDgx2QrQ"),
            "title": "",
            "published_at": "",
            "primary": True,
            "source": "seed",
        })

    ordered_watchlist = sorted(
        watchlist.items(),
        key=lambda kv: (0 if kv[1].get("primary") else 1, kv[0]),
    )
    primary_by_channel: list[list[dict[str, Any]]] = []
    secondary_by_channel: list[list[dict[str, Any]]] = []

    for publisher_name, cfg in ordered_watchlist:
        cid = str(cfg.get("channel_id") or "").strip()
        if not cid.startswith("UC") or len(cid) != 24 or cid in BLOCKED_CHANNEL_IDS:
            continue
        is_primary = bool(cfg.get("primary"))
        req_sa_intl = bool(cfg.get("require_sa_for_international_titles"))
        uploads_pl = "UU" + cid[2:]
        try:
            pl_resp = yt.playlistItems().list(
                part="contentDetails",
                playlistId=uploads_pl,
                maxResults=25,
            ).execute()
            pl_vids = [
                str(it.get("contentDetails", {}).get("videoId") or "").strip()
                for it in (pl_resp.get("items") or [])
                if it.get("contentDetails", {}).get("videoId")
            ]
            if not pl_vids:
                continue
            vid_resp = yt.videos().list(
                part="contentDetails,snippet,statistics",
                id=",".join(pl_vids[:25]),
            ).execute()
        except Exception as exc:
            print(f"[cloud] watchlist_skip publisher={publisher_name} err={type(exc).__name__}", flush=True)
            continue

        channel_picks: list[dict[str, Any]] = []
        for vr in vid_resp.get("items") or []:
            vid = str(vr.get("id") or "").strip()
            snip = vr.get("snippet") or {}
            if str(snip.get("channelId") or "").strip() != cid:
                continue
            if str(snip.get("liveBroadcastContent") or "none") != "none":
                continue
            try:
                dur_iso = str((vr.get("contentDetails") or {}).get("duration") or "")
                dur = float(isodate.parse_duration(dur_iso).total_seconds())
            except Exception:
                continue
            title = str(snip.get("title") or "").strip()
            url = f"https://www.youtube.com/watch?v={vid}"
            if (
                not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid)
                or vid in seen_vids
                or url in seen_urls
                or not (28.0 <= dur <= 210.0)
                or not title
                or title.casefold() in seen_titles
                or is_clipper_hub_source(publisher_name, title, cid)
                or is_ypp_unsafe_topic(title)
                or _is_off_niche_title(title, require_sa_for_international=req_sa_intl)
            ):
                continue
            stats = vr.get("statistics") or {}
            pub_at = str(snip.get("publishedAt") or "").strip()
            try:
                age_h = max(2.0, (dt.datetime.now(dt.timezone.utc).timestamp() - dt.datetime.fromisoformat(pub_at.replace("Z", "+00:00")).timestamp()) / 3600.0) if pub_at else 72.0
            except Exception:
                age_h = 72.0
            if pub_at and age_h > MAX_SHORT_AGE_DAYS * 24.0:
                continue
            seen_vids.add(vid)
            view_cnt = int(stats.get("viewCount") or 0)
            comment_cnt = int(stats.get("commentCount") or 0)
            vph = view_cnt / age_h
            viral_heat = vph * (1.0 + min(2.0, ((comment_cnt * 1000.0) / max(1000.0, view_cnt)) / 5.0))
            channel_picks.append({
                "vid": vid,
                "search_anchor": title,
                "publisher_hint": publisher_name,
                "channel_id": cid,
                "title": title,
                "published_at": pub_at,
                "primary": is_primary,
                "view_count": view_cnt,
                "views_per_hour": round(vph, 2),
                "viral_heat": round(viral_heat, 2),
                "age_hours": round(age_h, 1),
                "source": "watchlist_live",
            })

        channel_picks.sort(
            key=lambda r: (
                1 if float(r.get("age_hours") or 72.0) <= 14.0 * 24.0 else 0,
                float(r.get("viral_heat") or 0.0),
                r.get("published_at") or "",
            ),
            reverse=True,
        )
        per_channel_cap = 4 if is_primary else 2
        trimmed = channel_picks[:per_channel_cap]
        if trimmed:
            (primary_by_channel if is_primary else secondary_by_channel).append(trimmed)

    def _round_robin(groups: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        idx = 0
        while True:
            added = False
            for grp in groups:
                if idx < len(grp):
                    out.append(grp[idx])
                    added = True
            if not added:
                break
            idx += 1
        return out

    primary_by_channel.sort(key=lambda grp: grp[0].get("published_at") or "", reverse=True)
    secondary_by_channel.sort(key=lambda grp: grp[0].get("published_at") or "", reverse=True)
    watchlist_pool = [*_round_robin(primary_by_channel), *_round_robin(secondary_by_channel)]
    trending_shorts = _discover_sa_trending_shorts(
        yt,
        seen_urls=seen_urls,
        seen_titles=seen_titles,
        seen_vids=seen_vids,
        fire_topics=fire_topics,
        max_results=12,
    )
    if trending_shorts:
        combined = sorted(
            [*trending_shorts, *watchlist_pool],
            key=lambda r: (float(r.get("viral_heat") or 0.0), r.get("published_at") or ""),
            reverse=True,
        )
        ch_counts: dict[str, int] = {}
        capped: list[dict[str, Any]] = []
        for item in combined:
            ckey = str(item.get("channel_id") or item.get("publisher_hint") or item["vid"])
            if ch_counts.get(ckey, 0) >= 2:
                continue
            ch_counts[ckey] = ch_counts.get(ckey, 0) + 1
            capped.append(item)
        candidates.extend(capped)
    else:
        candidates.extend(watchlist_pool)
    return candidates[:max_candidates]


_WHISPER_CACHE: dict[str, Any] = {}

_SHORT_KNOWN_ENTITIES: tuple[tuple[str, str], ...] = (
    ("open chats", "Open Chats"),
    ("podcast and chill", "Podcast And Chill"),
    ("tol ass mo", "Tol Ass Mo"),
    ("tall ass mo", "Tol Ass Mo"),
    ("tallassmo", "Tol Ass Mo"),
    ("kabza de small", "Kabza De Small"),
    ("dj maphorisa", "DJ Maphorisa"),
    ("big zulu", "Big Zulu"),
    ("sol phenduka", "Sol Phenduka"),
    ("phil mphela", "Phil Mphela"),
    ("macg", "Podcast And Chill"),
    ("l-tido", "L-Tido"),
    ("cyan boujee", "Cyan Boujee"),
    ("naqueeda", "Naqueeda"),
    ("ghost hlubi", "Ghost Hlubi"),
    ("seemah", "Seemah"),
    ("spreading humours", "Spreading Humours"),
    ("read the room", "Read The Room"),
    ("new gen podcast", "New Gen Podcast"),
    ("new gen", "New Gen"),
    ("shebeshxt", "Shebeshxt"),
    ("nota", "Nota Baloyi"),
    ("lasizwe", "Lasizwe"),
    ("penuel", "The Penuel Show"),
    ("kabza", "Kabza De Small"),
    ("black coffee", "Black Coffee"),
    ("minnie dlamini", "Minnie Dlamini"),
    ("mawhoo", "MaWhoo"),
    ("king oumar", "King Oumar"),
    ("phiwe", "Phiwe"),
    ("upclose za", "UpClose ZA"),
    ("ngizwe", "Ngizwe Mchunu"),
    ("baddies", "Baddies"),
    ("amahle", "AmaHle"),
)


def _detect_whisper_runtime() -> tuple[str, str, int]:
    """Select CUDA float16 when available (or explicitly requested), otherwise CPU int8."""
    forced = str(os.environ.get("KLIPPINGSA_WHISPER_DEVICE") or "").strip().lower()
    if forced == "cuda":
        return ("cuda", "float16", 0)
    if forced == "cpu":
        return ("cpu", "int8", 4)
    try:
        import ctranslate2

        if int(ctranslate2.get_cuda_device_count() or 0) > 0:
            return ("cuda", "float16", 0)
    except Exception:
        pass
    return ("cpu", "int8", 4)


def _cross_check_short_headline_names(
    headline: str,
    source_title: str = "",
    transcript_text: str = "",
) -> str:
    """Align Short headline proper names with source_title and block ASR name fabrications (Shaba->Shabba, Juju->Dudu)."""
    import difflib

    head = re.sub(r"\s+", " ", str(headline or "")).strip()
    if not head:
        return ""
    src = re.sub(r"\s+", " ", str(source_title or "")).strip()
    tr = re.sub(r"\s+", " ", str(transcript_text or "")).strip()

    # Known canonical SA spellings first
    head = re.sub(r"\bShaba(['’]s)?\b", lambda m: f"Shabba{m.group(1) or ''}", head, flags=re.I)

    # Guard against fabricated "Juju" when source_title/transcript is non-political SA entertainment (e.g. Dudu / Shabba)
    ctx_low = f"{src} {tr}".casefold()
    src_low = src.casefold()
    political_juju = bool(re.search(r"\b(?:juju|julius|malema|eff|parliament|anc|state\s+capture)\b", src_low)) or bool(
        re.search(r"\b(?:julius|malema|eff)\b", ctx_low)
    )
    if not political_juju and re.search(r"\bjuju(['’]s)?\b", head, flags=re.I):
        if re.search(r"\bdudu\b", ctx_low):
            repl_base = "Dudu"
        elif re.search(r"\bshabba\b", src_low) and not re.search(r"\bshabba\b", head, flags=re.I):
            repl_base = "Shabba"
        else:
            repl_base = "Dudu"
        head = re.sub(r"\bjuju(['’]s)?\b", lambda m: f"{repl_base}{m.group(1) or ''}", head, flags=re.I)

    # Cross-check capitalized proper-name tokens in headline against proper nouns in source_title
    common_words = frozenset({
        "the", "and", "for", "with", "from", "this", "that", "what", "when", "where", "why", "who", "how",
        "live", "roast", "flight", "misses", "missed", "helping", "helps", "calls", "called", "claps",
        "back", "exposes", "exposed", "reacts", "speaks", "breaks", "silence", "opens", "abuse", "allegations",
        "claim", "check", "over", "after", "before", "about", "into", "onto", "truth", "story", "clip",
        "podcast", "chill", "cape", "town", "south", "africa", "mzansi", "shorts", "why", "on", "in",
    })
    src_names: list[str] = []
    seen_src_cf: set[str] = set()
    for raw_tok in re.findall(r"[A-Za-z][A-Za-z'’-]{2,24}", src):
        base_tok = re.sub(r"['’]s$", "", raw_tok, flags=re.I)
        cf = base_tok.casefold()
        if len(base_tok) >= 4 and base_tok[:1].isupper() and cf not in common_words and cf not in seen_src_cf:
            seen_src_cf.add(cf)
            src_names.append(base_tok)

    def _collapse(s: str) -> str:
        return re.sub(r"(.)\1+", r"\1", s.casefold())

    if src_names:
        def _align_tok(m: re.Match[str]) -> str:
            tok = m.group(0)
            poss = ""
            base = tok
            m_pos = re.match(r"^(.+?)(['’]s)$", tok, flags=re.I)
            if m_pos:
                base, poss = m_pos.group(1), m_pos.group(2)
            cf = base.casefold()
            if len(base) < 4 or not base[:1].isupper() or cf in common_words or cf in seen_src_cf:
                return tok
            col = _collapse(base)
            for sname in src_names:
                if _collapse(sname) == col:
                    return f"{sname}{poss}"
            best_match = ""
            best_ratio = 0.0
            for sname in src_names:
                if sname[:1].casefold() != base[:1].casefold():
                    continue
                if abs(len(sname) - len(base)) > 2:
                    continue
                ratio = difflib.SequenceMatcher(None, cf, sname.casefold()).ratio()
                if ratio >= 0.80 and ratio > best_ratio:
                    best_ratio = ratio
                    best_match = sname
            return f"{best_match}{poss}" if best_match else tok

        head = re.sub(r"\b[A-Za-z][A-Za-z'’-]{2,24}\b", _align_tok, head)
    return head


def _enrich_short_title(
    headline: str,
    *,
    publisher: str = "",
    source_title: str = "",
) -> str:
    """Ensure Shorts titles carry a recognizable SA show/entity anchor, strip clipper suffixes, and end with #Shorts."""
    base = re.sub(r"#shorts\b", "", re.sub(r"\s+", " ", str(headline or "")), flags=re.I).strip()
    base = re.sub(
        r"\s*\|\s*(?:Rewind\s+Streams(?:\s+RSA)?|Sip\s*&\s*Relax|Eish\s*Trends(?:\s*TV)?|"
        r"Daily\s*Scoop|SA\s*Streams|SA['’]?s\s*Top\s*Ghost|SA\s*Clips|Mzansi\s*Clips)\b.*$",
        "",
        base,
        flags=re.I,
    ).strip()
    base = base.rstrip(" |—–-:,")
    base = _cross_check_short_headline_names(base, source_title=source_title)
    if not base:
        base = f"{publisher or 'Mzansi'} Highlight"

    low_base = base.casefold()
    has_entity = any(tok in low_base for tok, _ in _SHORT_KNOWN_ENTITIES)
    show_prefix = ""
    if not has_entity or re.match(r"^(?:why\s+(?:i|my)|(?:i|my)\s+)", low_base):
        hay = f"{publisher} {source_title}".casefold()
        for tok, canon in _SHORT_KNOWN_ENTITIES:
            if tok in hay:
                show_prefix = canon
                break
        if not show_prefix and publisher:
            pub_clean = re.sub(r"\s+", " ", str(publisher)).strip()
            if pub_clean and not is_clipper_hub_source(pub_clean):
                show_prefix = pub_clean

    if show_prefix and show_prefix.casefold() not in low_base:
        candidate = f"{show_prefix}: {base}"
    else:
        candidate = base

    if len(candidate) > 90:
        candidate = _trim_phrase_cap(candidate, 90).rstrip(" |—–-:,")
    if "#shorts" not in candidate.casefold():
        candidate = f"{candidate} #Shorts"[:100]
    return candidate


_SHORT_COMMERCIAL_MUSIC_RE = re.compile(
    r"\b(?:official\s+(?:music\s+video|audio|lyric\s*video)|amapiano\s+mix|"
    r"dj\s+(?:mix|set)|live\s+performance|cover\s+song|karaoke)\b",
    re.IGNORECASE,
)
_SHORT_MUSIC_CUE_RE = re.compile(r"(?:\[\s*(?:music|singing|song|instrumental)\s*\]|\(\s*(?:music|singing)\s*\)|♪)", re.IGNORECASE)


_MULTI_WORD_SA_NAMES: tuple[str, ...] = (
    "Podcast And Chill With MacG",
    "Podcast And Chill",
    "Kabza De Small",
    "Tol Ass Mo",
    "Tall Ass Mo",
    "Spreading Humours",
    "Open Chats Podcast",
    "The Penuel Show",
    "New Gen Podcast",
    "Read The Room",
    "DJ Maphorisa",
    "Big Zulu",
    "Ghost Hlubi",
    "Cyan Boujee",
    "Sol Phenduka",
    "Phil Mphela",
    "Naledi Mallela",
    "Minnie Dlamini",
    "Black Coffee",
    "Lasizwe Dambuza",
    "King Oumar",
    "Nota Baloyi",
    "Chillers Punch",
    "Music Pulse",
    "TallAssMo",
)

_EXPLICIT_SHORT_PROFANITY_STEMS: tuple[str, ...] = (
    "fuck", "shit", "bitch", "bullshit", "motherfuck", "asshole", "dickhead", "fokken", "poes", "naai", "kak",
)


def _mask_short_profanity_token(raw_tok: str) -> str:
    """Mask explicit profanity in Short caption tokens (e.g. f***, s***, b****) while preserving punctuation."""
    txt = str(raw_tok or "")
    m = re.match(r"^([^A-Za-z0-9'*’]*)(.+?)([^A-Za-z0-9'*’]*)$", txt)
    if not m:
        return txt
    lead, core, trail = m.groups()
    alpha = re.sub(r"[^a-z]", "", core.casefold())
    if not alpha:
        return txt
    suffixes = {"", "s", "es", "ed", "ing", "er", "ers", "y", "z", "in", "a", "as", "az"}
    matched = any(
        alpha == stem or (len(stem) >= 4 and alpha.startswith(stem) and (alpha[len(stem):] in suffixes or stem in _EXPLICIT_SHORT_PROFANITY_STEMS))
        for stem in _EXPLICIT_SHORT_PROFANITY_STEMS
    )
    if not matched:
        return txt
    return f"{lead}{core[0]}{'*' * max(3, len(core) - 1)}{trail}"


def _mask_short_profanity_words(words: list[dict[str, Any]]) -> int:
    """Mask explicit profanity across Short transcript word tokens in-place, returning replacement count."""
    masked = 0
    for row in words:
        if not isinstance(row, dict):
            continue
        old = str(row.get("word") or row.get("text") or "").strip()
        if not old:
            continue
        new_tok = _mask_short_profanity_token(old)
        if new_tok != old:
            row["word"] = new_tok
            row["text"] = new_tok
            masked += 1
    return masked


def _detect_short_burned_in_captions(
    mp4_path: Path,
    s0: float,
    e0: float,
    *,
    num_samples: int = 7,
) -> bool:
    """Sample 6-8 frames across [s0, e0] to detect existing white/yellow burned-in captions in y=0.58..0.92."""
    if not mp4_path or not Path(mp4_path).is_file() or float(e0) <= float(s0):
        return False
    try:
        import cv2
        import numpy as np
    except Exception:
        return False

    cap = cv2.VideoCapture(str(mp4_path))
    if not cap.isOpened():
        return False
    n_samples = min(8, max(6, int(num_samples or 7)))
    span = max(0.2, float(e0) - float(s0))
    ts_list = [
        float(s0) + span * (0.08 + 0.84 * idx / max(1, n_samples - 1))
        for idx in range(n_samples)
    ]
    decoded = 0
    caption_hits = 0
    hit_records: list[tuple[np.ndarray, tuple[int, int, int, int]]] = []
    try:
        for ts in ts_list:
            cap.set(cv2.CAP_PROP_POS_MSEC, ts * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None or frame.size == 0:
                continue
            decoded += 1
            fh, fw = frame.shape[:2]
            y1, y2 = int(fh * 0.58), int(fh * 0.92)
            x1, x2 = int(fw * 0.10), int(fw * 0.90)
            if y2 <= y1 + 12 or x2 <= x1 + 24:
                continue
            roi = frame[y1:y2, x1:x2]
            rh, rw = roi.shape[:2]
            hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
            gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
            white_mask = (hsv[:, :, 2] >= 205) & (hsv[:, :, 1] <= 65)
            yellow_mask = (hsv[:, :, 0] >= 14) & (hsv[:, :, 0] <= 38) & (hsv[:, :, 1] >= 90) & (hsv[:, :, 2] >= 180)
            mask = ((white_mask | yellow_mask).astype("uint8")) * 255
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            min_gh = max(5, int(fh * 0.012))
            max_gh = max(min_gh + 4, int(fh * 0.075))
            max_gw = max(12, int(fw * 0.14))
            glyphs: list[tuple[int, int, int, int]] = []
            for cnt in contours:
                bx, by, bw, bh = cv2.boundingRect(cnt)
                if not (4 <= bw <= max_gw and min_gh <= bh <= max_gh):
                    continue
                if cv2.contourArea(cnt) < 16.0:
                    continue
                # Verify dark high-contrast outline / local surround around text glyph (filters white shirts)
                px1, py1 = max(0, bx - 3), max(0, by - 3)
                px2, py2 = min(rw, bx + bw + 3), min(rh, by + bh + 3)
                patch_g = gray[py1:py2, px1:px2]
                patch_m = mask[py1:py2, px1:px2] > 0
                ring_m = ~patch_m
                if not np.any(patch_m) or not np.any(ring_m):
                    continue
                if float(patch_g[patch_m].mean()) - float(patch_g[ring_m].mean()) < 45.0:
                    continue
                glyphs.append((bx, by, bw, bh))
            if len(glyphs) < 5:
                continue
            # Check horizontal contiguous text baseline bands spanning >=18% ROI width with consistent glyph size
            row_buckets: dict[int, list[tuple[int, int, int, int]]] = {}
            band_step = max(8, int(fh * 0.032))
            for g in glyphs:
                bk = int((g[1] + g[3] * 0.5) // band_step)
                row_buckets.setdefault(bk, []).append(g)
            matched_band: list[tuple[int, int, int, int]] | None = None
            for bk_glyphs in row_buckets.values():
                if len(bk_glyphs) < 6:
                    continue
                bk_sorted = sorted(bk_glyphs, key=lambda item: item[0])
                heights = sorted(g[3] for g in bk_sorted)
                med_h = float(heights[len(heights) // 2])
                if heights[-1] > max(12.0, heights[0] * 2.5):
                    continue
                y_mids = [g[1] + g[3] * 0.5 for g in bk_sorted]
                if float(np.std(y_mids)) > max(5.0, med_h * 0.45):
                    continue
                # Split into horizontally contiguous word clusters (reject wide empty dress/edge gaps)
                clusters: list[list[tuple[int, int, int, int]]] = [[bk_sorted[0]]]
                max_word_gap = max(24.0, med_h * 3.8)
                for g_cur in bk_sorted[1:]:
                    prev_r = max(g[0] + g[2] for g in clusters[-1])
                    if float(g_cur[0] - prev_r) <= max_word_gap:
                        clusters[-1].append(g_cur)
                    else:
                        clusters.append([g_cur])
                best_cl = max(clusters, key=lambda cl: (len(cl), cl[-1][0] + cl[-1][2] - cl[0][0]))
                if len(best_cl) >= 6:
                    span_w = max(g[0] + g[2] for g in best_cl) - min(g[0] for g in best_cl)
                    if span_w >= rw * 0.18:
                        matched_band = best_cl
                        break
            if matched_band is not None:
                caption_hits += 1
                gx1 = max(0, min(g[0] for g in matched_band) - 4)
                gy1 = max(0, min(g[1] for g in matched_band) - 4)
                gx2 = min(rw, max(g[0] + g[2] for g in matched_band) + 4)
                gy2 = min(rh, max(g[1] + g[3] for g in matched_band) + 4)
                soft_mask = cv2.GaussianBlur((mask > 0).astype(np.float32), (5, 5), 0)
                hit_records.append((soft_mask, (gx1, gy1, gx2, gy2)))
    finally:
        cap.release()
    if decoded == 0 or caption_hits < 3 or (caption_hits / float(decoded)) < 0.40:
        return False
    # Require >= 2 multi-scale temporal text changes so static/zoomed mic logos ("CHILLERS PUNCH") never trigger
    if len(hit_records) < 3:
        return False
    changed_pairs = 0
    total_pairs = 0
    for idx_r in range(len(hit_records) - 1):
        m_a, (ax1, ay1, ax2, ay2) = hit_records[idx_r]
        m_b, (bx1, by1, bx2, by2) = hit_records[idx_r + 1]
        tmpl_base = m_a[ay1:ay2, ax1:ax2]
        band_b = m_b[by1:by2, bx1:bx2]
        rh_b, rw_b = m_b.shape[:2]
        if tmpl_base.shape[0] < 6 or tmpl_base.shape[1] < 12 or band_b.shape[0] < 6 or band_b.shape[1] < 12:
            continue
        pad_x = max(48, int(rw_b * 0.25))
        pad_y = max(32, int(rh_b * 0.25))
        sx1, sy1 = max(0, ax1 - pad_x), max(0, ay1 - pad_y)
        sx2, sy2 = min(rw_b, ax2 + pad_x), min(rh_b, ay2 + pad_y)
        search_patch = m_b[sy1:sy2, sx1:sx2]
        best_sim = 0.0
        for sc in (0.68, 0.75, 0.82, 0.90, 1.00, 1.12, 1.22, 1.33, 1.45):
            tw_s = max(4, int(round(tmpl_base.shape[1] * sc)))
            th_s = max(4, int(round(tmpl_base.shape[0] * sc)))
            if th_s > search_patch.shape[0] or tw_s > search_patch.shape[1]:
                continue
            tmpl_s = tmpl_base if sc == 1.00 else cv2.resize(tmpl_base, (tw_s, th_s), interpolation=cv2.INTER_LINEAR)
            res_tm = cv2.matchTemplate(search_patch, tmpl_s, cv2.TM_CCOEFF_NORMED)
            _, max_sim, _, _ = cv2.minMaxLoc(res_tm)
            if float(max_sim) > best_sim:
                best_sim = float(max_sim)
        ar_a = float(tmpl_base.shape[1]) / float(max(1, tmpl_base.shape[0]))
        ar_b = float(band_b.shape[1]) / float(max(1, band_b.shape[0]))
        if max(ar_a, ar_b) / max(0.01, min(ar_a, ar_b)) <= 1.35:
            ca = cv2.resize(tmpl_base, (128, 32), interpolation=cv2.INTER_LINEAR)
            cb = cv2.resize(band_b, (144, 40), interpolation=cv2.INTER_LINEAR)
            res_canon = cv2.matchTemplate(cb, ca, cv2.TM_CCOEFF_NORMED)
            _, max_canon, _, _ = cv2.minMaxLoc(res_canon)
            if float(max_canon) > best_sim:
                best_sim = float(max_canon)
        total_pairs += 1
        if best_sim < 0.54:
            changed_pairs += 1
    if total_pairs == 0 or changed_pairs < 2:
        return False
    return True


def _extend_short_punchline_end(
    words: list[dict[str, Any]],
    s0: float,
    e0: float,
    *,
    max_extend_s: float = 2.5,
    max_clip_s: float = 58.0,
) -> float:
    """Extend source_end up to +2.5s (<= 58s clip span) when needed to finish a closing sentence or punchline."""
    if not words or float(e0) <= float(s0):
        return float(e0)
    ws = sorted(
        [w for w in words if isinstance(w, dict) and float(w.get("end", 0.0) or 0.0) > float(w.get("start", 0.0) or 0.0)],
        key=lambda item: float(item["start"]),
    )
    if not ws:
        return float(e0)
    ceil_t = min(float(e0) + float(max_extend_s), float(s0) + float(max_clip_s))
    if ceil_t <= float(e0) + 0.05:
        return float(e0)

    def _tok(w: dict[str, Any]) -> str:
        return str(w.get("word") or w.get("text") or "").strip().rstrip("\"'”’)]}")

    in_win = [w for w in ws if float(w["end"]) > float(s0) and float(w["start"]) < float(e0)]
    after = [w for w in ws if float(w["start"]) >= float(e0) - 0.05 and float(w["end"]) <= ceil_t]
    if not after:
        return float(e0)

    cur_ends_terminal = bool(in_win and _tok(in_win[-1]).endswith((".", "!", "?")))
    # 1) Finish incomplete trailing sentence if e0 ended mid-clause
    if not cur_ends_terminal:
        for idx, w in enumerate(after):
            if _tok(w).endswith((".", "!", "?")):
                nxt_s = float(after[idx + 1]["start"]) if idx + 1 < len(after) else float(w["end"]) + 0.25
                pad = min(0.16, max(0.0, (nxt_s - float(w["end"])) * 0.5))
                return round(min(ceil_t, float(w["end"]) + pad), 3)
        return round(min(ceil_t, float(after[-1]["end"]) + 0.10), 3)

    # 2) Capture a quick closing punchline sentence (<= 8 words ending cleanly in !/?/.) right after e0
    follow_clause: list[dict[str, Any]] = []
    for idx, w in enumerate(after):
        if not follow_clause and float(w["start"]) - float(e0) > 0.85:
            break
        follow_clause.append(w)
        if _tok(w).endswith((".", "!", "?")) and len(follow_clause) <= 8:
            nxt_s = float(after[idx + 1]["start"]) if idx + 1 < len(after) else float(w["end"]) + 0.35
            if (nxt_s - float(w["end"])) >= 0.25 or _tok(w).endswith(("!", "?")):
                pad = min(0.16, max(0.0, (nxt_s - float(w["end"])) * 0.5))
                return round(min(ceil_t, float(w["end"]) + pad), 3)
            break
        if len(follow_clause) > 8:
            break
    return float(e0)


def _resolve_short_display_publisher(publisher: str, title_ctx: str = "") -> str:
    """Resolve umbrella networks (e.g. MacG -> Podcast And Chill or SA sub-show) without misattributing."""
    pub = re.sub(r"\s+", " ", str(publisher or "")).strip() or "KlippingSA"
    low = str(title_ctx or "").casefold()
    is_macg_umbrella = pub.casefold() in {
        "macg", "podcast and chill", "podcast and chill with macg", "podcast and chill network",
    }
    if is_macg_umbrella:
        if re.search(r"\b(?:music\s+pulse|zaba|dlala\s+thukzin)\b", low) and "music pulse" in low:
            return "Music Pulse"
        if re.search(r"\b(?:chillers\s+punch)\b", low):
            return "Chillers Punch"
        if re.search(r"\b(?:spreading\s+humours|seemo|yanda|mohau|kelvin\s+shayi)\b", low):
            return "Spreading Humours"
        if re.search(r"\b(?:read\s+the\s+room|somizi)\b", low):
            return "Read The Room"
        return "Podcast And Chill"
    if pub.casefold() == "spreading humours":
        if re.search(r"\b(?:podcast\s*(?:and|&)\s*chill|roast|macg|sol(?:\s+phenduka)?)\b", low):
            return "Podcast And Chill"
    return pub


_SINGLE_WORD_SA_ENTITIES: tuple[str, ...] = (
    "L-Tido", "Shabba", "Sonwabile", "Tyla", "Zaba", "MacG", "Bonita", "Dudu", "Naqueeda",
    "Seemah", "Lasizwe", "Penuel", "Nota", "Shebeshxt", "Kabza", "MaWhoo", "Phiwe",
    "Ngizwe", "AmaHle", "Somizi", "Yanda", "Mohau", "Seemo", "Maphorisa",
)

_HEADLINE_ACTION_STOP_WORDS = frozenset({
    "post", "posts", "posted", "reacts", "reacted", "breaks", "broke", "speaks", "spoke",
    "drops", "dropped", "claps", "calls", "called", "exposes", "exposed", "slams", "slammed",
    "admits", "denies", "denied", "misses", "missed", "almost", "wild", "says", "said",
    "goes", "gets", "got", "helping", "helps", "helped", "leaves", "left", "opens", "opened",
    "explains", "explained", "claims", "claimed", "roasts", "roast", "responded", "responds",
    "defends", "apologizes", "his", "her", "their", "our", "your", "my", "its", "for", "with",
    "over", "about", "after", "before", "into", "onto", "online", "live", "back", "out", "off",
})


_NON_PERSON_TITLE_NOUNS = frozenset({
    "enemy", "poverty", "money", "love", "truth", "life", "people", "time", "family",
    "friend", "friends", "music", "flight", "airport", "house", "car", "club", "party",
    "woman", "women", "man", "men", "girl", "boy", "king", "queen", "god", "devil",
    "work", "job", "school", "church", "game", "dream", "pain", "fear", "hate", "peace",
    "power", "respect", "culture", "history", "country", "nation", "city", "town",
    "street", "world", "day", "night", "year", "years", "secret", "problem", "mistake",
    "lesson", "advice", "opinion", "fact", "news", "rumor", "gossip", "beef", "feud",
    "fight", "war", "battle", "clash", "backlash", "scandal", "moment", "reason", "way",
    "thing", "things", "place", "point", "side", "end", "start", "breakup", "divorce",
    "marriage", "wedding", "concert", "show", "tour", "album", "song", "video",
    "interview", "statement", "apology", "response", "reaction", "verdict", "receipt",
    "receipts", "claim", "claims", "lie", "lies", "scam", "crime", "case", "court",
    "police", "arrest", "jail", "prison", "death", "baby", "child", "kids", "mother",
    "father", "parent", "sister", "brother", "wife", "husband", "boyfriend", "girlfriend",
    "partner", "ex", "boss", "fan", "fans", "hater", "troll", "routine", "hustle",
    "grind", "success", "failure", "wealth", "rich", "poor", "broke", "check", "take",
    "hot", "real", "fake",
})

_SHOW_PREFIX_HINTS = (
    "podcast and chill", "podcast & chill", "podcast", "chill", "spreading humours",
    "sip & relax", "sip and relax", "l-tido podcast", "the popup", "channel o",
    "yfm", "kaya", "gagasi", "metro fm",
)


def _is_show_or_publisher_name(candidate: str, publisher: str = "") -> bool:
    low = re.sub(r"\s+", " ", str(candidate or "")).strip().casefold()
    if not low or low == "mzansi":
        return True
    if any(hint in low for hint in _SHOW_PREFIX_HINTS):
        return True
    if any(re.search(rf"\b{re.escape(mw)}\b", low, re.I) for mw in _MULTI_WORD_SA_NAMES):
        return False
    if any(re.search(rf"\b{re.escape(sw)}\b", low, re.I) for sw in _SINGLE_WORD_SA_ENTITIES):
        return False
    pub_low = re.sub(r"\s+", " ", str(publisher or "")).strip().casefold()
    if pub_low and (low == pub_low or low in pub_low or pub_low in low):
        return True
    return False


def _is_valid_short_thesis(thesis: str) -> bool:
    """Reject broken possessive/pronoun-verb inversions like 'ENEMY: MY IS POVERTY'."""
    t = re.sub(r"\s+", " ", str(thesis or "")).strip()
    if not t:
        return False
    if re.search(r"\b(?:MY|YOUR|HIS|HER|THEIR|OUR)\s+(?:IS|ARE|WAS|WERE)\b", t, flags=re.IGNORECASE):
        return False
    return True


def _extract_short_subject_and_focus(clean_head: str, source_title: str, publisher: str) -> tuple[str, str]:
    base_txt = clean_head or re.split(r"\s*[|—–]\s*", str(source_title or ""), 1)[0].strip() or str(publisher or "Mzansi")
    base_txt = re.split(r"\s*[|—–]\s*", base_txt, 1)[0].strip()
    if ":" in base_txt:
        lhs_show, rhs_quote = [s.strip() for s in base_txt.split(":", 1)]
        if lhs_show and rhs_quote and _is_show_or_publisher_name(lhs_show, publisher):
            return lhs_show[:28].strip(), rhs_quote[:40].strip()
    stop_ent = {
        "the", "this", "that", "why", "who", "what", "how", "when", "where", "watch", "live",
        "shorts", "mzansi", "south", "africa", "will", "would", "can", "could", "did", "does",
        "do", "is", "are", "was", "were", "has", "have", "had", "should", "may", "might", "must",
        "shall", "let", "here", "there", "never", "always", "every", "no", "not", "none",
        "at", "by", "on", "to", "in", "for", "of", "with", "and", "or", "but", "from", "into",
        "my", "your", "his", "her", "their", "our", "its", "an", "a",
        "roast", "writers", "writer", "host", "hosts", "guest", "guests", "material",
        "episode", "podcast", "clip", "story", "drama", "everyone", "someone", "nobody",
    } | set(_NON_PERSON_TITLE_NOUNS)
    def _pick_entity_from(txt_in: str) -> str:
        t_clean = re.split(r"\s*[|—–]\s*", str(txt_in or ""), 1)[0].strip()
        if not t_clean:
            return ""
        for mw in _MULTI_WORD_SA_NAMES:
            if re.search(rf"\b{re.escape(mw)}(?:['’]s)?\b", t_clean, flags=re.IGNORECASE):
                return "Tol Ass Mo" if mw.casefold() in {"tall ass mo", "tallassmo"} else mw
        for sw in _SINGLE_WORD_SA_ENTITIES:
            if re.search(rf"\b{re.escape(sw)}(?:['’]s)?\b", t_clean, flags=re.IGNORECASE):
                return sw
        entities = re.findall(
            r"\b[A-Z][A-Za-z0-9%'’-]{1,18}(?:\s+(?:De|And|The|Van|La|[A-Z])[A-Za-z0-9%'’-]{0,18})?",
            t_clean,
        )
        for ent in entities:
            parts = ent.strip().split()
            while parts and parts[0].casefold() in stop_ent:
                parts.pop(0)
            while parts and re.sub(r"['’]s$", "", parts[-1].casefold()) in (_HEADLINE_ACTION_STOP_WORDS | stop_ent):
                parts.pop()
            if not parts:
                continue
            cand_ent = re.sub(r"['’]s$", "", " ".join(parts).strip(), flags=re.I)
            if cand_ent.casefold() in stop_ent or all(p.casefold() in stop_ent for p in cand_ent.split()):
                continue
            return cand_ent
        return ""

    base_ent = _pick_entity_from(base_txt)
    picked_ent = base_ent or _pick_entity_from(source_title)
    if not picked_ent:
        picked_ent = re.sub(r"\s+", " ", str(publisher or "")).strip()

    ent_is_verified = bool(picked_ent) and (
        any(re.search(rf"\b{re.escape(mw)}\b", picked_ent, re.I) for mw in _MULTI_WORD_SA_NAMES)
        or any(re.search(rf"\b{re.escape(sw)}\b", picked_ent, re.I) for sw in _SINGLE_WORD_SA_ENTITIES)
        or (bool(publisher) and picked_ent.casefold() == str(publisher).strip().casefold())
    )
    starts_base = bool(picked_ent) and base_txt.casefold().startswith(picked_ent.casefold())

    if not picked_ent or (not base_ent) or (not starts_base and not ent_is_verified):
        focus_intact = re.sub(r"\s+", " ", base_txt).strip()[:40].strip()
        return picked_ent[:28].strip(), focus_intact

    tokens = [
        t for t in re.findall(r"[A-Za-z0-9%'’-]+", base_txt)
        if t.casefold() not in {"the", "a", "an", "to", "for", "of", "on", "in", "over", "about", "and", "with", "shorts"}
    ]
    ent_lows = {re.sub(r"['’]s$", "", p.casefold()) for p in picked_ent.split()}
    cand_focus = [
        t for t in tokens
        if re.sub(r"['’]s$", "", t.casefold()) not in ent_lows
    ][:5]
    if not cand_focus:
        cand_focus = [
            t for t in re.findall(r"[A-Za-z0-9%'’-]+", str(source_title or ""))
            if re.sub(r"['’]s$", "", t.casefold()) not in ent_lows and len(t) >= 3
        ][:5]
    focus_toks: list[str] = []
    for tok in cand_focus:
        trial = " ".join([*focus_toks, tok])
        if focus_toks and len(trial) > 30:
            break
        focus_toks.append(tok)
    dangling_focus_ends = _DANGLING_TRIM_WORDS | {"no", "not", "had", "has", "have", "did", "was", "were"}
    while len(focus_toks) > 1 and focus_toks[-1].casefold() in dangling_focus_ends:
        focus_toks.pop()
    return picked_ent[:28].strip(), " ".join(focus_toks)[:30].strip()


_DANGLING_TRIM_WORDS = frozenset({
    "a", "an", "and", "or", "but", "with", "to", "of", "the", "in", "on", "for", "at",
    "from", "into", "over", "about", "as", "by", "after", "before", "is", "are", "was",
    "were", "who", "what", "why", "how", "when", "where", "that", "this", "their", "my",
    "your", "his", "her", "our", "its", "helping",
})

_SENSITIVE_SHORT_TOPIC_RE = re.compile(
    r"\b(?:abuse[ds]?|abusing|assault(?:ed|s|ing)?|sexual(?:ly)?|rape[ds]?|raping|"
    r"trauma(?:tic|tized)?|gbv|crime[s]?|criminal|death[s]?|murder(?:ed|s|ing)?|"
    r"harass(?:ed|ment|ing)?|shoot(?:ing|s)?|arrest(?:ed|s|ing)?)\b",
    re.IGNORECASE,
)


def _is_sensitive_short_topic(text: str) -> bool:
    """Return True when a Short touches abuse, assault, sexual violence, GBV, crime, death, or arrest."""
    return bool(_SENSITIVE_SHORT_TOPIC_RE.search(str(text or "")))


def _trim_phrase_cap(text: str, max_len: int) -> str:
    txt = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(txt) <= max_len:
        return txt
    if len(txt) > max_len and not txt[max_len].isspace():
        cut = txt[:max_len].rsplit(" ", 1)[0].strip()
    else:
        cut = txt[:max_len].strip()
    if not cut:
        cut = txt[:max_len].strip()
    cut = cut.rstrip(" |—–-:,;")
    parts = cut.split()
    while len(parts) > 2 and parts[-1].rstrip(".,!?;:").casefold() in _DANGLING_TRIM_WORDS:
        parts.pop()
    return " ".join(parts).rstrip(" |—–-:,;")


def _short_callout_overlaps_topic(callout_src: str, *topic_texts: str, threshold: float = 0.60) -> bool:
    """Return True when callout_src repeats >= 60% of topic/headline tokens (preventing empty tautologies)."""
    stop = frozenset({"the", "a", "an", "to", "for", "of", "on", "in", "over", "about", "and", "with", "is", "are", "was", "were", "at", "by", "shorts", "key", "takeaway"})
    c_toks = {
        re.sub(r"[^a-z0-9]+", "", t.casefold())
        for t in re.findall(r"[A-Za-z0-9%'’-]+", str(callout_src or ""))
    }
    c_toks = {t for t in c_toks if t and t not in stop}
    if not c_toks:
        return True
    ref_toks = {
        re.sub(r"[^a-z0-9]+", "", t.casefold())
        for ref in topic_texts
        for t in re.findall(r"[A-Za-z0-9%'’-]+", str(ref or ""))
    }
    ref_toks = {t for t in ref_toks if t and t not in stop}
    if not ref_toks:
        return False
    return (len(c_toks & ref_toks) / float(len(c_toks))) >= float(threshold)


def _build_short_editorial_framing(
    headline: str,
    *,
    publisher: str = "",
    source_title: str = "",
    segment_text: str = "",
) -> dict[str, str]:
    """Generate topic- & entity-specific editorial thesis + tone-aware debate prompt without tautology cards."""
    clean_head = _cross_check_short_headline_names(
        re.sub(r"#shorts\b", "", re.sub(r"\s+", " ", str(headline or "")), flags=re.I).strip(),
        source_title=source_title,
        transcript_text=segment_text,
    )
    subject, focus = _extract_short_subject_and_focus(clean_head, source_title, publisher)
    subj_up = subject.upper()
    focus_up = focus.upper()
    hay = f"{clean_head} {source_title}".casefold()
    sensitive = _is_sensitive_short_topic(f"{clean_head} {source_title} {segment_text}")
    debate_subj_up = subj_up or "THIS"

    if sensitive:
        if any(k in hay for k in ("arrest", "court", "jail", "lawsuit", "sue", "case", "police")):
            lens = "CASE UPDATE"
        elif any(k in hay for k in ("expose", "exposed", "receipt", "proof")):
            lens = "RECEIPT CHECK"
        else:
            lens = "STATEMENT CHECK"
        debate_raw = "SENSITIVE STORY • SHARE THOUGHTS RESPECTFULLY"
    elif any(k in hay for k in ("expose", "exposed", "receipt", "lied", "lie", "proof", "scam", "fake")):
        lens = "RECEIPT CHECK"
        debate_raw = f"DOES {debate_subj_up} HAVE RECEIPTS? YES OR NO"
    elif any(k in hay for k in ("clap back", "responds", "response", "react", "defends", "apolog")):
        lens = "CLAPBACK CHECK"
        debate_raw = f"WAS {debate_subj_up}'S RESPONSE FAIR? COMMENT"
    elif any(k in hay for k in ("arrest", "court", "jail", "lawsuit", "sue", "case", "police")):
        lens = "CASE CHECK"
        debate_raw = f"FAIR ON {debate_subj_up} OR TOO FAR? COMMENT"
    elif any(k in hay for k in ("beef", "feud", "clash", "attack", "fight", "shade", "callout", "calls out")):
        lens = "FEUD BREAKDOWN"
        debate_raw = f"DID {debate_subj_up} CROSS THE LINE? COMMENT"
    else:
        lens = "CLAIM CHECK"
        debate_raw = "DO YOU AGREE WITH THIS TAKE? COMMENT" if not focus_up else "FAIR OR UNFAIR? DROP YOUR VERDICT"

    quote_src_up = (focus_up if ":" in clean_head and _is_show_or_publisher_name(subject, publisher) else clean_head.upper()).strip() or focus_up
    if not subject or (_is_show_or_publisher_name(subject, publisher) and quote_src_up):
        cand_quote = f"{quote_src_up} • {lens}" if quote_src_up else f"{subj_up} • {lens}"
        thesis_cand = cand_quote if len(cand_quote) <= 40 else _trim_phrase_cap(quote_src_up or f"{subj_up} • {lens}", 40)
    elif focus_up:
        thesis_cand = f"{subj_up}: {focus_up} • {lens}"
        if len(thesis_cand) > 40:
            thesis_cand = f"{subj_up} • {focus_up}"
        if len(thesis_cand) > 40:
            rem_focus = 40 - len(subj_up) - 3
            trimmed_focus = _trim_phrase_cap(focus_up, rem_focus) if rem_focus >= 12 else ""
            tf_parts = trimmed_focus.split() if trimmed_focus else []
            dangling_tf = _DANGLING_TRIM_WORDS | {"no", "not", "had", "has", "have", "did", "was", "were"}
            while tf_parts and tf_parts[-1].casefold() in dangling_tf:
                tf_parts.pop()
            trimmed_focus = " ".join(tf_parts).strip()
            if trimmed_focus and len(trimmed_focus) >= 8:
                thesis_cand = f"{subj_up} • {trimmed_focus}"
            else:
                thesis_cand = f"{subj_up} • {lens}"
    else:
        thesis_cand = f"{subj_up} • {lens}"

    final_thesis = _trim_phrase_cap(thesis_cand, 40)
    if not _is_valid_short_thesis(final_thesis):
        fb_quote = f"{(quote_src_up or clean_head.upper()).strip()} • {lens}"
        final_thesis = fb_quote if len(fb_quote) <= 40 else _trim_phrase_cap(quote_src_up or clean_head.upper(), 40)

    callout_src = focus_up or subj_up
    if _short_callout_overlaps_topic(callout_src, clean_head, source_title):
        short_mid_callout = ""
    else:
        short_mid_callout = _trim_phrase_cap(f"KEY TAKEAWAY: {callout_src}", 44)
    return {
        "short_editorial_thesis": final_thesis,
        "short_debate_prompt": _trim_phrase_cap(debate_raw, 52),
        "short_mid_callout": short_mid_callout,
    }


def _pick_non_sensitive_short_cta(vid: str, clean_head: str) -> str:
    """Return a varied, context-appropriate CTA prompt (never defaulting to repetitive FAIR OR CAP?)."""
    low = str(clean_head or "").casefold()
    if any(k in low for k in ("receipt", "expose", "exposed", "lie", "lied", "proof", "scam")):
        pool = (
            "RECEIPTS VALID OR REACH? COMMENT",
            "DO YOU BUY THESE RECEIPTS? COMMENT",
            "WHAT'S YOUR VERDICT? DROP IT BELOW",
        )
    elif any(k in low for k in ("airport", "flight", "story", "wild", "crazy", "trip")):
        pool = (
            "WHAT WOULD YOU DO? DROP YOUR TAKE",
            "WHO WAS IN THE WRONG? COMMENT",
            "WOULD YOU LET THIS SLIDE? COMMENT",
        )
    elif any(k in low for k in ("beef", "feud", "clash", "clap", "roast", "callout")):
        pool = (
            "WHO WON THIS EXCHANGE? COMMENT BELOW",
            "OVERREACTING OR VALID? DROP YOUR TAKE",
            "CO-SIGN OR NAH? LET'S HEAR IT",
        )
    else:
        pool = (
            "WHO'S RIGHT HERE? COMMENT BELOW",
            "OVERREACTING OR VALID? COMMENT",
            "WHAT'S YOUR TAKE? DROP A COMMENT",
            "CO-SIGN OR NAH? LET'S HEAR IT",
        )
    digest = hashlib.sha256(f"{vid}|{clean_head}".encode("utf-8")).digest()
    return pool[int.from_bytes(digest[:4], "big") % len(pool)]


def _append_short_verdict_outro_card(
    media_path: Path,
    *,
    vid: str,
    headline: str,
    source_title: str,
    segment_text: str,
    storage: _CloudStorage,
    api_key: str = "",
    ffmpeg_bin: str = "ffmpeg",
) -> tuple[Path, str, float | None, bool]:
    """Append an ultra-tight 1.2s silent/subtle-swoosh visual end-card (ZERO Short TTS voiceover)."""
    import array as _arr
    import math as _math
    import wave
    from PIL import Image, ImageDraw, ImageFont

    if os.environ.get("SA_BOT_KLIPPINGSA_SHORT_VERDICT_OUTRO", "1") != "1" or not media_path.is_file():
        return media_path, _file_sha(media_path), None, False

    out_dir = storage.temp_dir / f"short_verdict_{vid}"
    out_dir.mkdir(parents=True, exist_ok=True)
    clean_head = _cross_check_short_headline_names(
        re.sub(r"#shorts\b", "", re.sub(r"\s+", " ", str(headline or source_title or "Mzansi Debate")), flags=re.I).strip(),
        source_title=source_title,
        transcript_text=segment_text,
    )
    sensitive = _is_sensitive_short_topic(f"{clean_head} {source_title} {segment_text}")
    topic_short = _trim_phrase_cap(clean_head, 56) or "this clip"
    if sensitive:
        verdict_line = f"{topic_short} — a sensitive situation. Share your thoughts respectfully."
        tag_s = "KLIPPING SA  •  STORY CONTEXT"
        cta_s = "SENSITIVE STORY • SHARE THOUGHTS RESPECTFULLY"
    else:
        verdict_line = f"{topic_short} — what's your take? Drop your thoughts below."
        tag_s = "KLIPPING SA  •  YOUR VERDICT"
        cta_s = _pick_non_sensitive_short_cta(vid, clean_head)
    txt_sha = hashlib.sha256(f"{verdict_line}|{cta_s}".encode("utf-8")).hexdigest()[:10]
    card_dur = 1.20
    wav_path = out_dir / f"swoosh_{txt_sha}.wav"
    w_rate = 48000
    w_n = int(w_rate * card_dur)
    swoosh_n = int(w_rate * 0.25)
    w_samples = _arr.array("h")
    for wi in range(w_n):
        if wi < swoosh_n:
            wt = wi / float(w_rate)
            env = _math.sin(_math.pi * (wi / float(max(1, swoosh_n - 1)))) ** 1.5
            freq = 135.0 + 520.0 * (wi / float(max(1, swoosh_n - 1)))
            # Subtle low-gain (-18 dB) transition swoosh with zero voiceover
            val = 0.08 * env * _math.sin(2.0 * _math.pi * freq * wt)
            iv = int(max(-32767, min(32767, val * 32767.0)))
        else:
            iv = 0
        w_samples.append(iv)
        w_samples.append(iv)
    with wave.open(str(wav_path), "wb") as wf_w:
        wf_w.setparams((2, 2, w_rate, 0, "NONE", "not compressed"))
        wf_w.writeframes(w_samples.tobytes())

    width, height, fps_val = 1080, 1920, 30
    try:
        from style_fingerprint import probe_media
        pr = probe_media(media_path)
        if isinstance(pr, dict) and pr.get("width") and pr.get("height"):
            width, height = int(pr["width"]), int(pr["height"])
    except Exception:
        pass

    card_png = out_dir / f"verdict_card_{txt_sha}.png"
    canvas = Image.new("RGB", (width, height), "#090D18")
    draw = ImageDraw.Draw(canvas)
    for gy in range(0, height, 6):
        shade = int(9 + 12 * (gy / max(1, height)))
        draw.rectangle([0, gy, width, min(height, gy + 6)], fill=(shade, shade + 4, shade + 15))
    draw.rectangle([0, 0, width, max(10, int(height * 0.008))], fill="#FFD047")

    def _fnt(sz: int, bold: bool = True):
        for cand in (
            "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ):
            if Path(cand).is_file():
                return ImageFont.truetype(cand, sz)
        return ImageFont.load_default(size=sz)

    pad_x = max(56, int(width * 0.08))
    pill_y = int(height * 0.14)
    pill_h = max(62, int(height * 0.044))
    draw.rounded_rectangle([pad_x, pill_y, width - pad_x, pill_y + pill_h], radius=16, fill="#FFD047")
    f_tag = _fnt(max(26, int(width * 0.032)), True)
    tw_tag = draw.textlength(tag_s, font=f_tag)
    draw.text(((width - tw_tag) * 0.5, pill_y + pill_h * 0.22), tag_s, font=f_tag, fill="#090D18")

    box_top = pill_y + pill_h + max(44, int(height * 0.035))
    box_bot = int(height * 0.72)
    draw.rounded_rectangle([pad_x, box_top, width - pad_x, box_bot], radius=28, fill="#111829", outline="#FFD047", width=4)

    def _draw_wrapped(text_in: str, x0: int, y0: int, max_w: int, f_obj, fill_c: str, line_gap: int) -> int:
        cur = ""
        cy = y0
        for tok in str(text_in or "").split():
            trial = f"{cur} {tok}".strip()
            if cur and draw.textlength(trial, font=f_obj) > max_w:
                draw.text((x0, cy), cur, font=f_obj, fill=fill_c)
                cy += line_gap
                cur = tok
            else:
                cur = trial
        if cur:
            draw.text((x0, cy), cur, font=f_obj, fill=fill_c)
            cy += line_gap
        return cy

    inner_x = pad_x + 40
    inner_w = (width - pad_x * 2) - 80
    f_head = _fnt(max(30, int(width * 0.040)), True)
    next_y = _draw_wrapped(clean_head.upper(), inner_x, box_top + 48, inner_w, f_head, "#FFD047", max(42, int(width * 0.052)))
    draw.rectangle([inner_x, next_y + 12, width - pad_x - 40, next_y + 15], fill="#2C3854")
    f_body = _fnt(max(34, int(width * 0.046)), False)
    _draw_wrapped(verdict_line, inner_x, next_y + 42, inner_w, f_body, "#F5F7FC", max(48, int(width * 0.060)))

    cta_y = int(height * 0.77)
    cta_h = max(66, int(height * 0.048))
    draw.rounded_rectangle([pad_x, cta_y, width - pad_x, cta_y + cta_h], radius=18, fill="#19233A", outline="#47D0FF", width=3)
    cta_sz = max(24, int(width * 0.030))
    f_cta = _fnt(cta_sz, True)
    max_cta_w = (width - pad_x * 2) - 40
    while cta_sz > 16 and draw.textlength(cta_s, font=f_cta) > max_cta_w:
        cta_sz -= 2
        f_cta = _fnt(cta_sz, True)
    tw_cta = draw.textlength(cta_s, font=f_cta)
    draw.text(((width - tw_cta) * 0.5, cta_y + (cta_h - cta_sz) * 0.42), cta_s, font=f_cta, fill="#FFFFFF")
    canvas.save(card_png, "PNG")

    card_mp4 = out_dir / f"verdict_seg_{txt_sha}.mp4"
    final_mp4 = media_path.with_name(f"{media_path.stem}_verdict.mp4")
    ffconcat_p = out_dir / f"concat_{txt_sha}.txt"
    try:
        p_seg = subprocess.run(
            [
                ffmpeg_bin, "-nostdin", "-y", "-v", "error", "-threads", "1",
                "-loop", "1", "-framerate", str(fps_val), "-t", f"{card_dur:.3f}", "-i", str(card_png),
                "-i", str(wav_path),
                "-vf", f"scale={width}:{height}:flags=lanczos,fade=t=in:st=0:d=0.14,format=yuv420p,setsar=1",
                "-af", f"aresample=48000,apad,atrim=duration={card_dur:.3f},asetpts=PTS-STARTPTS",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", str(fps_val), "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000",
                "-shortest", str(card_mp4),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if p_seg.returncode != 0 or not card_mp4.is_file():
            return media_path, _file_sha(media_path), None, False

        body_dur_s = 0.0
        try:
            from style_fingerprint import probe_media as _probe_m
            pr_b = _probe_m(media_path)
            if isinstance(pr_b, dict):
                body_dur_s = float(pr_b.get("duration_s") or 0.0)
        except Exception:
            body_dur_s = 0.0

        p_cat = None
        if body_dur_s >= 2.0:
            xf_off = round(body_dur_s + 0.17, 3)
            fade_st = max(0.0, body_dur_s - 0.22)
            p_cat = subprocess.run(
                [
                    ffmpeg_bin, "-nostdin", "-y", "-v", "error", "-threads", "1",
                    "-i", str(media_path),
                    "-i", str(card_mp4),
                    "-filter_complex",
                    (
                        f"[0:v]setpts=PTS-STARTPTS,fps={fps_val},format=yuv420p,setsar=1,tpad=stop_mode=clone:stop_duration=0.35[bv];"
                        f"[1:v]setpts=PTS-STARTPTS,fps={fps_val},format=yuv420p,setsar=1[cv];"
                        f"[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,afade=t=out:st={fade_st:.3f}:d=0.20,apad=pad_dur=0.35[ba];"
                        f"[bv][cv]xfade=transition=fade:duration=0.18:offset={xf_off:.3f},format=yuv420p[vfin];"
                        f"[ba][1:a]acrossfade=d=0.18:c1=tri:c2=tri[afin]"
                    ),
                    "-map", "[vfin]", "-map", "[afin]",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000",
                    str(final_mp4),
                ],
                capture_output=True,
                text=True,
                timeout=90,
            )

        if p_cat is None or p_cat.returncode != 0 or not final_mp4.is_file():
            ffconcat_p.write_text(
                f"ffconcat version 1.0\nfile '{media_path.resolve().as_posix()}'\nfile '{card_mp4.resolve().as_posix()}'\n",
                encoding="utf-8",
            )
            p_cat = subprocess.run(
                [
                    ffmpeg_bin, "-nostdin", "-y", "-v", "error", "-threads", "1",
                    "-f", "concat", "-safe", "0", "-i", str(ffconcat_p),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000",
                    str(final_mp4),
                ],
                capture_output=True,
                text=True,
                timeout=90,
            )
        if p_cat.returncode == 0 and final_mp4.is_file() and final_mp4.stat().st_size > media_path.stat().st_size * 0.5:
            tot_d = 0.0
            try:
                from style_fingerprint import probe_media
                pr_fin = probe_media(final_mp4)
                if isinstance(pr_fin, dict):
                    tot_d = float(pr_fin.get("duration_s") or 0.0)
            except Exception:
                tot_d = 0.0
            print(f"[cloud] short_verdict_outro vid={vid} card_dur={card_dur:.2f}s verdict={verdict_line!r}", flush=True)
            return final_mp4, _file_sha(final_mp4), (tot_d or None), True
    except Exception:
        pass
    return media_path, _file_sha(media_path), None, False


def _build_short_debate_cta(title: str, publisher: str) -> str:
    clean_t = re.sub(r"#shorts\b", "", re.sub(r"\s+", " ", str(title or "")), flags=re.I).strip()
    lead = clean_t.split("|", 1)[0].strip() if clean_t else (publisher or "this moment")
    lead = _trim_phrase_cap(lead, 48).rstrip(" ?!.,;:-—–")
    lead_parts = lead.split()
    while len(lead_parts) > 2 and lead_parts[-1].casefold() in _DANGLING_TRIM_WORDS:
        lead_parts.pop()
    lead = " ".join(lead_parts) or (publisher or "this moment")
    if _is_sensitive_short_topic(f"{clean_t} {lead}"):
        question = f"What are your thoughts on {lead}? Share respectfully in the comments."
    else:
        question = f"Who's right in {lead}? Drop your verdict in the comments!"
    return (
        f"{question}\n"
        "Subscribe to @klippingsa for daily South African pop-culture & creator breakdowns."
    )


def _validate_short_transformative_edl(
    proj: dict[str, Any],
    *,
    title: str = "",
    source_title: str = "",
    max_music_tag_s: float = 4.0,
) -> tuple[bool, str | None]:
    """Ensure Shorts have genuine visual inserts, unique framing, and zero music/minor/ad-suitability violations."""
    if not isinstance(proj, dict):
        return False, "SHORT_MISSING_PROJECT"
    inserts = [ins for ins in (proj.get("viral_inserts") or []) if isinstance(ins, dict)]
    has_debate_or_outro = bool(
        proj.get("short_debate_prompt")
        or proj.get("short_mid_callout")
        or os.environ.get("SA_BOT_KLIPPINGSA_SHORT_VERDICT_OUTRO", "1") == "1"
    )
    has_framing = bool(proj.get("short_editorial_thesis") and has_debate_or_outro)
    if not inserts:
        return False, "SHORT_NO_TRANSFORMATIVE_VISUAL_EDIT"
    if not has_framing:
        return False, "SHORT_MISSING_EDITORIAL_FRAMING"

    segs = [s for s in (proj.get("segments") or []) if isinstance(s, dict)]
    text_parts = [str(title or ""), str(source_title or ""), str(proj.get("clip_headline") or "")]
    music_tag_dur = 0.0
    for seg in segs:
        seg_txt = " ".join(
            str(seg.get(k) or "")
            for k in ("text", "evidence_quote", "narration_text")
        )
        text_parts.append(seg_txt)
        words = seg.get("cut_words") or []
        if isinstance(words, list) and words:
            for w in words:
                if not isinstance(w, dict):
                    continue
                wtok = str(w.get("text") or w.get("word") or "")
                if _SHORT_MUSIC_CUE_RE.search(wtok):
                    try:
                        music_tag_dur += max(0.3, float(w.get("end", 0.0)) - float(w.get("start", 0.0)))
                    except (TypeError, ValueError):
                        music_tag_dur += 1.0
        elif _SHORT_MUSIC_CUE_RE.search(seg_txt):
            try:
                seg_dur = max(0.0, float(seg.get("source_end", 0.0)) - float(seg.get("source_start", 0.0)))
            except (TypeError, ValueError):
                seg_dur = 0.0
            music_tag_dur += seg_dur or 5.0

    combined_blob = " ".join(p for p in text_parts if p).strip()
    if is_ypp_unsafe_topic(combined_blob):
        return False, "SHORT_YPP_AD_SUITABILITY_RISK"
    if (
        proj.get("has_copyrighted_music") is True
        or _SHORT_COMMERCIAL_MUSIC_RE.search(f"{title} {source_title}")
        or music_tag_dur > max_music_tag_s
    ):
        return False, "SHORT_COMMERCIAL_MUSIC_RISK"
    return True, None


def _extract_yt_vid_and_offset(
    mp4_path: Path,
    *,
    vid: str = "",
    time_offset_s: float = 0.0,
) -> tuple[str, float]:
    """Resolve an 11-char YouTube ID and slice offset from explicit args, parent meta.json, or path names."""
    cand_vid = str(vid or "").strip()
    eff_offset = float(time_offset_s or 0.0)
    meta_path = mp4_path.parent / "meta.json"
    if meta_path.is_file():
        try:
            meta_obj = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(meta_obj, dict):
                if not re.fullmatch(r"[A-Za-z0-9_-]{11}", cand_vid):
                    for mk in ("source_id", "vid", "id", "video_id"):
                        mval = str(meta_obj.get(mk) or "").strip()
                        if re.fullmatch(r"[A-Za-z0-9_-]{11}", mval):
                            cand_vid = mval
                            break
                if eff_offset == 0.0:
                    eff_offset = float(meta_obj.get("source_time_offset") or meta_obj.get("start_s") or 0.0)
        except Exception:
            pass
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", cand_vid):
        for raw_name in (mp4_path.stem, mp4_path.parent.name):
            m_id = re.match(r"^(?:cloud_)?([A-Za-z0-9_-]{11})(?:$|[_.\-])", str(raw_name or "").strip())
            if m_id:
                cand_vid = m_id.group(1)
                break
    return (cand_vid if re.fullmatch(r"[A-Za-z0-9_-]{11}", cand_vid) else ""), max(0.0, eff_offset)


def _load_prestaged_transcript(
    cand_paths: list[Path],
    media_sha: str,
) -> dict[str, Any] | None:
    """Load and validate a pre-staged transcript.json / polished.json before running live json3 or Whisper."""
    seen: set[Path] = set()
    for p in cand_paths:
        if not p or p in seen or not p.is_file():
            continue
        seen.add(p)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        segs = data.get("segments")
        if not isinstance(segs, list) or not segs:
            continue
        has_words = bool(data.get("words")) or any(isinstance(s, dict) and s.get("words") for s in segs)
        if not has_words:
            continue
        src_sha = str(data.get("source_sha256") or "").strip()
        if src_sha and media_sha and src_sha != media_sha and data.get("provider") != "youtube_json3":
            continue
        data["source_sha256"] = media_sha or src_sha
        return data
    return None


def _faster_whisper_transcribe(
    mp4_path: Path,
    media_sha: str,
    storage: _CloudStorage,
    *,
    vid: str = "",
    time_offset_s: float = 0.0,
    max_duration_s: float | None = None,
    queue_dir: Path | None = None,
) -> dict[str, Any]:
    from sources import klippingsa_groq_asr

    fail_path = storage.output(
        f"cache/asr/failures/{klippingsa_groq_asr.MODEL}/{klippingsa_groq_asr.POLICY}/{media_sha}.json"
    )
    if fail_path.is_file():
        try:
            fdata = json.loads(fail_path.read_text("utf-8"))
            detail_s = str(fdata.get("http_detail") or "").strip()
            detail_part = f" detail={detail_s!r}" if detail_s else ""
            print(
                f"[cloud] groq_fallback sha={media_sha[:12]} reason={fdata.get('failure_code')} http={fdata.get('http_status')}{detail_part}",
                flush=True,
            )
        except Exception:
            pass

    cand_vid, eff_offset = _extract_yt_vid_and_offset(mp4_path, vid=vid, time_offset_s=time_offset_s)
    prestaged_cands: list[Path] = [
        mp4_path.parent / "transcript.json",
        mp4_path.parent / f"{mp4_path.stem}.transcript.json",
    ]
    if cand_vid:
        prestaged_cands.extend([
            mp4_path.parent / f"{cand_vid}.transcript.json",
            mp4_path.parent / f"{cand_vid}.polished.json",
        ])
    for base_q in (
        queue_dir,
        (PERSIST_ROOT / "queue" / cand_vid) if cand_vid else None,
        (PERSIST_ROOT / "long_queue" / cand_vid) if cand_vid else None,
    ):
        if base_q is not None:
            prestaged_cands.extend([
                base_q / "transcript.json",
                *(
                    [base_q / f"{cand_vid}.transcript.json", base_q / f"{cand_vid}.polished.json"]
                    if cand_vid
                    else []
                ),
            ])
    prestaged = _load_prestaged_transcript(prestaged_cands, media_sha)
    if prestaged is not None:
        print(
            f"[cloud] prestaged_transcript_ok vid={cand_vid or mp4_path.stem} "
            f"words={len(prestaged.get('words') or [])} segs={len(prestaged.get('segments') or [])}",
            flush=True,
        )
        return prestaged

    if cand_vid:
        try:
            from tools.klippingsa_zero_budget_runner import fetch_youtube_json3_transcript

            cookies_txt = os.environ.get("KLIPPINGSA_YT_COOKIES_TXT", "").strip()
            j3_tr = fetch_youtube_json3_transcript(
                cand_vid,
                out_dir=storage.temp_dir / "json3_subs",
                source_sha256=media_sha,
                time_offset_s=eff_offset,
                max_duration_s=max_duration_s,
                cookies_txt=cookies_txt,
            )
            if isinstance(j3_tr, dict) and j3_tr.get("segments"):
                print(
                    f"[cloud] json3_asr_ok vid={cand_vid} words={len(j3_tr.get('words') or [])} "
                    f"segs={len(j3_tr.get('segments') or [])} offset={eff_offset:.1f}s",
                    flush=True,
                )
                return j3_tr
        except Exception as j3_exc:
            print(
                f"[cloud] json3_asr_fallback vid={cand_vid} err={type(j3_exc).__name__}: {str(j3_exc)[:120]}",
                flush=True,
            )

    from faster_whisper import WhisperModel

    audio_cache = storage.output(f"temp/audio/cache/{media_sha}.flac")
    src = audio_cache if audio_cache.is_file() else mp4_path
    initial_prompt = (
        "South African entertainment conversation: Cyan Boujee, MacG, Sol Phenduka, L-Tido, K.O, "
        "Nota Baloyi, Shabba, Dudu, TallAssMo, Bonita, Sonwabile, Zaba, iPlan, Moët, Spreading Humours, "
        "Podcast and Chill, Cape Town Roast, Sbusiso, Sfiso, Scorpio Siya, Skorpioen, Don Design, Somizi, AKA, "
        "Read The Room, New Gen Podcast, Ghost Hlubi, Seemah, Lasizwe, Patrice Motsepe, NSFAS, "
        "Naqueeda, King Oumar, Thato, chillers, MaWhoo, Minnie Dlamini, Quinton Jones, Bazozwa, Black Coffee, "
        "UpClose ZA, Open Chats Podcast, moer, broer, yokuthi, Gudzumela, popayi, res mommy, umkhaba, angithi, gava, grootman, segue."
    )

    def _run_whisper(cand_model: str) -> tuple[list[dict[str, Any]], int, str]:
        w_dev, w_ctype, w_threads = _detect_whisper_runtime()
        if cand_model in _WHISPER_CACHE:
            model = _WHISPER_CACHE[cand_model]
        else:
            print(f"[cloud] whisper_init model={cand_model} device={w_dev} compute_type={w_ctype}", flush=True)
            if w_dev == "cuda":
                model = WhisperModel(cand_model, device="cuda", compute_type=w_ctype)
            else:
                model = WhisperModel(cand_model, device="cpu", compute_type=w_ctype, cpu_threads=w_threads)
            _WHISPER_CACHE[cand_model] = model
        segments_iter, info = model.transcribe(
            str(src),
            word_timestamps=True,
            beam_size=2,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 450},
            condition_on_previous_text=False,
            initial_prompt=initial_prompt,
        )
        segs_out: list[dict[str, Any]] = []
        word_cnt = 0
        last_end = 0.0
        for seg in segments_iter:
            s0 = max(last_end, float(seg.start))
            e0 = max(s0 + 0.02, float(seg.end))
            words: list[dict[str, Any]] = []
            for w in (seg.words or []):
                tok = str(getattr(w, "word", "") or "")
                if not tok.strip() or not re.search(r"[A-Za-z0-9]", tok):
                    continue
                ws = max(last_end, float(w.start))
                we = max(ws + 0.01, float(w.end))
                words.append({
                    "word": tok,
                    "text": tok,
                    "start": round(ws, 3),
                    "end": round(we, 3),
                    "probability": round(float(getattr(w, "probability", 1.0) or 1.0), 4),
                })
                last_end = we
            if words:
                e0 = max(e0, words[-1]["end"])
                segs_out.append({
                    "start": round(s0, 3),
                    "end": round(e0, 3),
                    "text": str(seg.text or "").strip(),
                    "words": words,
                })
                word_cnt += len(words)
            last_end = max(last_end, e0)
        return segs_out, word_cnt, str(getattr(info, "language", "en") or "en")

    prefer_fast_base = os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1"
    chosen_model_name = "base.en" if prefer_fast_base else "small.en"
    segments: list[dict[str, Any]] = []
    total_words = 0
    detected_lang = "en"
    try:
        segments, total_words, detected_lang = _run_whisper(chosen_model_name)
        if not prefer_fast_base and (total_words < 150 or len(segments) < 30):
            print(
                f"[cloud] whisper_low_coverage_fallback from=small.en to=base.en "
                f"segments={len(segments)} words={total_words}",
                flush=True,
            )
            chosen_model_name = "base.en"
            segments, total_words, detected_lang = _run_whisper("base.en")
    except Exception as m_exc:
        print(f"[cloud] whisper_load_skip model={chosen_model_name} err={type(m_exc).__name__}", flush=True)
        chosen_model_name = "base.en"
        segments, total_words, detected_lang = _run_whisper("base.en")

    class _LangInfo:
        def __init__(self, lang: str) -> None:
            self.language = lang

    info = _LangInfo(detected_lang)
    print(
        f"[cloud] faster_whisper_done model={chosen_model_name} sha={media_sha[:12]} "
        f"segments={len(segments)} words={total_words}",
        flush=True,
    )
    return {
        "source_sha256": media_sha,
        "provider": "faster_whisper",
        "model": chosen_model_name,
        "language": getattr(info, "language", None) or "en",
        "segments": segments,
    }


def _prepare_source_evidence(
    vid: str,
    *,
    search_anchor: str,
    publisher_hint: str,
    storage: _CloudStorage,
    persist: Path,
    allowed_channel_ids: set[str] | None = None,
    intl_restricted_channel_ids: set[str] | None = None,
    allow_unlisted_seed: bool = False,
    allow_discovered_sa: bool = False,
) -> tuple[Path | None, str | None]:
    from klippingsa_drama_research import require_hd_video
    from sources import klippingsa_asr_polish, klippingsa_groq_asr

    ev_dir = storage.output(f"research/creator_evidence/cloud_{vid}")
    ev_dir.mkdir(parents=True, exist_ok=True)
    url = f"https://www.youtube.com/watch?v={vid}"
    mp4_path = ev_dir / f"{vid}.mp4"
    q_dir = persist / "queue" / vid
    q_mp4 = q_dir / f"{vid}.mp4"
    q_meta_path = q_dir / "meta.json"
    q_polished = q_dir / f"{vid}.polished.json"

    if q_mp4.is_file() and q_meta_path.is_file():
        meta = json.loads(q_meta_path.read_text("utf-8"))
        q_cid = str(meta.get("channel_id") or meta.get("publisher_id") or "").strip()
        q_pub = str(meta.get("publisher") or meta.get("channel") or "").strip()
        q_ttl = str(meta.get("public_title") or meta.get("title") or "").strip()
        if is_corporate_copyright_source(q_pub, q_ttl, q_cid):
            return None, f"blocked_copyright_network:{q_cid}:{q_pub}"
        if is_clipper_hub_source(q_pub, q_ttl, q_cid):
            return None, f"blocked_clipper_hub:{q_cid}:{q_pub}"
        if is_ypp_unsafe_topic(q_ttl):
            return None, f"blocked_ypp_unsafe_topic:{q_ttl[:80]}"
        if not mp4_path.is_file():
            shutil.copy2(q_mp4, mp4_path)
    else:
        cookies_txt = os.environ.get("KLIPPINGSA_YT_COOKIES_TXT", "").strip()
        if not cookies_txt:
            return None, "NEEDS_STAGED_QUEUE_OR_YT_COOKIES"
        cookie_file = storage.temp_dir / f"yt_cookies_{os.getpid()}.txt"
        cookie_file.write_text(cookies_txt + "\n", encoding="utf-8")
        try:
            os.chmod(cookie_file, 0o600)
            common = [
                "yt-dlp",
                "--ignore-config",
                "--no-cache-dir",
                "--no-playlist",
                "--force-ipv4",
                "--socket-timeout",
                "15",
                "--retries",
                "3",
                "--js-runtimes",
                "node",
                "--remote-components",
                "ejs:github",
                "--cookies",
                str(cookie_file),
            ]
            meta_proc = subprocess.run(
                [*common, "--skip-download", "--dump-single-json", url],
                capture_output=True,
                text=True,
                timeout=40,
            )
            if meta_proc.returncode != 0 or not meta_proc.stdout.strip():
                err = (meta_proc.stderr or meta_proc.stdout or f"rc={meta_proc.returncode}").strip()[-220:]
                return None, f"meta_failed:{err}"
            meta = json.loads(meta_proc.stdout)
            meta_cid = str(meta.get("channel_id") or "").strip()
            meta_pub = str(meta.get("channel") or meta.get("uploader") or "").strip()
            meta_ttl = str(meta.get("title") or "").strip()
            if meta_cid in BLOCKED_CHANNEL_IDS or meta_pub.casefold() in BLOCKED_PUBLISHERS or is_corporate_copyright_source(meta_pub, meta_ttl, meta_cid):
                ch_label = meta_pub or "unknown"
                return None, f"blocked_foreign_channel:{meta_cid}:{ch_label}"
            if is_clipper_hub_source(meta_pub, meta_ttl, meta_cid):
                ch_label = meta_pub or "unknown"
                return None, f"blocked_clipper_hub:{meta_cid}:{ch_label}"
            if not allow_unlisted_seed and is_ypp_unsafe_topic(meta_ttl):
                return None, f"blocked_ypp_unsafe_topic:{meta_ttl[:80]}"
            allow_sa = bool(allow_unlisted_seed or allow_discovered_sa)
            if allowed_channel_ids and not allow_sa and meta_cid not in allowed_channel_ids:
                ch_label = meta_pub or "unknown"
                return None, f"off_niche_channel:{meta_cid}:{ch_label}"
            req_sa_intl = bool(intl_restricted_channel_ids and meta_cid in intl_restricted_channel_ids)
            if not allow_unlisted_seed and (
                _is_off_niche_title(str(meta.get("title") or ""), require_sa_for_international=req_sa_intl)
                or _NON_CLIP_TRENDING_RE.search(str(meta.get("title") or ""))
            ):
                return None, f"off_niche_title:{meta.get('title')}"
            dur = float(meta.get("duration") or 0)
            if not (25.0 <= dur <= 210.0):
                return None, f"duration_out_of_range:{dur}"
            if not mp4_path.is_file():
                dl_proc = subprocess.run(
                    [
                        *common,
                        "-f",
                        "bv*[height<=1920]+ba/b[ext=mp4]/b",
                        "--merge-output-format",
                        "mp4",
                        "-o",
                        str(mp4_path),
                        url,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=150,
                )
                if dl_proc.returncode != 0 or not mp4_path.is_file():
                    err = (dl_proc.stderr or dl_proc.stdout or f"rc={dl_proc.returncode}").strip()[-220:]
                    return None, f"download_failed:{err}"
        finally:
            try:
                cookie_file.unlink(missing_ok=True)
            except OSError:
                pass

    try:
        require_hd_video(mp4_path)
    except Exception as exc:
        return None, f"hd_check_failed:{exc}"

    media_sha = _file_sha(mp4_path)
    polished_path = ev_dir / f"{media_sha[:16]}.polished.json"
    if not polished_path.is_file():
        q_pre = _load_prestaged_transcript(
            [
                q_dir / "transcript.json",
                q_dir / f"{vid}.transcript.json",
                q_polished,
            ],
            media_sha,
        )
        if q_pre is not None:
            polished_path.write_text(json.dumps(q_pre, ensure_ascii=False), encoding="utf-8")
            print(f"[cloud] short_prestaged_transcript_ok vid={vid} segs={len(q_pre.get('segments') or [])}", flush=True)
    if not polished_path.is_file():
        transcript = klippingsa_groq_asr.transcribe_with_fallback(
            mp4_path,
            storage,
            local_fallback=lambda: _faster_whisper_transcribe(
                mp4_path, media_sha, storage, vid=vid, queue_dir=q_dir,
            ),
        )
        if isinstance(transcript, dict) and not transcript.get("source_sha256"):
            transcript["source_sha256"] = media_sha
        polished_path.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")

    tr_sha = _file_sha(polished_path)
    upload_date = str(meta.get("upload_date") or dt.date.today().strftime("%Y%m%d"))
    pub_iso = f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:8]}" if len(upload_date) == 8 and upload_date.isdigit() else dt.date.today().isoformat()
    pub_at = str(meta.get("published_at") or f"{pub_iso}T00:00:00+00:00")
    if isinstance(meta.get("timestamp"), (int, float)):
        pub_at = dt.datetime.fromtimestamp(float(meta["timestamp"]), dt.timezone.utc).isoformat()

    raw_publisher = str(meta.get("publisher") or meta.get("channel") or meta.get("uploader") or publisher_hint or "MacG")
    raw_public_title = str(meta.get("public_title") or meta.get("title") or search_anchor)
    publisher = _resolve_short_display_publisher(raw_publisher, f"{raw_public_title} {search_anchor}")
    source_entry = {
        "source_id": vid,
        "url": url,
        "publisher": publisher,
        "publisher_id": meta.get("channel_id") or meta.get("publisher_id"),
        "public_title": raw_public_title,
        "published": str(meta.get("published") or pub_iso),
        "published_at": pub_at,
        "source_time_offset": 0.0,
        "path": str(mp4_path),
        "media_sha256": media_sha,
        "transcript_path": str(polished_path),
        "transcript_sha256": tr_sha,
    }
    ev_path = ev_dir / "evidence.json"
    ev_path.write_text(json.dumps({"sources": [source_entry], "attributed_sources": []}, ensure_ascii=False, indent=2), encoding="utf-8")
    return ev_path, None


def _upload_and_publish_short(
    *,
    yt,
    media_path: Path,
    headline: str,
    source_url: str,
    publisher: str,
    media_sha: str,
    source_start: float,
    source_end: float,
    persist: Path,
    source_title: str = "",
) -> dict[str, Any]:
    from googleapiclient.http import MediaFileUpload
    from klippingsa_published_history import PublishedHistory

    title = _enrich_short_title(headline, publisher=publisher, source_title=source_title)
    short_cta = _build_short_debate_cta(title, publisher)
    description = (
        f"{short_cta}\n\n"
        f"Clip Source & Commentary Subject: {publisher}\n"
        f"{source_url}\n\n"
        "#Shorts #KlippingSA #MzansiDrama #SouthAfrica #Mzansi"
    )
    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": ["Shorts", "KlippingSA", "SouthAfrica", "Mzansi", "SACelebs", "SAStreamers", publisher],
            "categoryId": "24",
        },
        "status": {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(media_path), chunksize=-1, resumable=True, mimetype="video/mp4")
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    video_id = resp["id"]

    status_obj = {}
    for _ in range(36):
        rows = yt.videos().list(part="snippet,status", id=video_id).execute().get("items") or []
        if len(rows) != 1 or rows[0].get("snippet", {}).get("channelId") != CHANNEL_ID:
            raise RuntimeError(f"Uploaded video destination mismatch: {video_id}")
        status_obj = rows[0]["status"]
        up_state = status_obj.get("uploadStatus")
        if up_state == "processed":
            break
        if up_state in {"failed", "rejected", "deleted"}:
            raise RuntimeError(f"YouTube processing failed: {up_state}")
        time.sleep(5)
    else:
        raise RuntimeError("Timed out waiting for YouTube video processing")

    clean_status = {
        k: v
        for k, v in status_obj.items()
        if k in {"license", "embeddable", "publicStatsViewable", "selfDeclaredMadeForKids", "containsSyntheticMedia"}
    }
    yt.videos().update(
        part="status",
        body={"id": video_id, "status": {**clean_status, "privacyStatus": "public"}},
    ).execute()

    verify_rows: list[dict[str, Any]] = []
    for _ in range(6):
        verify_rows = yt.videos().list(part="snippet,status", id=video_id).execute().get("items") or []
        if len(verify_rows) == 1 and verify_rows[0]["status"].get("privacyStatus") == "public":
            break
        time.sleep(3)
    if len(verify_rows) != 1 or verify_rows[0]["status"].get("privacyStatus") != "public":
        raise RuntimeError(f"Public promotion readback failed for {video_id}")

    public_at = dt.datetime.now(dt.timezone(dt.timedelta(hours=2))).isoformat()
    receipt = {
        "status": "VERIFIED_PUBLIC",
        "video_id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "shorts_url": f"https://www.youtube.com/shorts/{video_id}",
        "channel_id": CHANNEL_ID,
        "title": title,
        "media_sha256": media_sha,
        "source_url": source_url,
        "source_window": [source_start, source_end],
        "public_at": public_at,
    }
    persist_state = persist / "state"
    persist_state.mkdir(parents=True, exist_ok=True)
    history = PublishedHistory(persist_state / "published_history.sqlite3")
    history.record_public(receipt, source_id=source_url, start=source_start, end=source_end)
    return receipt


RECENT_HOLD_TTL_SECONDS = 72 * 3600


def _load_recent_holds(persist: Path, *, now_ts: float | None = None) -> dict[str, dict[str, Any]]:
    now = time.time() if now_ts is None else float(now_ts)
    holds_path = persist / "state/recent_holds.json"
    holds: dict[str, dict[str, Any]] = {}
    if holds_path.is_file():
        try:
            raw = json.loads(holds_path.read_text("utf-8"))
            if isinstance(raw, dict):
                for vid, row in raw.items():
                    if isinstance(row, dict) and (now - float(row.get("ts") or 0)) <= RECENT_HOLD_TTL_SECONDS:
                        holds[str(vid)] = row
        except Exception:
            pass
    else:
        latest_path = persist / "state/latest_run.json"
        if latest_path.is_file():
            try:
                latest = json.loads(latest_path.read_text("utf-8"))
                stamp_str = str(latest.get("timestamp_utc") or "").strip()
                base_ts = now
                if stamp_str:
                    base_ts = dt.datetime.strptime(stamp_str, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
                if (now - base_ts) <= RECENT_HOLD_TTL_SECONDS:
                    for att in latest.get("attempts") or []:
                        if isinstance(att, dict) and att.get("status") == "HOLD" and att.get("vid"):
                            holds[str(att["vid"])] = {
                                "ts": base_ts,
                                "reason": att.get("reason") or att.get("stage"),
                                "av_score": att.get("av_score"),
                            }
            except Exception:
                pass
    return holds


def _record_recent_hold(
    persist: Path,
    holds: dict[str, dict[str, Any]],
    *,
    vid: str,
    reason: Any,
    av_score: Any = None,
    now_ts: float | None = None,
) -> None:
    now = time.time() if now_ts is None else float(now_ts)
    holds[vid] = {
        "ts": now,
        "reason": str(reason or "HOLD"),
        "av_score": av_score,
    }
    holds_path = persist / "state/recent_holds.json"
    holds_path.parent.mkdir(parents=True, exist_ok=True)
    holds_path.write_text(json.dumps(holds, ensure_ascii=False, indent=2), encoding="utf-8")


def _is_yt_bot_check_error(reason: Any) -> bool:
    low = str(reason or "").casefold()
    return any(
        needle in low
        for needle in (
            "exporting-youtube-cookies",
            "sign in to confirm",
            "not a bot",
            "needs_yt_cookies",
            "needs_staged_queue_or_yt_cookies",
        )
    )


def _flush_run_report(
    *,
    persist: Path,
    stamp: str,
    dry_run: bool,
    published_receipt: dict[str, Any] | None,
    attempts: list[dict[str, Any]],
    creds=None,
    vol_token: Path | None = None,
    neural_summary: dict[str, Any] | None = None,
    final: bool = False,
) -> dict[str, Any]:
    bot_alert = (
        final
        and published_receipt is None
        and any(_is_yt_bot_check_error((a or {}).get("reason")) for a in (attempts or []))
    )
    run_report = {
        "timestamp_utc": stamp,
        "channel_id": CHANNEL_ID,
        "dry_run": dry_run,
        "published": published_receipt,
        "attempts": attempts,
        **({"alert_code": "YT_BOT_CHECK_OR_QUEUE_EMPTY"} if bot_alert else {}),
        **({"neural_director": neural_summary} if neural_summary else {}),
    }
    if bot_alert:
        print(
            "::error title=KlippingSA Shorts Queue Empty / YouTube Bot Check::"
            "All live candidates hit YouTube bot check and Kaggle queue had no publishable Short. "
            "Check local PC feeder (KlippingSA_External_Feeder).",
            flush=True,
        )
    report_dir = persist / "runs" / stamp
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "live_receipt.json").write_text(json.dumps(run_report, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_path = persist / "state/latest_run.json"
    latest_path.parent.mkdir(parents=True, exist_ok=True)
    latest_path.write_text(json.dumps(run_report, ensure_ascii=False, indent=2), encoding="utf-8")
    if creds and vol_token is not None and creds.to_json():
        vol_token.parent.mkdir(parents=True, exist_ok=True)
        vol_token.write_text(creds.to_json(), encoding="utf-8")
    return run_report


_SHORT_REPAIRABLE_WD_FLAGS = frozenset({
    "WATCHDOG_WRONG_ENTITY_OR_RECEIPT",
    "WATCHDOG_UI_TRUNCATION_OR_COLLISION",
    "WATCHDOG_DESYNCED_CAPTIONS_OR_MIDWORD_CUT",
    "WATCHDOG_BAD_ATTRIBUTION_OR_TONE",
})


def _is_short_watchdog_repairable(wd_res: dict[str, Any] | None) -> bool:
    """Return True iff Short watchdog failed only on repairable receipt/card/caption/attribution issues."""
    if not isinstance(wd_res, dict) or wd_res.get("passed"):
        return False
    codes = [str(c).strip() for c in (wd_res.get("failure_codes") or []) if str(c).strip()]
    if not codes or codes == ["WATCHDOG_AUDIT_UNAVAILABLE"]:
        return False
    if str(wd_res.get("repair_hint") or "").strip().lower() == "reject_clip":
        return False
    return (
        any(c in _SHORT_REPAIRABLE_WD_FLAGS for c in codes)
        and all(
            c in _SHORT_REPAIRABLE_WD_FLAGS or c.startswith("WATCHDOG_LOW_RECEIPTS_QUALITY_")
            for c in codes
        )
    )


def _strip_unverified_short_inserts(proj: dict[str, Any]) -> None:
    """Remove video receipts and unverified social/stock/person inserts on self-repair retry."""
    if not isinstance(proj, dict):
        return
    proj.pop("video_receipts", None)
    inserts = proj.get("viral_inserts")
    if isinstance(inserts, list):
        kept = [
            ins for ins in inserts
            if isinstance(ins, dict)
            and str(ins.get("card_kind") or "").strip().lower()
            not in {"person_receipt", "tweet_receipt", "tweet", "news_receipt", "stock_photo"}
            and "account verified" not in str(ins.get("title") or "").casefold()
        ]
        proj["viral_inserts"] = kept


def _run_short_watchdog_and_repair(
    *,
    vid: str,
    media_path: Path,
    media_sha: str,
    verdict_total_dur: float | None,
    has_verdict_outro: bool,
    proj: dict[str, Any],
    seg0: dict[str, Any],
    cand: dict[str, Any],
    src0: dict[str, Any],
    storage: _CloudStorage,
    state_dir: Path,
    sl_mem: dict[str, Any],
    nd_mod: Any,
    director: Any,
    audit_fn: Any,
    repair_render_fn: Any = None,
) -> tuple[Path, str, float | None, bool, dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], bool]:
    """Audit rendered Short via external watchdog, ingest self-learning, and run max-1 autonomous repair pass."""
    short_wd_title = _enrich_short_title(
        str(proj.get("clip_headline") or cand.get("search_anchor") or src0.get("public_title") or ""),
        publisher=str(src0.get("publisher") or ""),
        source_title=str(src0.get("public_title") or ""),
    )
    def _call_short_audit(t_path: Path, t_title: str, t_proj: dict[str, Any]) -> dict[str, Any]:
        wd_kw: dict[str, Any] = {
            "title": t_title,
            "publisher": str(src0.get("publisher") or ""),
            "source_title": str(src0.get("public_title") or ""),
            "temp_dir": storage.temp_dir,
        }
        try:
            import inspect as _ins_wd
            _sig_p = _ins_wd.signature(audit_fn).parameters
            _has_vk = any(p.kind == _ins_wd.Parameter.VAR_KEYWORD for p in _sig_p.values())
            if _has_vk or "short_framing" in _sig_p:
                wd_kw["short_framing"] = {
                    "short_editorial_thesis": str(t_proj.get("short_editorial_thesis") or ""),
                    "short_debate_prompt": str(t_proj.get("short_debate_prompt") or ""),
                    "short_mid_callout": str(t_proj.get("short_mid_callout") or ""),
                }
        except Exception:
            pass
        return audit_fn(t_path, **wd_kw)

    short_wd_res = _call_short_audit(media_path, short_wd_title, proj)
    print(
        f"[short-watchdog] vid={vid} passed={short_wd_res.get('passed')} "
        f"score={short_wd_res.get('watchability_score')} "
        f"receipts={short_wd_res.get('receipts_quality_score')} "
        f"codes={short_wd_res.get('failure_codes')} "
        f"repair_hint={short_wd_res.get('repair_hint')} "
        f"summary={str(short_wd_res.get('summary') or '')[:160]}",
        flush=True,
    )
    if hasattr(nd_mod, "ingest_watchdog_learning"):
        try:
            nd_mod.ingest_watchdog_learning(state_dir, short_wd_res, kind="short", vid=vid)
        except Exception as ing_exc:
            print(f"[short-watchdog] ingest_skip vid={vid} err={type(ing_exc).__name__}", flush=True)

    auto_repaired = False
    if _is_short_watchdog_repairable(short_wd_res) and repair_render_fn is not None:
        if hasattr(nd_mod, "load_self_learning_memory"):
            try:
                sl_mem = nd_mod.load_self_learning_memory(state_dir)
            except Exception:
                pass
        try:
            rep = repair_render_fn(sl_mem, short_wd_res)
            if isinstance(rep, dict) and rep.get("media_path") and Path(str(rep["media_path"])).is_file():
                auto_repaired = True
                media_path = Path(str(rep["media_path"]))
                media_sha = str(rep.get("media_sha") or _file_sha(media_path))
                verdict_total_dur = rep.get("verdict_total_dur", verdict_total_dur)
                has_verdict_outro = bool(rep.get("has_verdict_outro", has_verdict_outro))
                if isinstance(rep.get("proj"), dict):
                    proj = rep["proj"]
                if isinstance(rep.get("seg0"), dict):
                    seg0 = rep["seg0"]
                rep_title = _enrich_short_title(
                    str(proj.get("clip_headline") or cand.get("search_anchor") or src0.get("public_title") or ""),
                    publisher=str(src0.get("publisher") or ""),
                    source_title=str(src0.get("public_title") or ""),
                )
                short_wd_res = _call_short_audit(media_path, rep_title, proj)
                print(
                    f"[short-self-repair] vid={vid} passed={short_wd_res.get('passed')} "
                    f"score={short_wd_res.get('watchability_score')} "
                    f"codes={short_wd_res.get('failure_codes')}",
                    flush=True,
                )
                if hasattr(nd_mod, "ingest_watchdog_learning"):
                    try:
                        nd_mod.ingest_watchdog_learning(
                            state_dir, short_wd_res, kind="short", vid=vid, auto_repaired=True
                        )
                    except Exception:
                        pass
        except Exception as rep_exc:
            print(f"[short-self-repair] err vid={vid} {type(rep_exc).__name__}: {str(rep_exc)[:160]}", flush=True)

    if not short_wd_res.get("passed") and short_wd_res.get("failure_codes") != ["WATCHDOG_AUDIT_UNAVAILABLE"]:
        if director is not None and hasattr(director, "record_render_feedback"):
            try:
                director.record_render_feedback(
                    source_vid=vid,
                    av_score=short_wd_res.get("watchability_score"),
                    production_ready=False,
                )
            except Exception:
                pass

    return (
        media_path,
        media_sha,
        verdict_total_dur,
        has_verdict_outro,
        proj,
        seg0,
        short_wd_res,
        sl_mem,
        auto_repaired,
    )


def _attach_short_investigative_receipts(
    proj: dict[str, Any],
    *,
    vid: str,
    words: list[dict[str, Any]],
    headline: str,
    source_title: str,
    publisher: str,
    work_dir: Path,
    api_key: str = "",
    learned_rules: list[str] | None = None,
    skip_short_receipts: bool = False,
    disable_unverified_inserts: bool = False,
    plan_fn=None,
    discover_fn=None,
    cutout_fn=None,
) -> dict[str, int]:
    """Attach 1-2 investigative visual receipts (floating person cutout / X card / 2.2-3.0s flashback) to a Short."""
    if disable_unverified_inserts:
        proj["disable_unverified_inserts"] = True
        _strip_unverified_short_inserts(proj)
    if skip_short_receipts:
        proj.pop("video_receipts", None)
        return {"video_receipts": 0, "viral_inserts": 0}
    segs = proj.get("segments") or []
    if not segs or not isinstance(segs[0], dict) or not words:
        return {"video_receipts": 0, "viral_inserts": 0}
    s0 = float(segs[0].get("source_start", 0.0) or 0.0)
    e0 = float(segs[0].get("source_end", 0.0) or 0.0)
    dur_s = max(0.0, e0 - s0)
    if dur_s < 12.0:
        return {"video_receipts": 0, "viral_inserts": 0}
    if not api_key and plan_fn is None and discover_fn is None:
        return {"video_receipts": 0, "viral_inserts": 0}

    import klippingsa_receipts_engine as re_eng

    work_dir.mkdir(parents=True, exist_ok=True)
    planner = plan_fn or re_eng.plan_long_editorial_enhancements
    plan_kwargs: dict[str, Any] = {
        "source_start": s0,
        "duration": dur_s,
        "source_meta": {
            "title": source_title or headline,
            "topic_anchor": headline,
            "channel_title": publisher,
            "video_id": vid,
        },
        "api_key": api_key,
        "v3_mode": True,
        "strict_mention_gate": True,
        "max_receipts_override": 2,
        "max_cutouts_override": 2,
    }
    if learned_rules:
        plan_kwargs["learned_rules"] = list(learned_rules)
    try:
        ed = planner(words, **plan_kwargs) or {}
    except TypeError:
        plan_kwargs.pop("learned_rules", None)
        ed = planner(words, **plan_kwargs) or {}
    reqs = [
        {
            **r,
            "display_label": re_eng.expand_sa_celeb_aliases(str(r.get("display_label") or "")).upper() or r.get("display_label"),
            "search_query": re_eng.expand_sa_celeb_aliases(str(r.get("search_query") or "")),
            "alt_search_query": re_eng.expand_sa_celeb_aliases(str(r.get("alt_search_query") or "")),
            "show_context": r.get("show_context") or publisher,
        }
        for r in (ed.get("receipt_requests") or [])
        if isinstance(r, dict)
    ]
    p_reqs = [
        {
            **p,
            "person_name": re_eng.expand_sa_celeb_aliases(str(p.get("person_name") or p.get("name") or "")),
            "search_query": re_eng.expand_sa_celeb_aliases(str(p.get("search_query") or "")),
            "show_context": p.get("show_context") or publisher,
        }
        for p in (ed.get("person_requests") or [])
        if isinstance(p, dict)
    ]

    cards_out: list[dict[str, Any]] = []
    discoverer = discover_fn or (
        lambda r_list: re_eng.discover_and_verify_video_receipts(
            r_list,
            work_dir=work_dir,
            source_video_id=vid,
            api_key=api_key,
            max_verified=1,
            max_tweet_cards=1,
            min_confidence=0.88,
            enable_web_bridge=True,
            social_cards_out=cards_out,
        )
    )
    verified_recs = discoverer(reqs) if reqs else []
    cutout_builder = cutout_fn or (
        lambda p_list: re_eng.build_verified_person_cutouts(
            p_list,
            work_dir=work_dir,
            source_video_id=vid,
            api_key=api_key,
            max_cutouts=1,
            min_confidence=0.85,
            strict_identity=True,
            v3_card=True,
            fallback_photo_receipts=verified_recs,
        )
    )
    cutouts = cutout_builder(p_reqs) if (p_reqs or verified_recs) else []

    added_vr = 0
    if verified_recs and isinstance(verified_recs[0], dict) and verified_recs[0].get("clip_path"):
        vr0 = dict(verified_recs[0])
        trig = max(4.2, min(max(4.5, dur_s - 4.2), float(vr0.get("trigger_time_s", dur_s * 0.42) or dur_s * 0.42)))
        vr_dur = max(2.2, min(3.0, float(vr0.get("duration_s", 2.6) or 2.6), dur_s - trig - 1.5))
        if vr_dur >= 2.0:
            vr0["start"] = round(trig, 3)
            vr0["end"] = round(trig + vr_dur, 3)
            proj["video_receipts"] = [vr0]
            added_vr = 1

    added_ins = 0
    pre_ins = [x for x in (proj.get("viral_inserts") or []) if isinstance(x, dict)]
    if cutouts and isinstance(cutouts[0], dict) and cutouts[0].get("sticker_path") and Path(str(cutouts[0]["sticker_path"])).is_file():
        pc0 = cutouts[0]
        p_t = max(3.5, min(max(4.0, dur_s - 3.5), float(pc0.get("trigger_time_s", dur_s * 0.65) or dur_s * 0.65)))
        if not (proj.get("video_receipts") and abs(p_t - float(proj["video_receipts"][0]["start"])) < 3.6):
            sp = Path(str(pc0["sticker_path"]))
            pre_ins.append({
                "path": str(sp),
                "sha256": _file_sha(sp),
                "start": round(p_t, 3),
                "end": round(min(dur_s - 1.2, p_t + 2.6), 3),
                "x": 68,
                "y": 420,
                "slide_side": "left",
                "title": str(pc0.get("person_name") or "PUBLIC FIGURE")[:32],
                "card_kind": "person_receipt",
            })
            added_ins += 1
    elif cards_out and isinstance(cards_out[0], dict) and cards_out[0].get("card_path") and Path(str(cards_out[0]["card_path"])).is_file():
        tc0 = cards_out[0]
        t_t = max(3.8, min(max(4.2, dur_s - 4.0), float(tc0.get("trigger_time_s", dur_s * 0.68) or dur_s * 0.68)))
        if not (proj.get("video_receipts") and abs(t_t - float(proj["video_receipts"][0]["start"])) < 3.8):
            cp = Path(str(tc0["card_path"]))
            pre_ins.append({
                "path": str(cp),
                "sha256": _file_sha(cp),
                "start": round(t_t, 3),
                "end": round(min(dur_s - 1.2, t_t + 2.8), 3),
                "x": 110,
                "y": 410,
                "slide_side": "center",
                "title": str(tc0.get("author") or "SOCIAL POST")[:32],
                "card_kind": "tweet_receipt",
            })
            added_ins += 1
    if pre_ins:
        proj["viral_inserts"] = pre_ins
    return {"video_receipts": added_vr, "viral_inserts": added_ins}


def execute_cloud_cycle(*, seed_video_id: str | None = None, dry_run: bool = False) -> dict[str, Any]:
    storage = _patch_cloud_runtime()
    persist = PERSIST_ROOT
    state_dir = persist / "state"
    (state_dir / "latest_short_preview.jpg").unlink(missing_ok=True)
    import klippingsa_neural_director as nd
    import klippingsa_story_first as story_first
    from sources.klippingsa_trace_short import review_short

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    t0 = time.monotonic()
    print(f"[cloud] cycle_start stamp={stamp} work_root={storage.data_root} persist_root={persist}", flush=True)

    yt, creds, vol_token, ch_item = _youtube_client(persist)
    gem_key_boot = str(os.environ.get("KLIPPINGSA_PAID_GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
    clipped_dna = nd.study_clipped_sa_channel(yt, state_dir, api_key=gem_key_boot)
    yt_sync_res = nd.sync_youtube_performance_rewards(yt, CHANNEL_ID, state_dir, dna=clipped_dna)
    sl_mem: dict[str, Any] = (
        nd.load_self_learning_memory(state_dir)
        if hasattr(nd, "load_self_learning_memory")
        else {
            "schema": "KLIPPINGSA_SELF_LEARNING_MEMORY_V1",
            "entity_mismatches": {},
            "tts_pronunciations": {},
            "asr_corrections": {},
            "banned_callout_patterns": [],
            "editorial_rules": [],
            "audit_history": [],
        }
    )
    learned_rules: list[str] = list(
        sl_mem.get("editorial_rules")
        or (nd.get_learned_editorial_rules(state_dir) if hasattr(nd, "get_learned_editorial_rules") else [])
    )
    comment_sync_res: dict[str, Any] = (
        nd.sync_live_comment_critiques(yt, CHANNEL_ID, state_dir, api_key=gem_key_boot)
        if hasattr(nd, "sync_live_comment_critiques")
        else {"checked_videos": 0, "critique_comments": 0, "rules_added": 0}
    )
    if (
        isinstance(comment_sync_res, dict)
        and int(comment_sync_res.get("rules_added") or 0) > 0
        and hasattr(nd, "load_self_learning_memory")
    ):
        sl_mem = nd.load_self_learning_memory(state_dir)
        learned_rules = list(sl_mem.get("editorial_rules") or learned_rules)
    director = nd.KlippingSANeuralDirector(state_dir, dna=clipped_dna)
    neural_summary: dict[str, Any] = {
        "clipped_sa_dna_samples": int(clipped_dna.get("sample_count") or 0),
        "yt_rewards_synced": yt_sync_res,
        "director_episodes": director.editorial_mlp.episodes,
        "self_learning_schema": sl_mem.get("schema"),
        "learned_rules_count": len(learned_rules),
        "comment_critiques_synced": comment_sync_res,
    }
    ignore_cooldown = str(os.environ.get("KLIPPINGSA_IGNORE_COOLDOWN") or "").strip().lower() in {"1", "true", "yes"}
    if not dry_run and not seed_video_id and not ignore_cooldown:
        hours_since = _hours_since_last_public_upload(yt, ch_item)
        if hours_since is not None and hours_since < 3.0:
            print(f"[cloud] cooldown_skip hours_since_last_public={hours_since:.2f} (< 3.0h)", flush=True)
            return _flush_run_report(
                persist=persist,
                stamp=stamp,
                dry_run=dry_run,
                published_receipt={
                    "status": "SKIPPED_COOLDOWN",
                    "hours_since_last_public": round(hours_since, 2),
                },
                attempts=[],
                creds=creds,
                vol_token=vol_token,
            )
    seen_urls, seen_titles = _already_published_sources(yt, ch_item, persist)
    recent_holds = _load_recent_holds(persist)
    has_cookies = bool(os.environ.get("KLIPPINGSA_YT_COOKIES_TXT", "").strip())
    watchlist = _load_watchlist()
    allowed_channel_ids = {cfg["channel_id"] for cfg in watchlist.values()}
    intl_restricted_channel_ids = {
        cfg["channel_id"]
        for cfg in watchlist.values()
        if cfg.get("require_sa_for_international_titles")
    }
    queued = _discover_queued_candidates(
        persist,
        seen_urls=seen_urls,
        seen_titles=seen_titles,
        seed_video_id=seed_video_id,
    )
    need_seed_fresh = bool(seed_video_id and not any(c["vid"] == seed_video_id for c in queued))
    live = (
        _discover_fresh_candidates(
            yt,
            seen_urls=seen_urls,
            seen_titles=seen_titles,
            seed_video_id=seed_video_id,
            max_candidates=18,
        )
        if has_cookies or not queued or need_seed_fresh
        else []
    )
    primary, backup = (live, queued) if has_cookies else (queued, live)
    candidates: list[dict[str, Any]] = []
    picked_vids: set[str] = set()
    for c in (*primary, *backup):
        if c["vid"] not in picked_vids:
            picked_vids.add(c["vid"])
            candidates.append(c)

    if seed_video_id:
        seeded = [c for c in candidates if c["vid"] == seed_video_id]
        candidates = seeded[:1] if seeded else candidates[:4]
    elif recent_holds:
        candidates.sort(key=lambda c: 1 if c["vid"] in recent_holds else 0)

    mode_label = "live_first" if has_cookies else "queue_first"
    pool_summary = [
        f"{c['vid']}({c.get('publisher_hint')}:{(c.get('title') or c.get('search_anchor') or '')[:32]})"
        for c in candidates
    ]
    print(
        f"[cloud] mode={mode_label} live_candidates={len(live)} queue_backup={len(queued)} "
        f"recent_holds={len(recent_holds)} pool={pool_summary} elapsed={time.monotonic()-t0:.1f}s",
        flush=True,
    )

    attempts: list[dict[str, Any]] = []
    published_receipt: dict[str, Any] | None = None
    render_attempts = 0
    selection_attempts = 0
    acquire_attempts = 0

    for cand in candidates:
        if (
            render_attempts >= 5
            or selection_attempts >= 8
            or acquire_attempts >= 14
            or (time.monotonic() - t0) >= 1200.0
        ):
            break
        vid = cand["vid"]
        c_t0 = time.monotonic()
        print(f"[cloud] acquire_start vid={vid}", flush=True)
        try:
            acquire_attempts += 1
            ev_path, acq_reason = _prepare_source_evidence(
                vid,
                search_anchor=cand["search_anchor"],
                publisher_hint=cand["publisher_hint"],
                storage=storage,
                persist=persist,
                allowed_channel_ids=allowed_channel_ids,
                intl_restricted_channel_ids=intl_restricted_channel_ids,
                allow_unlisted_seed=bool(seed_video_id and vid == seed_video_id),
                allow_discovered_sa=bool(cand.get("allow_discovered_sa")),
            )
            print(f"[cloud] acquire_done vid={vid} ok={ev_path is not None} reason={acq_reason} elapsed={time.monotonic()-c_t0:.1f}s", flush=True)
            if ev_path is None:
                attempts.append({"vid": vid, "stage": "acquire", "status": "SKIP", "reason": acq_reason})
                _flush_run_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token)
                continue

            ev_data = json.loads(ev_path.read_text("utf-8"))
            src0 = ev_data["sources"][0]
            disp_pub = _resolve_short_display_publisher(
                str(src0.get("publisher") or cand["publisher_hint"] or ""),
                f"{src0.get('public_title', '')} {cand.get('search_anchor', '')}",
            )
            src0["publisher"] = disp_pub
            pub_date = str(src0.get("published") or dt.date.today().isoformat())
            trace = {
                "topic": cand["search_anchor"],
                "search_anchor": cand["search_anchor"],
                "short_context_label": f"Credit: {disp_pub} | {pub_date}",
                "attribution_note": (
                    f"Show={disp_pub}; SourceTitle={src0.get('public_title', '')}. "
                    "Distinguish who is ACTUALLY telling the story vs who is merely mentioned so non-speaking guests are never misidentified as the speaker."
                ),
                "queries": [{"match_terms": []}],
                "source_checks": [{"report_path": str(ev_path)}],
            }

            def _make_short_editor(
                cur_sl_mem: dict[str, Any],
                cur_rules: list[str],
                *,
                skip_short_receipts: bool = False,
                disable_unverified_inserts: bool = False,
            ):
                def _editor_fn(root, *, manifest, config):
                    if isinstance(manifest, dict):
                        from klippingsa_source_dialogue import (
                            enforce_window_word_alignment,
                            proofread_sa_transcript_words,
                            snap_short_sentence_window,
                        )

                        srcs = manifest.get("sources") or []
                        src_tr_rec = (srcs[0].get("transcript") or {}) if srcs and isinstance(srcs[0], dict) else {}
                        tr_path_raw = src_tr_rec.get("path")
                        tr_words_raw = None
                        tr_payload_raw = None
                        if tr_path_raw and Path(str(tr_path_raw)).is_file():
                            try:
                                tr_payload_raw = json.loads(Path(str(tr_path_raw)).read_text("utf-8"))
                                tr_words_raw = tr_payload_raw.get("words") if isinstance(tr_payload_raw, dict) else tr_payload_raw
                            except Exception:
                                tr_words_raw = None
                        extra_asr = cur_sl_mem.get("asr_corrections") if isinstance(cur_sl_mem, dict) else None
                        for p in manifest.get("projects") or []:
                            if isinstance(p, dict) and p.get("kind") == "short":
                                segs_p = p.get("segments") or []
                                slice_words: list[dict[str, Any]] = []
                                if segs_p and isinstance(segs_p[0], dict):
                                    seg0_p = segs_p[0]
                                    if seg0_p.get("evidence_attribution"):
                                        seg0_p["evidence_attribution"] = _resolve_short_display_publisher(
                                            str(seg0_p.get("evidence_attribution") or ""),
                                            f"{src0.get('public_title', '')} {cand.get('search_anchor', '')}",
                                        )
                                    s0 = float(seg0_p.get("source_start", 0.0) or 0.0)
                                    e0 = float(seg0_p.get("source_end", 0.0) or 0.0)
                                    if isinstance(tr_words_raw, list) and tr_words_raw and e0 > s0:
                                        ext_e0 = _extend_short_punchline_end(tr_words_raw, s0, e0, max_extend_s=2.5, max_clip_s=58.0)
                                        snapped_s, snapped_e, snap_info = snap_short_sentence_window(
                                            tr_words_raw, s0, ext_e0, max_duration=58.0
                                        )
                                        if snap_info.get("snapped") and (abs(snapped_s - s0) > 0.02 or abs(snapped_e - e0) > 0.02):
                                            can_commit_snap = True
                                            if p.get("reviewed_camera_plan") and srcs and isinstance(srcs[0], dict) and srcs[0].get("path"):
                                                try:
                                                    from sources.klippingsa_trace_framing import plan_short_camera
                                                    src_media_p = Path(str(srcs[0]["path"]))
                                                    if src_media_p.is_file():
                                                        anchors_new = [
                                                            float(w.get("end", 0.0))
                                                            for w in tr_words_raw
                                                            if isinstance(w, dict) and snapped_s <= float(w.get("start", -1.0)) <= float(w.get("end", -1.0)) <= snapped_e
                                                        ]
                                                        proof_new = storage.output(f"research/story_trace/shorts/{vid}.snapped.framing.json")
                                                        proof_new.parent.mkdir(parents=True, exist_ok=True)
                                                        new_framing = plan_short_camera(
                                                            src_media_p,
                                                            snapped_s,
                                                            snapped_e,
                                                            anchors_new,
                                                            str(srcs[0].get("sha256") or src0.get("media_sha256") or ""),
                                                            proof_new,
                                                            scene_aware=(os.environ.get("SA_BOT_KLIPPINGSA_SPEAKER_FRAMING") == "1"),
                                                        )
                                                        if isinstance(new_framing, dict):
                                                            p["reviewed_camera_plan"] = new_framing
                                                        else:
                                                            can_commit_snap = False
                                                except Exception:
                                                    can_commit_snap = False
                                            if can_commit_snap:
                                                s0, e0 = snapped_s, snapped_e
                                                seg0_p["source_start"] = s0
                                                seg0_p["source_end"] = e0
                                                seg0_p["sentence_start"] = s0
                                                seg0_p["sentence_end"] = e0
                                                seg0_p["duration"] = round(e0 - s0, 3)
                                                print(f"[cloud] short_sentence_snap vid={vid} s0={s0:.3f} e0={e0:.3f}", flush=True)

                                    if srcs and isinstance(srcs[0], dict) and srcs[0].get("path"):
                                        src_media_chk = Path(str(srcs[0]["path"]))
                                        if src_media_chk.is_file() and _detect_short_burned_in_captions(src_media_chk, s0, e0):
                                            p["suppress_body_captions"] = True
                                            print(f"[cloud] short_burned_in_captions_detected vid={vid} s0={s0:.2f} e0={e0:.2f} suppress_body_captions=True", flush=True)

                                    if isinstance(tr_words_raw, list) and e0 > s0:
                                        aligned_slice, align_fixes = enforce_window_word_alignment(tr_words_raw, s0, e0)
                                        slice_words = [dict(w) for w in aligned_slice]
                                        if p.get("clip_headline"):
                                            p["clip_headline"] = _cross_check_short_headline_names(
                                                str(p["clip_headline"]),
                                                source_title=str(src0.get("public_title") or ""),
                                                transcript_text=" ".join(str(w.get("word") or "") for w in slice_words),
                                            )
                                        fixes_s = proofread_sa_transcript_words(
                                            slice_words,
                                            title=str(p.get("clip_headline") or src0.get("public_title") or ""),
                                            topic=str(cand.get("search_anchor") or ""),
                                            api_key=gem_key_boot,
                                            extra_asr_corrections=extra_asr if isinstance(extra_asr, dict) else None,
                                        )
                                        prof_masked = _mask_short_profanity_words(slice_words)
                                        p["mask_profanity"] = True
                                        p["audio_dips_enabled"] = True
                                        if p.get("clip_headline"):
                                            p["clip_headline"] = _cross_check_short_headline_names(
                                                str(p["clip_headline"]),
                                                source_title=str(src0.get("public_title") or ""),
                                                transcript_text=" ".join(str(w.get("word") or "") for w in slice_words),
                                            )
                                        if (fixes_s > 0 or align_fixes > 0 or prof_masked > 0) and slice_words:
                                            outside_pre = [w for w in tr_words_raw if isinstance(w, dict) and float(w.get("end", 0.0) or 0.0) <= s0]
                                            outside_post = [w for w in tr_words_raw if isinstance(w, dict) and float(w.get("start", 0.0) or 0.0) >= e0]
                                            tr_words_raw = [*outside_pre, *slice_words, *outside_post]
                                            proof_tr_path = Path(str(tr_path_raw)).with_name(f"{vid}.slang_proof.json")
                                            if isinstance(tr_payload_raw, dict):
                                                rebuilt_segs = [
                                                    {
                                                        "start": float(tr_words_raw[0].get("start", 0.0)),
                                                        "end": float(tr_words_raw[-1].get("end", 0.0)),
                                                        "text": " ".join(str(x.get("word") or x.get("text") or "").strip() for x in tr_words_raw),
                                                        "words": list(tr_words_raw),
                                                    }
                                                ] if tr_words_raw else []
                                                out_tr_obj = {**tr_payload_raw, "words": tr_words_raw, "segments": rebuilt_segs}
                                            else:
                                                out_tr_obj = tr_words_raw
                                            proof_tr_path.write_text(json.dumps(out_tr_obj, ensure_ascii=False), encoding="utf-8")
                                            proof_sha = _file_sha(proof_tr_path)
                                            srcs[0]["transcript"]["path"] = str(proof_tr_path)
                                            srcs[0]["transcript"]["sha256"] = proof_sha
                                            if isinstance(manifest.get("source"), dict) and isinstance(manifest["source"].get("transcript"), dict):
                                                manifest["source"]["transcript"]["path"] = str(proof_tr_path)
                                                manifest["source"]["transcript"]["sha256"] = proof_sha
                                            seg0_p["text"] = " ".join(str(w.get("word") or "") for w in slice_words).strip()
                                            if len(slice_words) >= 4:
                                                seg0_p["evidence_quote"] = " ".join(str(w.get("word") or "") for w in slice_words[:5]).strip()
                                            print(f"[cloud] short_slang_proofread vid={vid} fixes={fixes_s} align={align_fixes}", flush=True)

                                if p.get("clip_headline"):
                                    p["clip_headline"] = _cross_check_short_headline_names(
                                        str(p["clip_headline"]),
                                        source_title=str(src0.get("public_title") or ""),
                                        transcript_text=" ".join(str(w.get("word") or "") for w in slice_words),
                                    )
                                framing = _build_short_editorial_framing(
                                    str(p.get("clip_headline") or cand["search_anchor"] or ""),
                                    publisher=str(src0.get("publisher") or cand["publisher_hint"] or ""),
                                    source_title=str(src0.get("public_title") or ""),
                                    segment_text=" ".join(str(w.get("word") or "") for w in slice_words),
                                )
                                p["short_editorial_thesis"] = framing["short_editorial_thesis"]
                                if os.environ.get("SA_BOT_KLIPPINGSA_SHORT_VERDICT_OUTRO", "1") == "1":
                                    p.pop("short_debate_prompt", None)
                                else:
                                    p["short_debate_prompt"] = framing["short_debate_prompt"]
                                if framing["short_mid_callout"]:
                                    p["short_mid_callout"] = framing["short_mid_callout"]
                                else:
                                    p.pop("short_mid_callout", None)
                                try:
                                    _attach_short_investigative_receipts(
                                        p,
                                        vid=vid,
                                        words=slice_words,
                                        headline=str(p.get("clip_headline") or cand["search_anchor"] or ""),
                                        source_title=str(src0.get("public_title") or ""),
                                        publisher=str(src0.get("publisher") or cand["publisher_hint"] or ""),
                                        work_dir=storage.output(f"research/short_receipts_{vid}"),
                                        api_key=gem_key_boot,
                                        learned_rules=cur_rules,
                                        skip_short_receipts=skip_short_receipts,
                                        disable_unverified_inserts=disable_unverified_inserts,
                                    )
                                except Exception as sr_exc:
                                    print(f"[cloud] short_receipts_skip vid={vid} err={type(sr_exc).__name__}: {str(sr_exc)[:180]}", flush=True)
                    return story_first.run(
                        root,
                        manifest=manifest,
                        config={
                            **config,
                            "output_root": "renders",
                            **({"disable_unverified_inserts": True} if disable_unverified_inserts else {}),
                            "render": {**(config.get("render") or {}), "encoder_threads": 4},
                        },
                    )
                return _editor_fn

            selection_attempts += 1
            print(f"[cloud] review_short_start vid={vid}", flush=True)
            res = review_short(APP_ROOT, trace, editor=_make_short_editor(sl_mem, learned_rules))
            rendered = res.get("rendered") or []
            if rendered:
                render_attempts += 1
            qr = res.get("quality_review") or {}
            qr_media0 = (qr.get("media") or [{}])[0] if isinstance(qr.get("media"), list) and qr.get("media") else {}
            mm = qr_media0.get("multimodal_review") or {}
            av_score = mm.get("total")
            qr_findings = qr.get("findings") or []
            av_findings = [
                {
                    k: f[k]
                    for k in ("code", "severity", "start", "end", "message", "kind")
                    if k in f and f[k] is not None
                }
                for f in qr_findings
                if isinstance(f, dict)
            ][:10]
            mm_resp = mm.get("response") if isinstance(mm.get("response"), dict) else {}
            mm_summary = {
                "status": mm.get("status"),
                "total": av_score,
                "model_used": mm.get("model_used"),
                "reason": mm.get("reason") or mm_resp.get("reason"),
                "hard_gate_failures": mm_resp.get("hard_gate_failures"),
                "rubric_scores": {
                    k: v.get("score")
                    for k, v in (mm.get("rubric") or {}).items()
                    if isinstance(v, dict)
                },
                "critical_or_major_obs": [
                    {
                        "start": o.get("start"),
                        "end": o.get("end"),
                        "severity": o.get("severity"),
                        "text": str(o.get("text") or "")[:120],
                    }
                    for o in (mm.get("observations") or [])
                    if isinstance(o, dict) and o.get("severity") in ("critical", "major")
                ][:5],
            } if (mm or av_findings) else None
            sl_issue = res.get("source_led_issue")
            sl_report = res.get("source_led_selection_report")
            hold_reason = (
                res.get("reason")
                or sl_issue
                or mm.get("reason")
                or (", ".join(str(f.get("code") or f.get("message") or "") for f in qr_findings if isinstance(f, dict)) or None)
            )
            print(
                f"[cloud] review_short_done vid={vid} status={res.get('status')} ready={res.get('production_ready')} "
                f"av_score={av_score} mm_status={mm.get('status')} reason={hold_reason} issue={sl_issue} elapsed={time.monotonic()-c_t0:.1f}s",
                flush=True,
            )
            if not rendered or res.get("production_ready") is not True:
                print(
                    f"[cloud] short_hold_diag vid={vid} av_findings={json.dumps(av_findings, ensure_ascii=False)} "
                    f"mm_summary={json.dumps(mm_summary, ensure_ascii=False)}",
                    flush=True,
                )
            sl_diag: dict[str, Any] = {}
            if sl_report:
                try:
                    rpt = json.loads(Path(str(sl_report)).read_text("utf-8"))
                    resp_obj = rpt.get("response") or {}
                    resp_body = {}
                    if isinstance(resp_obj.get("content"), str) and resp_obj["content"].strip().startswith("{"):
                        try:
                            resp_body = json.loads(resp_obj["content"])
                        except Exception:
                            resp_body = {}
                    sl_diag = {
                        "candidate_count": rpt.get("candidate_count"),
                        "validation_issue": rpt.get("validation_issue"),
                        "editorial_category": resp_body.get("editorial_category"),
                        "missing_context": resp_body.get("missing_context"),
                        "rejection_reason": str(resp_body.get("rejection_reason") or "")[:160],
                        "provider_errors": rpt.get("provider_errors"),
                    }
                    print(f"[cloud] source_led_diag vid={vid} diag={json.dumps(sl_diag, ensure_ascii=False)}", flush=True)
                except Exception:
                    pass
            if not rendered or res.get("production_ready") is not True:
                attempts.append({
                    "vid": vid,
                    "stage": "render_or_av",
                    "status": res.get("status"),
                    "reason": hold_reason,
                    "source_led_issue": sl_issue,
                    "source_led_diag": sl_diag or None,
                    "av_score": av_score,
                    "av_findings": av_findings or None,
                    "mm_summary": mm_summary,
                    "mm_attempts": mm.get("attempts"),
                })
                _record_recent_hold(persist, recent_holds, vid=vid, reason=hold_reason, av_score=av_score)
                _flush_run_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token)
                continue

            run_dir = Path(res["run_dir"])
            edl = json.loads((run_dir / "edl.json").read_text("utf-8"))
            proj = edl["projects"][0]
            seg0 = proj["segments"][0]
            trans_ok, trans_reason = _validate_short_transformative_edl(
                proj,
                title=str(proj.get("clip_headline") or cand.get("search_anchor") or ""),
                source_title=str(src0.get("public_title") or ""),
            )
            if not trans_ok:
                print(
                    f"[cloud] short_hold_diag vid={vid} stage=transformative_short_gate reason={trans_reason} "
                    f"av_findings={json.dumps(av_findings, ensure_ascii=False)} mm_summary={json.dumps(mm_summary, ensure_ascii=False)}",
                    flush=True,
                )
                attempts.append({"vid": vid, "stage": "transformative_short_gate", "status": "HOLD", "reason": trans_reason, "av_findings": av_findings or None, "mm_summary": mm_summary})
                _record_recent_hold(persist, recent_holds, vid=vid, reason=trans_reason, av_score=av_score)
                _flush_run_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token)
                continue
            min_av_score = float(os.environ.get("SA_BOT_KLIPPINGSA_HARSH_AV_MIN_SCORE") or 70)
            if float(av_score or 0) < min_av_score:
                fail_tag = f"harsh_av_below_{int(min_av_score)}"
                print(
                    f"[cloud] short_hold_diag vid={vid} stage=harsh_av_score reason={fail_tag} "
                    f"av_findings={json.dumps(av_findings, ensure_ascii=False)} mm_summary={json.dumps(mm_summary, ensure_ascii=False)}",
                    flush=True,
                )
                attempts.append({"vid": vid, "stage": "harsh_av_score", "status": "HOLD", "av_score": av_score, "av_findings": av_findings or None, "mm_summary": mm_summary})
                _record_recent_hold(persist, recent_holds, vid=vid, reason=fail_tag, av_score=av_score)
                _flush_run_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token)
                continue

            media_path = Path(rendered[0]["path"])
            media_sha = str(rendered[0]["sha256"])
            media_path, media_sha, verdict_total_dur, has_verdict_outro = _append_short_verdict_outro_card(
                media_path,
                vid=vid,
                headline=str(proj.get("clip_headline") or cand.get("search_anchor") or ""),
                source_title=str(src0.get("public_title") or ""),
                segment_text=str(seg0.get("text") or ""),
                storage=storage,
                api_key=gem_key_boot,
            )
            import klippingsa_external_watchdog as _short_wd

            def _repair_short_render(updated_mem: dict[str, Any], _prior_wd: dict[str, Any]) -> dict[str, Any] | None:
                nonlocal learned_rules
                rep_rules = list(
                    updated_mem.get("editorial_rules")
                    or learned_rules
                )
                learned_rules = rep_rules
                rep_res = review_short(
                    APP_ROOT,
                    trace,
                    editor=_make_short_editor(
                        updated_mem,
                        rep_rules,
                        skip_short_receipts=True,
                        disable_unverified_inserts=True,
                    ),
                )
                rep_rendered = rep_res.get("rendered") or []
                if not rep_rendered or rep_res.get("production_ready") is not True:
                    return None
                rep_edl = json.loads((Path(rep_res["run_dir"]) / "edl.json").read_text("utf-8"))
                rep_proj = rep_edl["projects"][0]
                rep_seg0 = rep_proj["segments"][0]
                rep_mp, rep_sha, rep_tot_dur, rep_has_outro = _append_short_verdict_outro_card(
                    Path(rep_rendered[0]["path"]),
                    vid=vid,
                    headline=str(rep_proj.get("clip_headline") or cand.get("search_anchor") or ""),
                    source_title=str(src0.get("public_title") or ""),
                    segment_text=str(rep_seg0.get("text") or ""),
                    storage=storage,
                    api_key=gem_key_boot,
                )
                return {
                    "media_path": rep_mp,
                    "media_sha": rep_sha,
                    "verdict_total_dur": rep_tot_dur,
                    "has_verdict_outro": rep_has_outro,
                    "proj": rep_proj,
                    "seg0": rep_seg0,
                }

            (
                media_path,
                media_sha,
                verdict_total_dur,
                has_verdict_outro,
                proj,
                seg0,
                short_wd_res,
                sl_mem,
                auto_repaired,
            ) = _run_short_watchdog_and_repair(
                vid=vid,
                media_path=media_path,
                media_sha=media_sha,
                verdict_total_dur=verdict_total_dur,
                has_verdict_outro=has_verdict_outro,
                proj=proj,
                seg0=seg0,
                cand=cand,
                src0=src0,
                storage=storage,
                state_dir=state_dir,
                sl_mem=sl_mem,
                nd_mod=nd,
                director=director,
                audit_fn=_short_wd.audit_rendered_short_video,
                repair_render_fn=_repair_short_render,
            )
            neural_summary["learned_rules_count"] = len(learned_rules)
            neural_summary["short_watchdog_last"] = {
                "vid": vid,
                "passed": short_wd_res.get("passed"),
                "score": short_wd_res.get("watchability_score"),
                "receipts_quality_score": short_wd_res.get("receipts_quality_score"),
                "auto_repaired": auto_repaired,
            }
            if (
                not short_wd_res.get("passed")
                and short_wd_res.get("failure_codes") != ["WATCHDOG_AUDIT_UNAVAILABLE"]
            ):
                wd_reason = "SHORT_WATCHDOG_REJECT:" + ",".join(short_wd_res.get("failure_codes") or ["REJECTED"])
                attempts.append({
                    "vid": vid,
                    "stage": "short_external_watchdog",
                    "status": "HOLD",
                    "reason": wd_reason,
                    "av_score": av_score,
                    "watchdog_score": short_wd_res.get("watchability_score"),
                    "receipts_quality_score": short_wd_res.get("receipts_quality_score"),
                    "failure_codes": short_wd_res.get("failure_codes"),
                    "repair_hint": short_wd_res.get("repair_hint"),
                    "auto_repair_attempted": auto_repaired,
                })
                _record_recent_hold(persist, recent_holds, vid=vid, reason=wd_reason, av_score=av_score)
                _flush_run_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token, neural_summary=neural_summary)
                continue
            try:
                preview_path = persist / "state/latest_short_preview.jpg"
                preview_path.parent.mkdir(parents=True, exist_ok=True)
                dur_s = max(5.0, float(verdict_total_dur or rendered[0].get("duration_seconds") or float(seg0["source_end"]) - float(seg0["source_start"]) or 30.0))
                t1 = min(1.5, dur_s * 0.2)
                t2 = min(max(t1 + 1.0, dur_s * 0.5), max(1.0, dur_s - 0.5))
                ins_list = proj.get("viral_inserts") or []
                ins_t = (
                    float(ins_list[0].get("start", 0.0)) + 0.8
                    if ins_list and isinstance(ins_list[0], dict) and ins_list[0].get("start") is not None
                    else dur_s * 0.7
                )
                t3 = round(max(1.0, dur_s - 2.0), 2) if has_verdict_outro else min(max(0.5, ins_t), max(1.0, dur_s - 0.4))
                tile_tmp = storage.temp_dir / f"preview_frames_{vid}_{stamp}"
                tile_tmp.mkdir(parents=True, exist_ok=True)
                panels: list[Path] = []
                for p_idx, ts_val in enumerate((t1, t2, t3)):
                    panel = tile_tmp / f"p{p_idx}.png"
                    p_proc = subprocess.run(
                        ["ffmpeg", "-y", "-v", "error", "-ss", f"{ts_val:.2f}", "-i", str(media_path), "-frames:v", "1", "-vf", "scale=540:-2", str(panel)],
                        capture_output=True,
                        timeout=30,
                    )
                    if p_proc.returncode == 0 and panel.is_file():
                        panels.append(panel)
                if len(panels) == 3:
                    subprocess.run(
                        [
                            "ffmpeg", "-y", "-v", "error",
                            "-i", str(panels[0]), "-i", str(panels[1]), "-i", str(panels[2]),
                            "-filter_complex", "[0:v][1:v][2:v]hstack=inputs=3[out]",
                            "-map", "[out]", "-q:v", "3", str(preview_path),
                        ],
                        capture_output=True,
                        timeout=30,
                    )
            except Exception:
                pass
            if dry_run:
                published_receipt = {
                    "status": "DRY_RUN_READY",
                    "vid": vid,
                    "av_score": av_score,
                    "headline": proj.get("clip_headline"),
                    "publisher": src0.get("publisher"),
                    "channel_id": src0.get("publisher_id"),
                    "source_title": src0.get("public_title"),
                    "media_path": str(media_path),
                }
                director.record_render_feedback(source_vid=vid, av_score=av_score, production_ready=True)
                break

            print(f"[cloud] upload_start vid={vid} av_score={av_score} headline={proj.get('clip_headline')}", flush=True)
            published_receipt = _upload_and_publish_short(
                yt=yt,
                media_path=media_path,
                headline=str(proj.get("clip_headline") or src0.get("public_title") or ""),
                source_url=src0["url"],
                publisher=src0["publisher"],
                media_sha=media_sha,
                source_start=float(seg0["source_start"]),
                source_end=float(seg0["source_end"]),
                persist=persist,
                source_title=str(src0.get("public_title") or ""),
            )
            published_receipt["av_score"] = av_score
            published_receipt["source_vid"] = vid
            published_receipt["publisher"] = src0.get("publisher")
            published_receipt["channel_id"] = src0.get("publisher_id")
            published_receipt["source_title"] = src0.get("public_title")
            published_receipt["headline"] = proj.get("clip_headline")
            director.record_render_feedback(
                source_vid=vid,
                published_video_id=published_receipt.get("video_id"),
                av_score=av_score,
                production_ready=True,
            )
            print(f"[cloud] upload_done vid={vid} shorts_url={published_receipt.get('shorts_url')} elapsed={time.monotonic()-c_t0:.1f}s", flush=True)
            break
        except Exception as exc:
            print(f"[cloud] exception vid={vid} err={type(exc).__name__}: {str(exc)[:220]}", flush=True)
            attempts.append({"vid": vid, "stage": "exception", "error": f"{type(exc).__name__}: {str(exc)[:220]}"})
            _flush_run_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token, neural_summary=neural_summary)
            continue

    return _flush_run_report(
        persist=persist,
        stamp=stamp,
        dry_run=dry_run,
        published_receipt=published_receipt,
        attempts=attempts,
        creds=creds,
        vol_token=vol_token,
        neural_summary=neural_summary,
        final=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run one KlippingSA cloud cycle in GitHub Actions / Linux.")
    parser.add_argument("--seed-video-id", default="", help="Optional specific source video ID to prioritize")
    parser.add_argument("--dry-run", action="store_true", help="Render and AV-review without uploading to YouTube")
    args = parser.parse_args()
    seed = args.seed_video_id.strip() or None
    report = execute_cloud_cycle(seed_video_id=seed, dry_run=args.dry_run)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report.get("alert_code") == "YT_BOT_CHECK_OR_QUEUE_EMPTY":
        raise SystemExit(2)
