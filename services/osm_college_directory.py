import json
import logging
import threading
import time
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


logger = logging.getLogger(__name__)
NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "DigitalTwinSmartCampus/1.0 (OpenStreetMap directory sync)"
MAX_RESULTS = 50
_request_lock = threading.Lock()
_last_request_at = 0.0


class OpenStreetMapDirectoryError(RuntimeError):
    pass


def fetch_bengaluru_colleges():
    params = urlencode({
        "format": "jsonv2",
        "q": "colleges in Bengaluru, Karnataka, India",
        "limit": MAX_RESULTS,
        "addressdetails": 1,
        "extratags": 1,
    })
    request = Request(
        f"{NOMINATIM_SEARCH_URL}?{params}",
        headers={"User-Agent": USER_AGENT},
    )
    try:
        global _last_request_at
        with _request_lock:
            wait_seconds = 1.0 - (time.monotonic() - _last_request_at)
            if wait_seconds > 0:
                time.sleep(wait_seconds)
            _last_request_at = time.monotonic()
            with urlopen(request, timeout=15) as response:
                results = json.load(response)
    except (URLError, TimeoutError, json.JSONDecodeError) as error:
        logger.warning("OpenStreetMap college lookup failed: %s", error)
        raise OpenStreetMapDirectoryError(
            "OpenStreetMap is temporarily unavailable. Try again later.",
        ) from error
    if not isinstance(results, list):
        raise OpenStreetMapDirectoryError(
            "OpenStreetMap returned an unexpected college directory response.",
        )

    colleges = []
    seen = set()
    for item in results:
        if not isinstance(item, dict):
            continue
        address = item.get("address") or {}
        city_parts = (
            address.get("city", ""),
            address.get("city_district", ""),
            address.get("state_district", ""),
        )
        if not any("bengaluru" in part.casefold() for part in city_parts if part):
            continue
        if item.get("category") != "amenity" or item.get("type") not in {"college", "university"}:
            continue
        name = (item.get("name") or "").strip()
        if not name or any(term in name.casefold() for term in ("hostel", "training center", "training centre")):
            continue
        osm_type = item.get("osm_type")
        osm_id = item.get("osm_id")
        if osm_type not in {"node", "way", "relation"} or not isinstance(osm_id, int):
            continue
        identity = (osm_type, osm_id)
        if identity in seen:
            continue
        try:
            latitude = float(item["lat"])
            longitude = float(item["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if not 12.6 <= latitude <= 13.3 or not 77.3 <= longitude <= 78.1:
            continue
        licence = item.get("licence") or ""
        if "OpenStreetMap" not in licence or "ODbL" not in licence:
            continue

        extra_tags = item.get("extratags") or {}
        seen.add(identity)
        colleges.append({
            "name": name,
            "address": item.get("display_name", ""),
            "city": "Bengaluru",
            "state": address.get("state") or "Karnataka",
            "country": address.get("country") or "India",
            "latitude": latitude,
            "longitude": longitude,
            "osm_type": osm_type,
            "osm_id": osm_id,
            "location_source_url": f"https://www.openstreetmap.org/{osm_type}/{osm_id}",
            "website": extra_tags.get("contact:website") or extra_tags.get("website"),
            "contact_phone": extra_tags.get("contact:phone") or extra_tags.get("phone"),
            "contact_email": extra_tags.get("contact:email") or extra_tags.get("email"),
            "licence": licence,
        })
    return colleges
