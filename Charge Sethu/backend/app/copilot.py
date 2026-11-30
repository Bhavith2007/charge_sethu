"""Voice copilot brain. Uses Gemini function calling when GEMINI_API_KEY is set, otherwise a rule-based demo mode.
Facts (routes, prices, slots, availability, compatibility, bookings) always come from backend tools, never from the model's imagination.
The model can only *prepare* a booking; the booking is created after the user confirms (button or saying yes)."""
import re, datetime as dt
import httpx
from . import config, db, ev

YES = re.compile(r"^\s*(yes|yeah|yep|yup|sure|confirm|confirmed|go ahead|book it|do it|please do|ok|okay|correct)\b", re.I)
NO = re.compile(r"^\s*(no|nope|cancel|don't|do not|stop|never ?mind|not now)\b", re.I)

S = "STRING"
TOOLS = {
    "driver": [
        dict(name="extract_locations",
             description="Validate and update the driver's starting point (origin), destination, battery percentage, corridor_km, reserve_pct, or vehicle in the app state.",
             parameters=dict(type="OBJECT", properties=dict(
                 origin=dict(type=S, description="Starting city or place name"),
                 destination=dict(type=S, description="Destination city or place name"),
                 battery_percent=dict(type="NUMBER", description="Current battery percentage 1-100"),
                 vehicle_id=dict(type=S, description="Vehicle id: nexon, tiago, zs, xuv400, atto3"),
                 corridor_km=dict(type="NUMBER", description="Corridor search width in km (5-30)"),
                 reserve_pct=dict(type="NUMBER", description="Safety battery reserve percentage (5-30)"),
             ))),
        dict(name="search_chargers",
             description="Discover approved & external chargers near a city or along the current route corridor, with category, AC/DC, availability, corridor width, and price filters.",
             parameters=dict(type="OBJECT", properties=dict(
                 city=dict(type=S, description="Place to search near, e.g. Coonoor. Omit for current route corridor or origin."),
                 along_route=dict(type="BOOLEAN", description="True to search along the current origin->destination route corridor"),
                 corridor_km=dict(type="NUMBER", description="Search width on either side of the route in km"),
                 category=dict(type="S", description="public_commercial, verified_residential, community, or unverified_external"),
                 connector=dict(type="S", description="Type2, CCS2 or CHAdeMO"),
                 max_price=dict(type="NUMBER", description="Max rupees per kWh"),
                 kind=dict(type="S", description="AC or DC"),
                 available_only=dict(type="BOOLEAN", description="Only chargers currently available"),
                 sort_by=dict(type="S", description="price, power, distance or rating"),
             ))),
        dict(name="plan_route",
             description="Plan a battery-feasible road trip with corridor charging discovery, stops, 3 recommendation categories, arrival battery and coverage gaps.",
             parameters=dict(type="OBJECT", properties=dict(
                 origin=dict(type=S, description="Starting place; defaults to current origin"),
                 destination=dict(type=S, description="Destination place; defaults to current destination"),
                 battery_percent=dict(type="NUMBER", description="Battery percentage; defaults to current battery"),
                 corridor_km=dict(type="NUMBER", description="Corridor search width in km"),
                 reserve_pct=dict(type="NUMBER", description="Minimum arrival reserve %"),
             ), required=["destination"])),
        dict(name="check_compatibility",
             description="Verify connector, AC/DC, and power compatibility for the user's vehicle against a specific charger or nearby chargers.",
             parameters=dict(type="OBJECT", properties=dict(
                 charger=dict(type=S, description="Optional charger id or name"),
                 city=dict(type=S, description="Optional city to check nearby chargers"),
                 target_kwh=dict(type="NUMBER", description="Optional energy needed in kWh (default 15)"),
             ))),
        dict(name="compare_prices",
             description="Compare compatible charger prices per kWh, estimated cost, and charging speed near a city or along the route.",
             parameters=dict(type="OBJECT", properties=dict(
                 city=dict(type=S, description="Optional city to compare near"),
                 kind=dict(type="S", description="Optional AC or DC filter"),
                 kwh=dict(type="NUMBER", description="kWh to compare cost over (default 15)"),
             ))),
        dict(name="check_slots", description="List free hours at a charger on a date.",
             parameters=dict(type="OBJECT", properties=dict(charger=dict(type=S, description="Charger id or name"), date=dict(type=S, description="YYYY-MM-DD")), required=["charger", "date"])),
        dict(name="prepare_booking", description="Validate a booking and ask the user to confirm. Does NOT book. Always follow with a confirmation question.",
             parameters=dict(type="OBJECT", properties=dict(charger=dict(type=S), date=dict(type=S), start_hour=dict(type="INTEGER", description="24h clock hour"),
                                                          hours=dict(type="INTEGER")), required=["charger", "date", "start_hour"])),
        dict(name="emergency_assist",
             description="Find immediately reachable compatible chargers before battery hits reserve (including residential plugs) when battery is low or urgent.",
             parameters=dict(type="OBJECT", properties=dict(
                 location=dict(type=S, description="Current city or area; defaults to current origin"),
                 battery_percent=dict(type="NUMBER", description="Current battery percentage"),
                 reserve_pct=dict(type="NUMBER", description="Minimum reserve percentage (e.g. 10)"),
             ))),
    ],
    "host": [
        dict(name="host_summary", description="Today's bookings, upcoming bookings, earnings and utilisation for the host's chargers.", parameters=dict(type="OBJECT", properties=dict(unused=dict(type=S)))),
        dict(name="set_price", description="Change the price per kWh of one of the host's chargers.",
             parameters=dict(type="OBJECT", properties=dict(charger=dict(type=S), price_per_kwh=dict(type="NUMBER")), required=["charger", "price_per_kwh"])),
    ],
}


