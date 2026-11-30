"""Run: python test_smoke.py   (works offline: routing/geocoding fall back to estimates)"""
from fastapi.testclient import TestClient
from app.main import app
import datetime as dt

c = TestClient(app)
tok = lambda uid: {"Authorization": "Bearer " + c.post("/api/login", json={"user_id": uid}).json()["token"]}
ok = lambda name, cond, extra="": print(("PASS " if cond else "FAIL ") + name, extra) or cond
res = []

res.append(ok("health", c.get("/api/health").json()["ok"]))
p = c.post("/api/route/plan", json={"origin": "Coimbatore", "destination": "Ooty", "vehicle_id": "nexon", "battery_percent": 25}).json()
rec = p["routes"][p["recommended"]]
res.append(ok("Coimbatore->Ooty @25% feasible with stop(s)", rec["feasible"] and len(rec["stops"]) >= 1, f"{rec['distance_km']}km stops={[s['name'] for s in rec['stops']]} arrive={rec['arrival_soc_pct']}% src={p['source']}"))
res.append(ok("arrival battery stays above 10% reserve", rec["arrival_soc_pct"] >= 10))
p2 = c.post("/api/route/plan", json={"origin": "Coimbatore", "destination": "Chennai", "vehicle_id": "nexon", "battery_percent": 40}).json()
r2 = p2["routes"][p2["recommended"]]
res.append(ok("Coimbatore->Chennai honestly infeasible (network gaps)", not r2["feasible"], r2["problem"]))
res.append(ok("unknown place gives 404", c.post("/api/route/plan", json={"origin": "Coimbatore", "destination": "zzqxv nowhere"}).status_code == 404))

tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()
d = c.post("/api/bookings", headers=tok("u_priya"), json={"charger_id": "c1", "date": tomorrow, "start_hour": 17, "vehicle_id": "nexon"})
res.append(ok("double booking blocked (c1 17:00 pre-seeded)", d.status_code == 409, d.json()["detail"]["message"]))
b = c.post("/api/bookings", headers=tok("u_priya"), json={"charger_id": "c1", "date": tomorrow, "start_hour": 15, "hours": 2, "vehicle_id": "nexon"})
res.append(ok("booking created", b.status_code == 200, f"id={b.json().get('id')} cal={b.json().get('calendar_status')}"))
b2 = c.post("/api/bookings", headers=tok("u_arun"), json={"charger_id": "c1", "date": tomorrow, "start_hour": 16, "vehicle_id": "zs"})
res.append(ok("overlapping booking blocked", b2.status_code == 409))
res.append(ok("incompatible connector blocked", c.post("/api/bookings", headers=tok("u_arun"), json={"charger_id": "c15", "date": tomorrow, "start_hour": 10}).status_code == 400))
res.append(ok("pending charger not bookable", c.post("/api/bookings", headers=tok("u_arun"), json={"charger_id": "c16", "date": tomorrow, "start_hour": 10}).status_code == 400))
res.append(ok("ics download", "BEGIN:VCALENDAR" in c.get(f"/api/bookings/{b.json()['id']}/ics", params={"t": tok('u_priya')['Authorization'][7:]}).text))
res.append(ok("cancel frees slot", c.post(f"/api/bookings/{b.json()['id']}/cancel", headers=tok("u_priya")).json()["status"] == "cancelled"))

res.append(ok("host cannot book", c.post("/api/bookings", headers=tok("h_kavitha"), json={"charger_id": "c2", "date": tomorrow, "start_hour": 10}).status_code == 403))
res.append(ok("driver blocked from admin", c.get("/api/admin/overview", headers=tok("u_priya")).status_code == 403))
res.append(ok("admin overview", c.get("/api/admin/overview", headers=tok("a_root")).json()["bookings"] > 0))
res.append(ok("admin approves pending", c.post("/api/admin/chargers/c16/status", headers=tok("a_root"), json={"status": "approved"}).status_code == 200))
res.append(ok("host overview", c.get("/api/host/overview", headers=tok("h_kavitha")).json()["earnings_inr"] > 0))
res.append(ok("host edits price", c.patch("/api/host/chargers/c1", headers=tok("h_kavitha"), json={"price": 10}).json()["price"] == 10))
res.append(ok("host cannot edit others", c.patch("/api/host/chargers/c2", headers=tok("h_kavitha"), json={"price": 10}).status_code == 404))
res.append(ok("forged token rejected", c.get("/api/me", headers={"Authorization": "Bearer u_priya.deadbeef"}).status_code == 401))

H = tok("u_priya")
def say(text, **kw):
    r = c.post("/api/copilot", headers=H, json={"messages": [{"role": "user", "text": text}], "vehicle_id": "nexon", **kw}).json()
    print("   >", text, "\n   <", r["reply"]); return r
r = say("Plan a trip from Coimbatore to Ooty, my battery is 25 percent")
res.append(ok("copilot plans route", any(a["type"] == "route" for a in r["actions"])))
r = say("Show me the cheapest charger near Coonoor")
res.append(ok("copilot searches", any(a["type"] == "show_chargers" for a in r["actions"])))
r = say("Book Gandhipuram Fast Hub tomorrow at 5 pm")
pend = r["pending"]
res.append(ok("copilot prepares but does NOT book", pend is not None and not any(a["type"] == "booked" for a in r["actions"])))
before = c.get("/api/bookings/mine", headers=H).json()
r2 = c.post("/api/copilot", headers=H, json={"messages": [{"role": "user", "text": "yes"}], "pending": pend, "vehicle_id": "nexon"}).json()
after = c.get("/api/bookings/mine", headers=H).json()
print("   <", r2["reply"])
res.append(ok("saying yes creates exactly one booking", len(after) == len(before) + 1 and any(a["type"] == "booked" for a in r2["actions"])))
r = say("Book Kavitha's Courtyard tomorrow at 5 pm")
res.append(ok("copilot reports conflict + alternatives", pend is not None and "booked" in r["reply"].lower() and r["pending"] is None))
r = c.post("/api/copilot", headers=tok("h_kavitha"), json={"messages": [{"role": "user", "text": "how are my earnings today"}]}).json()
print("   <", r["reply"]); res.append(ok("host copilot", "booking" in r["reply"]))
print(f"\n{sum(res)}/{len(res)} passed")
