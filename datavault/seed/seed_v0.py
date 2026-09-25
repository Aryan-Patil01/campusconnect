"""
datavault/seed/seed_v0.py
-------------------------
Seed script: inserts a realistic starting dataset into data/campus.db.

Run via:
    python manage.py seed

What gets inserted
------------------
  Colleges  : 3  (SIT, LCE, NFI)
  Users     : 4  (2 students at SIT, 1 student at LCE, 1 admin – no college)
  Resources : 10 (mix of resource types, colleges, semesters)
  Listings  :  8 (mix of categories, prices, conditions)
  Team posts:  6 (mix of project / hackathon, open / closed)
  Events    :  6 (mix of post types; all published so they are searchable)
  ─────────────
  Total     : 30 content rows

All file paths are fictional placeholders — no real files are needed.
SHA-256 values are deterministic hex strings (not real hashes).

The script is idempotent in the sense that it aborts cleanly if any of
the seed colleges already exist, preventing double-inserts on re-run.
"""

import hashlib
import sys

import bcrypt


# ---------------------------------------------------------------------------
# Entry point (called by manage.py)
# ---------------------------------------------------------------------------

def run(conn) -> None:
    """
    Insert all seed data into `conn`.  The caller is responsible for
    committing or rolling back.  Aborts with a clear message if the
    database appears to be already seeded.
    """
    # Guard: abort if SIT already present
    existing = conn.execute(
        "SELECT id FROM colleges WHERE short_name = 'SIT'"
    ).fetchone()
    if existing:
        print(
            "Seed data already present (college 'SIT' exists). "
            "Delete data/campus.db and re-run 'python manage.py init-db' "
            "followed by 'python manage.py seed' to start fresh."
        )
        sys.exit(0)

    # -----------------------------------------------------------------------
    # Colleges
    # -----------------------------------------------------------------------
    college_rows = [
        ("Sunrise Institute of Technology",  "SIT"),
        ("Lakeview College of Engineering",  "LCE"),
        ("Northfield Institute",             "NFI"),
    ]
    for name, short in college_rows:
        conn.execute(
            "INSERT INTO colleges (name, short_name) VALUES (?, ?)",
            (name, short),
        )
    conn.commit()

    c = {
        row["short_name"]: row["id"]
        for row in conn.execute("SELECT id, short_name FROM colleges").fetchall()
    }

    # -----------------------------------------------------------------------
    # Users  (passwords are bcrypt hashes of "Password1!")
    # -----------------------------------------------------------------------
    _pw = bcrypt.hashpw(b"Password1!", bcrypt.gensalt(rounds=4)).decode()

    user_rows = [
        # name,          email,                  role,      college key
        ("Alice Kumar",  "alice@sit.edu",         "student", "SIT"),
        ("Bob Sharma",   "bob@sit.edu",           "student", "SIT"),
        ("Carol Nair",   "carol@lce.edu",         "student", "LCE"),
        ("Admin User",   "admin@campusconnect",   "admin",   None),
    ]
    for name, email, role, col_key in user_rows:
        college_id = c[col_key] if col_key else None
        conn.execute(
            "INSERT INTO users (name, email, password_hash, role, college_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (name, email, _pw, role, college_id),
        )
    conn.commit()

    u = {
        row["email"]: row["id"]
        for row in conn.execute("SELECT id, email FROM users").fetchall()
    }
    alice = u["alice@sit.edu"]
    bob   = u["bob@sit.edu"]
    carol = u["carol@lce.edu"]
    admin = u["admin@campusconnect"]

    # -----------------------------------------------------------------------
    # Resources (10)
    # -----------------------------------------------------------------------
    from datavault.repos import resources

    def _sha(s: str) -> str:
        return hashlib.sha256(s.encode()).hexdigest()

    resource_data = [
        # (uploader, title, description, type, course, subject, sem, dept, college, tags, filename)
        (alice, "ESP32 Getting Started – IoT Lab Manual",
         "Step-by-step ESP32 setup with Wi-Fi and GPIO examples.",
         "lab-manual",  "CS601", "IoT",               6, "CS", "SIT",
         "esp32, iot, lab",           "esp32_lab.pdf"),

        (alice, "Arduino vs ESP32 vs Raspberry Pi – Comparison Notes",
         "Side-by-side comparison of three popular embedded platforms.",
         "notes",       "CS501", "Embedded Systems",  5, "CS", "LCE",
         "esp32, arduino, raspberry-pi", "comparison_notes.docx"),

        (bob,  "Smart Irrigation using ESP32 – Mini Project Report",
         "IoT-based irrigation system using soil moisture and DHT11.",
         "project-report","CS701","IoT Projects",     7, "CS", "NFI",
         "esp32, iot, report",        "smart_irrigation.pdf"),

        (alice, "ESP-32 Wi-Fi Sensor Node Tutorial",
         "Connecting multiple sensors over MQTT.",
         "tutorial",   "CS601", "IoT",               6, "CS", "SIT",
         "wifi, sensors, mqtt",       "sensor_node_tutorial.pdf"),

        (bob,  "Embedded Systems Unit 4 – Microcontroller Peripherals",
         "Covers UART, SPI, I2C and ADC on common MCUs including ESP32.",
         "ppt",         "CS501", "Embedded Systems",  5, "CS", "LCE",
         "unit-4, peripherals, uart", "unit4_peripherals.pptx"),

        (carol,"Python for Data Science – Lecture Slides",
         "NumPy, Pandas, Matplotlib; practical examples.",
         "ppt",         "DS301", "Data Science",      3, "IT", "LCE",
         "python, numpy, pandas",     "python_ds.pptx"),

        (carol,"Database Management Systems – Previous Year Papers",
         "Question papers from 2021–2024.",
         "previous-year-paper","DB401","DBMS",        4, "CS", "LCE",
         "dbms, sql, previous-year",  "dbms_pyp.pdf"),

        (alice,"Operating Systems – Process Synchronisation Notes",
         "Semaphores, monitors, deadlock detection.",
         "notes",       "OS501", "Operating Systems", 5, "CS", "SIT",
         "os, synchronisation, deadlock","os_sync_notes.pdf"),

        (bob,  "Computer Networks – Subnetting Cheat Sheet",
         "Quick reference for CIDR, VLSM and subnet masks.",
         "notes",       "CN401", "Computer Networks", 4, "CS", "NFI",
         "networking, subnetting, cidr","subnetting.pdf"),

        (carol,"Machine Learning Lab Manual",
         "scikit-learn pipelines, cross-validation, confusion matrices.",
         "lab-manual",  "ML601","Machine Learning",   6, "IT", "LCE",
         "ml, sklearn, lab",          "ml_lab.pdf"),
    ]

    resource_ids = []
    for i, (uid, title, desc, rtype, code, subj, sem, dept, col_key, tags, fname) in enumerate(resource_data):
        r = resources.create(
            conn,
            uploader_id=uid,
            title=title,
            description=desc,
            resource_type=rtype,
            course_code=code,
            subject=subj,
            semester=sem,
            department=dept,
            college_id=c[col_key],
            tags=tags,
            file_path=f"storage/resources/2026/{i:04d}_{fname}",
            original_name=fname,
            size_bytes=(i + 1) * 51200,
            sha256=_sha(f"resource-{i}-{fname}"),
        )
        resource_ids.append(r["id"])

    # -----------------------------------------------------------------------
    # Listings (8)
    # -----------------------------------------------------------------------
    from datavault.repos import listings

    listing_data = [
        # (seller, title, desc, category, condition, type, price, college, tags, method, value)
        (alice, "ESP32 DevKit V1 (30-pin) – Brand New",
         "Never used. Bought two, need one.",
         "microcontroller","new",  "sell", 450, "SIT",
         "esp32, microcontroller",
         "email", "alice@sit.edu"),

        (bob,  "ESP32-CAM Module with USB Programmer",
         "Used once for a project demo. Fully functional.",
         "module",       "like_new","sell", 550, "SIT",
         "esp32-cam, camera, wifi",
         "phone", "9876543210"),

        (carol,"IoT Sensor Kit (DHT11, MQ-2, OLED)",
         "Complete kit with breadboard and jumper wires.",
         "kit",          "used",  "sell", 380, "LCE",
         "esp32, dht11, sensors",
         "handle", "@carol_lce"),

        (alice,"Arduino Uno R3 + Starter Kit",
         "Original kit, all components present.",
         "kit",          "like_new","sell", 700, "SIT",
         "arduino, starter-kit",
         "email", "alice@sit.edu"),

        (bob,  "GATE CS 2023 Study Material (Printed)",
         "Comprehensive printed notes + previous papers.",
         "book",         "used",  "sell", 300, "SIT",
         "gate, cs, study-material",
         "email", "bob@sit.edu"),

        (carol,"Raspberry Pi 4 Model B (4 GB)",
         "Selling after switching to Jetson Nano.",
         "module",       "like_new","sell", 4500,"LCE",
         "raspberry-pi, sbc, linux",
         "phone", "9988776655"),

        (alice,"Soldering Iron + Stand + Solder Wire",
         "60 W station, temperature adjustable.",
         "tool",         "used",  "sell", 350, "SIT",
         "soldering, tools, electronics",
         "email", "alice@sit.edu"),

        (bob,  "USB Logic Analyser (8-channel)",
         "Works with PulseView / Sigrok.",
         "tool",         "new",   "sell", 500, "NFI",
         "logic-analyser, debug, sigrok",
         "handle", "@bob_nfi"),
    ]

    listing_ids = []
    for seller, title, desc, cat, cond, ltype, price, col_key, tags, method, value in listing_data:
        lst = listings.create(
            conn,
            seller_id=seller,
            title=title,
            description=desc,
            category=cat,
            condition=cond,
            listing_type=ltype,
            price_inr=price,
            college_id=c[col_key],
            tags=tags,
            contact_method=method,
            contact_value=value,
        )
        listing_ids.append(lst["id"])

    # -----------------------------------------------------------------------
    # Team posts (6)
    # -----------------------------------------------------------------------
    from datavault.repos import teams

    team_data = [
        # (owner, title, desc, type, college, size, tags, roles, close?)
        (alice,
         "Smart Attendance using ESP32 + Face Recognition",
         "Hackathon project: ESP32-CAM + OpenCV on a Pi. Need two more devs.",
         "hackathon", "SIT", 4,
         "esp32, opencv, python, face-recognition",
         [{"role_name":"Python/OpenCV dev",  "skills":"python, opencv", "slots":1},
          {"role_name":"Embedded C dev",     "skills":"c, esp32",       "slots":1}],
         False),

        (bob,
         "Campus Air Quality Monitor (ESP32 + MQ135)",
         "Real-time AQI dashboard for the campus. Looking for a web dev.",
         "project", "SIT", 3,
         "esp32, mq135, flask, react",
         [{"role_name":"Web dashboard dev",  "skills":"flask, react",   "slots":1}],
         False),

        (carol,
         "ESP32 Home Automation Prototype",
         "Relay control via MQTT. Already have 4/4 members.",
         "project", "LCE", 4,
         "esp32, mqtt, home-automation",
         [{"role_name":"IoT developer",      "skills":"esp32, mqtt",    "slots":1}],
         True),   # will be closed after creation

        (alice,
         "ML-Based Leaf Disease Detection (Raspberry Pi)",
         "Final year project using MobileNet on Pi.",
         "project", "SIT", 3,
         "raspberry-pi, ml, tensorflow, python",
         [{"role_name":"ML engineer",        "skills":"tensorflow, python","slots":1},
          {"role_name":"Hardware integrator","skills":"raspberry-pi, gpio","slots":1}],
         False),

        (carol,
         "Blockchain-based Certificate Verification System",
         "Smart contracts on Ethereum. Hackathon track.",
         "hackathon", "LCE", 4,
         "blockchain, ethereum, solidity",
         [{"role_name":"Solidity dev",       "skills":"solidity, web3", "slots":1},
          {"role_name":"Frontend dev",       "skills":"react, js",      "slots":1}],
         False),

        (bob,
         "Autonomous Line-Following Robot",
         "PID control with IR sensors. Need one more embedded dev.",
         "project", "NFI", 3,
         "robotics, pid, embedded-c, arduino",
         [{"role_name":"Embedded C dev",     "skills":"c, arduino, pid","slots":1}],
         False),
    ]

    for owner, title, desc, ptype, col_key, size, tags, roles, should_close in team_data:
        post = teams.create_post(
            conn,
            owner_id=owner,
            title=title,
            description=desc,
            post_type=ptype,
            college_id=c[col_key],
            team_size=size,
            tags=tags,
            roles=roles,
        )
        if should_close:
            teams.close_post(conn, post["id"])

    # -----------------------------------------------------------------------
    # Events (6) — all published so they are immediately searchable
    # -----------------------------------------------------------------------
    from datavault.repos import events as ev_repo

    event_data = [
        ("workshop",
         "IoT & ESP32 Hands-on Workshop (2 days)",
         "Practical two-day workshop. Bring your own ESP32 kit.",
         "2026-10-10", "https://sit.edu/events/esp32-ws",
         "esp32, iot, workshop"),

        ("hackathon",
         "SmartCampus IoT Hackathon 2026",
         "36-hour hackathon. Prizes worth ₹50,000. Theme: campus automation.",
         "2026-11-07", "https://sit.edu/events/smarthack",
         "hackathon, iot, esp32, campus"),

        ("tech_update",
         "Tech Note: Choosing a Wi-Fi/BLE Microcontroller for Student IoT Projects",
         "Compares ESP32, ESP8266 and nRF52 on power, cost and SDK quality.",
         None, None,
         "esp32, ble, wifi, microcontroller"),

        ("opportunity",
         "Summer Internship: Embedded Systems – NovaTech Pvt Ltd",
         "6-week paid internship. Requires basic ESP32 / Arduino experience.",
         "2026-04-15", "https://novatech.example/intern",
         "internship, embedded, esp32"),

        ("seminar",
         "Introduction to Machine Learning for Engineers",
         "One-day seminar covering regression, classification and neural nets.",
         "2026-10-25", "https://lce.edu/events/ml-seminar",
         "ml, python, seminar"),

        ("announcement",
         "Platform Launch: CampusConnect is Live!",
         "We are excited to announce the launch of CampusConnect. "
         "Search across resources, marketplace, teams and events.",
         None, None,
         "announcement, launch"),
    ]

    for ptype, title, body, edate, link, tags in event_data:
        draft = ev_repo.create(
            conn,
            admin_id=admin,
            post_type=ptype,
            title=title,
            body=body,
            event_date=edate,
            link=link,
            tags=tags,
        )
        ev_repo.publish(conn, draft["id"])

    conn.commit()

    # -----------------------------------------------------------------------
    # Summary
    # -----------------------------------------------------------------------
    def _count(table):
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    print("Seed complete.")
    print(f"  colleges    : {_count('colleges')}")
    print(f"  users       : {_count('users')}")
    print(f"  resources   : {_count('resources')}")
    print(f"  listings    : {_count('listings')}")
    print(f"  team_posts  : {_count('team_posts')}")
    print(f"  events      : {_count('events')}")
    total = (
        _count("resources")
        + _count("listings")
        + _count("team_posts")
        + _count("events")
    )
    print(f"  -----------------")
    print(f"  content total: {total}")
    print(f"  index_jobs  : {_count('index_jobs')} queued")