class Ctx:
    def __init__(self, user, data):
        self.user = user
        self.role = (user or {}).get("role", "driver")
        self.vehicle_id = data.get("vehicle_id") or "nexon"
        self.battery = data.get("battery")
        self.origin = data.get("origin") or "Coimbatore"
        self.destination = data.get("destination") or None
        self.corridor_km = data.get("corridor_km")
        self.reserve_pct = data.get("reserve_pct")
        self.selected = data.get("selected_charger_id")
        self.pending = data.get("pending")
        self.actions = []


def _emit_trip_update(ctx, origin=None, destination=None, battery=None, vehicle_id=None, corridor_km=None, reserve_pct=None):
    payload = {"type": "set_trip"}
    if origin:
        ctx.origin = origin
        payload["origin"] = origin
    if destination:
        ctx.destination = destination
        payload["destination"] = destination
    if battery is not None:
        b = max(1, min(100, round(float(battery))))
        ctx.battery = b
        payload["battery"] = b
    if vehicle_id and vehicle_id in ev.VEH:
        ctx.vehicle_id = vehicle_id
        payload["vehicle_id"] = vehicle_id
    if corridor_km is not None:
        ctx.corridor_km = max(1.0, min(50.0, float(corridor_km)))
        payload["corridor_km"] = ctx.corridor_km
    if reserve_pct is not None:
        ctx.reserve_pct = max(5.0, min(30.0, float(reserve_pct)))
        payload["reserve_pct"] = ctx.reserve_pct
    if len(payload) > 1:
        ctx.actions.append(payload)


def _emit_filters(ctx, **filters):
    clean = {k: v for k, v in filters.items() if v is not None}
    if clean:
        ctx.actions.append({"type": "set_filters", "filters": clean})


def resolve_charger(ref, host_id=None):
    ref = (ref or "").strip()
    if not ref:
        return None
    rows = db.rows("SELECT * FROM chargers WHERE status='approved'" + (" AND host_id=?" if host_id else ""), (host_id,) if host_id else ())
    for c in rows:
        if c["id"].lower() == ref.lower():
            return c
    toks = [t for t in re.findall(r"[a-z0-9]+", ref.lower()) if t not in {"the", "charger", "plug", "hub", "at", "in", "station"}]
    best, score = None, 0
    for c in rows:
        hay = f"{c['name']} {c['city']}".lower()
        s = sum(t in hay for t in toks)
        if s > score:
            best, score = c, s
    return best


def norm_date(s):
    s = (s or "").strip().lower()
    today = ev.now_ist().date()
    if s in ("", "today"):
        return today.isoformat()
    if s == "tomorrow":
        return (today + dt.timedelta(days=1)).isoformat()
    return s


def _has_route_action(ctx):
    return any(a.get("type") == "route" for a in ctx.actions)


def _slim_charger(c):
    return dict(
        id=c["id"], name=c["name"], city=c.get("city") or "", connector=c.get("connector"),
        kind=c.get("kind"), category=c.get("category"), charger_type=c.get("charger_type"),
        speed_kw=c.get("eff_kw"), price_per_kwh=c.get("price"), pricing_source=c.get("pricing_source"),
        availability_status=c.get("availability_status"), availability_source=c.get("availability_source"),
        distance_km=c.get("distance_km"), off_km=c.get("off_km"), detour_km=c.get("detour_km"),
        detour_min=c.get("detour_min"), est_charging_minutes=c.get("est_charging_minutes"),
        rating=c.get("rating"), verification_status=c.get("verification_status"), bookable=c.get("bookable"),
    )


