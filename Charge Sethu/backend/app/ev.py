import math, re, time, datetime as dt
import httpx
from . import config, db, calendar_sync

IST = db.IST
SEED_CHARGER_IDS = {f"c{i}" for i in range(1, 18)}

_last_provider_call = {}
_route_cache = {}
_ocm_cache = {}
_overpass_cache = {}


def now_ist():
    return dt.datetime.now(IST)


def today_str():
    return now_ist().date().isoformat()


# ---------------------------------------------------------------- vehicles
VEHICLES = [
    dict(id="nexon", name="Tata Nexon EV Long Range", battery_kwh=40.5, kwh_per_km=0.150, connectors=["Type2", "CCS2"], ac_kw=7.2, dc_kw=50, voltage_v=320, max_current_a=160),
    dict(id="tiago", name="Tata Tiago EV", battery_kwh=24.0, kwh_per_km=0.115, connectors=["Type2", "CCS2"], ac_kw=7.2, dc_kw=25, voltage_v=320, max_current_a=80),
    dict(id="zs", name="MG ZS EV", battery_kwh=50.3, kwh_per_km=0.165, connectors=["Type2", "CCS2"], ac_kw=7.4, dc_kw=76, voltage_v=400, max_current_a=200),
    dict(id="xuv400", name="Mahindra XUV400", battery_kwh=39.4, kwh_per_km=0.150, connectors=["Type2", "CCS2"], ac_kw=7.2, dc_kw=50, voltage_v=350, max_current_a=150),
    dict(id="atto3", name="BYD Atto 3", battery_kwh=60.5, kwh_per_km=0.175, connectors=["Type2", "CCS2"], ac_kw=7.0, dc_kw=80, voltage_v=400, max_current_a=200),
]
VEH = {v["id"]: v for v in VEHICLES}

# ---------------------------------------------------------------- places (gazetteer; Nominatim is the fallback)
PLACES = {
    "coimbatore": ("Coimbatore", 11.0168, 76.9558, False),
    "ooty": ("Ooty", 11.4102, 76.6950, True),
    "coonoor": ("Coonoor", 11.3530, 76.7959, True),
    "kotagiri": ("Kotagiri", 11.4224, 76.8618, True),
    "mettupalayam": ("Mettupalayam", 11.2990, 76.9380, False),
    "pollachi": ("Pollachi", 10.6609, 77.0048, False),
    "valparai": ("Valparai", 10.3269, 76.9511, True),
    "palani": ("Palani", 10.4500, 77.5200, False),
    "dindigul": ("Dindigul", 10.3673, 77.9803, False),
    "madurai": ("Madurai", 9.9252, 78.1198, False),
    "tiruppur": ("Tiruppur", 11.1085, 77.3411, False),
    "erode": ("Erode", 11.3410, 77.7172, False),
    "salem": ("Salem", 11.6643, 78.1460, False),
    "karur": ("Karur", 10.9601, 78.0766, False),
    "trichy": ("Tiruchirappalli", 10.7905, 78.7047, False),
    "chennai": ("Chennai", 13.0827, 80.2707, False),
    "bengaluru": ("Bengaluru", 12.9716, 77.5946, False),
    "vellore": ("Vellore", 12.9165, 79.1325, False),
    "krishnagiri": ("Krishnagiri", 12.5186, 78.2137, False),
    "hosur": ("Hosur", 12.7409, 77.8253, False),
    "kanchipuram": ("Kanchipuram", 12.8342, 79.7036, False),
    "ambur": ("Ambur", 12.7916, 78.7167, False),
    "dharmapuri": ("Dharmapuri", 12.1211, 78.1582, False),
    "thanjavur": ("Thanjavur", 10.7870, 79.1378, False),
    "kodaikanal": ("Kodaikanal", 10.2381, 77.4892, True),
    "singanallur": ("Singanallur", 10.9985, 77.0310, False),
    "gandhipuram": ("Gandhipuram", 11.0183, 76.9725, False),
    "rs puram": ("RS Puram", 11.0071, 76.9503, False),
    "peelamedu": ("Peelamedu", 11.0250, 77.0021, False),
    "karamadai": ("Karamadai", 11.2400, 76.9600, False),
    "sulur": ("Sulur", 11.0250, 77.1300, False),
}
ALIASES = {
    "udhagamandalam": "ooty",
    "udagamandalam": "ooty",
    "ootacamund": "ooty",
    "bangalore": "bengaluru",
    "tiruchirappalli": "trichy",
    "trichi": "trichy",
    "kovai": "coimbatore",
    "coimbatore city": "coimbatore",
    "madras": "chennai",
}
CITY_CENTER = (11.0168, 76.9558)

CONNECTOR_STANDARDS = {
    "Type2": ["IEC 62196-2 Type 2", "AC Level 2 (Mode 3)"],
    "CCS2": ["IEC 62196-3 CCS Combo 2", "DIN 70121 / ISO 15118 DC"],
    "CHAdeMO": ["CHAdeMO DC Fast"],
}


def _rate_limit(provider, min_interval=0.2):
    now = time.monotonic()
    last = _last_provider_call.get(provider, 0.0)
    wait = min_interval - (now - last)
    if wait > 0:
        time.sleep(wait)
    _last_provider_call[provider] = time.monotonic()


def _http_json(method, url, provider, retries=2, timeout=10, **kwargs):
    """Execute HTTP request with rate limiting, retries, and clean error reporting."""
    last_err = None
    for attempt in range(retries + 1):
        try:
            _rate_limit(provider, 0.15 if attempt == 0 else 0.35 * attempt)
            r = httpx.request(method, url, timeout=timeout, **kwargs)
            if r.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                last_err = f"HTTP {r.status_code}"
                continue
            r.raise_for_status()
            return r.json(), None
        except Exception as e:
            last_err = f"{type(e).__name__}: {str(e)[:120]}"
            if attempt >= retries:
                break
    return None, last_err


def find_places(text):
    """Return canonical place keys in order of appearance."""
    t = text.lower()
    hits = []
    for name in list(PLACES) + list(ALIASES):
        for m in re.finditer(r"\b" + re.escape(name) + r"\b", t):
            hits.append((m.start(), ALIASES.get(name, name)))
    hits.sort()
    out = []
    for _, k in hits:
        if not out or out[-1] != k:
            out.append(k)
    return out


def geocode(q):
    key = re.sub(r"^[\s,.;:!?]+|[\s,.;:!?]+$", "", (q or "")).lower()
    if not key:
        return None
    key = ALIASES.get(key, key)
    if key in PLACES:
        n, la, ln, hill = PLACES[key]
        return dict(name=n, lat=la, lng=ln, hill=hill, source="gazetteer", validated=True)
    found = find_places(key)
    if found and len(key.split()) <= 3:
        n, la, ln, hill = PLACES[found[0]]
        return dict(name=n, lat=la, lng=ln, hill=hill, source="gazetteer", validated=True)
    ckey = f"geo:{key}"
    cached, _ = db.cache_get(ckey, max_age_sec=86400 * 7)
    if cached:
        return cached
    data, _ = _http_json(
        "GET",
        "https://nominatim.openstreetmap.org/search",
        provider="nominatim",
        retries=1,
        timeout=6,
        params={"q": q, "format": "json", "limit": 1, "countrycodes": "in"},
        headers=config.UA,
    )
    if data:
        res = dict(name=data[0]["display_name"].split(",")[0], lat=float(data[0]["lat"]), lng=float(data[0]["lon"]), hill=False, source="nominatim", validated=True)
        db.cache_set(ckey, "nominatim", res)
        return res
    return None


# ---------------------------------------------------------------- geometry
def hav(a_lat, a_lng, b_lat, b_lng):
    p = math.pi / 180
    a = math.sin((b_lat - a_lat) * p / 2) ** 2 + math.cos(a_lat * p) * math.cos(b_lat * p) * math.sin((b_lng - a_lng) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(max(0.0, min(1.0, a))))


def _downsample(coords, n=600):
    if len(coords) <= n:
        return coords
    step = (len(coords) - 1) / (n - 1)
    out = [coords[int(round(i * step))] for i in range(n - 1)]
    out.append(coords[-1])
    return out


