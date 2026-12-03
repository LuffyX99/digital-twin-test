import json
import logging
import re
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


logger = logging.getLogger(__name__)
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
ENTITY_ID_PATTERN = re.compile(r"^Q[1-9]\d*$")


class CollegeDirectoryError(RuntimeError):
    pass


def _request_json(params):
    url = f"{WIKIDATA_API}?{urlencode(params)}"
    request = Request(url, headers={"User-Agent": "SmartCampusDigitalTwin/1.0"})
    try:
        with urlopen(request, timeout=8) as response:
            return json.load(response)
    except (URLError, TimeoutError, json.JSONDecodeError) as error:
        logger.warning("Wikidata request failed: %s", error)
        raise CollegeDirectoryError("College directory is temporarily unavailable.") from error


def _claim_values(entity, property_id):
    values = []
    for claim in entity.get("claims", {}).get(property_id, []):
        value = claim.get("mainsnak", {}).get("datavalue", {}).get("value")
        if isinstance(value, str) and value.startswith(("https://", "http://")):
            values.append(value)
    return list(dict.fromkeys(values))


def search_colleges(query, limit=10):
    query = query.strip()
    if len(query) < 2:
        return []

    results = _request_json({
        "action": "wbsearchentities",
        "search": query[:160],
        "language": "en",
        "format": "json",
        "type": "item",
        "limit": min(max(limit, 1), 10),
    }).get("search", [])
    entity_ids = [
        item["id"] for item in results
        if isinstance(item.get("id"), str) and ENTITY_ID_PATTERN.fullmatch(item["id"])
    ]
    entities = {}
    if entity_ids:
        entities = _request_json({
            "action": "wbgetentities",
            "ids": "|".join(entity_ids),
            "props": "claims",
            "languages": "en",
            "format": "json",
        }).get("entities", {})

    colleges = []
    for item in results:
        entity_id = item.get("id")
        if entity_id not in entities or not ENTITY_ID_PATTERN.fullmatch(entity_id or ""):
            continue
        entity = entities[entity_id]
        colleges.append({
            "entity_id": entity_id,
            "name": item.get("label") or entity_id,
            "description": item.get("description") or "",
            "directory_url": f"https://www.wikidata.org/wiki/{entity_id}",
            "official_websites": _claim_values(entity, "P856"),
            "directory_source": "Wikidata (secondary discovery source)",
            "verification_status": "Not independently verified",
        })
    return colleges


def get_college(entity_id):
    if not isinstance(entity_id, str) or not ENTITY_ID_PATTERN.fullmatch(entity_id):
        return None
    result = _request_json({
        "action": "wbgetentities",
        "ids": entity_id,
        "props": "labels|descriptions|claims",
        "languages": "en",
        "format": "json",
    })
    entity = result.get("entities", {}).get(entity_id)
    if not entity or entity.get("missing") is not None:
        return None

    label = entity.get("labels", {}).get("en", {}).get("value", entity_id)
    description = entity.get("descriptions", {}).get("en", {}).get("value", "")
    return {
        "entity_id": entity_id,
        "name": label,
        "description": description,
        "directory_url": f"https://www.wikidata.org/wiki/{entity_id}",
        "official_websites": _claim_values(entity, "P856"),
        "directory_source": "Wikidata (secondary discovery source)",
        "verification_status": "Not independently verified",
    }
