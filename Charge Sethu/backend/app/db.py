import json, sqlite3, datetime as dt
from contextlib import closing
from zoneinfo import ZoneInfo
from .config import DB_PATH

IST = ZoneInfo("Asia/Kolkata")


def connect(autocommit=False):
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    if autocommit:
        c.isolation_level = None
    return c


def rows(sql, args=()):
    with closing(connect()) as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def row(sql, args=()):
    r = rows(sql, args)
    return r[0] if r else None


def run(sql, args=()):
    with closing(connect()) as c:
        cur = c.execute(sql, args)
        c.commit()
        return cur.lastrowid


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, name TEXT, role TEXT, email TEXT, blurb TEXT);
CREATE TABLE IF NOT EXISTS chargers(
  id TEXT PRIMARY KEY, host_id TEXT, name TEXT, city TEXT, address TEXT, lat REAL, lng REAL,
  connector TEXT, kind TEXT, power_kw REAL, price REAL, status TEXT, source TEXT, rating REAL,
  amenities TEXT, open_from INTEGER, open_to INTEGER, calendar_id TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS bookings(
  id INTEGER PRIMARY KEY AUTOINCREMENT, charger_id TEXT, user_id TEXT, vehicle_id TEXT, date TEXT,
  start_hour INTEGER, hours INTEGER, status TEXT, est_kwh REAL, est_cost REAL,
  calendar_status TEXT, calendar_event_id TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS external_cache(
  cache_key TEXT PRIMARY KEY, provider TEXT, payload TEXT, fetched_at TEXT);
"""


def cache_get(key, max_age_sec=900):
    r = row("SELECT payload, fetched_at FROM external_cache WHERE cache_key=?", (key,))
    if not r:
        return None, None
    try:
        age = (dt.datetime.now(IST) - dt.datetime.fromisoformat(r["fetched_at"])).total_seconds()
        if age <= max_age_sec:
            return json.loads(r["payload"]), r["fetched_at"]
    except Exception:
        pass
    return None, None


def cache_set(key, provider, payload):
    ts = dt.datetime.now(IST).isoformat(timespec="seconds")
    run("INSERT OR REPLACE INTO external_cache(cache_key, provider, payload, fetched_at) VALUES(?,?,?,?)",
        (key, provider, json.dumps(payload), ts))
    return ts

USERS = [
    ("u_priya", "Priya Raman", "driver", "priya@example.com", "Nexon EV owner, Singanallur"),
    ("u_arun", "Arun Kumar", "driver", "arun@example.com", "Weekend hill-station driver"),
    ("h_kavitha", "Kavitha Subramaniam", "host", "kavitha@example.com", "Two home chargers in Coimbatore"),
    ("h_senthil", "Senthil Murugan", "host", "senthil@example.com", "Highway fast-charge operator"),
    ("h_ravi", "Ravi Thomas", "host", "ravi@example.com", "Nilgiris tea-estate host"),
    ("a_root", "Bhavith Kiran", "admin", "admin@chargesethu.example", "Platform operations"),
]

# id, host, name, city, address, lat, lng, connector, kind, kW, price, status, source, rating, amenities, from, to, calendar
CHARGERS = [
    ("c1", "h_kavitha", "Kavitha's Courtyard", "Coimbatore", "RS Puram, Coimbatore", 11.0071, 76.9503, "Type2", "AC", 7.4, 9.0, "approved", "community", 4.8, "Covered parking, filter coffee", 6, 22),
    ("c2", "h_senthil", "Gandhipuram Fast Hub", "Coimbatore", "Cross Cut Rd, Gandhipuram", 11.0183, 76.9725, "CCS2", "DC", 30, 16.0, "approved", "commercial", 4.5, "Restrooms, snacks", 6, 23),
    ("c3", "h_kavitha", "Singanallur Garden Plug", "Coimbatore", "Near Singanallur Lake", 10.9985, 77.0310, "Type2", "AC", 3.3, 7.5, "approved", "community", 4.6, "Garden seating", 7, 21),
    ("c4", "h_senthil", "Peelamedu Tech Park Bay", "Coimbatore", "Avinashi Rd, Peelamedu", 11.0250, 77.0021, "CCS2", "DC", 60, 18.0, "approved", "commercial", 4.4, "Cafe, Wi-Fi", 0, 24),
    ("c5", "h_senthil", "Mettupalayam Highway Stop", "Mettupalayam", "Ooty Main Rd, Mettupalayam", 11.2990, 76.9380, "CCS2", "DC", 30, 15.0, "approved", "commercial", 4.3, "Tea stall, restrooms", 5, 23),
    ("c6", "h_ravi", "Coonoor Tea Estate Plug", "Coonoor", "Sim's Park Rd, Coonoor", 11.3530, 76.7959, "Type2", "AC", 7.4, 11.0, "approved", "community", 4.9, "Estate tea, view deck", 7, 20),
    ("c7", "h_ravi", "Kotagiri Homestay Charger", "Kotagiri", "Kotagiri Town", 11.4224, 76.8618, "Type2", "AC", 7.4, 10.0, "approved", "community", 4.7, "Homestay breakfast", 7, 20),
    ("c8", "h_ravi", "Ooty Lake Road Fast Charge", "Ooty", "Boat House Rd, Ooty", 11.4102, 76.6950, "CCS2", "DC", 30, 19.0, "approved", "commercial", 4.2, "Parking, snacks", 6, 22),
    ("c9", "h_kavitha", "Pollachi Farmhouse Plug", "Pollachi", "Coconut farm, Pollachi", 10.6609, 77.0048, "Type2", "AC", 7.4, 8.0, "approved", "community", 4.8, "Tender coconut", 7, 20),
    ("c10", "h_senthil", "Palani Bypass DC", "Palani", "Dindigul Rd, Palani", 10.4500, 77.5200, "CCS2", "DC", 50, 17.0, "approved", "commercial", 4.4, "Dhaba, restrooms", 0, 24),
    ("c11", "h_senthil", "Dindigul Roadside Hub", "Dindigul", "NH44, Dindigul", 10.3673, 77.9803, "CCS2", "DC", 60, 17.5, "approved", "commercial", 4.5, "Restaurant, restrooms", 0, 24),
    ("c12", "h_kavitha", "Madurai Meenakshi Nagar Plug", "Madurai", "Meenakshi Nagar, Madurai", 9.9330, 78.1250, "Type2", "AC", 7.4, 9.5, "approved", "community", 4.6, "Covered parking", 6, 22),
    ("c13", "h_senthil", "Tiruppur Knit Hub", "Tiruppur", "Avinashi Rd, Tiruppur", 11.1085, 77.3411, "CCS2", "DC", 30, 15.5, "approved", "commercial", 4.1, "Restrooms", 6, 23),
    ("c14", "h_senthil", "Erode Bypass Charge", "Erode", "Perundurai Rd, Erode", 11.3410, 77.7172, "CCS2", "DC", 50, 16.5, "approved", "commercial", 4.3, "Food court", 0, 24),
    ("c15", "h_senthil", "Salem Steel City CHAdeMO", "Salem", "Omalur Rd, Salem", 11.6643, 78.1460, "CHAdeMO", "DC", 25, 14.0, "approved", "commercial", 4.0, "Restrooms", 6, 22),
    ("c16", "h_ravi", "Karamadai Hillside Plug", "Karamadai", "Karamadai, Coimbatore", 11.2400, 76.9600, "Type2", "AC", 7.4, 8.0, "pending", "community", 0, "Hillside parking", 7, 20),
    ("c17", "h_kavitha", "Sulur Mango Farm", "Sulur", "Sulur, Coimbatore", 11.0250, 77.1300, "Type2", "AC", 7.4, 8.5, "pending", "community", 0, "Farm stay", 7, 20),
]


def init():
    with closing(connect()) as c:
        c.executescript(SCHEMA)
        c.commit()
    # Keep the built-in administrator identity correct for both fresh and existing databases.
    with closing(connect()) as c:
        c.execute("UPDATE users SET name=?, email=?, blurb=? WHERE id=?", ("Bhavith Kiran", "admin@chargesethu.example", "Platform operations", "a_root"))
        c.commit()
    if row("SELECT 1 AS x FROM users LIMIT 1"):
        return
    now = dt.datetime.now(IST).isoformat(timespec="seconds")
    with closing(connect()) as c:
        c.executemany("INSERT INTO users VALUES(?,?,?,?,?)", USERS)
        for ch in CHARGERS:
            c.execute("INSERT INTO chargers VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,?)", (*ch, now))
        today = dt.datetime.now(IST).date()
        d = lambda n: (today + dt.timedelta(days=n)).isoformat()
        seed = [  # charger, user, vehicle, date, start, hours, status, kwh
            ("c1", "u_priya", "nexon", d(-6), 9, 2, "completed", 14.0), ("c2", "u_arun", "zs", d(-5), 14, 1, "completed", 22.0),
            ("c1", "u_arun", "xuv400", d(-3), 18, 2, "completed", 14.5), ("c4", "u_priya", "nexon", d(-2), 12, 1, "completed", 28.0),
            ("c6", "u_arun", "nexon", d(-1), 11, 2, "completed", 14.0), ("c3", "u_priya", "tiago", d(-1), 20, 1, "completed", 3.0),
            ("c1", "u_arun", "zs", d(0), 19, 1, "confirmed", 6.7), ("c2", "u_priya", "nexon", d(1), 10, 1, "confirmed", 27.0),
            ("c1", "u_arun", "zs", d(1), 17, 1, "confirmed", 6.7), ("c5", "u_priya", "nexon", d(2), 8, 1, "confirmed", 27.0),
            ("c8", "u_arun", "atto3", d(3), 15, 1, "confirmed", 27.0),
        ]
        for ch_id, u, v, date, st, hrs, status, kwh in seed:
            price = c.execute("SELECT price FROM chargers WHERE id=?", (ch_id,)).fetchone()[0]
            c.execute("INSERT INTO bookings(charger_id,user_id,vehicle_id,date,start_hour,hours,status,est_kwh,est_cost,calendar_status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (ch_id, u, v, date, st, hrs, status, kwh, round(kwh * price, 2), "not_configured", now))
        c.commit()