def cumulative(coords, total_km):
    cum = [0.0]
    for i in range(1, len(coords)):
        cum.append(cum[-1] + hav(coords[i - 1][1], coords[i - 1][0], coords[i][1], coords[i][0]))
    scale = total_km / cum[-1] if cum[-1] else 1.0
    return [c * scale for c in cum]


def point_to_route_km(lat, lng, coords, cum):
    """Return (perpendicular_km, along_km) projected onto the closest road polyline segment."""
    if not coords:
        return 1e9, 0.0
    if len(coords) == 1:
        return hav(lat, lng, coords[0][1], coords[0][0]), 0.0
    cos_lat = math.cos(math.radians(lat))
    kx = 111.320 * cos_lat
    ky = 110.574
    px, py = lng * kx, lat * ky
    best_d2 = 1e18
    best_along = 0.0
    for i in range(len(coords) - 1):
        ax, ay = coords[i][0] * kx, coords[i][1] * ky
        bx, by = coords[i + 1][0] * kx, coords[i + 1][1] * ky
        dx, dy = bx - ax, by - ay
        len2 = dx * dx + dy * dy
        if len2 <= 1e-12:
            t = 0.0
        else:
            t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len2))
        cx, cy = ax + t * dx, ay + t * dy
        d2 = (px - cx) ** 2 + (py - cy) ** 2
        if d2 < best_d2:
            best_d2 = d2
            best_along = cum[i] + t * (cum[i + 1] - cum[i])
    return math.sqrt(best_d2), best_along


# ---------------------------------------------------------------- road routing
def _fetch_google_routes(o, d):
    if not config.GOOGLE_ROUTES_API_KEY:
        return None, None
    body = {
        "origin": {"location": {"latLng": {"latitude": o["lat"], "longitude": o["lng"]}}},
        "destination": {"location": {"latLng": {"latitude": d["lat"], "longitude": d["lng"]}}},
        "travelMode": "DRIVE",
        "computeAlternativeRoutes": True,
        "polylineEncoding": "GEO_JSON_LINESTRING",
    }
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": config.GOOGLE_ROUTES_API_KEY,
        "X-Goog-FieldMask": "routes.duration,routes.distanceMeters,routes.polyline.geoJsonLinestring",
    }
    data, err = _http_json("POST", "https://routes.googleapis.com/directions/v2:computeRoutes", provider="google_routes", retries=1, timeout=10, json=body, headers=headers)
    if not data or not data.get("routes"):
        return None, err or "No routes from Google Routes API"
    out = []
    for rt in data["routes"][:3]:
        coords = (rt.get("polyline") or {}).get("geoJsonLinestring", {}).get("coordinates") or []
        if len(coords) < 2:
            continue
        dur_s = float(str(rt.get("duration", "0s")).rstrip("s") or 0)
        out.append(dict(coords=_downsample(coords), km=rt["distanceMeters"] / 1000.0, minutes=dur_s / 60.0))
    return (out, None) if out else (None, "Empty geometry from Google Routes API")


def fetch_routes(o, d, hill):
    """Fetch navigable road routes from Google Routes API or OSRM. Never mislabels straight-line fallback as road routing."""
    key = (round(o["lat"], 3), round(o["lng"], 3), round(d["lat"], 3), round(d["lng"], 3))
    if key in _route_cache:
        return _route_cache[key]
    ckey = f"route:{key[0]},{key[1]}->{key[2]},{key[3]}"
    cached, _ = db.cache_get(ckey, max_age_sec=3600)
    if cached:
        res = (cached["routes"], cached["source"], cached["navigable"], cached.get("error"))
        _route_cache[key] = res
        return res

    g_err = None
    if config.GOOGLE_ROUTES_API_KEY:
        g_routes, g_err = _fetch_google_routes(o, d)
        if g_routes:
            res = (g_routes, "google_routes", True, None)
            _route_cache[key] = res
            db.cache_set(ckey, "google_routes", {"routes": g_routes, "source": "google_routes", "navigable": True, "error": None})
            return res

    osrm_data, osrm_err = _http_json(
        "GET",
        f"{config.OSRM_URL}/route/v1/driving/{o['lng']},{o['lat']};{d['lng']},{d['lat']}",
        provider="osrm",
        retries=2,
        timeout=12,
        params={"overview": "full", "geometries": "geojson", "alternatives": "true"},
        headers=config.UA,
    )
    if osrm_data and osrm_data.get("code") == "Ok" and osrm_data.get("routes"):
        routes = [
            dict(coords=_downsample(rt["geometry"]["coordinates"]), km=rt["distance"] / 1000.0, minutes=rt["duration"] / 60.0)
            for rt in osrm_data["routes"][:3]
        ]
        res = (routes, "osrm", True, None)
        _route_cache[key] = res
        db.cache_set(ckey, "osrm", {"routes": routes, "source": "osrm", "navigable": True, "error": None})
        return res

    # Honest straight-line fallback explicitly flagged as non-navigable
    n = 60
    coords = []
    straight_km = hav(o["lat"], o["lng"], d["lat"], d["lng"])
    for i in range(n + 1):
        t = i / n
        bow = math.sin(math.pi * t) * 0.02 * straight_km / 100.0
        coords.append([o["lng"] + (d["lng"] - o["lng"]) * t + bow, o["lat"] + (d["lat"] - o["lat"]) * t])
    km = straight_km * 1.2
    err_msg = osrm_err or g_err or "Routing service unavailable"
    fallback = [dict(coords=coords, km=km, minutes=km / (32 if hill else 45) * 60.0)]
    return fallback, "unavailable_fallback", False, err_msg


# ---------------------------------------------------------------- chargers, categories, availability & compatibility
def _provider_lookup():
    return {u["id"]: u["name"] for u in db.rows("SELECT id, name FROM users")}


def _classify_category(c):
    src = c.get("source") or "community"
    if src in ("ocm", "osm"):
        return "unverified_external"
    if src == "commercial":
        return "public_commercial"
    name_l = (c.get("name") or "").lower()
    if any(k in name_l for k in ("courtyard", "homestay", "home", "house", "villa", "apartment", "residency")):
        return "verified_residential"
    return "community"


def _availability_info(c, today=None, now_h=None):
    src = c.get("source") or "community"
    if src in ("ocm", "osm"):
        ext = c.get("ext_operational")
        if ext is False:
            return "unavailable", "externally_sourced", "External directory reports station not operational"
        if ext is True:
            return "unknown", "externally_sourced", "External directory reports operational (live slot occupancy unknown)"
        return "unknown", "unknown", "External directory listing — live availability unknown"

    if c.get("status") != "approved":
        return "unavailable", "provider_reported", f"Listing status is {c.get('status') or 'pending'}"

    today = today or today_str()
    now_h = now_ist().hour if now_h is None else now_h
    slots = slots_for(c, today)
    cal_live = bool(calendar_sync.configured() and c.get("calendar_id"))
    avail_src = "live" if cal_live else "provider_reported"
    open_from = int(c.get("open_from") or 0)
    open_to = int(c.get("open_to") or 24)
    future_free = [s for s in slots if s["available"]]
    curr = next((s for s in slots if s["hour"] == now_h), None)

    if now_h < open_from or now_h >= open_to:
        if future_free:
            return "available", avail_src, f"Opens at {hour_label(future_free[0]['hour'])} ({len(future_free)} slots today)"
        return "unavailable", avail_src, f"Closed now (open {hour_label(open_from)}–{hour_label(open_to)})"
    if curr and curr["reason"] not in ("booked", "host_busy"):
        rem = len(future_free) + (1 if curr["reason"] == "past" else 0)
        return "available", avail_src, f"Open now ({rem} available window{'s' if rem != 1 else ''} remaining today)"
    if future_free:
        return "occupied", avail_src, f"Busy this hour; next free slot at {future_free[0]['label']}"
    return "occupied", avail_src, "All remaining hours today are booked"


def effective_kw(c, veh):
    if not c.get("power_kw") or not c.get("kind"):
        return None
    cap = veh["dc_kw"] if c["kind"] == "DC" else veh["ac_kw"]
    return round(min(float(c["power_kw"]), cap), 1)


