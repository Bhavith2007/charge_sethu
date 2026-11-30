import hmac, hashlib, re, secrets
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, Header, HTTPException, Query, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from . import config, db, ev, copilot, calendar_sync

app = FastAPI(title="Charge Sethu API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
db.init()


# ---------------------------------------------------------------- auth (demo accounts, signed tokens)
def sign(uid):
    return f"{uid}.{hmac.new(config.SECRET.encode(), uid.encode(), hashlib.sha256).hexdigest()[:20]}"


def user_from_token(tok):
    if not tok or "." not in tok:
        return None
    uid, sig = tok.rsplit(".", 1)
    if not hmac.compare_digest(sign(uid).split(".")[1], sig):
        return None
    return db.row("SELECT * FROM users WHERE id=?", (uid,))


def optional_user(authorization: Optional[str] = Header(None)):
    return user_from_token(authorization.replace("Bearer ", "") if authorization else None)


def need_user(u=Depends(optional_user)):
    if not u:
        raise HTTPException(401, "Sign in first")
    return u


def need_role(*roles):
    def dep(u=Depends(need_user)):
        if u["role"] not in roles:
            raise HTTPException(403, "Not allowed for this account")
        return u
    return dep


def booking_error(e: ev.BookingError):
    return HTTPException(e.status, detail=dict(message=e.message, **e.extra))


@app.get("/api/health")
def health():
    return dict(
        ok=True,
        gemini=bool(config.GEMINI_API_KEY),
        gemini_model=config.GEMINI_MODEL,
        open_charge_map=bool(config.OCM_API_KEY),
        google_routes=bool(config.GOOGLE_ROUTES_API_KEY),
        google_calendar=calendar_sync.configured(),
        overpass=config.OVERPASS_ENABLED,
        osrm=config.OSRM_URL,
        default_corridor_km=config.DEFAULT_CORRIDOR_KM,
        default_reserve_pct=config.DEFAULT_RESERVE_PCT,
    )


@app.get("/api/vehicles")
def vehicles():
    return ev.VEHICLES


@app.get("/api/demo-users")
def demo_users():
    return db.rows("SELECT id, name, role, blurb FROM users ORDER BY role, name")


class Login(BaseModel):
    user_id: str


@app.post("/api/login")
def login(b: Login):
    u = db.row("SELECT * FROM users WHERE id=?", (b.user_id,))
    if not u:
        raise HTTPException(404, "Unknown account")
    return dict(token=sign(u["id"]), user=u)


class RegisterReq(BaseModel):
    name: str
    role: str


@app.post("/api/register")
def register(b: RegisterReq):
    name = " ".join(b.name.split()).strip()
    role = b.role.strip().lower()
    if role not in ("driver", "host"):
        raise HTTPException(400, "Only driver and host accounts can be created here")
    if len(name) < 2 or len(name) > 80:
        raise HTTPException(400, "Enter a name between 2 and 80 characters")
    uid = ("u_" if role == "driver" else "h_") + secrets.token_hex(8)
    db.run("INSERT INTO users(id,name,role,email,blurb) VALUES(?,?,?,?,?)", (uid, name, role, f"{uid}@chargesethu.local", f"New {role} account"))
    user = db.row("SELECT * FROM users WHERE id=?", (uid,))
    return dict(token=sign(uid), user=user)


@app.get("/api/me")
def me(u=Depends(need_user)):
    return u


# ---------------------------------------------------------------- chargers & trips
@app.get("/api/chargers")
def chargers(vehicle_id: Optional[str] = None, connector: Optional[str] = None, kind: Optional[str] = None, max_price: Optional[float] = None,
             lat: Optional[float] = None, lng: Optional[float] = None, compatible_only: bool = False,
             category: Optional[str] = None, available_only: bool = False, limit: Optional[int] = None):
    near = (lat, lng) if lat is not None and lng is not None else ev.CITY_CENTER
    return ev.list_chargers(vehicle_id, connector, max_price, kind, near, compatible_only=compatible_only,
                            category=category, available_only=available_only, limit=limit)


@app.get("/api/chargers/discover")
def discover_chargers(city: Optional[str] = None, vehicle_id: str = "nexon", radius_km: float = 35.0,
                      category: Optional[str] = None, kind: Optional[str] = None, connector: Optional[str] = None,
                      max_price: Optional[float] = None, available_only: bool = False, compatible_only: bool = False,
                      limit: int = 50, offset: int = 0):
    try:
        return ev.discover_near_location(
            location_q=city, vehicle_id=vehicle_id, radius_km=radius_km, category=category, kind=kind,
            connector=connector, max_price=max_price, available_only=available_only,
            compatible_only=compatible_only, limit=limit, offset=offset,
        )
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/chargers/{cid}/slots")
def slots(cid: str, date: str = Query(default=None)):
    c = db.row("SELECT c.*, u.name AS provider_name FROM chargers c LEFT JOIN users u ON u.id=c.host_id WHERE c.id=?", (cid,))
    if not c:
        raise HTTPException(404, "No such charger")
    d = date or ev.today_str()
    return dict(charger=ev.serialize(c), date=d, slots=ev.slots_for(c, d))


@app.get("/api/geocode")
def geocode(q: str):
    g = ev.geocode(q)
    if not g:
        raise HTTPException(404, f"Couldn't find '{q}'")
    return g


class PlanReq(BaseModel):
    origin: str
    destination: str
    vehicle_id: str = "nexon"
    battery_percent: float = 60
    corridor_km: Optional[float] = None
    reserve_pct: Optional[float] = None


@app.post("/api/route/plan")
def plan(b: PlanReq):
    if not 1 <= b.battery_percent <= 100:
        raise HTTPException(400, "Battery must be between 1 and 100")
    try:
        return ev.plan_trip(b.origin, b.destination, b.vehicle_id, b.battery_percent, corridor_km=b.corridor_km, reserve_pct=b.reserve_pct)
    except ValueError as e:
        raise HTTPException(404, str(e))


# ---------------------------------------------------------------- bookings
class BookReq(BaseModel):
    charger_id: str
    date: str
    start_hour: int
    hours: int = 1
    vehicle_id: Optional[str] = "nexon"


@app.post("/api/bookings")
def book(b: BookReq, u=Depends(need_role("driver", "admin"))):
    try:
        return ev.create_booking(u, b.charger_id, b.date, b.start_hour, b.hours, b.vehicle_id)
    except ev.BookingError as e:
        raise booking_error(e)


@app.get("/api/bookings/mine")
def my_bookings(u=Depends(need_user)):
    return db.rows("""SELECT b.*, c.name AS charger_name, c.city, c.address, c.connector FROM bookings b JOIN chargers c ON c.id=b.charger_id
                      WHERE b.user_id=? ORDER BY b.date DESC, b.start_hour DESC""", (u["id"],))


@app.post("/api/bookings/{bid}/cancel")
def cancel(bid: int, u=Depends(need_user)):
    try:
        return ev.cancel_booking(u, bid)
    except ev.BookingError as e:
        raise booking_error(e)


@app.get("/api/bookings/{bid}/ics")
def ics(bid: int, t: str = ""):
    u = user_from_token(t)
    b = ev.get_booking(bid)
    if not u or not b or u["id"] not in (b["user_id"], b["host_id"]) and u["role"] != "admin":
        raise HTTPException(404, "Not found")
    return Response(ev.ics_for(b), media_type="text/calendar", headers={"Content-Disposition": f"attachment; filename=charge-sethu-{bid}.ics"})


# ---------------------------------------------------------------- host
@app.get("/api/host/overview")
def host_overview(u=Depends(need_role("host"))):
    return ev.host_stats(u["id"])


@app.get("/api/host/bookings")
def host_bookings(u=Depends(need_role("host"))):
    return db.rows("""SELECT b.*, c.name AS charger_name, u.name AS driver_name FROM bookings b JOIN chargers c ON c.id=b.charger_id JOIN users u ON u.id=b.user_id
                      WHERE c.host_id=? ORDER BY b.date DESC, b.start_hour DESC""", (u["id"],))


class ChargerIn(BaseModel):
    name: str
    city: str
    address: str = ""
    lat: float
    lng: float
    connector: str
    power_kw: float
    price: float
    open_from: int = 7
    open_to: int = 21
    amenities: str = ""
    calendar_id: Optional[str] = None


def check_charger(b: ChargerIn):
    if b.connector not in ("Type2", "CCS2", "CHAdeMO"):
        raise HTTPException(400, "Connector must be Type2, CCS2 or CHAdeMO")
    if not 3 <= b.price <= 60:
        raise HTTPException(400, "Price must be between 3 and 60 rupees per kWh")
    if not 1 <= b.power_kw <= 350 or not 0 <= b.open_from < b.open_to <= 24:
        raise HTTPException(400, "Check power and opening hours")
    if not (6 <= b.lat <= 36 and 68 <= b.lng <= 98):
        raise HTTPException(400, "That location isn't in India")


@app.post("/api/host/chargers")
def add_charger(b: ChargerIn, u=Depends(need_role("host"))):
    check_charger(b)
    cid = f"c{db.row('SELECT COUNT(*) AS n FROM chargers')['n'] + 1}_{u['id'][-3:]}"
    db.run("INSERT INTO chargers VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
           (cid, u["id"], b.name, b.city, b.address, b.lat, b.lng, b.connector, "AC" if b.connector == "Type2" else "DC", b.power_kw, b.price, "pending",
            "community", 0, b.amenities, b.open_from, b.open_to, b.calendar_id or None, ev.now_ist().isoformat(timespec="seconds")))
    return ev.serialize(db.row("SELECT * FROM chargers WHERE id=?", (cid,)), host_view=True)


class ChargerPatch(BaseModel):
    price: Optional[float] = None
    open_from: Optional[int] = None
    open_to: Optional[int] = None
    calendar_id: Optional[str] = None
    amenities: Optional[str] = None


@app.patch("/api/host/chargers/{cid}")
def patch_charger(cid: str, b: ChargerPatch, u=Depends(need_role("host"))):
    c = db.row("SELECT * FROM chargers WHERE id=? AND host_id=?", (cid, u["id"]))
    if not c:
        raise HTTPException(404, "Not your charger")
    v = {**c, **{k: val for k, val in b.model_dump().items() if val is not None}}
    if not 3 <= v["price"] <= 60 or not 0 <= v["open_from"] < v["open_to"] <= 24:
        raise HTTPException(400, "Check price (3 to 60) and opening hours")
    db.run("UPDATE chargers SET price=?, open_from=?, open_to=?, calendar_id=?, amenities=? WHERE id=?",
           (v["price"], v["open_from"], v["open_to"], v["calendar_id"], v["amenities"], cid))
    return ev.serialize(db.row("SELECT * FROM chargers WHERE id=?", (cid,)), host_view=True)


# ---------------------------------------------------------------- admin
@app.get("/api/admin/overview")
def admin_overview(u=Depends(need_role("admin"))):
    return ev.admin_overview()


@app.get("/api/admin/chargers")
def admin_chargers(u=Depends(need_role("admin"))):
    return db.rows("SELECT c.*, u.name AS host_name FROM chargers c LEFT JOIN users u ON u.id=c.host_id ORDER BY CASE c.status WHEN 'pending' THEN 0 ELSE 1 END, c.name")


class StatusIn(BaseModel):
    status: str


@app.post("/api/admin/chargers/{cid}/status")
def admin_status(cid: str, b: StatusIn, u=Depends(need_role("admin"))):
    if b.status not in ("approved", "rejected", "pending"):
        raise HTTPException(400, "Bad status")
    if not db.row("SELECT 1 AS x FROM chargers WHERE id=?", (cid,)):
        raise HTTPException(404, "No such charger")
    db.run("UPDATE chargers SET status=? WHERE id=?", (b.status, cid))
    return dict(id=cid, status=b.status)


@app.get("/api/admin/bookings")
def admin_bookings(u=Depends(need_role("admin"))):
    return db.rows("""SELECT b.*, c.name AS charger_name, u.name AS driver_name FROM bookings b JOIN chargers c ON c.id=b.charger_id JOIN users u ON u.id=b.user_id
                      ORDER BY b.date DESC, b.start_hour DESC LIMIT 100""")


# ---------------------------------------------------------------- copilot
class Msg(BaseModel):
    role: str
    text: str


class CopilotReq(BaseModel):
    messages: list[Msg]
    vehicle_id: Optional[str] = "nexon"
    battery: Optional[float] = None
    origin: Optional[str] = None
    destination: Optional[str] = None
    corridor_km: Optional[float] = None
    reserve_pct: Optional[float] = None
    selected_charger_id: Optional[str] = None
    pending: Optional[dict] = None


@app.post("/api/copilot")
def copilot_endpoint(b: CopilotReq, u=Depends(need_user)):
    return copilot.handle([m.model_dump() for m in b.messages], b.model_dump(exclude={"messages"}), u)


# ---------------------------------------------------------------- built frontend (npm run build) served from the same origin
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@app.get("/{path:path}")
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "No such endpoint")
    if not DIST.exists():
        return Response("Frontend not built yet. Run: cd frontend && npm install && npm run build  (or use npm run dev)", media_type="text/plain")
    f = (DIST / path).resolve()
    if path and f.is_file() and DIST in f.parents:
        return FileResponse(f)
    return FileResponse(DIST / "index.html")