def exec_tool(name, a, ctx):
    veh = ev.VEH.get(ctx.vehicle_id) or ev.VEHICLES[0]
    if name == "extract_locations":
        out = {}
        o_geo, d_geo = None, None
        if a.get("origin"):
            o_geo = ev.geocode(a["origin"])
            if not o_geo:
                return {"error": f"I couldn't find '{a['origin']}' on the map."}
            out["origin"] = o_geo
        if a.get("destination"):
            d_geo = ev.geocode(a["destination"])
            if not d_geo:
                return {"error": f"I couldn't find '{a['destination']}' on the map."}
            out["destination"] = d_geo
        if a.get("vehicle_id") and a["vehicle_id"] in ev.VEH:
            out["vehicle"] = ev.VEH[a["vehicle_id"]]["name"]
        if a.get("battery_percent") is not None:
            out["battery_percent"] = max(1, min(100, round(float(a["battery_percent"]))))
        _emit_trip_update(
            ctx,
            origin=o_geo["name"] if o_geo else None,
            destination=d_geo["name"] if d_geo else None,
            battery=a.get("battery_percent"),
            vehicle_id=a.get("vehicle_id"),
            corridor_km=a.get("corridor_km"),
            reserve_pct=a.get("reserve_pct"),
        )
        return {"updated": out, "current_origin": ctx.origin, "current_destination": ctx.destination, "current_battery_pct": ctx.battery}

    if name == "search_chargers":
        corridor = float(a.get("corridor_km") or ctx.corridor_km or config.DEFAULT_CORRIDOR_KM)
        cat = a.get("category")
        kind = a.get("kind")
        conn = a.get("connector")
        avail_only = bool(a.get("available_only"))
        max_price = a.get("max_price")

        if a.get("along_route") and ctx.destination and not a.get("city"):
            try:
                res = ev.plan_trip(ctx.origin or "Coimbatore", ctx.destination, ctx.vehicle_id, ctx.battery or 60, corridor_km=corridor, reserve_pct=ctx.reserve_pct)
            except ValueError as e:
                return {"error": str(e)}
            items = list(res.get("chargers_along_route") or [])
            items = [c for c in items if c.get("compatible")]
            if cat:
                items = [c for c in items if c.get("category") == cat]
            if kind:
                items = [c for c in items if (c.get("kind") or "").lower() == kind.lower()]
            if conn:
                items = [c for c in items if (c.get("connector") or "").lower() == conn.lower()]
            if avail_only:
                items = [c for c in items if c.get("availability_status") == "available"]
            if max_price is not None:
                items = [c for c in items if c.get("price") is not None and c["price"] <= float(max_price)]
            sort_by = a.get("sort_by")
            if sort_by == "price":
                items.sort(key=lambda c: (c.get("price") is None, c.get("price") or 9999))
            elif sort_by == "power":
                items.sort(key=lambda c: -(c.get("eff_kw") or 0))
            elif sort_by == "distance":
                items.sort(key=lambda c: (c.get("off_km") or 0, c.get("along_km") or 0))
            _emit_filters(ctx, category=cat or "all", kind=kind or "all", availableOnly=avail_only, corridorKm=corridor)
            ctx.actions.append({"type": "route", "result": res, "highlight_ids": [c["id"] for c in items]})
            ctx.actions.append({"type": "show_chargers", "ids": [c["id"] for c in items], "keep_tab": True})
            return {
                "vehicle": veh["name"],
                "scope": f"{res['origin']['name']} to {res['destination']['name']} (within {corridor:g} km)",
                "count": len(items),
                "coverage_gaps": res["discovery_summary"]["coverage_gaps"],
                "recommendations": ev.recommend_options(items, veh),
                "chargers": [_slim_charger(c) for c in items[:10]],
            }

        search_city = a.get("city") or ctx.origin
        try:
            disc = ev.discover_near_location(
                location_q=search_city, vehicle_id=ctx.vehicle_id, radius_km=40.0, category=cat, kind=kind,
                connector=conn, max_price=max_price, available_only=avail_only, compatible_only=True, limit=30,
            )
        except ValueError as e:
            return {"error": str(e)}
        items = disc["chargers"]
        sort_by = a.get("sort_by") or "distance"
        if sort_by == "price":
            items = sorted(items, key=lambda c: (c.get("price") is None, c.get("price") or 9999, c["distance_km"]))
        elif sort_by == "power":
            items = sorted(items, key=lambda c: (-(c.get("eff_kw") or 0), c["distance_km"]))
        elif sort_by == "rating":
            items = sorted(items, key=lambda c: (-(c.get("rating") or 0), c["distance_km"]))
        shown = items[:8]
        _emit_filters(ctx, category=cat or "all", kind=kind or "all", availableOnly=avail_only)
        ctx.actions.append({"type": "show_chargers", "ids": [c["id"] for c in shown], "keep_tab": _has_route_action(ctx)})
        return {
            "vehicle": veh["name"],
            "location": disc["location"],
            "count": len(shown),
            "total_matching": disc["total"],
            "recommendations": disc["recommendations"],
            "chargers": [_slim_charger(c) for c in shown],
        }

    if name == "plan_route":
        dest_q = a.get("destination") or ctx.destination
        if not dest_q:
            return {"error": "Tell me your destination city so I can plan the route."}
        origin_q = a.get("origin") or ctx.origin or "Coimbatore"
        soc = a.get("battery_percent") if a.get("battery_percent") is not None else (ctx.battery if ctx.battery is not None else 60)
        soc = max(1.0, min(100.0, float(soc)))
        corridor = float(a.get("corridor_km") or ctx.corridor_km or config.DEFAULT_CORRIDOR_KM)
        reserve = float(a.get("reserve_pct") or ctx.reserve_pct or config.DEFAULT_RESERVE_PCT)
        try:
            res = ev.plan_trip(origin_q, dest_q, ctx.vehicle_id, soc, corridor_km=corridor, reserve_pct=reserve)
        except ValueError as e:
            return {"error": str(e)}
        _emit_trip_update(ctx, origin=res["origin"]["name"], destination=res["destination"]["name"], battery=soc, corridor_km=corridor, reserve_pct=reserve)
        rec = res["routes"][res["recommended"]]
        stop_ids = [s["id"] for s in rec["stops"]]
        ctx.actions.append({"type": "route", "result": res, "highlight_ids": stop_ids})
        return {
            "vehicle": veh["name"],
            "origin": res["origin"],
            "destination": res["destination"],
            "start_battery_pct": soc,
            "reserve_pct": reserve,
            "corridor_km": corridor,
            "data_source": res["source"],
            "is_navigable_road_route": res["is_navigable_road_route"],
            "routing_error": res["routing_error"],
            "discovery_summary": res["discovery_summary"],
            "recommendations": res["recommendations"],
            "notes": res["notes"],
            "recommended": dict(
                label=rec["label"], distance_km=rec["distance_km"], drive_minutes=rec["drive_minutes"], total_minutes=rec["total_minutes"],
                feasible=rec["feasible"], problem=rec["problem"], arrival_battery_pct=rec["arrival_soc_pct"], total_charging_cost_inr=rec["total_cost_inr"],
                stops=[dict(id=s["id"], name=s["name"], city=s["city"], connector=s["connector"], kind=s["kind"], category=s["category"],
                            charger_type=s["charger_type"], speed_kw=s["eff_kw"], price_per_kwh=s["price"], pricing_source=s["pricing_source"],
                            availability_status=s["availability_status"], arrive_battery_pct=s["arrive_soc_pct"],
                            charge_to_pct=s["depart_soc_pct"], charge_minutes=s["charge_minutes"], cost_inr=s["cost_inr"], detour_km=s["detour_km"],
                            bookable=s["bookable"]) for s in rec["stops"]],
            ),
            "alternatives": [dict(label=r["label"], distance_km=r["distance_km"], feasible=r["feasible"], stops=len(r["stops"])) for r in res["routes"] if r["index"] != res["recommended"]],
        }

    if name == "check_compatibility":
        c = resolve_charger(a.get("charger")) if a.get("charger") else (db.row("SELECT c.*, u.name AS provider_name FROM chargers c LEFT JOIN users u ON u.id=c.host_id WHERE c.id=?", (ctx.selected,)) if ctx.selected and not a.get("city") else None)
        try:
            res = ev.verify_compatibility(ctx.vehicle_id, charger_row=c, city=a.get("city") or (None if c else ctx.origin), target_kwh=float(a.get("target_kwh") or 15))
        except ValueError as e:
            return {"error": str(e)}
        comp_ids = [x["id"] for x in res["chargers"] if x.get("compatible")]
        if comp_ids:
            ctx.actions.append({"type": "show_chargers", "ids": comp_ids, "keep_tab": _has_route_action(ctx)})
        return res

    if name == "compare_prices":
        try:
            res = ev.compare_charger_prices(ctx.vehicle_id, city=a.get("city"), kind=a.get("kind"), kwh=float(a.get("kwh") or 15))
        except ValueError as e:
            return {"error": str(e)}
        if res["options"]:
            ctx.actions.append({"type": "show_chargers", "ids": [o["id"] for o in res["options"]], "keep_tab": _has_route_action(ctx)})
        return res

    if name in ("check_slots", "prepare_booking"):
        c = resolve_charger(a.get("charger")) or (db.row("SELECT * FROM chargers WHERE id=?", (ctx.selected,)) if ctx.selected else None)
        if not c:
            return {"error": "I couldn't tell which charger you mean. Ask the user to name one or tap it on the map."}
        date = norm_date(a.get("date"))
        if name == "check_slots":
            free = [s["label"] for s in ev.slots_for(c, date) if s["available"]]
            return {"charger": c["name"], "date": date, "free_slots": free, "open": f"{ev.hour_label(c['open_from'])} to {ev.hour_label(c['open_to'])}"}
        try:
            p = ev.preview_booking(c["id"], date, int(a["start_hour"]), int(a.get("hours") or 1), ctx.vehicle_id)
        except ev.BookingError as e:
            return {"error": e.message, **e.extra}
        ctx.actions.append({"type": "confirm_booking", "pending": p})
        return {"status": "awaiting_user_confirmation", "booking": p, "instruction": "Read the summary back and ask the user to confirm. The booking is NOT made yet."}

    if name == "emergency_assist":
        soc = a.get("battery_percent") if a.get("battery_percent") is not None else (ctx.battery if ctx.battery is not None else 10)
        res_pct = a.get("reserve_pct") if a.get("reserve_pct") is not None else ctx.reserve_pct
        _emit_trip_update(ctx, battery=soc, reserve_pct=res_pct)
        try:
            res = ev.emergency_charging_assist(a.get("location") or ctx.origin, ctx.vehicle_id, soc, reserve_pct=res_pct)
        except ValueError as e:
            return {"error": str(e)}
        ids = [o["id"] for o in res["options"]]
        if ids:
            ctx.actions.append({"type": "show_chargers", "ids": ids, "keep_tab": _has_route_action(ctx)})
        return res

    if name == "host_summary":
        st = ev.host_stats(ctx.user["id"])
        return {k: v for k, v in st.items() if k != "chargers"} | {"chargers": [dict(id=c["id"], name=c["name"], price_per_kwh=c["price"], status=c["status"]) for c in st["chargers"]]}

    if name == "set_price":
        c = resolve_charger(a.get("charger"), ctx.user["id"])
        p = float(a["price_per_kwh"])
        if not c:
            return {"error": "None of your chargers match that name"}
        if not 3 <= p <= 60:
            return {"error": "Price must be between 3 and 60 rupees per kWh"}
        db.run("UPDATE chargers SET price=? WHERE id=?", (p, c["id"]))
        ctx.actions.append({"type": "refresh"})
        return {"updated": c["name"], "new_price_per_kwh": p}

    return {"error": "unknown tool"}