def serialize(c, veh=None, host_view=False, providers=None, today=None, now_h=None, include_availability=True):
    out = dict(c)
    if not host_view:
        out.pop("calendar_id", None)
    src = c.get("source") or "community"
    is_external = src in ("ocm", "osm")
    is_seed = c.get("id") in SEED_CHARGER_IDS

    out["bookable"] = (not is_external) and c.get("status", "approved") == "approved"
    out["category"] = _classify_category(c)
    out["charger_type"] = "residential" if src == "community" else "public"
    out["verification_status"] = (
        "unverified_external" if is_external
        else "verified_provider" if c.get("status", "approved") == "approved"
        else "pending_verification"
    )
    out["data_origin"] = (
        "open_charge_map" if src == "ocm"
        else "osm_overpass" if src == "osm"
        else "demo_seed" if is_seed
        else "host_submitted"
    )
    out["is_emergency_ready"] = bool((not is_external) and c.get("open_from") == 0 and c.get("open_to") == 24)
    out["provider_name"] = c.get("provider_name") or (providers.get(c.get("host_id")) if providers and c.get("host_id") else None)
    out["num_connectors"] = c.get("num_connectors") if c.get("num_connectors") is not None else (1 if not is_external else None)
    out["standards"] = CONNECTOR_STANDARDS.get(c.get("connector"))
    out["rating"] = float(c["rating"]) if (c.get("rating") is not None and float(c["rating"]) > 0) else None
    out["last_updated"] = c.get("last_updated") or c.get("created_at")

    # Honest pricing provenance (never invent price for external listings)
    if c.get("price") is None:
        out["price"] = None
        out["pricing_source"] = "unavailable"
    else:
        out["price"] = float(c["price"])
        out["pricing_source"] = "externally_sourced" if is_external else ("simulated" if is_seed else "provider_reported")

    if include_availability:
        av_status, av_src, av_note = _availability_info(c, today=today, now_h=now_h)
        out["availability_status"] = av_status
        out["availability_source"] = av_src
        out["availability_note"] = av_note
    else:
        out["availability_status"] = "unknown" if is_external else "provider_reported"
        out["availability_source"] = "unknown" if is_external else "provider_reported"
        out["availability_note"] = None

    if veh:
        conn = c.get("connector")
        p_kw = c.get("power_kw")
        kind = c.get("kind")
        if not conn or not p_kw or float(p_kw) <= 0 or not kind:
            out["compatible"] = False
            out["compatibility_status"] = "unverified"
            out["compatibility_reason"] = "Technical specification incomplete (connector or kW rating unavailable)"
            out["eff_kw"] = None
        elif conn not in veh["connectors"]:
            out["compatible"] = False
            out["compatibility_status"] = "incompatible"
            out["compatibility_reason"] = f"{conn} is incompatible with {veh['name']} ({', '.join(veh['connectors'])})"
            out["eff_kw"] = 0.0
        else:
            out["compatible"] = True
            out["compatibility_status"] = "compatible"
            out["compatibility_reason"] = f"Verified compatible ({conn}, up to {effective_kw(c, veh)} kW for {veh['name']})"
            out["eff_kw"] = effective_kw(c, veh)
    return out


def list_chargers(vehicle_id=None, connector=None, max_price=None, kind=None, near=None, status="approved",
                  compatible_only=False, category=None, available_only=False, limit=None, include_availability=True):
    sql, args = "SELECT c.*, u.name AS provider_name FROM chargers c LEFT JOIN users u ON u.id=c.host_id", []
    if status:
        sql += " WHERE c.status=?"
        args.append(status)
    items = db.rows(sql, args)
    veh = VEH.get(vehicle_id)
    today = today_str()
    now_h = now_ist().hour
    out = []
    for c in items:
        if connector and (c.get("connector") or "").lower() != connector.lower():
            continue
        if kind and (c.get("kind") or "").lower() != kind.lower():
            continue
        if max_price is not None and (c.get("price") is None or c["price"] > max_price):
            continue
        s = serialize(c, veh, today=today, now_h=now_h, include_availability=include_availability)
        if compatible_only and veh and not s.get("compatible"):
            continue
        if category and s["category"] != category:
            continue
        if available_only and s["availability_status"] != "available":
            continue
        if near:
            s["distance_km"] = round(hav(near[0], near[1], c["lat"], c["lng"]), 1)
            s["distance_from_user_km"] = s["distance_km"]
        out.append(s)
    if near:
        out.sort(key=lambda x: x["distance_km"])
    return out[:limit] if limit else out


# ---------------------------------------------------------------- external directories (OCM + Overpass)
OCM_TYPES = {25: ("Type2", "AC"), 1036: ("Type2", "AC"), 33: ("CCS2", "DC"), 2: ("CHAdeMO", "DC")}


def _parse_ocm_price(usage_cost):
    if not usage_cost or not isinstance(usage_cost, str):
        return None
    if re.search(r"\bfree\b", usage_cost, re.I):
        return 0.0
    m = re.search(r"(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)\s*(?:/|per)?\s*kwh", usage_cost, re.I)
    if m:
        return float(m.group(1))
    return None


def ocm_near(lat, lng, radius=25, max_results=50, offset=0):
    """Query Open Charge Map with caching, pagination, and honest metadata (never invents missing price/kW)."""
    if not config.OCM_API_KEY:
        return [], "OCM_API_KEY not configured"
    r_km = int(max(5, min(100, round(radius))))
    key = (round(lat, 2), round(lng, 2), r_km, max_results, offset)
    if key in _ocm_cache and time.time() - _ocm_cache[key][0] < 900:
        return _ocm_cache[key][1], None
    ckey = f"ocm:{key[0]},{key[1]}:r{r_km}:m{max_results}:o{offset}"
    cached, fetched_at = db.cache_get(ckey, max_age_sec=1800)
    if cached is not None:
        _ocm_cache[key] = (time.time(), cached)
        return cached, None

    params = {
        "output": "json", "latitude": lat, "longitude": lng, "distance": r_km, "distanceunit": "KM",
        "maxresults": max_results, "compact": "false", "verbose": "false", "countrycode": "IN",
    }
    if offset > 0:
        params["offset"] = offset
    data, err = _http_json(
        "GET",
        "https://api.openchargemap.io/v3/poi/",
        provider="ocm",
        retries=2,
        timeout=10,
        headers={**config.UA, "X-API-Key": config.OCM_API_KEY},
        params=params,
    )
    if err or not isinstance(data, list):
        return [], err or "Invalid OCM response"

    now_iso = now_ist().isoformat(timespec="seconds")
    out = []
    for p in data:
        a = p.get("AddressInfo") or {}
        if a.get("Latitude") is None or a.get("Longitude") is None:
            continue
        best = None
        total_pts = p.get("NumberOfPoints")
        for cn in p.get("Connections") or []:
            t = OCM_TYPES.get(cn.get("ConnectionTypeID"))
            kw = cn.get("PowerKW")
            if t:
                score = (float(kw) if kw else 0.0) + 1.0
                if best is None or score > best[3]:
                    best = (t[0], t[1], float(kw) if kw else None, score)
        op = p.get("OperatorInfo") or {}
        st = p.get("StatusType") or {}
        addr_parts = [x for x in (a.get("AddressLine1"), a.get("Town"), a.get("StateOrProvince")) if x]
        out.append(dict(
            id=f"ocm_{p['ID']}",
            host_id=None,
            provider_name=op.get("Title") or None,
            name=a.get("Title") or "Public charging station",
            city=a.get("Town") or "",
            address=", ".join(addr_parts),
            lat=float(a["Latitude"]),
            lng=float(a["Longitude"]),
            connector=best[0] if best else None,
            kind=best[1] if best else None,
            power_kw=best[2] if best else None,
            num_connectors=int(total_pts) if total_pts else (len(p.get("Connections") or []) or None),
            price=_parse_ocm_price(p.get("UsageCost")),
            status="approved",
            source="ocm",
            ext_operational=st.get("IsOperational"),
            rating=None,
            amenities=p.get("UsageCost") or "External listing from Open Charge Map",
            open_from=0,
            open_to=24,
            last_updated=p.get("DateLastStatusUpdate") or p.get("DateLastVerified") or now_iso,
        ))
    _ocm_cache[key] = (time.time(), out)
    db.cache_set(ckey, "ocm", out)
    return out, None


