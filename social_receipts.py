"""Optional, source-attributed X post lookup and evidence-card generation.

Requires an X API v2 Bearer Token in X_BEARER_TOKEN and API access to the relevant endpoint.
A post is a statement by its author, not independent proof that the statement is true.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

USER_AGENT = "EditorialPro/8.0 (optional X public-post receipts)"
BASE = "https://api.x.com/2"


class SocialReceiptError(RuntimeError):
    pass


def _token() -> str:
    return os.getenv("X_BEARER_TOKEN", "").strip()


def extract_post_id(value: str) -> str:
    value = str(value or "").strip()
    if re.fullmatch(r"\d{5,25}", value):
        return value
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme != "https" or parsed.hostname not in {"x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}:
        raise ValueError("Provide an X/Twitter status URL or numeric post ID")
    match = re.search(r"/status/(\d{5,25})(?:/|$)", parsed.path)
    if not match:
        raise ValueError("X/Twitter URL does not contain a status ID")
    return match.group(1)


def _get_json(path: str, params: dict[str, Any], timeout: int = 30) -> dict[str, Any]:
    token = _token()
    if not token:
        raise SocialReceiptError("X_BEARER_TOKEN is not configured")
    url = BASE + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT,
                                                "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read(6 * 1024 * 1024 + 1)
            if len(raw) > 6 * 1024 * 1024:
                raise SocialReceiptError("X API response exceeded size limit")
            data = json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Don't print the authorization header or full URL.
        body = ""
        try:
            body = exc.read(500).decode("utf-8", "ignore")
        except Exception:
            pass
        raise SocialReceiptError(f"X API returned HTTP {exc.code}: {body[:240]}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise SocialReceiptError(f"X API network error: {type(exc).__name__}") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise SocialReceiptError("X API returned invalid JSON") from None
    if not isinstance(data, dict):
        raise SocialReceiptError("Unexpected X API response structure")
    return data


def _normalise(post: dict[str, Any], includes: dict[str, Any] | None = None) -> dict[str, Any]:
    includes = includes or {}
    users = {str(u.get("id")): u for u in includes.get("users", []) if isinstance(u, dict)}
    user = users.get(str(post.get("author_id")), {})
    pid = str(post.get("id") or "")
    handle = str(user.get("username") or "unknown")
    media_rows = []
    media_index = {str(x.get("media_key")): x for x in includes.get("media", []) if isinstance(x, dict)}
    for key in (post.get("attachments") or {}).get("media_keys", []):
        m = media_index.get(str(key), {})
        media_rows.append({"type": m.get("type"), "url": m.get("url") or m.get("preview_image_url"),
                           "alt_text": m.get("alt_text"), "width": m.get("width"), "height": m.get("height")})
    return {"provider": "x", "post_id": pid, "text": str(post.get("text") or ""),
            "author_name": str(user.get("name") or handle), "username": handle,
            "verified": bool(user.get("verified", False)), "created_at": post.get("created_at"),
            "public_metrics": post.get("public_metrics") or {}, "lang": post.get("lang"),
            "url": f"https://x.com/{handle}/status/{pid}" if pid else "",
            "media": media_rows, "fetched_at": datetime.now(timezone.utc).isoformat(),
            "note": "This receipt preserves what the account posted; it is not independent verification of the claim."}


def fetch_post(value: str) -> dict[str, Any]:
    pid = extract_post_id(value)
    data = _get_json(f"/tweets/{pid}", {"tweet.fields": "created_at,author_id,public_metrics,lang,attachments,entities,referenced_tweets",
                                        "expansions": "author_id,attachments.media_keys",
                                        "user.fields": "name,username,verified,profile_image_url",
                                        "media.fields": "type,url,preview_image_url,alt_text,width,height"})
    if not data.get("data"):
        errors = data.get("errors") or []
        raise SocialReceiptError("X post lookup returned no post data: " + json.dumps(errors)[:250])
    return _normalise(data["data"], data.get("includes"))


def search_recent(query: str, limit: int = 5) -> list[dict[str, Any]]:
    q = re.sub(r"\s+", " ", str(query or "")).strip()[:450]
    if not q:
        return []
    limit = max(10, min(25, int(limit)))  # current API endpoint has a minimum result count of 10
    data = _get_json("/tweets/search/recent", {"query": q, "max_results": limit,
                            "tweet.fields": "created_at,author_id,public_metrics,lang,attachments,entities,referenced_tweets",
                            "expansions": "author_id,attachments.media_keys",
                            "user.fields": "name,username,verified,profile_image_url",
                            "media.fields": "type,url,preview_image_url,alt_text,width,height"})
    includes = data.get("includes") or {}
    out = [_normalise(p, includes) for p in data.get("data", []) if isinstance(p, dict)]
    out.sort(key=lambda p: (p.get("created_at") or "", int((p.get("public_metrics") or {}).get("like_count", 0))), reverse=True)
    return out[:limit]


def render_receipt_card(post: dict[str, Any], out_path: str | Path) -> Path:
    """Render an attributed 16:9 source card; it is not a forged screenshot of X's UI."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise SocialReceiptError("Pillow is required to render X receipt cards: pip install Pillow") from exc
    out = Path(out_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    w, h = 1920, 1080
    image = Image.new("RGB", (w, h), (17, 20, 27))
    draw = ImageDraw.Draw(image)
    font_paths = [Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/arialbd.ttf"),
                  Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")]
    def font(size: int, bold: bool = False):
        preferred = [p for p in font_paths if p.exists() and (("bd" in p.name.lower()) == bold)]
        try:
            return ImageFont.truetype(str(preferred[0] if preferred else next(p for p in font_paths if p.exists())), size=size)
        except Exception:
            return ImageFont.load_default()
    f_label, f_name, f_handle, f_body, f_footer = font(28, True), font(44, True), font(30), font(42), font(24)
    # Restrained evidence card; no misleading platform impersonation.
    draw.rounded_rectangle((70, 65, w-70, h-65), radius=28, fill=(26, 30, 40), outline=(68, 76, 92), width=3)
    draw.rounded_rectangle((110, 105, 480, 160), radius=16, fill=(35, 93, 145))
    draw.text((132, 116), "PUBLIC X POST · SOURCE", font=f_label, fill=(255, 255, 255))
    draw.text((120, 210), str(post.get("author_name", "Unknown author"))[:100], font=f_name, fill=(245, 247, 250))
    draw.text((120, 275), "@" + str(post.get("username", "unknown"))[:80], font=f_handle, fill=(159, 173, 195))
    if post.get("created_at"):
        draw.text((120, 325), str(post["created_at"]), font=f_footer, fill=(159, 173, 195))
    body = str(post.get("text", "")).strip()
    if len(body) > 420:
        body = body[:417].rsplit(" ", 1)[0] + "…"
    max_width = w - 260
    words, lines, current = body.split(), [], ""
    for word in words:
        candidate = (current + " " + word).strip()
        if draw.textlength(candidate, font=f_body) <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    y = 410
    max_lines = 8
    for line in lines[:max_lines]:
        draw.text((120, y), line, font=f_body, fill=(242, 244, 248))
        y += 58
    if len(lines) > max_lines:
        draw.text((120, y), "[Text shortened for readability]", font=f_footer, fill=(190, 198, 211))
        y += 34
    metrics = post.get("public_metrics") or {}
    metrics_text = f"Likes {metrics.get('like_count','—')}  ·  Reposts {metrics.get('retweet_count','—')}  ·  Replies {metrics.get('reply_count','—')}"
    draw.text((120, 890), metrics_text[:180], font=f_footer, fill=(189, 198, 212))
    draw.text((120, 942), str(post.get("url", ""))[:180], font=f_footer, fill=(118, 194, 255))
    draw.text((120, 995), "A post is a source statement, not independent verification of its claim.", font=f_footer, fill=(183, 188, 199))
    image.save(out, "PNG", optimize=True)
    return out


def save_receipt(post: dict[str, Any], out_dir: str | Path) -> dict[str, Any]:
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    receipt_id = re.sub(r"[^0-9]", "", str(post.get("post_id", "")))
    if not receipt_id:
        raise SocialReceiptError("Receipt has no post ID")
    data_path = out / f"x_receipt_{receipt_id}.json"
    card_path = out / f"x_receipt_{receipt_id}.png"
    data_path.write_text(json.dumps(post, ensure_ascii=False, indent=2), "utf-8")
    render_receipt_card(post, card_path)
    return {"asset_id": f"x_post_{receipt_id}", "provider": "x", "media_type": "photo",
            "local_path": str(card_path), "asset_path": str(card_path), "creator": "@" + str(post.get("username", "unknown")),
            "source_page": str(post.get("url", "")), "creator_page": "https://x.com/" + str(post.get("username", "unknown")),
            "tags": post.get("text", ""), "query": post.get("text", "")[:100], "illustrative": False,
            "visual_role": "social_receipt", "license_note": "X public post rendered as an attributed source card; confirm platform/developer terms and any republication permission before publication.",
            "metadata_path": str(data_path), "post": post}


def search_and_render(query: str, out_dir: str | Path, limit: int = 4) -> list[dict[str, Any]]:
    results = search_recent(query + " -is:retweet", limit=limit)
    return [save_receipt(post, out_dir) for post in results]


def best_for_text(receipts: list[dict[str, Any]], text: str, used_ids: set[str] | None = None) -> dict[str, Any] | None:
    used_ids = used_ids or set()
    words = set(re.findall(r"[a-z0-9]{3,}", str(text or "").lower()))
    ranked = []
    for receipt in receipts:
        if receipt.get("asset_id") in used_ids:
            continue
        other = set(re.findall(r"[a-z0-9]{3,}", str(receipt.get("tags", "")).lower()))
        overlap = len(words & other)
        ranked.append((overlap, receipt))
    if not ranked:
        return None
    ranked.sort(key=lambda x: x[0], reverse=True)
    return ranked[0][1] if ranked[0][0] >= 2 else None