def _clean_reply(text):
    t = re.sub(r"[`*_#]+", "", text or "")
    return re.sub(r"\s+", " ", t).strip()


def system_prompt(ctx):
    veh = ev.VEH.get(ctx.vehicle_id) or ev.VEHICLES[0]
    base = (f"You are Charge Sethu Copilot, a friendly voice assistant for an Indian community EV charging marketplace. Today is {ev.today_str()} (IST). "
            "Speak in short, natural, spoken English with no markdown, bullets, asterisks, or emojis; two to four sentences unless asked for more. Give a clear reason for recommendations. "
            "Ask only necessary questions. Facts about locations, chargers, compatibility, prices, routes, slots, availability, coverage gaps, and bookings MUST come from tools; never invent them. "
            "If a value is missing (price, power, live availability on external directories), clearly state that it is unavailable or unknown. "
            "Never claim a booking is made: prepare_booking only asks the user to confirm. Prices are rupees per kWh. Use the 12 hour clock when speaking times.")
    if ctx.role == "host":
        return base + f" The user is a charger host named {ctx.user['name']}. Help with bookings, earnings and pricing."
    sel_txt = ""
    if ctx.selected:
        sc = db.row("SELECT name, city FROM chargers WHERE id=?", (ctx.selected,))
        if sc:
            sel_txt = f" Currently selected charger: {sc['name']} in {sc['city']}."
    return base + (f" The user drives a {veh['name']}. Current battery: {ctx.battery if ctx.battery is not None else 'unknown'}%. "
                   f"Current starting point: {ctx.origin}. Current destination: {ctx.destination or 'not set'}. "
                   f"Corridor width: {ctx.corridor_km or config.DEFAULT_CORRIDOR_KM} km. Safety reserve: {ctx.reserve_pct or config.DEFAULT_RESERVE_PCT}%.{sel_txt} "
                   "Whenever the user updates origin, destination, battery, vehicle, or corridor width, call extract_locations, plan_route, or search_chargers so the map and filters stay synchronized.")


def gemini(messages, ctx):
    tools = [dict(functionDeclarations=TOOLS["host" if ctx.role == "host" else "driver"])]
    contents = [dict(role="user" if m["role"] == "user" else "model", parts=[dict(text=m["text"])]) for m in messages[-12:] if m.get("text")]
    for _ in range(6):
        r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent",
                       headers={"x-goog-api-key": config.GEMINI_API_KEY, "Content-Type": "application/json"},
                       json=dict(systemInstruction=dict(parts=[dict(text=system_prompt(ctx))]), contents=contents, tools=tools), timeout=40)
        r.raise_for_status()
        candidates = r.json().get("candidates") or []
        parts = (candidates[0].get("content") or {}).get("parts", []) if candidates else []
        calls = [p for p in parts if "functionCall" in p]
        if not calls:
            txt = _clean_reply(" ".join(p.get("text", "") for p in parts))
            return txt or "Sorry, I didn't catch that. Could you say it again?"
        contents.append(dict(role="model", parts=parts))
        resp = []
        for p in calls:
            fc = p["functionCall"]
            resp.append(dict(functionResponse=dict(name=fc["name"], response=dict(result=exec_tool(fc["name"], fc.get("args") or {}, ctx)))))
        contents.append(dict(role="user", parts=resp))
    return "That took too many steps. Could you try a simpler request?"