def overpass_bbox(south, west, north, east):
    """Query OpenStreetMap Overpass for real amenity=charging_station nodes/ways in a bounding box."""
    if not config.OVERPASS_ENABLED:
        return [], "Overpass disabled"
    key = (round(south, 2), round(west, 2), round(north, 2), round(east, 2))
    if key in _overpass_cache and time.time() - _overpass_cache[key][0] < 1800:
        return _overpass_cache[key][1], _overpass_cache[key][2]
    ckey = f"osm:{key[0]},{key[1]},{key[2]},{key[3]}"
    cached, fetched_at = db.cache_get(ckey, max_age_sec=3600)
    if cached is not None:
        _overpass_cache[key] = (time.time(), cached, None)
        return cached, None

    q = f'[out:json][timeout:6];nwr["amenity"="charging_station"]({key[0]},{key[1]},{key[2]},{key[3]});out center;'
    data, err = _http_json(
        "POST",
        config.OVERPASS_URL,
        provider="overpass",
        retries=0,
        timeout=6,
        data={"data": q},
        headers={**config.UA, "Accept": "application/json"},
    )
    if err or not isinstance(data, dict):
        # Cache negative result briefly (2 min) so rapid consecutive clicks don't hammer Overpass
        _overpass_cache[key] = (time.time() - 1680, [], err or "Overpass unavailable")
        return [], err or "Overpass unavailable"

    now_iso = now_ist().isoformat(timespec="seconds")
    out = []
    for el in data.get("elements") or []:
        tags = el.get("tags") or {}
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lng = el.get("lon") or (el.get("center") or {}).get("lon")
        if lat is None or lng is None:
            continue
        conn, kind, p_kw = None, None, None
        if any(k in tags for k in ("socket:type2_combo", "socket:ccs", "socket:ccs2")):
            conn, kind = "CCS2", "DC"
        elif "socket:chademo" in tags:
            conn, kind = "CHAdeMO", "DC"
        elif "socket:type2" in tags:
            conn, kind = "Type2", "AC"
        for kw_key in ("socket:type2_combo:output", "socket:ccs:output", "socket:type2:output", "capacity:output"):
            if tags.get(kw_key):
                m = re.search(r"(\d+(?:\.\d+)?)", str(tags[kw_key]))
                if m:
                    p_kw = float(m.group(1))
                    break
        cap = None
        if tags.get("capacity") and str(tags["capacity"]).isdigit():
            cap = int(tags["capacity"])
        out.append(dict(
            id=f"osm_{el['type']}_{el['id']}",
            host_id=None,
            provider_name=tags.get("operator") or tags.get("brand") or None,
            name=tags.get("name") or tags.get("operator") or "Public OSM Charging Station",
            city=tags.get("addr:city") or tags.get("addr:town") or "",
            address=", ".join(x for x in (tags.get("addr:street"), tags.get("addr:city")) if x),
            lat=float(lat),
            lng=float(lng),
            connector=conn,
            kind=kind,
            power_kw=p_kw,
            num_connectors=cap,
            price=0.0 if tags.get("fee") == "no" else None,
            status="approved",
            source="osm",
            ext_operational=None,
            rating=None,
            amenities="OpenStreetMap public charging directory record",
            open_from=0,
            open_to=24,
            last_updated=now_iso,
        ))
    _overpass_cache[key] = (time.time(), out, None)
    db.cache_set(ckey, "overpass", out)
    return out, None


