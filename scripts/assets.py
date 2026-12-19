#!/usr/bin/env python3
"""Download public presentation assets and make stylesheet references local.

Run with Python 3.11+ and lxml installed. Re-running is safe and resumes from
reports/asset-manifest.json. This intentionally never downloads JavaScript,
trackers, game clients, or video payloads.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import mimetypes
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from lxml import html

try:
    import httpx
except ImportError:
    httpx = None

PROJECT = Path(__file__).resolve().parents[1]
ORIGIN = "https://heroesofnewerth.com"
ASSET_DIR = PROJECT / "source" / "assets"
RAW_DIR = ASSET_DIR / ".original"
MANIFEST = PROJECT / "reports" / "asset-manifest.json"
HEADERS = {"User-Agent": "Mozilla/5.0"}
CSS_URL = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.I)
CSS_IMPORT = re.compile(r"@import\s+(['\"])(.*?)\1", re.I)
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".ico", ".avif"}
FONT_EXT = {".woff", ".woff2", ".ttf", ".otf", ".eot"}
VIDEO_EXT = {".mp4", ".webm", ".mov", ".m4v", ".avi", ".mp3", ".ogg", ".wav"}
ALLOWED_HOSTS = {"heroesofnewerth.com", "www.heroesofnewerth.com", "gamestorage.juvio.com", "hon-public.juvio.com", "i.ytimg.com", "fonts.googleapis.com", "fonts.gstatic.com"}
CLIENT = None
BLOCKED_HOSTS: set[str] = set()
SKIP_HOSTS: set[str] = set()
HOST_LOCK = threading.Lock()
NEXT_REQUEST: dict[str, float] = {}


def wait_for_request(host: str) -> bool:
    """Pace per origin; a 429 stops that origin for the rest of this run."""
    interval = 1.2 if host in {"heroesofnewerth.com", "www.heroesofnewerth.com"} else 0.2
    with HOST_LOCK:
        if host in SKIP_HOSTS or host in BLOCKED_HOSTS:
            return False
        now = time.monotonic()
        start = max(now, NEXT_REQUEST.get(host, now))
        NEXT_REQUEST[host] = start + interval
    if start > now:
        time.sleep(start - now)
    with HOST_LOCK:
        return host not in SKIP_HOSTS and host not in BLOCKED_HOSTS


def absolute(value: str, base: str = ORIGIN + "/") -> str | None:
    value = (value or "").strip()
    if not value or value.startswith(("data:", "blob:", "#", "javascript:")):
        return None
    parsed = urllib.parse.urlsplit(urllib.parse.urljoin(base, value))
    if parsed.scheme not in ("https", "http"):
        return None
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, ""))


def canonical(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    if p.hostname == "gamestorage.juvio.com" and p.path.startswith("/cdn-cgi/image/"):
        path = p.path.split("/", 4)
        if len(path) == 5:
            return urllib.parse.urlunsplit((p.scheme, p.netloc, "/" + path[4], p.query, ""))
    return url


def accept(url: str, kind: str = "image") -> bool:
    p = urllib.parse.urlsplit(url)
    if p.hostname not in ALLOWED_HOSTS:
        return False
    suffix = Path(p.path).suffix.lower()
    if suffix in VIDEO_EXT:
        return False
    return kind == "css" or suffix in IMAGE_EXT | FONT_EXT | {".css"}


def urls_in_css(text: str, base: str):
    for match in CSS_URL.finditer(text):
        url = absolute(match.group(2), base)
        if url:
            yield url
    for match in CSS_IMPORT.finditer(text):
        url = absolute(match.group(2), base)
        if url:
            yield url


def discover_html() -> dict[str, str]:
    found: dict[str, str] = {}
    # Only mirror the short homepage clips. Patch previews stream on demand.
    home = json.loads((PROJECT / 'content/home-videos.json').read_text(encoding='utf-8'))
    for name in [home['trailer'], *home['roles'].values(), *home['bosses'].values()]:
        found[f'{ORIGIN}/hon-content/media/video/{name}.mp4'] = 'video'
    for name in home['bosses'].values():
        found[f'{ORIGIN}/hon-content/media/video/{name}-poster.webp'] = 'image'
    previews = json.loads((PROJECT / 'content/patch-previews.json').read_text(encoding='utf-8'))
    for clips in previews.values():
        for path in clips.values():
            found[ORIGIN + path + '-poster.webp'] = 'image'
    for path in sorted((PROJECT / "source" / "pages").glob("*.html")):
        if path.name.startswith("sitemap"):
            continue
        try:
            tree = html.fromstring(path.read_bytes())
        except Exception:
            continue
        for node in tree.xpath("//img | //picture/source | //input[@type='image'] | //video[@poster]"):
            if node.tag == "img" and (node.get("height") == "1" or node.get("width") == "1"):
                continue
            for attr in ("src", "poster"):
                url = absolute(node.get(attr, ""))
                if url and accept(url):
                    found[url] = "image"
            # A srcset URL can contain commas in Cloudflare image options.
            for candidate in re.findall(r"(\S+)\s+\d+(?:\.\d+)?[wx](?:\s*,|$)", node.get("srcset", "")):
                url = absolute(candidate)
                if url and accept(url):
                    found[url] = "image"
        for node in tree.xpath("//link[@rel='stylesheet'] | //link[@rel='icon'] | //link[@rel='apple-touch-icon']"):
            kind = "css" if node.get("rel") == "stylesheet" else "image"
            url = absolute(node.get("href", ""))
            if url and accept(url, kind):
                found[url] = kind
        for node in tree.xpath("//*[@style]"):
            for url in urls_in_css(node.get("style", ""), ORIGIN + "/"):
                if accept(url):
                    found[url] = "image"
        for node in tree.xpath("//style"):
            for url in urls_in_css(node.text or "", ORIGIN + "/"):
                if accept(url):
                    found[url] = "css" if Path(urllib.parse.urlsplit(url).path).suffix == ".css" else "image"
    return found


def filename(url: str, content_type: str = "") -> str:
    ext = Path(urllib.parse.urlsplit(url).path).suffix.lower()
    if ext not in IMAGE_EXT | FONT_EXT | {".css", ".mp4"}:
        ext = mimetypes.guess_extension(content_type.split(";")[0]) or ".bin"
    return hashlib.sha256(url.encode()).hexdigest()[:20] + ext


def download(url: str, kind: str):
    host = urllib.parse.urlsplit(url).hostname or ""
    cached_name = filename(url)
    cached_path = ASSET_DIR / cached_name
    if cached_path.is_file() and cached_path.stat().st_size:
        raw_path = RAW_DIR / cached_name
        data = (raw_path if raw_path.exists() else cached_path).read_bytes()
        return {"canonical_url": url, "local_path": "assets/" + cached_name, "source_path": "source/assets/" + cached_name, "status": "ok", "bytes": len(data), "content_type": mimetypes.guess_type(cached_name)[0] or "application/octet-stream", "sha256": hashlib.sha256(data).hexdigest(), "fetched_at": datetime.fromtimestamp(cached_path.stat().st_mtime, timezone.utc).isoformat(), "seconds": 0}
    for attempt in range(3):
        if not wait_for_request(host):
            return {"canonical_url": url, "status": "external", "reason": "Host deferred after rate limit or by --skip-host; not requested"}
        started = time.monotonic()
        try:
            if CLIENT is not None:
                response = CLIENT.get(url)
                if response.status_code >= 400:
                    raise urllib.error.HTTPError(url, response.status_code, response.reason_phrase, response.headers, None)
                content_type = response.headers.get("content-type", "").split(";")[0]
                data = response.content
            else:
                with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=45) as response:
                    content_type = response.headers.get("content-type", "").split(";")[0]
                    data = response.read(25 * 1024 * 1024 + 1)
            if data is not None:
                if len(data) > 25 * 1024 * 1024:
                    raise ValueError("Asset exceeds 25 MiB; left external")
                if content_type.startswith("text/html"):
                    raise ValueError("Expected presentation asset; received HTML")
                name = filename(url, content_type)
                (ASSET_DIR / name).write_bytes(data)
                if kind == "css" or content_type == "text/css" or name.endswith(".css"):
                    RAW_DIR.mkdir(parents=True, exist_ok=True)
                    (RAW_DIR / name).write_bytes(data)
                return {
                    "canonical_url": url,
                    "local_path": "assets/" + name,
                    "source_path": "source/assets/" + name,
                    "status": "ok",
                    "bytes": len(data),
                    "content_type": content_type,
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "fetched_at": datetime.now(timezone.utc).isoformat(),
                    "seconds": round(time.monotonic() - started, 2),
                }
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                with HOST_LOCK:
                    BLOCKED_HOSTS.add(host)
                return {"canonical_url": url, "status": "failed", "http_status": exc.code, "retry_after": exc.headers.get("Retry-After") if exc.headers else None, "error": str(exc)}
            if exc.code not in {500, 502, 503, 504} or attempt == 2:
                return {"canonical_url": url, "status": "failed", "http_status": exc.code, "error": str(exc)}
        except Exception as exc:
            if attempt == 2 or isinstance(exc, ValueError):
                return {"canonical_url": url, "status": "failed", "error": str(exc)}
        time.sleep(0.5 * (attempt + 1))


def save_manifest(assets: dict, discovered: int, pages: int):
    unique = {entry["canonical_url"]: entry for entry in assets.values()}
    result = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_origin": ORIGIN,
        "assets": dict(sorted(assets.items())),
        "summary": {
            "source_pages": pages,
            "observed_urls": len(assets),
            "unique_resources": len(unique),
            "downloaded": sum(v["status"] == "ok" for v in unique.values()),
            "failed": sum(v["status"] == "failed" for v in unique.values()),
            "deferred": sum(v["status"] == "external" for v in unique.values()),
            "bytes": sum(v.get("bytes", 0) for v in unique.values() if v["status"] == "ok"),
        },
        "notes": ["Homepage motion clips are local. Other video and audio streams, game downloads, JavaScript, trackers and unrelated social assets are not mirrored.", "CSS references resolve to local siblings when downloads succeed; unavailable assets retain their official absolute URL.", "The .original directory stores original stylesheet bytes for repeatable localization."],
    }
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    temp = MANIFEST.with_suffix(".tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(MANIFEST)
    return result["summary"]


def run(workers: int, retry_failed: bool):
    global CLIENT
    if httpx is not None:
        try:
            CLIENT = httpx.Client(headers=HEADERS, follow_redirects=True, timeout=45, limits=httpx.Limits(max_connections=workers, max_keepalive_connections=workers))
        except ImportError:
            CLIENT = None
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    assets = json.loads(MANIFEST.read_text()).get("assets", {}) if MANIFEST.exists() else {}
    found = discover_html()
    # On a resumed crawl, prioritize dependencies of the already cached styles.
    for entry in assets.values():
        if entry.get("status") == "ok" and entry.get("local_path", "").endswith(".css"):
            raw_path = RAW_DIR / Path(entry["source_path"]).name
            if raw_path.exists():
                for url in urls_in_css(raw_path.read_text(encoding="utf-8", errors="replace"), entry["canonical_url"]):
                    if accept(url):
                        found[url] = "css" if Path(urllib.parse.urlsplit(url).path).suffix.lower() == ".css" else "image"
    pages = len(list((PROJECT / "source" / "pages").glob("*.html")))
    processed: set[str] = set()
    while found:
        grouped: dict[str, dict] = {}
        for url, kind in found.items():
            canon = canonical(url)
            group = grouped.setdefault(canon, {"urls": set(), "kind": kind})
            group["urls"].update((url, canon))
            if kind == "css":
                group["kind"] = kind
        pending = []
        for canon, group in grouped.items():
            old = assets.get(canon)
            if old and old.get("status") == "ok" and (PROJECT / old["source_path"]).is_file():
                for url in group["urls"]:
                    assets[url] = old
            elif canon not in processed and (retry_failed or not old or old.get("status") != "failed"):
                pending.append((canon, group["kind"]))
        def priority(pair):
            url, kind = pair
            path = urllib.parse.urlsplit(url).path.lower()
            if kind == "css":
                return 0
            if Path(path).suffix in FONT_EXT:
                return 1
            if any(token in path for token in ("background", "hon_icon", "logo", "banner", "phoenix-crest")):
                return 2
            return 4 if "/patch" in path else 3
        pending.sort(key=priority)
        print(json.dumps({"discovered_urls": len(found), "canonical_resources": len(grouped), "pending": len(pending)}), flush=True)
        completed = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(download, url, kind): url for url, kind in pending}
            for future in concurrent.futures.as_completed(futures):
                canon = futures[future]
                entry = future.result()
                for url in grouped[canon]["urls"]:
                    assets[url] = entry
                processed.add(canon)
                completed += 1
                if entry["status"] == "failed":
                    print(json.dumps({"failed": canon, "error": entry.get("error")}), flush=True)
                if completed % 50 == 0 or completed == len(pending):
                    print(json.dumps({"completed": completed, "total": len(pending), "summary": save_manifest(assets, len(found), pages)}), flush=True)
        nested = {}
        for canon, group in grouped.items():
            entry = assets.get(canon)
            if not entry or entry["status"] != "ok" or not entry.get("local_path", "").endswith(".css"):
                continue
            raw_path = RAW_DIR / Path(entry["source_path"]).name
            raw = raw_path.read_text(encoding="utf-8", errors="replace") if raw_path.exists() else (PROJECT / entry["source_path"]).read_text(encoding="utf-8", errors="replace")
            for url in urls_in_css(raw, canon):
                if accept(url) and canonical(url) not in processed and canonical(url) not in grouped:
                    nested[url] = "css" if Path(urllib.parse.urlsplit(url).path).suffix.lower() == ".css" else "image"
        found = nested
    # Rewrite all original CSS now that dependency mapping is complete.
    css_seen = set()
    for entry in assets.values():
        if entry["status"] != "ok" or not entry.get("local_path", "").endswith(".css") or entry["canonical_url"] in css_seen:
            continue
        css_seen.add(entry["canonical_url"])
        source_path = PROJECT / entry["source_path"]
        raw_path = RAW_DIR / source_path.name
        raw = raw_path.read_text(encoding="utf-8", errors="replace") if raw_path.exists() else source_path.read_text(encoding="utf-8", errors="replace")
        def replace_url(match):
            url = absolute(match.group(2), entry["canonical_url"])
            if not url:
                return match.group(0)
            target = assets.get(url) or assets.get(canonical(url))
            replacement = Path(target["local_path"]).name if target and target["status"] == "ok" else url
            fragment = urllib.parse.urlsplit(match.group(2)).fragment
            if fragment:
                replacement += "#" + fragment
            return 'url("' + replacement + '")'
        localized = CSS_URL.sub(replace_url, raw)
        source_path.write_text(localized, encoding="utf-8")
    summary = save_manifest(assets, 0, pages)
    print(json.dumps({"done": summary}), flush=True)
    if CLIENT is not None:
        CLIENT.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--skip-host", action="append", default=[], help="Do not request this origin; existing cached assets are still used")
    args = parser.parse_args()
    SKIP_HOSTS.update(args.skip_host)
    run(min(max(args.workers, 1), 6), args.retry_failed)