# ------------------------------------------------------------ demo mode (no API key)
def _hour(text):
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)", text, re.I)
    if m:
        h = int(m.group(1)) % 12
        return h + (12 if m.group(3).lower().startswith("p") else 0)
    m = re.search(r"\bat (\d{1,2})\b", text)
    return int(m.group(1)) if m else None


def _extract_battery(t):
    m = re.search(r"(\d{1,3})\s*(?:%|percent|pct)\b", t)
    if not m:
        m = re.search(r"\bbattery(?:\s+is)?(?:\s+at|\s+to)?\s+(\d{1,3})\b", t)
    if not m:
        return None
    return max(1.0, min(100.0, float(m.group(1))))


def _extract_corridor(t):
    m = re.search(r"\bwithin\s+(\d{1,2})\s*(?:km|kilometres?|kilometers?)\b", t)
    return float(m.group(1)) if m else None


def _extract_vehicle(t):
    checks = [
        ("nexon", r"\bnexon\b"),
        ("tiago", r"\btiago\b"),
        ("zs", r"\b(zs|mg)\b"),
        ("xuv400", r"\bxuv\s*400\b|\bmahindra\b"),
        ("atto3", r"\batto\s*3\b|\bbyd\b"),
    ]
    for vid, pat in checks:
        if re.search(pat, t):
            return vid
    return None


def _clean_place_phrase(s):
    s = re.sub(r"\b(and|then|please|now|instead|today|tomorrow|with|using|having|my|battery|find|show|check|for|at|on)\b.*$", "", s, flags=re.I)
    return re.sub(r"^[\s,.;:!?]+|[\s,.;:!?]+$", "", s)


def _extract_route_places(text):
    """Extract (origin, destination) preserving preposition direction and handling partial updates."""
    t = text.strip()
    m = re.search(r"\b(?:between)\s+([A-Za-z][A-Za-z\s]{1,30}?)\s+and\s+([A-Za-z][A-Za-z\s]{1,30})", t, re.I)
    if m:
        return _clean_place_phrase(m.group(1)), _clean_place_phrase(m.group(2))

    m = re.search(r"\b(?:go(?:ing)?\s+to|head(?:ing)?\s+to|travel(?:ling)?\s+to|to)\s+([A-Za-z][A-Za-z\s]{1,30}?)\s+\bfrom\s+([A-Za-z][A-Za-z\s]{1,30})", t, re.I)
    if m:
        return _clean_place_phrase(m.group(2)), _clean_place_phrase(m.group(1))

    m = re.search(r"\b(?:start(?:ing)?\s+(?:from|at|in)|from)\s+([A-Za-z][A-Za-z\s]{1,30}?)\s+(?:and\s+)?(?:go(?:ing)?\s+to|head(?:ing)?\s+to|travel(?:ling)?\s+to|to)\s+([A-Za-z][A-Za-z\s]{1,30})", t, re.I)
    if m:
        return _clean_place_phrase(m.group(1)), _clean_place_phrase(m.group(2))

    places = ev.find_places(text)
    if len(places) >= 2:
        return ev.PLACES[places[0]][0], ev.PLACES[places[-1]][0]

    m = re.search(r"\b(?:start(?:ing)?\s+(?:from|at)|origin(?:\s+is|\s+to)?|depart(?:ing)?\s+from|change\s+(?:start|origin|starting point)\s+to|from)\s+([A-Za-z][A-Za-z\s]{1,30})", t, re.I)
    if m and not re.search(r"\b(charger|station|plug|book|reserve)\b", t, re.I):
        cand = _clean_place_phrase(m.group(1))
        if cand:
            return cand, None

    m = re.search(r"\b(?:go(?:ing)?\s+to|head(?:ing)?\s+to|travel(?:ling)?\s+to|drive\s+to|trip\s+to|route\s+to|way\s+to|destination(?:\s+is|\s+to)?|change\s+destination\s+to)\s+([A-Za-z][A-Za-z\s]{1,30})", t, re.I)
    if m:
        cand = _clean_place_phrase(m.group(1))
        if cand:
            return None, cand

    if len(places) == 1 and re.search(r"\b(route|trip|travel|travelling|drive|going to|go to|way to|head to)\b", t, re.I):
        return None, ev.PLACES[places[0]][0]

    return None, None