def _norm_name(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def deduplicate_chargers(items):
    """Deduplicate stations across internal DB, OCM, and OSM using IDs, coordinates (~80m), and normalized names."""
    seen_ids = set()
    kept = []
    for c in items:
        cid = c.get("id")
        if cid in seen_ids:
            continue
        nm = _norm_name(c.get("name"))
        dup = False
        for k in kept:
            d_km = hav(c["lat"], c["lng"], k["lat"], k["lng"])
            if d_km <= 0.08 or (d_km <= 0.35 and nm and nm == _norm_name(k.get("name"))):
                dup = True
                break
        if not dup:
            seen_ids.add(cid)
            kept.append(c)
    return kept


def build_corridor_segments(coords, total_km, step_km=40.0, max_segments=12):
    """Sample geographic search segments along the entire route from origin through intermediate towns to destination."""
    if not coords:
        return []
    cum = cumulative(coords, total_km)
    n_seg = min(max_segments, max(2, int(math.ceil(total_km / step_km)) + 1))
    targets = [total_km * i / (n_seg - 1) for i in range(n_seg)]
    segments = []
    idx = 0
    for i, target in enumerate(targets):
        while idx < len(cum) - 1 and cum[idx] < target:
            idx += 1
        lng, lat = coords[idx]
        segments.append(dict(index=i, lat=round(lat, 4), lng=round(lng, 4), along_km=round(cum[idx], 1)))
    return segments


def discover_corridor_chargers(route_coords, total_km, vehicle_id=None, corridor_km=None, limit=100, offset=0,
                               origin_coords=None, include_external=True):
    """Discover, deduplicate, categorize, and annotate all stations along a route corridor."""
    corridor = float(corridor_km if corridor_km is not None else config.DEFAULT_CORRIDOR_KM)
    corridor = max(1.0, min(50.0, corridor))
    veh = VEH.get(vehicle_id) if vehicle_id else None
    cum = cumulative(route_coords, total_km)
    segments = build_corridor_segments(route_coords, total_km)
    today = today_str()
    now_h = now_ist().hour

    internal_rows = db.rows("SELECT c.*, u.name AS provider_name FROM chargers c LEFT JOIN users u ON u.id=c.host_id WHERE c.status='approved'")
    pool = list(internal_rows)
    sources_status = {
        "internal_db": {"status": "ok", "count": len(internal_rows)},
        "open_charge_map": {"status": "skipped", "count": 0, "message": "OCM_API_KEY not configured"},
        "osm_overpass": {"status": "skipped", "count": 0, "message": "Disabled"},
    }

    if include_external:
        ocm_raw = []
        ocm_errs = []
        if config.OCM_API_KEY:
            for seg in segments:
                pts, err = ocm_near(seg["lat"], seg["lng"], radius=max(corridor, 20.0), max_results=50)
                ocm_raw.extend(pts)
                if err:
                    ocm_errs.append(err)
            sources_status["open_charge_map"] = {
                "status": "ok" if not ocm_errs else ("partial" if ocm_raw else "error"),
                "count": len(ocm_raw),
                "message": "; ".join(dict.fromkeys(ocm_errs)) if ocm_errs else "Live Open Charge Map API",
            }
            pool.extend(ocm_raw)

        if config.OVERPASS_ENABLED:
            lats = [c[1] for c in route_coords]
            lngs = [c[0] for c in route_coords]
            pad_deg = corridor / 111.0
            # Cap single Overpass query span to keep public server healthy; split into route segment boxes if long
            osm_raw = []
            osm_errs = []
            if total_km <= 160:
                pts, err = overpass_bbox(min(lats) - pad_deg, min(lngs) - pad_deg, max(lats) + pad_deg, max(lngs) + pad_deg)
                osm_raw.extend(pts)
                if err:
                    osm_errs.append(err)
            else:
                for seg in segments[::2]:
                    pts, err = overpass_bbox(seg["lat"] - pad_deg, seg["lng"] - pad_deg, seg["lat"] + pad_deg, seg["lng"] + pad_deg)
                    osm_raw.extend(pts)
                    if err:
                        osm_errs.append(err)
                        break  # avoid hammering overloaded Overpass mirrors on failure
            sources_status["osm_overpass"] = {
                "status": "ok" if not osm_errs else ("partial" if osm_raw else "unavailable"),
                "count": len(osm_raw),
                "message": "; ".join(dict.fromkeys(osm_errs)) if osm_errs else "Live OpenStreetMap Overpass API",
            }
            pool.extend(osm_raw)

    unique_pool = deduplicate_chargers(pool)
    origin_pt = origin_coords or (route_coords[0][1], route_coords[0][0])

    discovered = []
    for c in unique_pool:
        off_km, along_km = point_to_route_km(c["lat"], c["lng"], route_coords, cum)
        if off_km > corridor:
            continue
        s = serialize(c, veh, today=today, now_h=now_h, include_availability=True)
        s["along_km"] = round(along_km, 1)
        s["off_km"] = round(off_km, 1)
        s["distance_from_route_km"] = s["off_km"]
        s["detour_km"] = round(off_km * 2.0, 1)
        s["detour_min"] = round((off_km * 2.0) / 35.0 * 60.0)
        s["distance_km"] = round(hav(origin_pt[0], origin_pt[1], c["lat"], c["lng"]), 1)
        s["distance_from_user_km"] = s["distance_km"]
        if veh and s.get("eff_kw"):
            target_kwh = round(veh["battery_kwh"] * 0.5, 1)
            s["est_charging_minutes"] = round(target_kwh / (s["eff_kw"] * 0.9) * 60)
            s["est_charging_cost_inr"] = round(target_kwh * s["price"]) if s["price"] is not None else None
        else:
            s["est_charging_minutes"] = None
            s["est_charging_cost_inr"] = None
        discovered.append(s)

    discovered.sort(key=lambda x: (x["along_km"], x["off_km"]))

    # Coverage gap analysis across the journey
    gaps = []
    comp_along = sorted(x["along_km"] for x in discovered if x.get("compatible"))
    max_gap_threshold = 75.0
    pts_check = [0.0] + comp_along + [total_km]
    for i in range(len(pts_check) - 1):
        span = round(pts_check[i + 1] - pts_check[i], 1)
        if span > max_gap_threshold:
            gaps.append(f"Coverage gap of {span} km between km {round(pts_check[i], 1)} and km {round(pts_check[i + 1], 1)} with no verified compatible charger.")

    by_category = {}
    by_source = {}
    for x in discovered:
        by_category[x["category"]] = by_category.get(x["category"], 0) + 1
        by_source[x["source"]] = by_source.get(x["source"], 0) + 1

    paged = discovered[offset: offset + limit] if limit else discovered[offset:]
    summary = {
        "corridor_km": corridor,
        "segments_searched": len(segments),
        "segments": segments,
        "total_discovered": len(discovered),
        "total_compatible": sum(1 for x in discovered if x.get("compatible")),
        "total_available": sum(1 for x in discovered if x.get("availability_status") == "available"),
        "by_category": by_category,
        "by_source": by_source,
        "coverage_gaps": gaps,
        "sources_status": sources_status,
        "pagination": {"offset": offset, "limit": limit, "returned": len(paged), "total": len(discovered)},
    }
    return paged, discovered, summary


def recommend_options(candidates, veh=None):
    """Compute Best Overall, Cheapest Compatible, and Fastest Suitable from strictly verified compatible chargers."""
    comp = [c for c in candidates if c.get("compatibility_status") == "compatible" and c.get("compatible")]
    if not comp:
        return {"best_overall": None, "cheapest_compatible": None, "fastest_suitable": None}

    def avail_rank(c):
        return {"available": 3, "occupied": 1, "unknown": 1, "unavailable": 0}.get(c.get("availability_status"), 1)

    def overall_score(c):
        detour_pen = (c.get("detour_km") or c.get("distance_km") or 0) * 1.8
        avail_bonus = avail_rank(c) * 15
        ver_bonus = 12 if c.get("verification_status") == "verified_provider" else 0
        speed_bonus = (c.get("eff_kw") or 0) * 0.6
        price_pen = (c["price"] if c.get("price") is not None else 20.0) * 0.8
        rating_bonus = (c.get("rating") or 3.5) * 3.0
        return avail_bonus + ver_bonus + speed_bonus + rating_bonus - detour_pen - price_pen

    best_overall = max(comp, key=overall_score)
    priced = [c for c in comp if c.get("price") is not None]
    cheapest = min(priced, key=lambda c: (c["price"], -avail_rank(c), -(c.get("eff_kw") or 0), c.get("detour_km") or c.get("distance_km") or 0)) if priced else None
    fastest = max(comp, key=lambda c: (c.get("eff_kw") or 0, avail_rank(c), -(c.get("detour_km") or c.get("distance_km") or 0)))

    def slim(c):
        if not c:
            return None
        return {
            "id": c["id"],
            "name": c["name"],
            "city": c["city"],
            "category": c["category"],
            "connector": c["connector"],
            "kind": c["kind"],
            "eff_kw": c.get("eff_kw"),
            "price": c.get("price"),
            "pricing_source": c.get("pricing_source"),
            "availability_status": c.get("availability_status"),
            "availability_source": c.get("availability_source"),
            "distance_km": c.get("distance_km"),
            "off_km": c.get("off_km"),
            "detour_km": c.get("detour_km"),
            "rating": c.get("rating"),
            "verification_status": c.get("verification_status"),
            "bookable": c.get("bookable"),
        }

    return {
        "best_overall": slim(best_overall),
        "cheapest_compatible": slim(cheapest),
        "fastest_suitable": slim(fastest),
    }


# ---------------------------------------------------------------- trip planning
def plan_charging(total_km, cands, veh, soc_pct, factor, reserve_pct=10):
    """Greedy planner. `factor` (>1 on hill routes) applies only to the final climb: the last 60% of the route, capped at 55 km."""
    cap, cons = veh["battery_kwh"], veh["kwh_per_km"]
    reserve = cap * reserve_pct / 100.0
    hill_start = total_km - min(total_km * 0.6, 55.0) if factor > 1 else total_km + 1.0

    def need(a, b):
        flat = max(0.0, min(b, hill_start) - a)
        hill = max(0.0, b - max(a, hill_start))
        return cons * (flat + hill * factor)

    def reach_from(pos, budget):
        flat_km = max(0.0, hill_start - pos)
        if budget <= flat_km * cons:
            return pos + budget / cons
        return max(pos, hill_start) + (budget - flat_km * cons) / (cons * factor)

    energy, pos, used, stops = cap * soc_pct / 100.0, 0.0, set(), []
    while len(stops) < 8:
        reach = reach_from(pos, max(energy - reserve, 0.0))
        if reach >= total_km:
            return True, stops, round((energy - need(pos, total_km)) / cap * 100.0, 1), None
        # Only plan stops at strictly compatible chargers with known power and non-unavailable status
        opts = [
            c for c in cands
            if c["id"] not in used
            and c.get("compatibility_status") == "compatible"
            and c.get("eff_kw")
            and c.get("availability_status") != "unavailable"
            and pos - 0.1 <= c["along_km"] <= reach
        ]
        best, best_plan = None, None
        scored = []
        for c in opts:
            arrive = energy - need(pos, max(c["along_km"], pos))
            if arrive < reserve * 0.7:  # safety buffer check
                continue
            want = need(c["along_km"], total_km) + reserve + cap * 0.05
            target = min(want, cap * (0.8 if c["kind"] == "DC" else 0.95))
            if target - arrive < 1.0:
                continue
            minutes = (target - arrive) / (c["eff_kw"] * 0.9) * 60.0
            price_val = c["price"] if c.get("price") is not None else 18.0
            avail_bonus = 6.0 if c.get("availability_status") == "available" else (0.0 if c.get("availability_status") == "occupied" else -8.0)
            rel_bonus = (c.get("rating") or 3.5) * 1.2 + (4.0 if c.get("verification_status") == "verified_provider" else 0.0)
            scored.append((c["along_km"] - minutes * 0.6 - c["detour_km"] * 4.0 - price_val * 0.5 + avail_bonus + rel_bonus, c, (arrive, target)))
        if scored:
            _, best, best_plan = max(scored, key=lambda t: t[0])
        if not best:
            return False, stops, None, f"No compatible charger within reach after about {round(reach)} km"
        arrive, target = best_plan
        added = target - arrive
        stop_price = best.get("price")
        stops.append(dict(
            best,
            arrive_soc_pct=round(arrive / cap * 100.0),
            depart_soc_pct=round(target / cap * 100.0),
            energy_kwh=round(added, 1),
            charge_minutes=round(added / (best["eff_kw"] * 0.9) * 60.0),
            cost_inr=round(added * stop_price) if stop_price is not None else None,
            detour_min=round(best["detour_km"] / 35.0 * 60.0),
        ))
        used.add(best["id"])
        energy, pos = target, max(best["along_km"], pos)
    return False, stops, None, "Trip needs more than 8 charging stops"


def plan_trip(origin_q, dest_q, vehicle_id, soc_pct, corridor_km=None, reserve_pct=None):
    veh = VEH.get(vehicle_id) or VEHICLES[0]
    o, d = geocode(origin_q), geocode(dest_q)
    if not o:
        raise ValueError(f"I couldn't find '{origin_q}' on the map")
    if not d:
        raise ValueError(f"I couldn't find '{dest_q}' on the map")
    hill = o["hill"] or d["hill"]
    factor = 1.2 if d["hill"] else 1.0
    corridor = float(corridor_km if corridor_km is not None else config.DEFAULT_CORRIDOR_KM)
    reserve = float(reserve_pct if reserve_pct is not None else config.DEFAULT_RESERVE_PCT)
    reserve = max(5.0, min(30.0, reserve))

    routes, source, is_navigable, routing_error = fetch_routes(o, d, hill)
    results = []
    all_corridor_map = {}
    overall_sources = {}
    overall_gaps = []
    segments_count = 0

    for i, rt in enumerate(routes):
        _, all_corridor, disc_summary = discover_corridor_chargers(
            rt["coords"], rt["km"], vehicle_id=veh["id"], corridor_km=corridor, limit=None,
            origin_coords=(o["lat"], o["lng"]), include_external=True,
        )
        for ch in all_corridor:
            all_corridor_map.setdefault(ch["id"], ch)
        if i == 0:
            overall_sources = disc_summary["sources_status"]
            overall_gaps = disc_summary["coverage_gaps"]
            segments_count = disc_summary["segments_searched"]

        # Route planning considers chargers within corridor (preferring <= 8 km off-route when road-routed, up to corridor)
        stop_pool = [c for c in all_corridor if c["off_km"] <= max(8.0, min(corridor, 15.0))]
        feasible, stops, arrival, problem = plan_charging(rt["km"], stop_pool, veh, soc_pct, factor, reserve_pct=reserve)
        charge_min = sum(s["charge_minutes"] for s in stops)
        detour_min = sum(s["detour_min"] for s in stops)
        drive_min = round(rt["minutes"] * (1.1 if hill else 1.0))
        known_costs = [s["cost_inr"] for s in stops if s.get("cost_inr") is not None]
        recs = recommend_options(all_corridor, veh)
        results.append(dict(
            index=i,
            label=f"Route {chr(65 + i)}",
            distance_km=round(rt["km"], 1),
            drive_minutes=drive_min,
            coords=rt["coords"],
            feasible=feasible,
            problem=problem,
            stops=stops,
            arrival_soc_pct=arrival,
            charge_minutes=charge_min,
            total_minutes=drive_min + charge_min + detour_min,
            total_cost_inr=sum(known_costs) if len(known_costs) == len(stops) else (sum(known_costs) if known_costs else None),
            candidates=len(all_corridor),
            compatible_candidates=sum(1 for c in all_corridor if c.get("compatible")),
            available_candidates=sum(1 for c in all_corridor if c.get("availability_status") == "available"),
            recommendations=recs,
            discovery=disc_summary,
        ))

    order = sorted(results, key=lambda r: (not r["feasible"], r["total_minutes"] + (r["total_cost_inr"] or 0) * 0.3))
    rec_idx = order[0]["index"]
    notes = []
    if not is_navigable:
        notes.append(f"Road routing service failed ({routing_error}). Displaying straight-line fallback ONLY — not a navigable road route.")
    if d["hill"]:
        notes.append("Hill climb: energy use raised 20% on the final stretch uphill.")
    if not config.OCM_API_KEY:
        notes.append("Open Charge Map key not set; external OCM public directory was skipped.")
    for g in overall_gaps:
        notes.append(g)

    corridor_list = sorted(all_corridor_map.values(), key=lambda x: (x["along_km"], x["off_km"]))
    return dict(
        origin=o,
        destination=d,
        vehicle=veh,
        start_soc_pct=soc_pct,
        reserve_pct=reserve,
        corridor_km=corridor,
        routes=results,
        recommended=rec_idx,
        source=source,
        is_navigable_road_route=is_navigable,
        routing_error=routing_error,
        chargers_along_route=corridor_list,
        discovery_summary={
            "corridor_km": corridor,
            "segments_searched": segments_count,
            "total_discovered": len(corridor_list),
            "total_compatible": sum(1 for c in corridor_list if c.get("compatible")),
            "total_available": sum(1 for c in corridor_list if c.get("availability_status") == "available"),
            "coverage_gaps": overall_gaps,
            "sources_status": overall_sources,
        },
        recommendations=results[rec_idx]["recommendations"],
        notes=notes,
    )


# ---------------------------------------------------------------- slots & bookings
class BookingError(Exception):
    def __init__(self, message, status=400, extra=None):
        super().__init__(message)
        self.message, self.status, self.extra = message, status, extra or {}


def hour_label(h):
    h = h % 24
    return f"{(h % 12) or 12} {'AM' if h < 12 else 'PM'}"


def slots_for(charger, date):
    booked = {h for b in db.rows("SELECT start_hour, hours FROM bookings WHERE charger_id=? AND date=? AND status='confirmed'", (charger["id"], date))
              for h in range(b["start_hour"], b["start_hour"] + b["hours"])}
    cal = calendar_sync.busy_hours(charger.get("calendar_id"), date)
    now = now_ist()
    out = []
    for h in range(int(charger["open_from"]), int(charger["open_to"])):
        reason = None
        if date < today_str() or (date == today_str() and h <= now.hour):
            reason = "past"
        elif h in booked:
            reason = "booked"
        elif h in cal:
            reason = "host_busy"
        out.append(dict(hour=h, label=hour_label(h), available=reason is None, reason=reason))
    return out


def _validate(charger_id, date, start, hours, vehicle_id):  # noqa
    try:
        dt.date.fromisoformat(date)
    except Exception:
        raise BookingError("Date must look like 2026-12-01")
    c = db.row("SELECT * FROM chargers WHERE id=?", (charger_id,))
    if not c:
        raise BookingError("That charger doesn't exist", 404)
    if c["status"] != "approved":
        raise BookingError("This charger isn't open for booking yet")
    if not 1 <= hours <= 4:
        raise BookingError("You can book between 1 and 4 hours")
    veh = VEH.get(vehicle_id)
    if veh and c["connector"] not in veh["connectors"]:
        raise BookingError(f"{c['name']} has a {c['connector']} connector, which your {veh['name']} can't use")
    slots = {s["hour"]: s for s in slots_for(c, date)}
    wanted = list(range(start, start + hours))
    bad = [h for h in wanted if h not in slots or not slots[h]["available"]]
    if bad:
        free = [s["label"] for s in sorted((x for x in slots.values() if x["available"]), key=lambda x: abs(x["hour"] - start))]
        reasons = {slots[h]["reason"] if h in slots else "closed" for h in bad}
        why = "already booked" if "booked" in reasons else "not available" if reasons - {"closed"} else "outside opening hours"
        raise BookingError(f"{hour_label(bad[0])} on {date} is {why}", 409, {"free_slots": free[:8]})
    return c, veh


def estimate(c, veh, hours):
    if not veh:
        return round(c["power_kw"] * hours * 0.5, 1), round(c["power_kw"] * hours * 0.5 * c["price"])
    kwh = round(min(effective_kw(c, veh) * hours * 0.9, veh["battery_kwh"] * 0.8), 1)
    return kwh, round(kwh * c["price"])


def preview_booking(charger_id, date, start, hours, vehicle_id):
    c, veh = _validate(charger_id, date, start, hours, vehicle_id)
    kwh, cost = estimate(c, veh, hours)
    return dict(charger_id=c["id"], charger_name=c["name"], date=date, start_hour=start, hours=hours, vehicle_id=vehicle_id,
                est_kwh=kwh, est_cost=cost, label=f"{hour_label(start)} to {hour_label(start + hours)}", price_per_kwh=c["price"])


def create_booking(user, charger_id, date, start, hours, vehicle_id):
    c, veh = _validate(charger_id, date, start, hours, vehicle_id)
    kwh, cost = estimate(c, veh, hours)
    con = db.connect(autocommit=True)
    try:
        con.execute("BEGIN IMMEDIATE")
        clash = con.execute("SELECT 1 FROM bookings WHERE charger_id=? AND date=? AND status='confirmed' AND start_hour < ? AND start_hour + hours > ?",
                            (charger_id, date, start + hours, start)).fetchone()
        if clash:
            con.execute("ROLLBACK")
            raise BookingError("Someone just booked that slot", 409)
        cur = con.execute("INSERT INTO bookings(charger_id,user_id,vehicle_id,date,start_hour,hours,status,est_kwh,est_cost,calendar_status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                          (charger_id, user["id"], vehicle_id, date, start, hours, "confirmed", kwh, cost, "not_configured", now_ist().isoformat(timespec="seconds")))
        bid = cur.lastrowid
        con.execute("COMMIT")
    finally:
        con.close()
    status, event_id = calendar_sync.create_event(c.get("calendar_id"), f"EV charging: {user['name']} at {c['name']}", date, start, hours,
                                                 f"Booked via Charge Sethu. Vehicle: {veh['name'] if veh else 'n/a'}. Est. {kwh} kWh.")
    db.run("UPDATE bookings SET calendar_status=?, calendar_event_id=? WHERE id=?", (status, event_id, bid))
    return get_booking(bid)


def get_booking(bid):
    return db.row("""SELECT b.*, c.name AS charger_name, c.city, c.address, c.connector, c.lat, c.lng, c.host_id, u.name AS driver_name
                     FROM bookings b JOIN chargers c ON c.id=b.charger_id JOIN users u ON u.id=b.user_id WHERE b.id=?""", (bid,))


def cancel_booking(user, bid):
    b = get_booking(bid)
    if not b:
        raise BookingError("Booking not found", 404)
    if user["role"] != "admin" and user["id"] not in (b["user_id"], b["host_id"]):
        raise BookingError("This isn't your booking", 403)
    if b["status"] != "confirmed":
        raise BookingError("Only confirmed bookings can be cancelled")
    c = db.row("SELECT calendar_id FROM chargers WHERE id=?", (b["charger_id"],))
    calendar_sync.delete_event(c and c["calendar_id"], b["calendar_event_id"])
    db.run("UPDATE bookings SET status='cancelled' WHERE id=?", (bid,))
    return get_booking(bid)


def ics_for(b):
    d = b["date"].replace("-", "")
    end = b["start_hour"] + b["hours"]
    return "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Charge Sethu//EN", "BEGIN:VEVENT", f"UID:chargesethu-{b['id']}@chargesethu",
                        f"DTSTAMP:{now_ist().strftime('%Y%m%dT%H%M%S')}", f"DTSTART;TZID=Asia/Kolkata:{d}T{b['start_hour']:02d}0000",
                        f"DTEND;TZID=Asia/Kolkata:{d}T{min(end, 23):02d}{'59' if end >= 24 else '00'}00", f"SUMMARY:EV charging at {b['charger_name']}",
                        f"LOCATION:{b['address']}", f"DESCRIPTION:{b['connector']} charger, est. {b['est_kwh']} kWh, approx Rs {b['est_cost']}", "END:VEVENT", "END:VCALENDAR"])


