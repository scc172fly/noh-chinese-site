#!/usr/bin/env python3
"""Offline semantic audit of the bounded public-guide snapshot and its HTML."""
from __future__ import annotations

import collections
import datetime as dt
import json
import re
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from lxml import html

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def source_icon(entity):
    value = entity.get("icon") or entity.get("portrait") or ""
    if isinstance(value, list):
        value = value[0] if value else ""
    return urljoin("https://gamedata.juvio.com/", value) if value else ""


def canonical_route(href):
    path = urlsplit(href or "").path.rstrip("/")
    return path.removeprefix("/zh-hans") or "/"


def main():
    guides = load(ROOT / "reports/guide-manifest.json")
    crawl = load(ROOT / "reports/crawl-manifest.json")
    data = load(ROOT / "source/gamedata.json")
    hero_id = {x["id"]: x for x in data["heroes"]}
    hero_name = {x["name"]: x for x in data["heroes"]}
    item_id = {x["id"]: x for x in data["items"]}
    item_name = {x["name"]: x for x in data["items"]}
    abilities = {x["name"]: x for x in data["abilities"]}
    pages = {x["route"]: x for x in crawl["pages"]}
    expected = {x["route"].rsplit("/", 1)[-1] for x in crawl["discovered_public_guides"]}
    routes = {"heroes": {}, "items": {}}
    errors = []
    counts = collections.Counter()
    conflicts = []
    unresolved = collections.Counter()
    unlinked = collections.Counter()

    def error(gid, check, detail):
        errors.append({"id": gid, "check": check, "detail": detail})

    # Resolve entity IDs from the official SSR detail-page icons. This checks
    # generated links against the captured site rather than repeating its slug
    # implementation, including the tier-item and punctuation edge cases.
    for route, record in pages.items():
        kind = next((k for k in routes if route.startswith("/learnatorium/" + k + "/")), None)
        if not kind or not record.get("content_available"):
            continue
        tree = html.fromstring((ROOT / record["file"]).read_bytes())
        icons = tree.xpath('//img[contains(concat(" ",normalize-space(@class)," ")," hero-detail-icon ")]/@src')
        if icons:
            match = re.search(r"/" + kind + r"/(\d+)/", icons[0])
            if match:
                routes[kind][int(match.group(1))] = route

    good = {gid: record for gid, record in guides["guides"].items() if record.get("state") == "ok"}
    excluded = {gid for gid, record in guides["guides"].items() if record.get("state") == "excluded"}
    if set(good) | excluded != expected:
        error("inventory", "snapshot_complete", {"missing": sorted(expected - set(good) - excluded), "unexpected": sorted((set(good) | excluded) - expected)})
    for gid, record in good.items():
        counts["guides"] += 1
        guide = load(ROOT / record["data_file"])["guide"]["guide"]
        raw = (ROOT / record["file"]).read_text(encoding="utf-8")
        tree = html.fromstring(raw)
        if guide.get("id") != gid or guide.get("isHidden") or guide.get("isDeleted"):
            error(gid, "public_identity", "Guide ID mismatch, hidden guide, or deleted guide.")
        author = tree.xpath('string(//*[@data-preserve="author"])')
        if author == str(guide.get("authorName") or "Unknown author"):
            counts["authors_preserved"] += 1
        else:
            error(gid, "author", {"source": guide.get("authorName"), "rendered": author})
        account = str(guide.get("authorAccountId") or "")
        if account and account in raw:
            error(gid, "account_id", "Public HTML contains an account identifier.")
        else:
            counts["private_account_ids_absent"] += 1
        if tree.xpath('//form|//iframe|//*[@onclick or @onload or @onerror]'):
            error(gid, "safe_html", "Unexpected form, iframe, or executable event attribute.")
        for node in tree.iter():
            if not isinstance(node.tag, str):
                continue
            if any(key.lower().startswith("on") for key in node.attrib):
                error(gid, "safe_html", "Executable event attribute.")
            if any(str(node.get(key) or "").lstrip().lower().startswith("javascript:") for key in ("href", "src")):
                error(gid, "safe_html", "Executable URL.")
        for script in tree.xpath("//script"):
            if script.get("type") != "application/json" or script.get("id") != "guide-metadata":
                error(gid, "safe_html", "Unexpected script.")
            elif set(json.loads(script.text or "{}")) != {"authorName"}:
                error(gid, "metadata_fields", "Metadata contains fields other than the public author display name.")

        hero = hero_id.get(guide.get("heroId")) or hero_name.get(guide.get("heroName"))
        if not hero:
            error(gid, "hero_identity", guide.get("heroName"))
            continue
        expected_route = routes["heroes"].get(hero["id"])
        hero_links = tree.xpath('//header[contains(@class,"zh-guide-heading")]//a/@href')
        hero_images = tree.xpath('//img[contains(@class,"zh-guide-hero-icon")]/@src')
        if len(hero_links) != 1 or canonical_route(hero_links[0]) != expected_route:
            error(gid, "hero_route", {"expected": expected_route, "actual": hero_links})
        elif hero_images != [source_icon(hero)]:
            error(gid, "hero_icon", hero_images)
        else:
            counts["hero_routes_verified"] += 1
        if expected_route:
            index = expected_route.replace("/learnatorium/heroes/", "/guides/heroes/")
            back = tree.xpath('//article[contains(@class,"zh-guide-detail")]/a/@href')
            if len(back) != 1 or canonical_route(back[0]) != index or index not in pages:
                error(gid, "hero_guide_index", back)

        levels = guide.get("levelGuide") or []
        skill_rows = tree.xpath('//table[contains(@class,"zh-skill-table")]/tbody/tr')
        if levels:
            counts["skill_tables"] += 1
            if len(skill_rows) != 5:
                error(gid, "skill_rows", len(skill_rows))
            else:
                columns = [row.xpath("./td") for row in skill_rows]
                if any(len(row) != max(25, len(levels)) for row in columns):
                    error(gid, "skill_columns", [len(row) for row in columns])
                else:
                    for level, source_slot in enumerate(levels):
                        active = [slot for slot, row in enumerate(columns) if "active" in (row[level].get("class") or "").split()]
                        expected_slot = [source_slot] if source_slot in range(5) else []
                        if active != expected_slot or source_slot not in (-1, 0, 1, 2, 3, 4):
                            error(gid, "skill_choice", {"level": level + 1, "source": source_slot, "active": active})
                        else:
                            counts["skill_levels_verified"] += 1
                            counts["unassigned_skill_levels"] += source_slot == -1
                    for slot in range(4):
                        inventory = hero.get("inventory" + str(slot)) or []
                        internal = inventory[0] if isinstance(inventory, list) and inventory else inventory
                        ability = abilities.get(internal, {})
                        actual = skill_rows[slot].xpath("./th/img/@src")
                        expected_icon = [source_icon(ability)] if source_icon(ability) else []
                        if actual != expected_icon:
                            error(gid, "skill_identity", {"slot": slot, "expected": expected_icon, "actual": actual})

        categories = guide.get("itemCategories") or []
        rendered_categories = tree.xpath('//section[contains(concat(" ",normalize-space(@class)," ")," zh-guide-category ")]')
        if len(rendered_categories) != len(categories):
            error(gid, "item_categories", {"source": len(categories), "rendered": len(rendered_categories)})
        for category, rendered in zip(categories, rendered_categories):
            names, ids = category.get("items") or [], category.get("itemIds") or []
            cards = rendered.xpath('./ul/li[contains(@class,"zh-guide-item")]')
            if len(cards) != max(len(names), len(ids)):
                error(gid, "item_count", {"source_names": len(names), "source_ids": len(ids), "rendered": len(cards)})
            for position, card in enumerate(cards):
                internal = names[position] if position < len(names) else ""
                number = ids[position] if position < len(ids) else None
                by_name, by_id = item_name.get(internal), item_id.get(number)
                if by_name and by_id and by_name["name"] != by_id["name"]:
                    conflicts.append({"id": gid, "internal_name": internal, "numeric_id": number, "numeric_id_name": by_id["name"], "resolution": "Matched the official viewer: internal item name takes precedence."})
                entity = by_name or by_id
                counts["item_entries_verified"] += 1
                if not entity:
                    unresolved[internal or str(number)] += 1
                    if not card.xpath('.//code[@data-preserve="entity-id"]'):
                        error(gid, "legacy_item", internal or number)
                    continue
                if card.xpath('.//img/@src') != ([source_icon(entity)] if source_icon(entity) else []):
                    error(gid, "item_identity", {"item": entity["name"], "position": position})
                actual = [canonical_route(x) for x in card.xpath('.//a/@href')]
                route = routes["items"].get(entity["id"])
                if route:
                    if actual != [route]:
                        error(gid, "item_route", {"item": entity["name"], "expected": route, "actual": actual})
                    else:
                        counts["item_routes_verified"] += 1
                else:
                    unlinked[entity["name"]] += 1
                    if actual:
                        error(gid, "item_route", {"item": entity["name"], "unexpected_link": actual})
        page = pages.get(record["route"], {})
        if page.get("file") != record["file"] or page.get("content_kind") != "api-rendered" or not page.get("content_available") or page.get("error"):
            error(gid, "main_manifest", "Current route is not linked to its available API-rendered content.")

    report = {"updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
              "passed": not errors, "expected_guides": len(expected), "excluded_guides": len(excluded),
              "counts": dict(counts), "official_ssr_entity_routes": {k: len(v) for k, v in routes.items()},
              "unlinked_known_items": dict(unlinked), "unresolved_item_references": dict(unresolved),
              "source_item_identifier_conflicts": conflicts, "errors": errors}
    path = ROOT / "reports/guide-audit.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)
    print(json.dumps({"passed": report["passed"], "counts": report["counts"], "errors": len(errors), "source_conflicts": len(conflicts)}, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