def _speak_route_summary(r, dest_label, want_charger_explain=False):
    rec = r["recommended"]
    disc = r.get("discovery_summary") or {}
    cov_note = f" I found {disc.get('total_discovered', 0)} stations along this corridor, with {disc.get('total_compatible', 0)} compatible with your vehicle." if want_charger_explain else ""
    if not rec["feasible"]:
        return f"I can't find a safe way to {dest_label} with {r['start_battery_pct']:.0f} percent battery. {rec['problem']}.{cov_note} Try starting with more charge or a different vehicle."
    if not rec["stops"]:
        msg = f"You can reach {dest_label} directly without a charging stop. It is about {rec['distance_km']:.0f} kilometres, around {rec['drive_minutes']} minutes, arriving with {rec['arrival_battery_pct']:.0f} percent battery.{cov_note}"
        best = (r.get("recommendations") or {}).get("best_overall")
        if want_charger_explain and best:
            p_txt = f" at {best['price']:g} rupees per unit" if best.get("price") is not None else " (price information unavailable)"
            msg += f" The best compatible station along the route is {best['name']} in {best['city']} at {best['eff_kw']:g} kilowatts{p_txt}."
        return msg
    s = rec["stops"][0]
    kind_word = "residential community" if s["charger_type"] == "residential" else "public"
    more = f" plus {len(rec['stops']) - 1} more stop{'s' if len(rec['stops']) > 2 else ''}" if len(rec["stops"]) > 1 else ""
    p_txt = f"at {s['price_per_kwh']:g} rupees per unit" if s.get("price_per_kwh") is not None else "with price unavailable"
    c_txt = f" for roughly {s['cost_inr']} rupees" if s.get("cost_inr") is not None else ""
    reason = f"I recommend {s['name']} in {s['city']}, a compatible {kind_word} {s['connector']} {s['kind']} charger delivering {s['speed_kw']:g} kilowatts {p_txt}."
    return (f"Here is your trip from {r['origin']['name']} to {dest_label}: {rec['distance_km']:.0f} kilometres, about {rec['total_minutes']} minutes total.{cov_note} "
            f"{reason} You will arrive there with {s['arrive_battery_pct']} percent, charge for about {s['charge_minutes']} minutes to {s['charge_to_pct']} percent"
            f"{c_txt}{more}, and reach {dest_label} with {rec['arrival_battery_pct']:.0f} percent. Want me to check booking slots at {s['name']}?")