# ---------------------------------------------------------------- stats
def host_stats(host_id):
    chs = db.rows("SELECT * FROM chargers WHERE host_id=?", (host_id,))
    ids = [c["id"] for c in chs]
    if not ids:
        return dict(chargers=[], today_bookings=0, upcoming=0, earnings_inr=0, kwh=0, utilization_pct=0, booked_hours_week=0)
    q = ",".join("?" * len(ids))
    bs = db.rows(f"SELECT * FROM bookings WHERE charger_id IN ({q}) AND status IN ('confirmed','completed')", ids)
    today = today_str()
    week = [(dt.date.fromisoformat(today) + dt.timedelta(days=i)).isoformat() for i in range(7)]
    open_h = sum(c["open_to"] - c["open_from"] for c in chs) * 7
    booked_h = sum(b["hours"] for b in bs if b["date"] in week)
    return dict(chargers=[serialize(c, host_view=True, include_availability=False) for c in chs], today_bookings=sum(b["date"] == today for b in bs),
                upcoming=sum(b["date"] >= today and b["status"] == "confirmed" for b in bs),
                earnings_inr=round(sum(b["est_cost"] for b in bs) * (1 - config.PLATFORM_FEE)), kwh=round(sum(b["est_kwh"] for b in bs)),
                utilization_pct=round(100 * booked_h / open_h) if open_h else 0, booked_hours_week=booked_h)


