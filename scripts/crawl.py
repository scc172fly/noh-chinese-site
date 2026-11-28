#!/usr/bin/env python3
"""Capture the public HoN website as a resumable, provenance-tracked snapshot.

The crawler reads the site's own sitemaps, keeps one source locale per route,
and never submits forms or accesses authenticated endpoints. Source HTML is
kept unchanged; localization and static rendering happen in separate steps.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from lxml import html

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://heroesofnewerth.com"
NAMESPACE = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
LOCALES = set("th fil id ms vi my lo km ko zh-hans zh-hant ja ru uk es pt-br de tr fr pl el sv fi da no nl".split())
SERVICE_ROUTES = {"/signup", "/redeem", "/vouchers", "/marketplace"}
EXPLANATORY_ROUTES = {
    "/support", "/bugs", "/custom-icons", "/submissions", "/privacy-policy",
    "/terms", "/terms-of-service", "/download", "/faq", "/contact",
    "/welcome-back", "/more-information", "/rules", "/resellers",
    "/sbt", "/sbt/agreement", "/become-a-gm", "/become-a-gm/terms", "/jade",
}
GUIDE_DETAIL = re.compile(r"^/guides/[0-9a-f]{8}-[0-9a-f-]{27,}$")
CLIENT = None
RATE_LIMITED = threading.Event()
REQUEST_LOCK = threading.Lock()
NEXT_REQUEST_AT = 0.0
REQUEST_INTERVAL = 1.0


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def canonical_route(url: str) -> str | None:
    p = urllib.parse.urlsplit(urllib.parse.urljoin(ORIGIN, url))
    if p.hostname not in {"heroesofnewerth.com", "www.heroesofnewerth.com"}:
        return None
    parts = p.path.strip("/").split("/")
    if parts and parts[0] in LOCALES:
        parts = parts[1:]
    return "/" + "/".join(parts).rstrip("/")


def local_file(route: str) -> Path:
    name = "zh-hans" + ("__" + route.strip("/").replace("/", "__") if route != "/" else "")
    return ROOT / "source" / "pages" / (name + ".html")


def get(url: str) -> tuple[bytes, str, int, str]:
    global NEXT_REQUEST_AT
    with REQUEST_LOCK:
        if RATE_LIMITED.is_set():
            raise RuntimeError("Deferred: the origin returned HTTP 429; wait before resuming.")
        delay = NEXT_REQUEST_AT - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        if RATE_LIMITED.is_set():
            raise RuntimeError("Deferred: the origin returned HTTP 429; wait before resuming.")
        NEXT_REQUEST_AT = time.monotonic() + REQUEST_INTERVAL
    if CLIENT is not None:
        try:
            response = CLIENT.get(url)
        except Exception as exc:
            raise urllib.error.URLError(str(exc)) from exc
        if response.status_code >= 400:
            if response.status_code == 429:
                RATE_LIMITED.set()
            raise urllib.error.HTTPError(url, response.status_code, response.reason_phrase, dict(response.headers), None)
        return response.content, str(response.url), response.status_code, response.headers.get("content-type", "")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html,application/xml;q=0.9,*/*;q=0.5"})
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            return response.read(), response.geturl(), response.status, response.headers.get("content-type", "")
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            RATE_LIMITED.set()
        raise


def capture(entry: dict, refresh: bool = False) -> dict:
    result = dict(entry)
    path = local_file(entry["route"])
    result["file"] = str(path.relative_to(ROOT))
    try:
        cache_valid = path.exists() and path.stat().st_size > 1000 and b"</html>" in path.read_bytes()[-4096:].lower()
        if cache_valid and not refresh:
            body = path.read_bytes()
            result.update(status=200, final_url=entry.get("final_url"), reused_snapshot=True,
                          fetched_at=entry.get("fetched_at") or dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds"))
        else:
            for attempt in range(2):
                try:
                    body, final_url, status, content_type = get(entry["source_url"])
                    result.update(status=status, final_url=final_url, content_type=content_type, fetched_at=now())
                    break
                except urllib.error.HTTPError as exc:
                    if attempt == 0 and exc.code in {500, 502, 503, 504}:
                        time.sleep(2)
                        continue
                    raise
                except (urllib.error.URLError, TimeoutError):
                    if attempt == 0:
                        time.sleep(2)
                        continue
                    raise
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        document = html.fromstring(body)
        titles = document.xpath("//title/text()")
        app_root = document.xpath('//*[@id="root"]')
        content_available = bool(app_root and app_root[0].text_content().strip())
        result.update(bytes=len(body), sha256=hashlib.sha256(body).hexdigest(),
                      title=titles[0] if titles else "", html_lang=document.get("lang", ""),
                      content_available=content_available,
                      content_kind="rendered_html" if content_available else "metadata_shell")
        result.pop("error", None)
        result.pop("deferred", None)
    except Exception as exc:
        result.update(status=getattr(exc, "code", None), error=f"{type(exc).__name__}: {exc}", attempted_at=now())
        if isinstance(exc, RuntimeError) and str(exc).startswith("Deferred:"):
            result["deferred"] = True
        if getattr(exc, "code", None) == 429:
            headers = getattr(exc, "headers", {}) or {}
            result["retry_after"] = headers.get("retry-after") or headers.get("Retry-After")
    return result


def load_sitemaps() -> tuple[list[dict], dict]:
    folder = ROOT / "source" / "sitemaps"
    folder.mkdir(parents=True, exist_ok=True)
    index = ROOT / "source" / "pages" / "sitemap.xml.html"
    if not index.exists():
        index.parent.mkdir(parents=True, exist_ok=True)
        index.write_bytes(get(ORIGIN + "/sitemap.xml")[0])
    sitemap_urls = [e.text for e in ET.fromstring(index.read_bytes()).findall(f"{NAMESPACE}sitemap/{NAMESPACE}loc")]
    all_entries: dict[str, dict] = {}
    counts = {}
    for sitemap_url in sitemap_urls:
        filename = urllib.parse.urlsplit(sitemap_url).path.rsplit("/", 1)[-1]
        path = folder / filename
        if not path.exists():
            path.write_bytes(get(sitemap_url)[0])
        routes: dict[str, list[str]] = {}
        elements = ET.fromstring(path.read_bytes()).findall(f"{NAMESPACE}url/{NAMESPACE}loc")
        for element in elements:
            route = canonical_route(element.text)
            if route is not None:
                routes.setdefault(route, []).append(element.text)
        counts[filename] = {"all_locale_urls": len(elements), "canonical_routes": len(routes)}
        for route, urls in routes.items():
            chinese = [u for u in urls if urllib.parse.urlsplit(u).path == "/zh-hans" or urllib.parse.urlsplit(u).path.startswith("/zh-hans/")]
            english = [u for u in urls if (urllib.parse.urlsplit(u).path.strip("/").split("/")[0] or "") not in LOCALES]
            chosen = (chinese or english or urls)[0]
            all_entries.setdefault(route, {"route": route, "source_url": chosen, "discovered_in": sitemap_url, "source_locale": "zh-Hans" if chinese else "en"})
    # Capture the user's exact initial source URLs when those files were already
    # supplied by the initial inspection, even where sitemap locale support differs.
    for route in ["/learnatorium/heroes", "/learnatorium/heroes/accursed", "/learnatorium/items", "/learnatorium/mechanics", "/patch-notes"]:
        if route in all_entries and local_file(route).exists():
            all_entries[route]["source_url"] = ORIGIN + "/zh-hans" + route
            all_entries[route]["final_url"] = ORIGIN + "/zh-hans" + route
    return list(all_entries.values()), counts


def discovered_links(pages: list[dict]) -> dict[str, dict]:
    links = {}
    for entry in pages:
        if entry.get("error") or not entry.get("file"):
            continue
        document = html.fromstring((ROOT / entry["file"]).read_bytes())
        for value in document.xpath("//a[@href]/@href"):
            route = canonical_route(value)
            if route and (route in EXPLANATORY_ROUTES or GUIDE_DETAIL.fullmatch(route)):
                url = urllib.parse.urljoin(ORIGIN, value)
                parts = urllib.parse.urlsplit(url)
                url = urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
                previous = links.get(route)
                if previous is None or "/zh-hans/" in url:
                    links[route] = {"route": route, "source_url": url, "discovered_in": entry["source_url"], "source_locale": "zh-Hans" if "/zh-hans/" in url else "en"}
    return links


def write_manifest(manifest: dict) -> None:
    path = ROOT / "reports" / "crawl-manifest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest["updated_at"] = now()
    manifest["counts"] = {
        "pages": len(manifest["pages"]),
        "successful": sum(1 for p in manifest["pages"] if p.get("status") == 200 and not p.get("error")),
        "failed": sum(1 for p in manifest["pages"] if p.get("error") and not p.get("deferred")),
        "deferred": sum(1 for p in manifest["pages"] if p.get("deferred")),
        "content_available": sum(1 for p in manifest["pages"] if p.get("content_available") and not p.get("error")),
        "metadata_shells": sum(1 for p in manifest["pages"] if p.get("content_kind") == "metadata_shell" and not p.get("error")),
        "service_bridges": len(manifest["excluded"]),
    }
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def main() -> None:
    global CLIENT, REQUEST_INTERVAL
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--include-guides", action="store_true", help="Also capture every individual public guide linked from the snapshot.")
    parser.add_argument("--inventory-only", action="store_true")
    parser.add_argument("--transport", choices=["urllib", "httpx"], default="urllib", help="httpx uses a persistent connection pool; install httpx[socks] if your environment needs a SOCKS proxy.")
    parser.add_argument("--interval", type=float, default=1.0, help="Minimum seconds between request starts across all workers (default: 1). Any HTTP 429 stops new requests.")
    args = parser.parse_args()
    REQUEST_INTERVAL = max(0.5, args.interval)
    if args.transport == "httpx":
        import httpx
        CLIENT = httpx.Client(headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html,application/xml;q=0.9,*/*;q=0.5"},
                             follow_redirects=True, timeout=45,
                             limits=httpx.Limits(max_connections=min(args.workers, 6), max_keepalive_connections=min(args.workers, 6)))
    entries, counts = load_sitemaps()
    old_path = ROOT / "reports" / "crawl-manifest.json"
    old = json.loads(old_path.read_text()) if old_path.exists() else {}
    previous = {p["route"]: p for p in old.get("pages", [])}
    manifest = {
        "snapshot_started_at": old.get("snapshot_started_at", now()), "origin": ORIGIN,
        "scope": "One locale per official public sitemap route; linked explanatory pages; individual public guides when --include-guides is used. No account access or form submission.",
        "sitemap_counts": counts, "pages": list(previous.values()),
        "excluded": [{"route": route, "reason": "Official account, redemption, or marketplace service; static site supplies an official-service bridge."} for route in sorted(SERVICE_ROUTES)],
    }
    queue = [entry for entry in entries if entry["route"] not in SERVICE_ROUTES]
    # Existing cache entries are first; then hero/item data for localization.
    queue.sort(key=lambda e: (not local_file(e["route"]).exists(), 0 if e["route"].startswith("/learnatorium/") else 1, e["route"]))
    print(json.dumps({"event": "inventory", "sitemaps": counts, "scheduled": len(queue), "service_bridges": len(SERVICE_ROUTES)}), flush=True)
    if args.inventory_only:
        return

    def run(batch: list[dict], stop_on_guide_shell: bool = False) -> bool:
        iterator = iter(batch)
        stop_for_shell = False
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(args.workers, 6))) as executor:
            futures = {}
            def submit_one() -> None:
                if RATE_LIMITED.is_set() or stop_for_shell:
                    return
                entry = next(iterator, None)
                if entry is not None:
                    futures[executor.submit(capture, {**previous.get(entry["route"], {}), **entry}, args.refresh)] = entry
            for _ in range(min(args.workers, 6)):
                submit_one()
            while futures:
                completed, _ = concurrent.futures.wait(futures, return_when=concurrent.futures.FIRST_COMPLETED)
                for future in completed:
                    futures.pop(future)
                    result = future.result()
                    records = {p["route"]: p for p in manifest["pages"]}
                    records[result["route"]] = result
                    manifest["pages"] = list(records.values())
                    if result.get("status") == 429:
                        manifest["rate_limit"] = {"observed_at": result["attempted_at"], "retry_after": result.get("retry_after"), "source_url": result["source_url"], "action": "Stopped all new requests. Resume manually after the server-specified delay; if absent, allow a substantial cooldown."}
                    if stop_on_guide_shell and result.get("content_kind") == "metadata_shell":
                        stop_for_shell = True
                        manifest["guide_source_boundary"] = "Individual guide URLs return metadata-only HTML with an empty application root. Further HTML-only guide requests were stopped; HTTP 200 is not body-content capture. Guide detail bodies require the official client data API, otherwise retain official links."
                    write_manifest(manifest)
                    print(json.dumps({"event": "page", "done": len(manifest["pages"]), "route": result["route"], "status": result.get("status"), "bytes": result.get("bytes"), "error": result.get("error")}, ensure_ascii=False), flush=True)
                    submit_one()
        return not RATE_LIMITED.is_set()

    if not run(queue):
        manifest["complete"] = False
        write_manifest(manifest)
        return
    done = {e["route"] for e in manifest["pages"]}
    found = discovered_links(manifest["pages"])
    guide_links = [e for route, e in found.items() if GUIDE_DETAIL.fullmatch(route)]
    manifest["discovered_public_guides"] = guide_links
    core_links = [e for route, e in found.items() if route in EXPLANATORY_ROUTES and route not in done]
    print(json.dumps({"event": "linked_inventory", "extra_explanatory_pages": len(core_links), "individual_guides": len(guide_links)}, ensure_ascii=False), flush=True)
    write_manifest(manifest)
    if core_links:
        if not run(core_links):
            manifest["complete"] = False
            write_manifest(manifest)
            return
    if args.include_guides:
        # Include prior failures again, but cached successful pages need no request.
        run(guide_links, stop_on_guide_shell=True)
    successes = {e["route"] for e in manifest["pages"] if e.get("status") == 200 and not e.get("error")}
    manifest["complete"] = not any(e.get("error") for e in manifest["pages"]) and not RATE_LIMITED.is_set()
    manifest["content_complete"] = manifest["complete"] and all(e.get("content_available") for e in manifest["pages"])
    rendered = {e["route"] for e in manifest["pages"] if e.get("content_available") and not e.get("error")}
    manifest["core_content_complete"] = all(e["route"] in rendered for e in queue)
    manifest["individual_guides_captured"] = args.include_guides and all(e["route"] in rendered for e in guide_links)
    write_manifest(manifest)
    print(json.dumps({"event": "complete", "counts": manifest["counts"], "individual_guides": len(guide_links), "captured_guides": args.include_guides}), flush=True)
    if CLIENT is not None:
        CLIENT.close()


if __name__ == "__main__":
    main()