def demo(text, ctx):
    t = text.lower()
    places = ev.find_places(text)
    if ctx.role == "host":
        if re.search(r"price|rate|per unit|per kwh", t):
            m = re.search(r"(\d+(?:\.\d+)?)", t)
            c = resolve_charger(text, ctx.user["id"])
            if m and c:
                r = exec_tool("set_price", {"charger": c["id"], "price_per_kwh": float(m.group(1))}, ctx)
                return f"Done. {r['updated']} now charges {r['new_price_per_kwh']:g} rupees per unit." if "error" not in r else r["error"]
            return "Tell me the charger name and the new price, for example: set Kavitha's Courtyard to 10 rupees."
        r = exec_tool("host_summary", {}, ctx)
        pl = lambda n, w: f"{n} {w}" + ("" if n == 1 else "s")
        return (f"You have {pl(r['today_bookings'], 'booking')} today and {r['upcoming']} upcoming. Estimated earnings so far are {r['earnings_inr']} rupees "
                f"from {r['kwh']} kilowatt hours, with {pl(r['booked_hours_week'], 'hour')} booked in the next seven days.")

    # 1. Booking flow
    if re.search(r"\b(book|reserve|schedule)\b", t):
        h = _hour(text)
        c = resolve_charger(text) or (db.row("SELECT * FROM chargers WHERE id=?", (ctx.selected,)) if ctx.selected else None)
        if not c:
            return "Which charger should I book? Say its name, or tap one on the map first."
        if h is None:
            return f"What time would you like at {c['name']}?"
        date = "tomorrow" if "tomorrow" in t else "today"
        r = exec_tool("prepare_booking", {"charger": c["id"], "date": date, "start_hour": h, "hours": 1}, ctx)
        if "error" in r:
            free = r.get("free_slots")
            return r["error"] + (f". Free times that day include {', '.join(free[:4])}. Which would you like?" if free else ".")
        b = r["booking"]
        return f"I can book {b['charger_name']} on {b['date']} from {b['label']}. It will use about {b['est_kwh']} units, roughly {b['est_cost']} rupees. Should I confirm this booking?"

    # 2. Slot availability check
    if re.search(r"\b(slots?|availability|available|free time|open hours)\b", t) and not re.search(r"\b(emergency|stranded|urgent)\b", t):
        c = resolve_charger(text) or (db.row("SELECT * FROM chargers WHERE id=?", (ctx.selected,)) if ctx.selected else None)
        if c:
            date = "tomorrow" if "tomorrow" in t else "today"
            r = exec_tool("check_slots", {"charger": c["id"], "date": date}, ctx)
            if "error" in r:
                return r["error"]
            free = r["free_slots"]
            if not free:
                return f"{r['charger']} has no free slots left on {r['date']}."
            return f"{r['charger']} is open {r['open']} and has {len(free)} free slots on {r['date']}, including {', '.join(free[:5])}."

    # Extract details
    batt = _extract_battery(t)
    corridor = _extract_corridor(t)
    veh_id = _extract_vehicle(t)
    orig_cand, dest_cand = _extract_route_places(text)
    wants_charger = bool(re.search(r"charger|charging|plug|station|compatible|fit|points?", t))
    wants_route_corridor = bool(re.search(r"\b(along (?:my |the )?route|between|corridor|on my way)\b", t))
    wants_residential = bool(re.search(r"\bresidential|home\b", t))
    wants_public = bool(re.search(r"\bpublic|commercial\b", t))
    wants_dc = bool(re.search(r"\bfast\b|\bdc\b", t))
    wants_ac = bool(re.search(r"\bac\b", t)) and not wants_dc
    wants_emergency = bool(re.search(r"\b(emergency|stranded|stuck|running out|almost empty|dead|rescue|urgent|before my battery reaches)\b", t))

    # 3. Ask for distance, price, and charging time on selected or current context
    if re.search(r"\bdistance\b", t) and re.search(r"\bprice\b", t) and re.search(r"\b(time|duration)\b", t):
        c = resolve_charger(text) or (db.row("SELECT c.*, u.name AS provider_name FROM chargers c LEFT JOIN users u ON u.id=c.host_id WHERE c.id=?", (ctx.selected,)) if ctx.selected else None)
        if c:
            comp = exec_tool("check_compatibility", {"charger": c["id"]}, ctx)
            ch = comp["chargers"][0]
            near = ev.geocode(ctx.origin or "Coimbatore")
            d_km = round(ev.hav(near["lat"], near["lng"], c["lat"], c["lng"]), 1) if near else None
            p_txt = f"{ch['price_per_kwh']:g} rupees per kilowatt hour" if ch.get("price_per_kwh") is not None else "price information unavailable"
            t_txt = f"about {ch['est_minutes_for_kwh']} minutes for 15 kilowatt hours" if ch.get("est_minutes_for_kwh") else "charging time unavailable"
            return f"{ch['name']} is {d_km} kilometres away, priced at {p_txt}, and takes {t_txt} on your {comp['vehicle']}."
        r = exec_tool("search_chargers", {"along_route": bool(ctx.destination), "sort_by": "distance"}, ctx)
        if r.get("chargers"):
            ch = r["chargers"][0]
            p_txt = f"{ch['price_per_kwh']:g} rupees per kilowatt hour" if ch.get("price_per_kwh") is not None else "price unavailable"
            t_txt = f"about {ch['est_charging_minutes']} minutes" if ch.get("est_charging_minutes") else "duration unavailable"
            return f"{ch['name']} in {ch['city']} is {ch.get('distance_km')} kilometres from your start, priced at {p_txt}, taking {t_txt} for a mid-trip charge."

    # 4. Emergency / "before my battery reaches 10%"
    if wants_emergency or (batt is not None and batt <= 15 and not dest_cand and not orig_cand):
        loc = orig_cand or (ev.PLACES[places[0]][0] if places else ctx.origin)
        reserve = batt if "reaches" in t else (ctx.reserve_pct or 10)
        cur_batt = ctx.battery if ("reaches" in t and ctx.battery is not None) else (batt if batt is not None else ctx.battery)
        r = exec_tool("emergency_assist", {"location": loc, "battery_percent": cur_batt, "reserve_pct": reserve}, ctx)
        if "error" in r:
            return r["error"]
        rec = r.get("recommended")
        if not rec:
            return f"I couldn't find a compatible charger near {r['location']}."
        kind_word = "residential" if rec["charger_type"] == "residential" else "public"
        slot_note = f" Next open slot today is {rec['next_free_slot_today']}." if rec.get("next_free_slot_today") else ""
        if rec["reachable_using_reserve"]:
            safety = f"before reaching your {r['reserve_pct']:g} percent reserve" if rec["reachable_safely"] else "using your safety reserve"
            return (f"With {r['battery_pct']:.0f} percent battery on your {r['vehicle']}, your safe range is {r['safe_range_km']} kilometres. "
                    f"Head to {rec['name']} in {rec['city']}, a compatible {kind_word} {rec['connector']} {rec['kind']} charger about {rec['est_road_km']} kilometres away, "
                    f"reachable {safety}.{slot_note} I've highlighted the closest options on the map.")
        return (f"Warning: at {r['battery_pct']:.0f} percent, your estimated max range is {r['max_range_km']} kilometres, and the closest compatible charger "
                f"is {rec['name']} about {rec['est_road_km']} kilometres away. Please conserve power or request roadside assistance.")

    # 5. Filtered search along active route ("Show me residential chargers along my route", "Find fast DC chargers within 10 km of my route", "alternative charging points")
    if (wants_route_corridor or corridor is not None or wants_residential or re.search(r"\balternative\b", t)) and (ctx.destination or (orig_cand and dest_cand)) and not (orig_cand and dest_cand and not wants_route_corridor):
        if orig_cand or dest_cand or batt is not None or veh_id or corridor is not None:
            loc_res = exec_tool("extract_locations", {"origin": orig_cand, "destination": dest_cand, "battery_percent": batt, "vehicle_id": veh_id, "corridor_km": corridor}, ctx)
            if "error" in loc_res:
                return loc_res["error"]
        cat = "verified_residential" if wants_residential else ("public_commercial" if wants_public else None)
        kind = "DC" if wants_dc else ("AC" if wants_ac else None)
        r = exec_tool("search_chargers", {"along_route": True, "corridor_km": corridor or ctx.corridor_km, "category": cat, "kind": kind}, ctx)
        if "error" in r:
            return r["error"]
        if not r["chargers"]:
            gap_msg = (" " + r["coverage_gaps"][0]) if r.get("coverage_gaps") else ""
            return f"I didn't find any matching compatible chargers along {r['scope']}.{gap_msg} Try widening the corridor or clearing filters."
        names = ", ".join(c["name"] for c in r["chargers"][:3])
        return f"I found {r['count']} compatible stations along {r['scope']}, including {names}. I've updated the map filters and highlighted them for you."

    # 6. Location / route / battery / vehicle update -> keep store synced & plan route
    if orig_cand or dest_cand or (batt is not None and ctx.destination) or (veh_id and ctx.destination):
        if orig_cand or dest_cand or batt is not None or veh_id or corridor is not None:
            loc_res = exec_tool("extract_locations", {
                "origin": orig_cand, "destination": dest_cand, "battery_percent": batt, "vehicle_id": veh_id, "corridor_km": corridor,
            }, ctx)
            if "error" in loc_res:
                return loc_res["error"]
        if ctx.destination:
            r = exec_tool("plan_route", {"origin": ctx.origin, "destination": ctx.destination, "battery_percent": ctx.battery, "corridor_km": corridor or ctx.corridor_km}, ctx)
            if "error" in r:
                return r["error"]
            rec = r["recommended"]
            if wants_charger or wants_route_corridor:
                search_args = {"along_route": True, "corridor_km": corridor or ctx.corridor_km}
                if wants_dc:
                    search_args["kind"] = "DC"
                elif wants_ac:
                    search_args["kind"] = "AC"
                if wants_residential:
                    search_args["category"] = "verified_residential"
                # Highlight compatible stations along the route while keeping the Trip tab active
                route_action = next((a for a in ctx.actions if a.get("type") == "route"), None)
                if route_action:
                    corridor_comp = [c["id"] for c in route_action["result"].get("chargers_along_route", []) if c.get("compatible")]
                    stop_ids = [s["id"] for s in rec["stops"]]
                    merged = list(dict.fromkeys(stop_ids + corridor_comp))
                    if merged:
                        route_action["highlight_ids"] = merged
                        ctx.actions.append({"type": "show_chargers", "ids": merged, "keep_tab": True})
            return _speak_route_summary(r, r["destination"]["name"], want_charger_explain=(wants_charger or wants_route_corridor))
        parts = []
        if orig_cand:
            parts.append(f"Starting location set to {ctx.origin}.")
        if batt is not None:
            parts.append(f"Battery updated to {ctx.battery} percent.")
        parts.append("Where would you like to drive to?")
        return " ".join(parts)

    # 7. Battery update only
    if batt is not None:
        exec_tool("extract_locations", {"battery_percent": batt}, ctx)
        return f"Updated your battery level to {ctx.battery} percent. Tell me your destination whenever you're ready to plan a route."

    # 8. Cheapest / price comparison
    if re.search(r"\b(compare|comparison|cheaper|cheapest|cost|price)\b", t) and not re.search(r"\bnear\b", t):
        city = ev.PLACES[places[0]][0] if places else ctx.origin
        r = exec_tool("compare_prices", {"city": city}, ctx)
        if "error" in r:
            return r["error"]
        opts = r["options"]
        if not opts:
            return f"I couldn't find compatible chargers with published pricing near {city}."
        ch, fa = opts[0], max(opts, key=lambda o: o["speed_kw"] or 0)
        return (f"Near {city}, the cheapest compatible option is {ch['name']} ({ch['charger_type']}) at {ch['price_per_kwh']:g} rupees per unit "
                f"for {ch['speed_kw']:g} kilowatts. For faster charging, {fa['name']} delivers {fa['speed_kw']:g} kilowatts at {fa['price_per_kwh']:g} rupees per unit.")

    # 9. Compatibility verification
    if re.search(r"\b(compatible|compatibility|fit my|connector|work with)\b", t) and not re.search(r"\b(closest|nearest|cheap|fast)\b", t):
        c = resolve_charger(text)
        city = None if c else (ev.PLACES[places[0]][0] if places else ctx.origin)
        r = exec_tool("check_compatibility", {"charger": c["id"] if c else None, "city": city}, ctx)
        if "error" in r:
            return r["error"]
        ch = r["chargers"][0] if r["chargers"] else None
        if c and ch:
            if ch["compatible"]:
                return f"Yes, {ch['name']} uses {ch['connector']}, which fits your {r['vehicle']} at up to {ch['effective_kw']:g} kilowatts and {ch['price_per_kwh']:g} rupees per unit."
            return f"No, {ch['name']} uses {ch['connector']}, which is not compatible with your {r['vehicle']}."
        return f"I found {r.get('compatible_count', 0)} compatible chargers near {city} for your {r['vehicle']} and highlighted them on the map."

    # 10. General charger discovery ("closest compatible charger", "cheapest charger near Coonoor", etc.)
    if wants_charger or re.search(r"\b(cheap|fast|quick|power|nearby|near|closest|nearest)\b", t):
        sort = "price" if re.search(r"cheap|price|lowest", t) else "power" if re.search(r"fast|quick|power", t) else "distance"
        kind = "DC" if wants_dc else ("AC" if wants_ac else None)
        cat = "verified_residential" if wants_residential else ("public_commercial" if wants_public else None)
        r = exec_tool("search_chargers", {"city": ev.PLACES[places[0]][0] if places else ctx.origin, "sort_by": sort, "kind": kind, "category": cat}, ctx)
        if "error" in r:
            return r["error"]
        if not r["chargers"]:
            return "I couldn't find a compatible charger matching that request."
        top = r["chargers"][0]
        word = {"price": "cheapest", "power": "fastest", "distance": "closest"}[sort]
        kind_word = "residential" if top["charger_type"] == "residential" else "public"
        p_txt = f"for {top['price_per_kwh']:g} rupees per unit" if top.get("price_per_kwh") is not None else "with price unavailable"
        return (f"I found {r['count']} compatible options for your {r['vehicle']}. The {word} is {top['name']} in {top['city']}, a {kind_word} {top['kind']} charger "
                f"at {top['speed_kw']:g} kilowatts {p_txt}, {top['distance_km']:g} kilometres away. I've marked them on the map.")

    return "I can plan a trip with corridor charging discovery, filter residential or fast DC chargers, compare prices, or book a slot. Try: Find all charging stations between Coimbatore and Ooty."