def admin_overview():
    bs = db.rows("SELECT * FROM bookings WHERE status IN ('confirmed','completed')")
    today = dt.date.fromisoformat(today_str())
    days = [(today + dt.timedelta(days=i)).isoformat() for i in range(-6, 4)]
    gmv = sum(b["est_cost"] for b in bs)
    return dict(users=db.row("SELECT COUNT(*) AS n FROM users")["n"], drivers=db.row("SELECT COUNT(*) AS n FROM users WHERE role='driver'")["n"],
                hosts=db.row("SELECT COUNT(*) AS n FROM users WHERE role='host'")["n"],
                chargers={r["status"]: r["n"] for r in db.rows("SELECT status, COUNT(*) AS n FROM chargers GROUP BY status")},
                bookings=len(bs), gmv_inr=round(gmv), platform_fee_inr=round(gmv * config.PLATFORM_FEE), kwh=round(sum(b["est_kwh"] for b in bs)),
                per_day=[dict(date=d, count=sum(b["date"] == d for b in bs)) for d in days],
                top=db.rows("SELECT c.name, COUNT(*) AS n FROM bookings b JOIN chargers c ON c.id=b.charger_id WHERE b.status IN ('confirmed','completed') GROUP BY c.id ORDER BY n DESC LIMIT 5"))


# ---------------------------------------------------------------- copilot & discovery helpers
def discover_near_location(location_q=None, vehicle_id="nexon", radius_km=35.0, category=None, kind=None, connector=None,
                           max_price=None, available_only=False, compatible_only=True, limit=30, offset=0):
    """Discover chargers near a city/coordinate from internal DB + configured external directories."""
    veh = VEH.get(vehicle_id) or VEHICLES[0]
    near = CITY_CENTER
    loc_name = "Coimbatore"
    if location_q:
        g = geocode(location_q)
        if not g:
            raise ValueError(f"Couldn't find '{location_q}'")
        near = (g["lat"], g["lng"])
        loc_name = g["name"]

    today = today_str()
    now_h = now_ist().hour
    pool = db.rows("SELECT c.*, u.name AS provider_name FROM chargers c LEFT JOIN users u ON u.id=c.host_id WHERE c.status='approved'")
    if config.OCM_API_KEY:
        pts, _ = ocm_near(near[0], near[1], radius=radius_km, max_results=50)
        pool.extend(pts)
    if config.OVERPASS_ENABLED and radius_km <= 40:
        pad = radius_km / 111.0
        pts, _ = overpass_bbox(near[0] - pad, near[1] - pad, near[0] + pad, near[1] + pad)
        pool.extend(pts)

    pool = deduplicate_chargers(pool)
    out = []
    for c in pool:
        d_km = round(hav(near[0], near[1], c["lat"], c["lng"]), 1)
        if d_km > radius_km:
            continue
        if connector and (c.get("connector") or "").lower() != connector.lower():
            continue
        if kind and (c.get("kind") or "").lower() != kind.lower():
            continue
        if max_price is not None and (c.get("price") is None or c["price"] > max_price):
            continue
        s = serialize(c, veh, today=today, now_h=now_h, include_availability=True)
        if compatible_only and not s.get("compatible"):
            continue
        if category and s["category"] != category:
            continue
        if available_only and s["availability_status"] != "available":
            continue
        s["distance_km"] = d_km
        s["distance_from_user_km"] = d_km
        out.append(s)
    out.sort(key=lambda x: x["distance_km"])
    paged = out[offset: offset + limit] if limit else out[offset:]
    return {
        "location": loc_name,
        "radius_km": radius_km,
        "total": len(out),
        "chargers": paged,
        "recommendations": recommend_options(out, veh),
    }


def verify_compatibility(vehicle_id, charger_row=None, city=None, target_kwh=15.0):
    """Verify connector, AC/DC, and power compatibility for one charger or chargers near a city."""
    veh = VEH.get(vehicle_id) or VEHICLES[0]
    if charger_row is not None:
        s = serialize(charger_row, veh)
        kw = s.get("eff_kw")
        mins = round(target_kwh / (kw * 0.9) * 60) if s.get("compatible") and kw else None
        return {
            "vehicle": veh["name"],
            "vehicle_connectors": veh["connectors"],
            "vehicle_max_ac_kw": veh["ac_kw"],
            "vehicle_max_dc_kw": veh["dc_kw"],
            "vehicle_voltage_v": veh["voltage_v"],
            "chargers": [{
                "id": s["id"],
                "name": s["name"],
                "city": s["city"],
                "connector": s["connector"],
                "kind": s["kind"],
                "category": s["category"],
                "charger_type": s["charger_type"],
                "charger_kw": s["power_kw"],
                "compatible": s["compatible"],
                "compatibility_status": s["compatibility_status"],
                "compatibility_reason": s["compatibility_reason"],
                "effective_kw": kw,
                "price_per_kwh": s["price"],
                "pricing_source": s["pricing_source"],
                "availability_status": s["availability_status"],
                "est_minutes_for_kwh": mins,
                "est_cost_inr": round(target_kwh * s["price"]) if (s["compatible"] and s["price"] is not None) else None,
                "bookable": s["bookable"],
            }],
        }
    disc = discover_near_location(city, veh["id"], radius_km=40.0, compatible_only=False, limit=25)
    nearby = disc["chargers"]
    return {
        "vehicle": veh["name"],
        "vehicle_connectors": veh["connectors"],
        "target_kwh": target_kwh,
        "compatible_count": sum(1 for c in nearby if c["compatible"]),
        "incompatible_count": sum(1 for c in nearby if c["compatibility_status"] == "incompatible"),
        "unverified_count": sum(1 for c in nearby if c["compatibility_status"] == "unverified"),
        "chargers": [{
            "id": c["id"],
            "name": c["name"],
            "city": c["city"],
            "connector": c["connector"],
            "kind": c["kind"],
            "category": c["category"],
            "charger_type": c["charger_type"],
            "compatible": c["compatible"],
            "compatibility_status": c["compatibility_status"],
            "effective_kw": c["eff_kw"],
            "price_per_kwh": c["price"],
            "pricing_source": c["pricing_source"],
            "availability_status": c["availability_status"],
            "distance_km": c["distance_km"],
            "est_minutes_for_kwh": round(target_kwh / (c["eff_kw"] * 0.9) * 60) if c["compatible"] and c["eff_kw"] else None,
            "est_cost_inr": round(target_kwh * c["price"]) if (c["compatible"] and c["price"] is not None) else None,
        } for c in nearby[:8]],
    }


def compare_charger_prices(vehicle_id, city=None, kind=None, kwh=15.0):
    """Compare compatible charger pricing and charge speeds near a city or across the network."""
    veh = VEH.get(vehicle_id) or VEHICLES[0]
    if city:
        disc = discover_near_location(city, veh["id"], radius_km=45.0, kind=kind, compatible_only=True, limit=30)
        items = disc["chargers"]
    else:
        items = list_chargers(veh["id"], kind=kind, near=CITY_CENTER, compatible_only=True)
    priced = [c for c in items if c.get("price") is not None]
    ranked = sorted(priced, key=lambda c: (c["price"], -(c.get("eff_kw") or 0), c.get("distance_km") or 0))[:8]
    fastest = max(items, key=lambda c: c.get("eff_kw") or 0) if items else None
    cheapest = ranked[0] if ranked else None
    return {
        "vehicle": veh["name"],
        "kwh_basis": kwh,
        "city": city,
        "cheapest_id": cheapest["id"] if cheapest else None,
        "fastest_id": fastest["id"] if fastest else None,
        "options": [{
            "id": c["id"],
            "name": c["name"],
            "city": c["city"],
            "kind": c["kind"],
            "category": c["category"],
            "charger_type": c["charger_type"],
            "connector": c["connector"],
            "speed_kw": c["eff_kw"],
            "price_per_kwh": c["price"],
            "pricing_source": c["pricing_source"],
            "availability_status": c["availability_status"],
            "est_cost_inr": round(kwh * c["price"]),
            "est_minutes": round(kwh / (c["eff_kw"] * 0.9) * 60) if c.get("eff_kw") else None,
            "distance_km": c.get("distance_km"),
            "bookable": c["bookable"],
        } for c in ranked],
    }


def emergency_charging_assist(location_q=None, vehicle_id="nexon", battery_percent=10.0, reserve_pct=None):
    """Find immediate reachable compatible chargers when battery is critically low."""
    veh = VEH.get(vehicle_id) or VEHICLES[0]
    loc = geocode(location_q) if location_q else None
    if location_q and not loc:
        raise ValueError(f"Couldn't find '{location_q}'")
    near = (loc["lat"], loc["lng"]) if loc else CITY_CENTER
    loc_name = loc["name"] if loc else "Coimbatore"
    soc = max(1.0, min(100.0, float(battery_percent)))
    res_pct = float(reserve_pct if reserve_pct is not None else config.DEFAULT_RESERVE_PCT)
    energy_kwh = veh["battery_kwh"] * soc / 100.0
    reserve_kwh = veh["battery_kwh"] * res_pct / 100.0
    max_range_km = round(energy_kwh / veh["kwh_per_km"], 1)
    safe_range_km = round(max(energy_kwh - reserve_kwh, 0.0) / veh["kwh_per_km"], 1)

    disc = discover_near_location(loc_name, veh["id"], radius_km=max(30.0, max_range_km), compatible_only=True, limit=20)
    items = disc["chargers"]

    today = today_str()
    now_h = now_ist().hour
    candidates = []
    for c in items[:10]:
        dist = c["distance_km"]
        est_road_km = round(dist * 1.2, 1)
        reachable_safely = est_road_km <= safe_range_km
        reachable_using_reserve = est_road_km <= max_range_km
        next_slot = None
        if c["bookable"]:
            free = [s for s in slots_for(c, today) if s["available"] and s["hour"] >= now_h]
            if free:
                next_slot = free[0]["label"]
        candidates.append({
            "id": c["id"],
            "name": c["name"],
            "city": c["city"],
            "address": c.get("address") or c["city"],
            "connector": c["connector"],
            "kind": c["kind"],
            "category": c["category"],
            "charger_type": c["charger_type"],
            "speed_kw": c["eff_kw"],
            "price_per_kwh": c["price"],
            "pricing_source": c["pricing_source"],
            "availability_status": c["availability_status"],
            "availability_source": c["availability_source"],
            "distance_km": dist,
            "est_road_km": est_road_km,
            "reachable_safely": reachable_safely,
            "reachable_using_reserve": reachable_using_reserve,
            "bookable": c["bookable"],
            "next_free_slot_today": next_slot,
        })
    reachable = [x for x in candidates if x["reachable_using_reserve"]]
    return {
        "location": loc_name,
        "vehicle": veh["name"],
        "battery_pct": soc,
        "reserve_pct": res_pct,
        "safe_range_km": safe_range_km,
        "max_range_km": max_range_km,
        "reachable_count": len(reachable),
        "recommended": reachable[0] if reachable else (candidates[0] if candidates else None),
        "options": reachable[:6] if reachable else candidates[:5],
    }