# ------------------------------------------------------------ entry point
def handle(messages, data, user):
    ctx = Ctx(user, data)
    last = next((m["text"] for m in reversed(messages) if m["role"] == "user"), "")
    mode = "gemini" if config.GEMINI_API_KEY else "demo"
    if ctx.pending and user:
        if YES.match(last):
            p = ctx.pending
            try:
                b = ev.create_booking(user, p["charger_id"], p["date"], p["start_hour"], p["hours"], p.get("vehicle_id"))
                cal = {"created": " It's also on the host's calendar.", "failed": " The calendar sync failed, but the booking itself is saved.", "not_configured": ""}[b["calendar_status"]]
                ctx.actions.append({"type": "booked", "booking": b})
                return dict(reply=f"Confirmed. {b['charger_name']} is yours on {b['date']} from {p['label']}.{cal}", actions=ctx.actions, pending=None, mode=mode)
            except ev.BookingError as e:
                return dict(reply=e.message + ". Want to try another time?", actions=[], pending=None, mode=mode)
        if NO.match(last):
            return dict(reply="No problem, I've dropped that booking. What else can I do?", actions=[{"type": "cancel_pending"}], pending=None, mode=mode)
    note = None
    if mode == "gemini":
        try:
            reply = gemini(messages, ctx)
        except Exception as e:
            note = f"Gemini unavailable ({type(e).__name__}); answered in demo mode."
            ctx.actions.clear()
            reply, mode = demo(last, ctx), "demo"
    else:
        reply = demo(last, ctx)
    pend = next((a["pending"] for a in ctx.actions if a["type"] == "confirm_booking"), None)
    return dict(reply=reply, actions=ctx.actions, pending=pend or (None if ctx.actions else ctx.pending), mode=mode, note=note)
