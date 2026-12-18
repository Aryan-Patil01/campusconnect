"""
datavault/seed/seed_v1.py
--------------------------
Full ~300-item seed dataset (§18.2).

Counts (on top of whatever seed_v0 inserted):
  Resources   : 110 new  → 120 total
  Listings    :  82 new  →  90 total
  Team posts  :  44 new  →  50 total
  Events      :  34 new  →  40 total
  ─────────────────────────────────
  Content     : 300 total

Also adds two extra users (Dave at NFI, Eve at SIT) so the new items
have varied uploaders.

Deliberately tricky cases (see tests/data/tricky.md for details):
  TC-1  ESP-32 hyphen variant (title + tags use "ESP-32"; tokenizer → esp32)
  TC-2  ESP32-CAM variant (title uses "ESP32-CAM"; tokenizer → esp32, cam)
  TC-3  Sold ESP32 listing (created then mark_sold → tombstone)
  TC-4  Full team (all role slots filled → status=closed)
  TC-5  Scanned PDF — no text layer (index_state forced to 'metadata_only')
  TC-6  Corrupt PDF (index_state forced to 'failed', attempts=3)
  TC-7  Duplicate-upload target (unique sha256; a second attempt would get 409)
  TC-8  Very long report (size_bytes=18 MB, long description for length norm)
  TC-9  Title-only match ("oscilloscope" appears only in title, not body/tags)
  TC-10 Body-only match ("oscilloscope" appears only in description, not title)
  TC-11 Near-tied scores (two resources with deliberately similar tf vectors)
"""

import hashlib
import sys


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def run(conn) -> None:
    """
    Extend the existing seed with ~270 more content rows.
    Aborts cleanly if seed_v1 has already run (guards on a sentinel resource
    title that only this script inserts).
    """
    sentinel = conn.execute(
        "SELECT id FROM resources WHERE title = 'SEED-V1-SENTINEL'"
    ).fetchone()
    if sentinel:
        ensure_kle_tech(conn)
        print(
            "seed_v1 already applied (sentinel row found). "
            "Ensured KLE Tech seed data is present."
        )
        return

    # ------------------------------------------------------------------
    # Resolve existing colleges and users
    # ------------------------------------------------------------------
    c = {
        row["short_name"]: row["id"]
        for row in conn.execute("SELECT id, short_name FROM colleges").fetchall()
    }
    if not c:
        print("No colleges found — run seed_v0 first.")
        sys.exit(1)

    u = {
        row["email"]: row["id"]
        for row in conn.execute("SELECT id, email FROM users").fetchall()
    }

    alice = u.get("alice@sit.edu")
    bob   = u.get("bob@sit.edu")
    carol = u.get("carol@lce.edu")
    admin = u.get("admin@campusconnect")

    # Add two more students if not present
    import bcrypt
    _pw = bcrypt.hashpw(b"Password1!", bcrypt.gensalt(rounds=4)).decode()

    for name, email, col_key in [
        ("Dave Pillai", "dave@nfi.edu",  "NFI"),
        ("Eve Thomas",  "eve@sit.edu",   "SIT"),
    ]:
        if email not in u:
            conn.execute(
                "INSERT INTO users (name, email, password_hash, role, college_id) "
                "VALUES (?, ?, ?, 'student', ?)",
                (name, email, _pw, c[col_key]),
            )
    conn.commit()

    # Refresh user map
    u = {
        row["email"]: row["id"]
        for row in conn.execute("SELECT id, email FROM users").fetchall()
    }
    alice = u["alice@sit.edu"]
    bob   = u["bob@sit.edu"]
    carol = u["carol@lce.edu"]
    admin = u["admin@campusconnect"]
    dave  = u["dave@nfi.edu"]
    eve   = u["eve@sit.edu"]

    def _sha(s: str) -> str:
        return hashlib.sha256(s.encode()).hexdigest()

    # ------------------------------------------------------------------
    # Import repo layer
    # ------------------------------------------------------------------
    from datavault.repos import resources, listings, teams, events as ev_repo

    # ==================================================================
    # RESOURCES  (110 new rows; 10 from seed_v0 already exist)
    # ==================================================================

    def _res(i, uid, title, desc, rtype, code, subj, sem, dept, col_key, tags, fname,
             *, forced_state=None):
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
            file_path=f"storage/resources/2026/v1_{i:04d}_{fname}",
            original_name=fname,
            size_bytes=(i + 1) * 40960,
            sha256=_sha(f"v1-resource-{i}-{fname}"),
        )
        if forced_state:
            conn.execute(
                "UPDATE resources SET index_state = ? WHERE id = ?",
                (forced_state, r["id"]),
            )
            if forced_state == "failed":
                # Simulate 3 attempts exhausted (SQLite UPDATE does not support
                # ORDER BY/LIMIT unless compiled with SQLITE_ENABLE_UPDATE_DELETE_LIMIT,
                # so we use a subquery to find the latest job id first).
                row = conn.execute(
                    "SELECT id FROM index_jobs "
                    "WHERE source_id = ? AND doc_type = 'R' "
                    "ORDER BY id DESC LIMIT 1",
                    (r["id"],),
                ).fetchone()
                if row:
                    conn.execute(
                        "UPDATE index_jobs SET attempts = 3, status = 'failed' "
                        "WHERE id = ?",
                        (row["id"],),
                    )
        return r

    resource_rows = [
        # ── TC-1: ESP-32 hyphen variant ──────────────────────────────────
        # title + tags use "ESP-32"; tokenizer normalises → esp32
        (10,  alice, "ESP-32 Mesh Networking Lab Notes",
         "Setting up ESP-32 mesh using painlessMesh library. "
         "Wi-Fi based multi-node sensor network.",
         "notes",        "CS601","IoT",               6,"CS","SIT",
         "esp-32, mesh, wifi, painlessmesh",           "esp32_mesh_notes.pdf",
         {}),

        # ── TC-2: ESP32-CAM variant ──────────────────────────────────────
        (11,  bob,  "ESP32-CAM Face Detection with OpenCV",
         "Stream JPEG frames from ESP32-CAM to a Python server running OpenCV. "
         "Includes wiring diagram and Flask server code.",
         "project-report","CS701","IoT Projects",    7,"CS","SIT",
         "esp32-cam, opencv, flask, camera",          "esp32cam_face.pdf",
         {}),

        # ── TC-8: Very long report (length normalisation test) ───────────
        (12,  carol,"Comprehensive Survey: Embedded RTOS Platforms (120 pages)",
         ("This 120-page survey covers FreeRTOS, Zephyr, RIOT-OS, ThreadX "
          "and MicroPython on ESP32, STM32 and nRF52840. "
          "Each platform is evaluated on memory footprint, interrupt latency, "
          "driver support, community size and licensing. "
          "Benchmarks include context-switch time, TCP throughput and idle power. "
          "Appendices contain full configuration files and porting guides. " * 6),
         "project-report","CS801","Advanced Embedded", 8,"CS","LCE",
         "rtos, freertos, zephyr, esp32, stm32, survey", "rtos_survey_120p.pdf",
         {}),

        # ── TC-9: Title-only match for "oscilloscope" ────────────────────
        # "oscilloscope" in title; description talks about general lab work
        (13,  dave, "Digital Oscilloscope Usage Guide",
         "How to use the lab instruments for waveform capture and signal analysis. "
         "Covers triggering, time-base settings and probe calibration.",
         "lab-manual",  "EC401","Electronics Lab",   4,"EC","NFI",
         "electronics, lab, instruments",             "oscilloscope_guide.pdf",
         {}),

        # ── TC-10: Body-only match for "oscilloscope" ────────────────────
        # title is generic; body mentions oscilloscope several times
        (14,  dave, "Electronics Lab Practical Manual – Semester 4",
         "Experiment 1: Measure voltage divider output using a digital oscilloscope. "
         "Experiment 2: Observe oscilloscope waveform for RC low-pass filter. "
         "Experiment 3: Oscilloscope calibration using 1 kHz square wave. "
         "Experiment 4: Frequency measurement with oscilloscope and function generator.",
         "lab-manual",  "EC401","Electronics Lab",   4,"EC","NFI",
         "electronics, lab, rc-circuit, filters",     "ec_lab_manual.pdf",
         {}),

        # ── TC-11a: Near-tied score document A ───────────────────────────
        # term "microcontroller": title tf=1, tags tf=1, body tf=4 → wtf=9
        (15,  eve,  "Microcontroller Architecture – Unit 2 Notes",
         "Unit 2 covers microcontroller memory organisation, interrupt vectors, "
         "timer/counter registers and serial communication on the 8051 and AVR. "
         "A microcontroller is compared with a microprocessor. "
         "The microcontroller I/O ports are explained with examples.",
         "notes",       "EC501","Microcontrollers",  5,"EC","SIT",
         "microcontroller, 8051, avr, timers",        "mcu_unit2_notes.pdf",
         {}),

        # ── TC-11b: Near-tied score document B ───────────────────────────
        # term "microcontroller": title tf=1, tags tf=2, body tf=2 → wtf=9
        (16,  eve,  "Microcontroller Programming Lab",
         "Lab exercises for microcontroller peripherals: GPIO blink, UART echo, "
         "I2C sensor read, SPI display write. "
         "Each microcontroller experiment includes circuit diagram.",
         "lab-manual",  "EC501","Microcontrollers",  5,"EC","SIT",
         "microcontroller, embedded, microcontroller-lab, gpio", "mcu_lab.pdf",
         {}),

        # ── TC-5: Scanned PDF (no text layer → metadata_only) ───────────
        (17,  bob,  "Analog Electronics – Hand-Written Notes (Scanned)",
         "Scanned handwritten notes for analog electronics. "
         "No text layer — indexed as metadata only.",
         "notes",       "EC301","Analog Electronics",3,"EC","NFI",
         "analog, electronics, scanned, handwritten",  "analog_scanned.pdf",
         {"forced_state": "metadata_only"}),

        # ── TC-6: Corrupt PDF (→ failed after 3 attempts) ────────────────
        (18,  carol,"[CORRUPT] Digital Signal Processing Slides",
         "Lecture slides for DSP — file is corrupt and cannot be extracted.",
         "ppt",         "EC601","DSP",               6,"EC","LCE",
         "dsp, corrupt, signal-processing",           "dsp_corrupt.pdf",
         {"forced_state": "failed"}),

        # ── TC-7: Duplicate-upload target ────────────────────────────────
        # This is the canonical copy; a second upload with the same bytes
        # would have the same sha256 and be rejected with 409.
        (19,  alice,"Python Cheat Sheet – Quick Reference (1 page)",
         "One-page quick reference covering data types, comprehensions, "
         "file I/O and common stdlib modules.",
         "notes",       "CS201","Python Programming",2,"CS","SIT",
         "python, cheatsheet, quick-reference",        "python_cheatsheet.pdf",
         {}),

        # ── Sentinel (guard row for idempotency) ─────────────────────────
        (20,  admin,"SEED-V1-SENTINEL",
         "Internal marker row inserted by seed_v1. Do not delete.",
         "notes",       None, None, None, None, "SIT",
         None, "sentinel.txt",
         {}),
    ]

    # Bulk resources 21–109: varied topics to reach 120 total
    bulk_resources = [
        # ESP32 / IoT / Embedded (more)
        (21,  alice,"ESP32 with MQTT and Node-RED Dashboard",
         "Publish DHT22 sensor data from ESP32 to Mosquitto broker, visualise in Node-RED.",
         "tutorial","CS601","IoT",6,"CS","SIT","esp32, mqtt, node-red, dht22","esp32_mqtt_nodered.pdf",{}),
        (22,  bob,  "FreeRTOS on ESP32 – Tasks and Queues",
         "Creating tasks, message queues and semaphores on ESP32 using the Arduino FreeRTOS port.",
         "notes","CS701","RTOS",7,"CS","SIT","freertos, esp32, rtos, tasks","freertos_esp32.pdf",{}),
        (23,  carol,"ESP32 Deep-Sleep Power Optimisation",
         "Reducing ESP32 current draw to 10 µA using deep sleep, ULP co-processor and wake stubs.",
         "tutorial","CS601","IoT",6,"CS","LCE","esp32, low-power, deep-sleep, ulp","esp32_deepsleep.pdf",{}),
        (24,  dave, "Arduino Sensor Shield Project – Full Report",
         "Interfacing accelerometer, barometer and RTC on an Arduino Mega 2560.",
         "project-report","EC401","Embedded",4,"EC","NFI","arduino, sensors, report","arduino_sensor_shield.pdf",{}),
        (25,  eve,  "ESP32 BLE Beacon Scanner",
         "Scanning BLE advertisements with ESP32 and logging to SD card.",
         "tutorial","CS601","IoT",6,"CS","SIT","esp32, ble, bluetooth, sd-card","esp32_ble_beacon.pdf",{}),
        (26,  alice,"LoRa WAN with ESP32 and TTN",
         "Sending ESP32 sensor data over LoRaWAN to The Things Network.",
         "tutorial","CS701","IoT Projects",7,"CS","SIT","esp32, lora, lorawan, ttn","esp32_lorawan.pdf",{}),
        (27,  bob,  "ESP32 OTA Firmware Update over Wi-Fi",
         "Implementing over-the-air updates using the ArduinoOTA library.",
         "tutorial","CS601","IoT",6,"CS","SIT","esp32, ota, wifi, firmware","esp32_ota.pdf",{}),
        (28,  carol,"ESP32 vs STM32 – Performance Benchmarks",
         "GPIO toggle speed, ADC sampling rate, FreeRTOS task latency on both platforms.",
         "notes","CS501","Embedded Systems",5,"CS","LCE","esp32, stm32, benchmark, embedded","esp32_vs_stm32.pdf",{}),
        # Python / ML / Data Science
        (29,  dave, "NumPy Broadcasting Explained",
         "Visual explanation of broadcasting rules with shape diagrams and worked examples.",
         "notes","DS301","Data Science",3,"IT","NFI","numpy, python, broadcasting","numpy_broadcast.pdf",{}),
        (30,  eve,  "Pandas Data Cleaning Cookbook",
         "Handling missing values, duplicates, type coercion and string normalisation in Pandas.",
         "notes","DS301","Data Science",3,"IT","SIT","pandas, python, data-cleaning","pandas_cookbook.pdf",{}),
        (31,  alice,"Scikit-learn Pipeline Tutorial",
         "Building reproducible ML pipelines with ColumnTransformer and GridSearchCV.",
         "tutorial","ML601","Machine Learning",6,"IT","SIT","sklearn, pipeline, ml, python","sklearn_pipeline.pdf",{}),
        (32,  bob,  "Deep Learning with TensorFlow – Lab 3",
         "Convolutional neural networks for image classification on CIFAR-10.",
         "lab-manual","ML701","Deep Learning",7,"IT","SIT","tensorflow, cnn, deep-learning, lab","dl_lab3.pdf",{}),
        (33,  carol,"OpenCV Face Detection Tutorial",
         "Haar cascade and DNN-based face detection in Python with webcam stream.",
         "tutorial","CV601","Computer Vision",6,"IT","LCE","opencv, face-detection, python, cv","opencv_face.pdf",{}),
        (34,  dave, "NLP Text Classification with BERT",
         "Fine-tuning BERT on a custom sentiment dataset using HuggingFace Transformers.",
         "project-report","ML701","NLP",7,"IT","NFI","bert, nlp, transformers, python","bert_sentiment.pdf",{}),
        (35,  eve,  "Reinforcement Learning – Q-Learning Lab",
         "Implementing Q-learning and DQN on CartPole and FrozenLake environments.",
         "lab-manual","ML701","Reinforcement Learning",7,"IT","SIT","rl, q-learning, dqn, gym","rl_lab.pdf",{}),
        # DBMS / OS / Networks
        (36,  alice,"DBMS Normalisation – 1NF to BCNF Notes",
         "Functional dependencies, normal forms and decomposition with worked examples.",
         "notes","DB401","DBMS",4,"CS","SIT","dbms, normalisation, sql, relations","dbms_norm.pdf",{}),
        (37,  bob,  "Transaction Management and ACID Properties",
         "Concurrency control, two-phase locking, serializability and recovery.",
         "notes","DB401","DBMS",4,"CS","SIT","dbms, transactions, acid, 2pl","dbms_transactions.pdf",{}),
        (38,  carol,"SQL Query Optimisation Techniques",
         "Indexes, query plans, EXPLAIN, covering indexes and join strategies.",
         "tutorial","DB401","DBMS",4,"CS","LCE","sql, query-opt, index, dbms","sql_optimisation.pdf",{}),
        (39,  dave, "Operating Systems – Memory Management Notes",
         "Paging, segmentation, TLBs, page replacement algorithms (FIFO, LRU, Clock).",
         "notes","OS501","Operating Systems",5,"CS","NFI","os, paging, memory, tlb","os_memory.pdf",{}),
        (40,  eve,  "File System Internals – Inodes and ext4",
         "Inode structure, directory entries, journaling and fsck in ext4.",
         "notes","OS501","Operating Systems",5,"CS","SIT","os, ext4, inode, filesystems","os_fs.pdf",{}),
        (41,  alice,"TCP/IP Protocol Suite – Detailed Notes",
         "IP addressing, subnetting, ARP, TCP three-way handshake, sliding window.",
         "notes","CN401","Computer Networks",4,"CS","SIT","tcp, ip, networks, subnetting","tcpip_notes.pdf",{}),
        (42,  bob,  "Network Security – TLS Handshake Explained",
         "Certificate chain verification, cipher suites, forward secrecy in TLS 1.3.",
         "notes","CN601","Network Security",6,"CS","SIT","tls, security, certificates, https","tls_notes.pdf",{}),
        (43,  carol,"Wireless Networks – 802.11 Standards",
         "802.11a/b/g/n/ac/ax comparison, CSMA/CA, hidden terminal problem.",
         "notes","CN501","Wireless Networks",5,"CS","LCE","wifi, 802-11, wireless, csma","wireless_notes.pdf",{}),
        # DSA / Algorithms
        (44,  dave, "Data Structures – Trees and Graphs Notes",
         "BST, AVL, red-black trees; BFS, DFS, Dijkstra and Floyd-Warshall.",
         "notes","CS301","Data Structures",3,"CS","NFI","dsa, trees, graphs, algorithms","dsa_trees.pdf",{}),
        (45,  eve,  "Dynamic Programming – 50 Problems with Solutions",
         "LCS, knapsack, coin change, matrix chain, edit distance with detailed derivations.",
         "notes","CS401","Algorithms",4,"CS","SIT","dp, algorithms, competitive, solutions","dp_50_problems.pdf",{}),
        (46,  alice,"Competitive Programming Starter Pack",
         "STL containers, sorting, binary search, two-pointer, sliding window.",
         "notes","CS401","Algorithms",4,"CS","SIT","cpp, competitive, stl, algorithms","cp_starter.pdf",{}),
        # Web / Cloud / DevOps
        (47,  bob,  "React.js Component Lifecycle and Hooks",
         "useState, useEffect, useContext, useReducer with practical examples.",
         "tutorial","WD501","Web Development",5,"IT","SIT","react, javascript, hooks, frontend","react_hooks.pdf",{}),
        (48,  carol,"Node.js REST API with Express and MongoDB",
         "Building a CRUD API with Express.js, Mongoose ODM and JWT authentication.",
         "tutorial","WD501","Web Development",5,"IT","LCE","nodejs, express, mongodb, api","nodejs_api.pdf",{}),
        (49,  dave, "Docker and Kubernetes Fundamentals",
         "Containerisation, Dockerfile best practices, Kubernetes deployments and services.",
         "tutorial","CS701","DevOps",7,"CS","NFI","docker, kubernetes, devops, containers","docker_k8s.pdf",{}),
        (50,  eve,  "FastAPI for Python Developers",
         "Building async REST APIs with FastAPI, Pydantic models and OpenAPI docs.",
         "tutorial","WD601","Web Development",6,"IT","SIT","fastapi, python, async, pydantic","fastapi_tutorial.pdf",{}),
        # Electronics / EC
        (51,  alice,"Operational Amplifier Circuits – Design Notes",
         "Inverting, non-inverting, integrator, differentiator, instrumentation amp.",
         "notes","EC301","Analog Electronics",3,"EC","SIT","op-amp, analog, circuits, electronics","opamp_notes.pdf",{}),
        (52,  bob,  "Digital Electronics – Combinational Circuits",
         "Mux, demux, encoder, decoder, adder and subtractor design.",
         "notes","EC201","Digital Electronics",2,"EC","SIT","digital, logic, mux, decoder","digital_comb.pdf",{}),
        (53,  carol,"VLSI Design – CMOS Inverter Analysis",
         "Noise margins, propagation delay and power analysis of CMOS inverter.",
         "notes","EC601","VLSI",6,"EC","LCE","vlsi, cmos, inverter, digital-design","vlsi_cmos.pdf",{}),
        (54,  dave, "Power Electronics – DC-DC Converters",
         "Buck, boost and buck-boost converter design and efficiency analysis.",
         "notes","EC501","Power Electronics",5,"EC","NFI","power, dc-dc, buck, boost","power_electronics.pdf",{}),
        (55,  eve,  "Communication Systems – AM and FM Modulation",
         "Amplitude and frequency modulation theory, bandwidth and SNR analysis.",
         "notes","EC401","Communication Systems",4,"EC","SIT","am, fm, modulation, communication","comms_notes.pdf",{}),
        # Mathematics / Science
        (56,  alice,"Engineering Mathematics – Laplace Transforms",
         "Laplace transform pairs, inverse transform, solving ODEs with initial conditions.",
         "notes","MA301","Engineering Math",3,"CS","SIT","math, laplace, ode, transforms","laplace_notes.pdf",{}),
        (57,  bob,  "Probability and Statistics for Engineers",
         "Random variables, distributions, hypothesis testing and regression.",
         "notes","MA401","Probability",4,"CS","SIT","probability, statistics, regression, math","prob_stats.pdf",{}),
        (58,  carol,"Linear Algebra – Eigenvalues and PCA",
         "Eigendecomposition, SVD and Principal Component Analysis with Python.",
         "notes","MA301","Linear Algebra",3,"CS","LCE","linear-algebra, pca, svd, python","linalg_pca.pdf",{}),
        # Previous year papers (varied)
        (59,  dave, "Computer Networks PYQ 2020–2024",
         "Solved previous-year question papers for Computer Networks.",
         "previous-year-paper","CN401","Computer Networks",4,"CS","NFI","cn, pyq, previous-year","cn_pyq.pdf",{}),
        (60,  eve,  "DBMS PYQ 2019–2024",
         "Solved question papers for Database Management Systems.",
         "previous-year-paper","DB401","DBMS",4,"CS","SIT","dbms, pyq, sql","dbms_pyq.pdf",{}),
        (61,  alice,"OS PYQ 2020–2024",
         "Solved question papers for Operating Systems.",
         "previous-year-paper","OS501","Operating Systems",5,"CS","SIT","os, pyq","os_pyq.pdf",{}),
        (62,  bob,  "Machine Learning PYQ 2021–2024",
         "Solved question papers for Machine Learning.",
         "previous-year-paper","ML601","Machine Learning",6,"IT","SIT","ml, pyq, sklearn","ml_pyq.pdf",{}),
        (63,  carol,"Embedded Systems PYQ 2020–2024",
         "Solved question papers for Embedded Systems with ESP32 and Arduino.",
         "previous-year-paper","CS501","Embedded Systems",5,"CS","LCE","embedded, esp32, pyq","embedded_pyq.pdf",{}),
        # Project reports
        (64,  dave, "Smart Parking System using IR Sensors and ESP32",
         "Automatic parking slot detection with IR sensors and ESP32, displayed on a web dashboard.",
         "project-report","CS701","IoT Projects",7,"CS","NFI","esp32, parking, ir-sensor, project","smart_parking.pdf",{}),
        (65,  eve,  "Home Energy Monitor using ESP32 and CT Sensor",
         "Measuring AC current with SCT-013 CT sensor, ESP32 ADC and OLED display.",
         "project-report","CS701","IoT Projects",7,"CS","SIT","esp32, energy, ct-sensor, ac","energy_monitor.pdf",{}),
        (66,  alice,"Gesture-Controlled Robot using MPU6050 and ESP32",
         "Reading IMU data from MPU6050, transmitting via ESP-NOW to a motor driver.",
         "project-report","CS701","Robotics",7,"CS","SIT","esp32, mpu6050, imu, robot","gesture_robot.pdf",{}),
        (67,  bob,  "Image Steganography in Python",
         "Hiding text in PNG images using LSB substitution and evaluating PSNR.",
         "project-report","CS601","Information Security",6,"CS","SIT","steganography, python, security, psnr","steganography.pdf",{}),
        (68,  carol,"Blockchain Voting System – Solidity + Web3.py",
         "Decentralised voting using Ethereum smart contracts and a Flask front-end.",
         "project-report","CS701","Blockchain",7,"CS","LCE","blockchain, solidity, voting, ethereum","blockchain_voting.pdf",{}),
        (69,  dave, "Face Recognition Attendance System",
         "dlib + face_recognition library on Raspberry Pi with SQLite attendance log.",
         "project-report","CS701","CV Projects",7,"CS","NFI","face-recognition, raspberry-pi, dlib, attendance","face_attendance.pdf",{}),
        (70,  eve,  "Plant Monitoring System – Arduino + Blynk",
         "Soil moisture and temperature monitoring with Arduino Uno and Blynk IoT platform.",
         "project-report","CS601","IoT Projects",6,"CS","SIT","arduino, blynk, soil, iot","plant_monitor.pdf",{}),
        # Misc useful resources
        (71,  alice,"Git and GitHub Workflow for Teams",
         "Branching strategies, pull request reviews, CI with GitHub Actions.",
         "tutorial","CS201","Software Engineering",2,"CS","SIT","git, github, ci-cd, workflow","git_tutorial.pdf",{}),
        (72,  bob,  "Linux Command Line Survival Guide",
         "Essential bash commands, pipes, redirection, cron and process management.",
         "notes","CS201","Linux",2,"CS","SIT","linux, bash, commands, shell","linux_guide.pdf",{}),
        (73,  carol,"LaTeX for Engineers – Quick Start",
         "Document structure, equations, tables, figures and bibliography in LaTeX.",
         "tutorial","CS201","Technical Writing",2,"CS","LCE","latex, writing, equations, report","latex_guide.pdf",{}),
        (74,  dave, "Regular Expressions – Practical Guide",
         "Regex syntax, lookaheads, named groups and common patterns in Python.",
         "notes","CS301","Programming",3,"CS","NFI","regex, python, patterns","regex_guide.pdf",{}),
        (75,  eve,  "REST API Design Best Practices",
         "Resource naming, versioning, status codes, pagination and error formats.",
         "notes","WD501","Web Development",5,"IT","SIT","api, rest, http, design","rest_api.pdf",{}),
        (76,  alice,"GraphQL vs REST – When to Use Each",
         "Comparison of GraphQL and REST for data-fetching patterns in SPAs.",
         "notes","WD601","Web Development",6,"IT","SIT","graphql, rest, api, comparison","graphql_vs_rest.pdf",{}),
        (77,  bob,  "Cryptography Basics – AES and RSA",
         "Symmetric and asymmetric encryption with Python pycryptodome examples.",
         "notes","CS601","Information Security",6,"CS","SIT","cryptography, aes, rsa, python","crypto_basics.pdf",{}),
        (78,  carol,"Software Testing – Unit and Integration Testing",
         "pytest fixtures, mocking, coverage and test-driven development cycle.",
         "notes","CS501","Software Engineering",5,"CS","LCE","testing, pytest, tdd, coverage","testing_notes.pdf",{}),
        (79,  dave, "Agile and Scrum for Student Projects",
         "Sprint planning, user stories, burndown charts and retrospectives.",
         "notes","CS401","Project Management",4,"CS","NFI","agile, scrum, project-management","agile_scrum.pdf",{}),
        (80,  eve,  "System Design Primer – Scalability Concepts",
         "Load balancing, caching, message queues and database sharding.",
         "notes","CS601","System Design",6,"CS","SIT","system-design, scalability, caching, queues","system_design.pdf",{}),
        # More Electronics
        (81,  alice,"8051 Microcontroller – Assembly Programming",
         "MOV, ACALL, AJMP, timer interrupts and serial port programming in 8051 assembly.",
         "notes","EC401","Microcontrollers",4,"EC","SIT","8051, assembly, microcontroller, interrupts","8051_asm.pdf",{}),
        (82,  bob,  "STM32 Bare-Metal Programming with HAL",
         "Clock configuration, GPIO, USART and I2C on STM32F4 using CubeIDE.",
         "tutorial","EC501","Microcontrollers",5,"EC","SIT","stm32, hal, bare-metal, embedded","stm32_hal.pdf",{}),
        (83,  carol,"PCB Design with KiCad – Beginner Guide",
         "Schematic capture, footprint assignment, layout rules and Gerber export.",
         "tutorial","EC401","Electronics Design",4,"EC","LCE","pcb, kicad, schematic, gerber","kicad_guide.pdf",{}),
        (84,  dave, "Raspberry Pi Zero W – Headless Setup and GPIO",
         "SSH over USB, GPIO control with RPi.GPIO and pigpio in Python.",
         "tutorial","CS501","Embedded Linux",5,"CS","NFI","raspberry-pi, gpio, python, headless","rpi_zero.pdf",{}),
        (85,  eve,  "Jetson Nano – Object Detection with YOLOv5",
         "Setting up CUDA, PyTorch and running YOLOv5 inference on Jetson Nano.",
         "tutorial","CS701","Edge AI",7,"CS","SIT","jetson, yolo, object-detection, edge-ai","jetson_yolo.pdf",{}),
        # Additional DS / Cloud
        (86,  alice,"Apache Kafka for Python Developers",
         "Producers, consumers, partitions and consumer groups with kafka-python.",
         "tutorial","CS701","Big Data",7,"CS","SIT","kafka, streaming, python, big-data","kafka_python.pdf",{}),
        (87,  bob,  "Spark DataFrames and SQL – Lab Manual",
         "Loading CSV, transformations, aggregations and writing Parquet with PySpark.",
         "lab-manual","CS701","Big Data",7,"CS","SIT","spark, pyspark, big-data, lab","spark_lab.pdf",{}),
        (88,  carol,"AWS S3 and Lambda – Serverless Primer",
         "Deploying a Python Lambda triggered by S3 events using the AWS SAM CLI.",
         "tutorial","CS701","Cloud",7,"CS","LCE","aws, lambda, s3, serverless","aws_lambda.pdf",{}),
        (89,  dave, "Introduction to Computer Architecture",
         "Von Neumann model, instruction pipeline, cache hierarchy and memory hierarchy.",
         "notes","CS301","Computer Architecture",3,"CS","NFI","architecture, pipeline, cache, cpu","arch_notes.pdf",{}),
        (90,  eve,  "Compiler Design – Parsing and Syntax Analysis",
         "CFGs, LL(1) and LALR(1) parsing, parse tables and yacc/bison examples.",
         "notes","CS601","Compilers",6,"CS","SIT","compilers, parsing, grammar, lalr","compiler_notes.pdf",{}),
        (91,  alice,"Theory of Computation – Automata and Languages",
         "DFA, NFA, regular expressions, CFGs, PDAs and Turing machines.",
         "notes","CS401","Theory of Computation",4,"CS","SIT","toc, automata, turing, formal-languages","toc_notes.pdf",{}),
        (92,  bob,  "Software Architecture – Design Patterns",
         "Singleton, factory, observer, strategy, decorator and MVC with Python examples.",
         "notes","CS501","Software Engineering",5,"CS","SIT","design-patterns, oop, python, architecture","design_patterns.pdf",{}),
        (93,  carol,"Mobile App Development with Flutter",
         "Widgets, state management with Riverpod and REST API integration in Flutter.",
         "tutorial","CS601","Mobile Dev",6,"CS","LCE","flutter, dart, mobile, riverpod","flutter_tutorial.pdf",{}),
        (94,  dave, "Unity Game Development – C# Basics",
         "GameObjects, transforms, physics, colliders and basic scripting in Unity.",
         "tutorial","CS501","Game Dev",5,"CS","NFI","unity, csharp, game-dev, gameobject","unity_basics.pdf",{}),
        (95,  eve,  "Introduction to Cybersecurity",
         "Threat landscape, OWASP Top 10, SQL injection, XSS and basic pen-testing.",
         "notes","CS601","Cybersecurity",6,"CS","SIT","security, owasp, xss, sql-injection","cybersec_intro.pdf",{}),
        (96,  alice,"Data Warehousing and OLAP Concepts",
         "Star schema, snowflake schema, ETL pipelines and OLAP operations.",
         "notes","DB501","Data Warehousing",5,"CS","SIT","dwh, olap, etl, star-schema","dwh_notes.pdf",{}),
        (97,  bob,  "Cloud Native Patterns – Microservices",
         "Service decomposition, API gateway, circuit breaker and service mesh.",
         "notes","CS701","Cloud Architecture",7,"CS","SIT","microservices, cloud, api-gateway, circuit-breaker","microservices.pdf",{}),
        (98,  carol,"Image Processing Fundamentals",
         "Convolution, Gaussian blur, Sobel edge detection, morphological operations.",
         "notes","CV501","Image Processing",5,"IT","LCE","image-processing, opencv, convolution, sobel","img_processing.pdf",{}),
        (99,  dave, "Ethical Hacking – Kali Linux Toolkit",
         "nmap, Metasploit, Burp Suite, Wireshark usage in a controlled lab environment.",
         "tutorial","CS601","Ethical Hacking",6,"CS","NFI","kali, metasploit, hacking, nmap","kali_toolkit.pdf",{}),
        (100, eve,  "Cloud Computing – IaaS PaaS SaaS Models",
         "Deployment models, virtualisation, hypervisors and cloud economics.",
         "notes","CS601","Cloud Computing",6,"CS","SIT","cloud, iaas, paas, saas","cloud_models.pdf",{}),
        (101, alice,"Quantum Computing – Introduction for CS Students",
         "Qubits, superposition, entanglement, quantum gates and Shor's algorithm.",
         "notes","CS701","Quantum",7,"CS","SIT","quantum, qubits, quantum-gates, shors","quantum_intro.pdf",{}),
        (102, bob,  "3D Printing for Engineers – FDM Guide",
         "Slicing parameters, infill patterns, support structures and post-processing.",
         "tutorial","EC301","Fabrication",3,"EC","SIT","3d-printing, fdm, slicing, fabrication","3dprint_guide.pdf",{}),
        (103, carol,"Signal Processing – DFT and FFT Notes",
         "Discrete Fourier Transform, Fast Fourier Transform algorithm and spectral analysis.",
         "notes","EC601","Signal Processing",6,"EC","LCE","fft, dft, signal-processing, spectrum","fft_notes.pdf",{}),
        (104, dave, "Control Systems – PID Controller Design",
         "Proportional-integral-derivative controller tuning, Ziegler-Nichols method.",
         "notes","EC601","Control Systems",6,"EC","NFI","pid, control-systems, ziegler-nichols","pid_notes.pdf",{}),
        (105, eve,  "Internet of Things – Security Threat Model",
         "Attack surfaces in IoT: firmware extraction, MQTT interception, DoS on ESP32.",
         "notes","CS701","IoT Security",7,"CS","SIT","iot, security, mqtt, esp32, threat-model","iot_security.pdf",{}),
        (106, alice,"Arduino Serial Communication – UART SPI I2C",
         "Protocols compared with oscilloscope screenshots and Arduino code examples.",
         "notes","EC401","Embedded",4,"EC","SIT","arduino, uart, spi, i2c, serial","arduino_serial.pdf",{}),
        (107, bob,  "Microwave Engineering – Transmission Lines",
         "S-parameters, impedance matching, Smith chart and stub tuning.",
         "notes","EC701","Microwave Eng",7,"EC","SIT","microwave, s-parameters, smith-chart","microwave_notes.pdf",{}),
        (108, carol,"Optical Fibre Communication Basics",
         "Single-mode vs multi-mode fibre, attenuation, dispersion and splicing.",
         "notes","EC601","Optical Comm",6,"EC","LCE","optical, fibre, communication, photonics","optical_notes.pdf",{}),
        (109, dave, "Embedded Linux – Buildroot and Yocto",
         "Cross-compilation, kernel configuration, rootfs and device tree on Raspberry Pi.",
         "tutorial","CS701","Embedded Linux",7,"CS","NFI","embedded-linux, buildroot, yocto, rpi","embedded_linux.pdf",{}),
        (110, eve,  "Introduction to FPGA – VHDL Basics",
         "Sequential and combinational logic in VHDL, simulation with GHDL.",
         "notes","EC601","FPGA",6,"EC","SIT","fpga, vhdl, digital-design, ghdl","fpga_vhdl.pdf",{}),
        # Extra resources to reach 120 total (v0:10 + v1:110 → 120)
        (111, alice,"Network Packet Analyser – Wireshark Lab",
         "Capturing and dissecting HTTP, DNS and TCP packets with Wireshark filters.",
         "lab-manual","CN401","Computer Networks",4,"CS","SIT",
         "wireshark, network, tcp, http, lab","wireshark_lab.pdf",{}),
        (112, bob,  "ESP32 Touch Sensor and Capacitive Buttons",
         "Using ESP32 built-in capacitive touch pins to build a touchpad interface.",
         "tutorial","CS601","IoT",6,"CS","SIT",
         "esp32, touch, capacitive, gpio","esp32_touch.pdf",{}),
        (113, carol,"RTOS Task Scheduling – Priority Inversion Demo",
         "Demonstrating priority inversion and the priority-ceiling protocol "
         "on FreeRTOS using a three-task example on ESP32.",
         "notes","CS701","RTOS",7,"CS","LCE",
         "freertos, rtos, scheduling, priority-inversion","rtos_priority.pdf",{}),
        (114, dave, "Arduino Nano BLE Sense – IMU and Microphone",
         "Reading accelerometer, gyroscope and microphone data from Arduino Nano 33 BLE Sense.",
         "tutorial","EC501","Microcontrollers",5,"EC","NFI",
         "arduino, ble, imu, microphone, nano-ble","nano_ble_imu.pdf",{}),
        (115, eve,  "Cybersecurity CTF Writeups – HackTheBox 2025",
         "Step-by-step solutions for five HackTheBox machines covering web, pwn and crypto.",
         "notes","CS601","Cybersecurity",6,"CS","SIT",
         "ctf, hackthebox, web, pwn, writeup","ctf_writeups.pdf",{}),
        (116, alice,"Agile Sprint Board – Trello for Student Projects",
         "Setting up a Trello Kanban board for sprint planning, backlog and retrospective.",
         "tutorial","CS401","Project Management",4,"CS","SIT",
         "agile, trello, kanban, sprint","agile_trello.pdf",{}),
        (117, bob,  "Raspberry Pi Pico W – MicroPython Getting Started",
         "Connecting to Wi-Fi, reading GPIO and sending data to a REST API with MicroPython.",
         "tutorial","CS601","IoT",6,"CS","SIT",
         "raspberry-pi, pico, micropython, wifi","pico_w_micropython.pdf",{}),
        (118, carol,"Database Indexing and Query Plan Analysis",
         "Clustered vs non-clustered indexes, covering indexes and reading EXPLAIN QUERY PLAN in SQLite.",
         "notes","DB401","DBMS",4,"CS","LCE",
         "dbms, index, query-plan, sqlite, explain","db_index_notes.pdf",{}),
        (119, dave, "Introduction to ROS 2 – Nodes and Topics",
         "Setting up ROS 2 Humble, writing publisher/subscriber nodes in Python, "
         "visualising tf frames with RViz2.",
         "tutorial","CS701","Robotics",7,"CS","NFI",
         "ros2, robotics, python, rviz, topics","ros2_intro.pdf",{}),
    ]

    # Combine tricky + bulk, insert all
    all_resource_rows = resource_rows + bulk_resources
    for row in all_resource_rows:
        i, uid, title, desc, rtype, code, subj, sem, dept, col_key, tags, fname, kwargs = row
        _res(i, uid, title, desc, rtype, code, subj, sem, dept, col_key, tags, fname,
             **kwargs)

    conn.commit()
    print(f"  resources inserted: {len(all_resource_rows)}")  # 101 → total 120 with v0's 10 + 9 extra

    # ==================================================================
    # LISTINGS  (82 new rows; 8 from seed_v0 already exist → 90 total)
    # ==================================================================

    def _lst(seller, title, desc, cat, cond, ltype, price, col_key, tags,
             method, value, *, sold=False):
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
        if sold:
            listings.mark_sold(conn, lst["id"])
        return lst

    listing_rows = [
        # ── TC-3: Sold ESP32 listing (creates then tombstones in index) ──
        (bob,  "ESP32-WROOM-32D – Sold (no longer available)",
         "ESP32 module with antenna. Already sold to a classmate.",
         "microcontroller","used","sell",300,"SIT",
         "esp32, wroom, sold","email","bob@sit.edu",{"sold":True}),

        # ── ESP32 / IoT components ────────────────────────────────────────
        (alice,"ESP32-S3 DevKit – Brand New",
         "Latest ESP32-S3 with USB-C, LiPo charging circuit and 8 MB PSRAM.",
         "microcontroller","new","sell",650,"SIT",
         "esp32, esp32-s3, usb-c","email","alice@sit.edu",{}),
        (bob,  "ESP32-C3 Mini Board",
         "Tiny ESP32-C3 RISC-V board. Used for one semester project.",
         "microcontroller","like_new","sell",320,"SIT",
         "esp32, esp32-c3, riscv","phone","9876540001",{}),
        (carol,"NodeMCU ESP8266 (5 pcs)",
         "Five NodeMCU boards, all working. Selling as a lot.",
         "microcontroller","used","sell",600,"LCE",
         "esp8266, nodemcu, wifi","handle","@carol_lce",{}),
        (dave, "Wemos D1 Mini + Shield Pack",
         "D1 Mini with relay shield and OLED shield. Used once.",
         "module","like_new","sell",400,"NFI",
         "wemos, d1-mini, esp8266","email","dave@nfi.edu",{}),
        (eve,  "ESP32 PoE-ETH (Olimex)",
         "Ethernet + PoE capable ESP32 board. New in box.",
         "module","new","sell",1200,"SIT",
         "esp32, ethernet, poe","email","eve@sit.edu",{}),
        (alice,"DHT22 Temperature + Humidity Sensor (10 pcs)",
         "Genuine DHT22 sensors. Selling remaining stock.",
         "sensor","new","sell",500,"SIT",
         "dht22, sensor, temperature","email","alice@sit.edu",{}),
        (bob,  "HC-SR04 Ultrasonic Sensor (5 pcs)",
         "Ultrasonic distance sensors. All tested and working.",
         "sensor","used","sell",200,"SIT",
         "ultrasonic, sensor, hc-sr04","phone","9876540002",{}),
        (carol,"MPU6050 IMU Breakout (3 pcs)",
         "6-axis IMU breakout boards. 2 new, 1 used.",
         "sensor","like_new","sell",300,"LCE",
         "mpu6050, imu, accelerometer","handle","@carol_lce",{}),
        (dave, "MAX30102 Heart Rate + SpO2 Sensor",
         "Pulse oximetry sensor module. New in anti-static bag.",
         "sensor","new","sell",350,"NFI",
         "max30102, heart-rate, spo2","email","dave@nfi.edu",{}),
        (eve,  "BMP280 Pressure + Temperature Sensor (4 pcs)",
         "I2C barometric sensors, calibrated and tested.",
         "sensor","new","sell",280,"SIT",
         "bmp280, pressure, weather","email","eve@sit.edu",{}),
        (alice,"OLED 0.96\" I2C Display (SSD1306)",
         "Blue/yellow OLED display module. Pack of 3.",
         "module","new","sell",420,"SIT",
         "oled, ssd1306, display, i2c","email","alice@sit.edu",{}),
        (bob,  "16x2 LCD with I2C Backpack",
         "Character LCD with I2C adapter. Tested with Arduino and ESP32.",
         "module","used","sell",180,"SIT",
         "lcd, i2c, display, arduino","phone","9876540003",{}),
        (carol,"2.4\" TFT Touchscreen (ILI9341)",
         "SPI colour TFT with touch. Tested with ESP32 and STM32.",
         "module","like_new","sell",550,"LCE",
         "tft, ili9341, touchscreen, spi","handle","@carol_lce",{}),
        (dave, "Relay Module 4-Channel (5V)",
         "4-channel relay board, optocoupler isolated.",
         "module","new","sell",220,"NFI",
         "relay, 4-channel, module","email","dave@nfi.edu",{}),
        (eve,  "L298N Motor Driver Module",
         "Dual H-bridge motor driver. 2 units available.",
         "module","used","sell",160,"SIT",
         "l298n, motor-driver, dc-motor","email","eve@sit.edu",{}),
        (alice,"LiPo Battery 3.7V 2000mAh + TP4056 Charger",
         "18650 cell and charger board. One pack available.",
         "module","used","sell",300,"SIT",
         "lipo, battery, tp4056, charger","email","alice@sit.edu",{}),
        (bob,  "Breadboard (full-size) x3 + Jumper Wires (200 pcs)",
         "Three full-size breadboards and a jumper wire pack.",
         "kit","new","sell",350,"SIT",
         "breadboard, jumper-wires, prototyping","phone","9876540004",{}),
        (carol,"Arduino Starter Kit (Elegoo Mega)",
         "Full Elegoo Mega 2560 starter kit. All components present.",
         "kit","like_new","sell",1500,"LCE",
         "arduino, elegoo, starter-kit","handle","@carol_lce",{}),
        (dave, "Raspberry Pi 3B+ (working, no SD card)",
         "Pi 3B+ with official case and heat sinks. No SD card included.",
         "module","used","sell",1800,"NFI",
         "raspberry-pi, rpi, linux","email","dave@nfi.edu",{}),
        (eve,  "Jetson Nano 4GB Developer Kit",
         "Selling after upgrading to Orin. All accessories included.",
         "module","like_new","sell",7500,"SIT",
         "jetson, nvidia, edge-ai","email","eve@sit.edu",{}),
        (alice,"Oscilloscope DSO138 (Mini)",
         "Small DIY oscilloscope kit, assembled and calibrated.",
         "tool","used","sell",800,"SIT",
         "oscilloscope, dso138, test-equipment","email","alice@sit.edu",{}),
        (bob,  "Multimeter – Fluke 101 Basic",
         "Genuine Fluke 101, works perfectly. Selling because I got a better one.",
         "tool","used","sell",1200,"SIT",
         "multimeter, fluke, test-equipment","phone","9876540005",{}),
        (carol,"Hot Air Rework Station (858D+)",
         "SMD rework station, used for about 20 boards. Works well.",
         "tool","used","sell",2200,"LCE",
         "hot-air, rework, smd, soldering","handle","@carol_lce",{}),
        (dave, "3D Printer – Ender 3 Pro",
         "Creality Ender 3 Pro with auto-levelling BLTouch and direct drive.",
         "tool","used","sell",8000,"NFI",
         "3d-printer, ender3, fdm, creality","email","dave@nfi.edu",{}),
        (eve,  "STM32F4 Discovery Board",
         "Original ST Discovery board with debugger. All headers soldered.",
         "microcontroller","like_new","sell",900,"SIT",
         "stm32, discovery, arm","email","eve@sit.edu",{}),
        (alice,"nRF52840 Dongle",
         "Nordic Semiconductor BLE dongle, new in box. 2 available.",
         "module","new","sell",450,"SIT",
         "nrf52840, ble, bluetooth, nordic","email","alice@sit.edu",{}),
        (bob,  "ATtiny85 + Digispark Board",
         "Tiny AVR USB board, perfect for small HID projects.",
         "microcontroller","new","sell",200,"SIT",
         "attiny, digispark, avr, usb","phone","9876540006",{}),
        (carol,"Waveform Generator AD9833",
         "Programmable sine/triangle/square wave module, SPI interface.",
         "module","new","sell",280,"LCE",
         "signal-generator, ad9833, waveform","handle","@carol_lce",{}),
        # Books
        (dave, "The C Programming Language – Kernighan & Ritchie (2nd Ed)",
         "Classic K&R C. Good condition, minor pencil notes.",
         "book","used","sell",250,"NFI",
         "c, programming, book, kernighan","email","dave@nfi.edu",{}),
        (eve,  "Clean Code – Robert C. Martin",
         "Excellent condition. Must-read for software engineers.",
         "book","like_new","sell",350,"SIT",
         "clean-code, software-engineering, book","email","eve@sit.edu",{}),
        (alice,"Introduction to Algorithms – CLRS (3rd Ed)",
         "CLRS algorithms textbook. Some highlighting in Chapter 6.",
         "book","used","sell",600,"SIT",
         "algorithms, clrs, dsa, textbook","email","alice@sit.edu",{}),
        (bob,  "Computer Networks – Tanenbaum (5th Ed)",
         "Tanenbaum networking textbook. Good condition.",
         "book","used","sell",450,"SIT",
         "networking, tanenbaum, book","phone","9876540007",{}),
        (carol,"Operating Systems: Three Easy Pieces",
         "OSTEP physical print. Very good condition.",
         "book","like_new","sell",400,"LCE",
         "os, ostep, operating-systems, book","handle","@carol_lce",{}),
        (dave, "Deep Learning – Goodfellow, Bengio, Courville",
         "The deep learning bible. Minor spine wear.",
         "book","used","sell",700,"NFI",
         "deep-learning, ai, textbook","email","dave@nfi.edu",{}),
        (eve,  "Pattern Recognition and Machine Learning – Bishop",
         "PRML book. Good condition with some dog-ears.",
         "book","used","sell",650,"SIT",
         "ml, pattern-recognition, bishop, book","email","eve@sit.edu",{}),
        (alice,"Designing Data-Intensive Applications – Kleppmann",
         "DDIA paperback. New-like condition.",
         "book","like_new","sell",800,"SIT",
         "system-design, databases, kleppmann, book","email","alice@sit.edu",{}),
        # Kits / bundles
        (bob,  "Raspberry Pi 4 Starter Kit (4GB + 32GB SD + Case)",
         "Full bundle with power supply, heat sinks and fan.",
         "kit","new","sell",4200,"SIT",
         "raspberry-pi, kit, bundle","phone","9876540008",{}),
        (carol,"ESP32 Sensor Bundle (10 sensors + breadboard)",
         "DHT22, BMP280, MPU6050, HC-SR04, PIR, soil, LDR, OLED, relay, jumper wires.",
         "kit","new","sell",1800,"LCE",
         "esp32, sensors, kit, bundle","handle","@carol_lce",{}),
        (dave, "GATE CS 2024 Postal Study Material",
         "Full postal course for GATE CS. All subjects covered.",
         "book","used","sell",800,"NFI",
         "gate, cs, study-material, postal","email","dave@nfi.edu",{}),
        (eve,  "Soldering Practice Kit (SMD + Through-hole)",
         "PCB with various components for soldering practice.",
         "kit","new","sell",250,"SIT",
         "soldering, smd, practice, pcb","email","eve@sit.edu",{}),
        (alice,"Hackathon Essentials Pack (jumper wires, LEDs, resistors)",
         "Quick-pack for hackathon prototyping.",
         "kit","new","free",0,"SIT",
         "hackathon, components, free","email","alice@sit.edu",{}),
        (bob,  "Logic Analyser 24MHz 8-channel (Cypress FX2)",
         "Works with PulseView. All channels tested.",
         "tool","used","sell",600,"SIT",
         "logic-analyser, pulseview, debug","phone","9876540009",{}),
        (carol,"JTAG Debugger – J-Link EDU Mini",
         "SEGGER J-Link for ARM Cortex. New in box.",
         "tool","new","sell",2800,"LCE",
         "jlink, jtag, debug, arm","handle","@carol_lce",{}),
        (dave, "Acoustic Emission Sensor Module",
         "Sound/vibration sensor with comparator. New.",
         "sensor","new","sell",120,"NFI",
         "sound, vibration, sensor","email","dave@nfi.edu",{}),
        (eve,  "Soil Moisture Sensor (Capacitive, 5 pcs)",
         "Capacitive (not resistive) soil moisture sensors.",
         "sensor","new","sell",300,"SIT",
         "soil, moisture, capacitive","email","eve@sit.edu",{}),
        (alice,"PIR Motion Sensor HC-SR501 (4 pcs)",
         "Adjustable delay and sensitivity. All tested.",
         "sensor","new","sell",200,"SIT",
         "pir, motion, sensor","email","alice@sit.edu",{}),
        (bob,  "Air Quality Sensor MQ-135",
         "MQ-135 gas sensor for CO2/NH3/benzene detection.",
         "sensor","used","sell",150,"SIT",
         "mq135, air-quality, gas-sensor","phone","9876540010",{}),
        (carol,"Water Flow Sensor YF-S201",
         "1-30 L/min flow meter. Used in one project.",
         "sensor","used","sell",180,"LCE",
         "water-flow, yf-s201, iot","handle","@carol_lce",{}),
        (dave, "DC Gear Motor + L298N Bundle",
         "Two 12V gear motors with L298N driver board.",
         "module","used","sell",350,"NFI",
         "dc-motor, gear-motor, l298n, robotics","email","dave@nfi.edu",{}),
        (eve,  "Servo Motor MG996R (4 pcs)",
         "Metal gear servos. 3 new, 1 used.",
         "module","like_new","sell",600,"SIT",
         "servo, mg996r, motor, robotics","email","eve@sit.edu",{}),
        (alice,"Stepper Motor 28BYJ-48 + ULN2003 Driver",
         "Budget stepper kit. Perfect for hobbyist projects.",
         "module","new","sell",220,"SIT",
         "stepper, 28byj, uln2003","email","alice@sit.edu",{}),
        (bob,  "18650 Lithium Cell (10 pcs, tested)",
         "10 x 18650 cells, all charged and capacity-tested.",
         "module","used","sell",500,"SIT",
         "18650, battery, lithium","phone","9876540011",{}),
        (carol,"TP-Link WR840N Router (Wi-Fi)",
         "Fully working router. Selling because I got a newer one.",
         "other","used","sell",400,"LCE",
         "wifi, router, networking","handle","@carol_lce",{}),
        (dave, "USB-C PD Trigger Board",
         "Request up to 20V from USB-C PD charger.",
         "module","new","sell",180,"NFI",
         "usb-c, pd, trigger","email","dave@nfi.edu",{}),
        (eve,  "LiDAR Sensor TF-Luna (UART/I2C)",
         "Single-point distance sensor, 0.2–8 m range.",
         "sensor","like_new","sell",1800,"SIT",
         "lidar, tf-luna, distance","email","eve@sit.edu",{}),
        (alice,"Camera Module OV5640 5MP (for ESP32-S3)",
         "2592×1944 JPEG camera module for ESP32-S3.",
         "module","new","sell",550,"SIT",
         "camera, ov5640, esp32-s3","email","alice@sit.edu",{}),
        (bob,  "USB Bench Power Supply (0–30V 5A)",
         "Adjustable PSU with display. Works well.",
         "tool","used","sell",3000,"SIT",
         "power-supply, bench, adjustable","phone","9876540012",{}),
        (carol,"Thermal Camera Module MLX90640 (32x24)",
         "IR thermal sensor array. New in bag.",
         "sensor","new","sell",2500,"LCE",
         "thermal, mlx90640, infrared, sensor","handle","@carol_lce",{}),
        # Exchange listings
        (dave, "Looking for: ESP32 DevKit – Exchange for Pi Zero W",
         "I have a Pi Zero W. Will exchange for an ESP32 DevKit v1.",
         "microcontroller","used","exchange",0,"NFI",
         "esp32, exchange, pi-zero","email","dave@nfi.edu",{}),
        (eve,  "Giving Away: Breadboards (5 pcs) – Free",
         "Old breadboards with some broken ties. Still mostly usable. Free.",
         "other","used","free",0,"SIT",
         "breadboard, free","email","eve@sit.edu",{}),
        # Sold items (index tombstone demos)
        (alice,"Arduino Nano (SOLD)",
         "Already sold. Listing left for reference.",
         "microcontroller","used","sell",200,"SIT",
         "arduino, nano, sold","email","alice@sit.edu",{"sold":True}),
        (bob,  "FPGA Spartan-6 Board (SOLD)",
         "Xilinx Spartan-6 board. Already sold.",
         "microcontroller","used","sell",1500,"SIT",
         "fpga, spartan, sold","phone","9876540013",{"sold":True}),
        (carol,"Oscilloscope Rigol DS1054Z (SOLD)",
         "Rigol DS1054Z 4-channel oscilloscope. Sold.",
         "tool","used","sell",12000,"LCE",
         "oscilloscope, rigol, sold","handle","@carol_lce",{"sold":True}),
        # Extra listings to reach 90 total (v0:8 + v1:82)
        (dave, "ESP32 Feather HUZZAH32 (Adafruit)",
         "Adafruit HUZZAH32 Feather, LiPo-charging built in. New in box.",
         "microcontroller","new","sell",950,"NFI",
         "esp32, feather, adafruit, lipo","email","dave@nfi.edu",{}),
        (eve,  "Teensy 4.1 (600 MHz ARM Cortex-M7)",
         "Very fast MCU board. Used once for audio DSP project.",
         "microcontroller","like_new","sell",2200,"SIT",
         "teensy, cortex-m7, audio, dsp","email","eve@sit.edu",{}),
        (alice,"RP2040 Pico (5 pcs)",
         "Five Raspberry Pi Pico boards, all unused.",
         "microcontroller","new","sell",750,"SIT",
         "pico, rp2040, micropython, raspberry-pi","email","alice@sit.edu",{}),
        (bob,  "GPS Module u-blox NEO-6M",
         "Serial GPS with antenna. Tested and working.",
         "sensor","like_new","sell",280,"SIT",
         "gps, neo-6m, ublox, tracking","phone","9876540014",{}),
        (carol,"INA219 Current Sensor (3 pcs)",
         "I2C current/power monitor breakouts. New.",
         "sensor","new","sell",360,"LCE",
         "ina219, current, power, i2c","handle","@carol_lce",{}),
        (dave, "NeoPixel LED Strip (1 m, 60 LEDs/m)",
         "WS2812B addressable RGB LED strip. Unused.",
         "module","new","sell",450,"NFI",
         "neopixel, ws2812b, rgb, led","email","dave@nfi.edu",{}),
        (eve,  "ESP32 Audio Kit (LyraT v4.3)",
         "Espressif LyraT dev board with audio codec and microphone array.",
         "module","like_new","sell",1800,"SIT",
         "esp32, audio, lyrat, microphone","email","eve@sit.edu",{}),
        (alice,"AD9850 DDS Signal Generator Module",
         "0–40 MHz sine wave generator, SPI interface. New.",
         "module","new","sell",320,"SIT",
         "signal-generator, dds, ad9850, rf","email","alice@sit.edu",{}),
        (bob,  "PCB Etching Kit (FeCl3 + Press-n-Peel)",
         "Everything needed for single-layer PCB etching at home.",
         "kit","new","sell",280,"SIT",
         "pcb, etching, fecl3, diy","phone","9876540015",{}),
        (carol,"ESD Mat + Wrist Strap",
         "Anti-static work mat with wrist strap. Used but effective.",
         "tool","used","sell",300,"LCE",
         "esd, anti-static, workbench","handle","@carol_lce",{}),
        (dave, "Digital Caliper 150 mm (Mitutoyo)",
         "High-precision digital caliper. Very good condition.",
         "tool","like_new","sell",900,"NFI",
         "caliper, measurement, precision, mitutoyo","email","dave@nfi.edu",{}),
        (eve,  "Infrared Thermometer (Non-contact)",
         "Measures surface temperature from -50°C to 380°C.",
         "tool","used","sell",350,"SIT",
         "thermometer, infrared, temperature","email","eve@sit.edu",{}),
        (alice,"Beginner Python + Arduino Bundle (3 books)",
         "Python Crash Course, Arduino Cookbook and Learning C. All in good condition.",
         "book","used","sell",500,"SIT",
         "python, arduino, book, bundle, beginner","email","alice@sit.edu",{}),
        (bob,  "The Pragmatic Programmer (2nd Ed)",
         "Excellent condition. Foundational reading for software engineers.",
         "book","like_new","sell",400,"SIT",
         "programming, software-engineering, book","phone","9876540016",{}),
        (carol,"Code Complete 2 – Steve McConnell",
         "Comprehensive software construction guide. Minor shelf wear.",
         "book","used","sell",450,"LCE",
         "programming, code-quality, book","handle","@carol_lce",{}),
        (dave, "ESP32 Smart Greenhouse Kit",
         "Full kit: ESP32, soil moisture, DHT22, relay, 12V pump. Never used.",
         "kit","new","sell",2200,"NFI",
         "esp32, greenhouse, soil, relay, kit","email","dave@nfi.edu",{}),
        (eve,  "Robotics Arm Kit (6-DOF, Servo-based)",
         "Aluminium 6-DOF robot arm kit with 6× MG996R servos. Unassembled.",
         "kit","new","sell",3500,"SIT",
         "robot-arm, servo, 6dof, robotics","email","eve@sit.edu",{}),
        (alice,"ESP32-CAM Board (SOLD)",
         "ESP32-CAM with OV2640. Already sold.",
         "module","used","sell",380,"SIT",
         "esp32-cam, camera, sold","email","alice@sit.edu",{"sold":True}),
    ]

    for row in listing_rows:
        seller, title, desc, cat, cond, ltype, price, col_key, tags, method, value, kwargs = row
        _lst(seller, title, desc, cat, cond, ltype, price, col_key, tags,
             method, value, **kwargs)

    conn.commit()
    print(f"  listings inserted: {len(listing_rows)}")

    # ==================================================================
    # TEAM POSTS  (44 new rows; 6 from seed_v0 → 50 total)
    # ==================================================================

    def _post(owner, title, desc, ptype, col_key, size, tags, roles,
              *, close=False, fill_first_role=False):
        """Create a team post, optionally close it or fill its first role."""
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
        if fill_first_role and post["roles"]:
            # Insert team_members directly to simulate a filled role
            role = post["roles"][0]
            filler = eve if owner != eve else dave
            conn.execute(
                "INSERT INTO team_members (post_id, user_id, role_id) VALUES (?,?,?)",
                (post["id"], filler, role["id"]),
            )
            conn.execute(
                "UPDATE team_roles SET filled = slots WHERE id = ?",
                (role["id"],),
            )
        if close:
            teams.close_post(conn, post["id"])
        return post

    # ── TC-4: Full team (all roles filled → closed automatically) ────────
    # We create a post with one slot, fill it, then the post is closed.
    full_team_post = teams.create_post(
        conn,
        owner_id=alice,
        title="ESP32 Smart Dustbin – Team Full (Closed)",
        description="Automatic waste-level monitoring with ESP32 and ultrasonic sensor. "
                    "All slots filled.",
        post_type="project",
        college_id=c["SIT"],
        team_size=2,
        tags="esp32, ultrasonic, iot, smart-dustbin",
        roles=[{"role_name": "IoT developer", "skills": "esp32, arduino", "slots": 1}],
    )
    # Fill the slot by inserting team_member directly
    role_id_ft = full_team_post["roles"][0]["id"]
    conn.execute(
        "INSERT INTO team_members (post_id, user_id, role_id) VALUES (?,?,?)",
        (full_team_post["id"], bob, role_id_ft),
    )
    conn.execute(
        "UPDATE team_roles SET filled = slots WHERE id = ?",
        (role_id_ft,),
    )
    teams.close_post(conn, full_team_post["id"])

    team_rows = [
        # Open ESP32 / IoT teams
        (bob,  "Smart Mirror with ESP32 and Python",
         "Raspberry Pi + ESP32 driving a two-way mirror display. Need frontend dev.",
         "project","SIT",3,"esp32, python, raspberry-pi, display",
         [{"role_name":"Frontend dev","skills":"html, css, js","slots":1}],
         {"close":False}),
        (carol,"Campus Air-Pollution Map – ESP32 + Google Maps",
         "Distributed ESP32 nodes sending MQ-135 data to a Flask server with a map UI.",
         "project","LCE",4,"esp32, mq135, flask, maps",
         [{"role_name":"Backend dev","skills":"flask, python","slots":1},
          {"role_name":"Hardware dev","skills":"esp32, sensors","slots":1}],
         {"close":False}),
        (dave, "Agricultural Drone with ESP32 Flight Controller",
         "Fixed-wing drone with ESP32 autopilot. Need aerodynamics / control expert.",
         "project","NFI",4,"esp32, drone, control, pid",
         [{"role_name":"Control systems","skills":"pid, matlab","slots":1}],
         {"close":False}),
        (eve,  "Wearable Fall-Detection Device (MPU6050 + ESP32)",
         "BLE-enabled fall alert for the elderly. Need app dev.",
         "project","SIT",3,"esp32, mpu6050, ble, fall-detection",
         [{"role_name":"Mobile dev","skills":"flutter, dart","slots":1}],
         {"close":False}),
        (alice,"IoT-based Cold-Chain Monitor",
         "Temperature and humidity logging for medicine transport with ESP32.",
         "project","SIT",3,"esp32, dht22, cold-chain, iot",
         [{"role_name":"Embedded dev","skills":"esp32, c++","slots":1}],
         {"close":False}),
        (bob,  "Autonomous Maze-Solving Robot",
         "Flood-fill algorithm on ESP32 with IR sensors. Need one more dev.",
         "project","SIT",3,"esp32, maze, algorithm, ir-sensor",
         [{"role_name":"Algorithm dev","skills":"c++, recursion","slots":1}],
         {"close":False}),
        # Hackathon teams (open)
        (carol,"Smart Campus Hackathon – IoT Track",
         "Building a smart classroom occupancy system for the SmartCampus hackathon.",
         "hackathon","LCE",4,"iot, esp32, hackathon",
         [{"role_name":"IoT dev","skills":"esp32","slots":1},
          {"role_name":"Dashboard","skills":"react","slots":1}],
         {"close":False}),
        (dave, "Fintech Hackathon – Expense Tracker App",
         "Building a UPI-integrated expense tracker. Need UI and backend devs.",
         "hackathon","NFI",4,"fintech, flutter, fastapi",
         [{"role_name":"Flutter dev","skills":"flutter, dart","slots":1},
          {"role_name":"API dev","skills":"fastapi, python","slots":1}],
         {"close":False}),
        (eve,  "Healthcare Hackathon – Remote Patient Monitor",
         "Pulse, SpO2 and temperature remote monitoring via MQTT.",
         "hackathon","SIT",4,"healthcare, iot, mqtt, esp32",
         [{"role_name":"Hardware","skills":"esp32, max30102","slots":1},
          {"role_name":"Backend","skills":"python, mqtt","slots":1}],
         {"close":False}),
        (alice,"EdTech Hackathon – Offline Quiz Platform",
         "Quiz platform that works offline over local Wi-Fi using ESP32 AP mode.",
         "hackathon","SIT",3,"edtech, esp32, wifi, quiz",
         [{"role_name":"Full-stack","skills":"flask, html","slots":1}],
         {"close":False}),
        # ML / AI / CV teams
        (bob,  "Sign Language Recognition – OpenCV + LSTM",
         "Real-time hand gesture → text using OpenCV and LSTM on Raspberry Pi.",
         "project","SIT",3,"opencv, lstm, python, sign-language",
         [{"role_name":"ML engineer","skills":"tensorflow, lstm","slots":1}],
         {"close":False}),
        (carol,"Drowsiness Detection for Drivers (YOLOv5 + dlib)",
         "Eye-blink rate and head-pose estimation in real-time.",
         "project","LCE",3,"yolo, dlib, opencv, safety",
         [{"role_name":"CV engineer","skills":"opencv, python","slots":1}],
         {"close":False}),
        (dave, "Satellite Image Classification – Keras",
         "Classifying land-use from Sentinel-2 images using a CNN.",
         "project","NFI",4,"keras, cnn, remote-sensing, satellite",
         [{"role_name":"ML dev","skills":"keras, python","slots":2}],
         {"close":False}),
        (eve,  "Automated Plant Disease Detection",
         "Transfer learning on PlantVillage dataset with MobileNetV2.",
         "project","SIT",3,"mobilenet, plant-disease, tensorflow",
         [{"role_name":"ML engineer","skills":"tensorflow, python","slots":1}],
         {"close":False}),
        # Web / Cloud / App teams
        (alice,"Campus Lost & Found Web App",
         "Report and find lost items on campus. React + FastAPI + PostgreSQL.",
         "project","SIT",4,"react, fastapi, postgres, web",
         [{"role_name":"Frontend","skills":"react, js","slots":1},
          {"role_name":"Backend","skills":"fastapi, python","slots":1}],
         {"close":False}),
        (bob,  "Resume Builder with LaTeX Export",
         "Web form → LaTeX → PDF generator. Need backend dev.",
         "project","SIT",3,"latex, python, web, resume",
         [{"role_name":"Backend dev","skills":"flask, latex","slots":1}],
         {"close":False}),
        (carol,"Book Exchange Platform",
         "Peer-to-peer used textbook exchange for college students.",
         "project","LCE",3,"web, flask, book-exchange, sqlite",
         [{"role_name":"Full-stack","skills":"flask, html, js","slots":1}],
         {"close":False}),
        (dave, "Timetable Generator (Constraint Satisfaction)",
         "Automated college timetable using backtracking and CSP.",
         "project","NFI",3,"python, csp, scheduling, algorithm",
         [{"role_name":"Algorithm","skills":"python, csp","slots":1}],
         {"close":False}),
        (eve,  "Online Judge Platform (Competitive Programming)",
         "Build a mini Codeforces: submission, judge, leaderboard.",
         "hackathon","SIT",4,"competitive, judge, docker, python",
         [{"role_name":"Backend","skills":"python, docker","slots":1},
          {"role_name":"Frontend","skills":"react","slots":1}],
         {"close":False}),
        # Security / Blockchain
        (alice,"Password Manager with End-to-End Encryption",
         "AES-256 encrypted vault synced via a FastAPI server.",
         "project","SIT",3,"security, aes, fastapi, python",
         [{"role_name":"Security dev","skills":"python, crypto","slots":1}],
         {"close":False}),
        (bob,  "NFT Marketplace (Ethereum + IPFS)",
         "Mint and trade ERC-721 tokens. Need Solidity and React devs.",
         "hackathon","SIT",4,"blockchain, solidity, react, ipfs",
         [{"role_name":"Solidity","skills":"solidity","slots":1},
          {"role_name":"Frontend","skills":"react, ethers-js","slots":1}],
         {"close":False}),
        # Closed / completed posts (Q3 and Q4 test data)
        (carol,"Line-Following Robot (Completed)",
         "Final project completed and submitted. Team is done.",
         "project","LCE",3,"robotics, arduino, pid",
         [{"role_name":"Embedded dev","skills":"arduino, c","slots":1}],
         {"close":True}),
        (dave, "Plant Watering Bot (Closed – No More Slots)",
         "All team members joined. Post closed by owner.",
         "project","NFI",3,"arduino, iot, plant",
         [{"role_name":"Hardware dev","skills":"arduino","slots":1}],
         {"close":True}),
        (eve,  "Quiz App (Closed – Project Done)",
         "Project submitted. Closed post.",
         "project","SIT",2,"flutter, dart, quiz",
         [{"role_name":"App dev","skills":"flutter","slots":1}],
         {"close":True}),
        # More open teams (varied skills)
        (alice,"Distributed Hash Table – Python Implementation",
         "Implementing Kademlia DHT from scratch in Python.",
         "project","SIT",3,"dht, distributed, python, kademlia",
         [{"role_name":"Systems dev","skills":"python, networking","slots":1}],
         {"close":False}),
        (bob,  "Traffic Light Controller with FPGA",
         "Finite state machine for traffic signal control on Spartan-6.",
         "project","SIT",3,"fpga, vhdl, fsm, traffic",
         [{"role_name":"FPGA dev","skills":"vhdl, xilinx","slots":1}],
         {"close":False}),
        (carol,"Health Data Analytics Dashboard",
         "Visualise wearable sensor data with Plotly Dash.",
         "project","LCE",3,"python, dash, plotly, healthcare",
         [{"role_name":"Data analyst","skills":"pandas, plotly","slots":1}],
         {"close":False}),
        (dave, "CAN Bus Vehicle Data Logger",
         "Read OBD-II data via CAN bus and log to SD card with STM32.",
         "project","NFI",3,"stm32, can-bus, obd2, automotive",
         [{"role_name":"Embedded dev","skills":"stm32, can","slots":1}],
         {"close":False}),
        (eve,  "Social Media Sentiment Analyser",
         "Twitter/X API → BERT sentiment → real-time dashboard.",
         "project","SIT",3,"nlp, bert, python, sentiment",
         [{"role_name":"NLP dev","skills":"transformers, python","slots":1}],
         {"close":False}),
        # Hackathons with mixed open/closed
        (alice,"MedTech Hackathon – Telemedicine App",
         "Video consultation + prescription management. Need full-stack dev.",
         "hackathon","SIT",4,"healthcare, react, fastapi, telemedicine",
         [{"role_name":"Full-stack","skills":"react, fastapi","slots":1}],
         {"close":False}),
        (bob,  "AgriTech Hackathon – Crop Yield Predictor",
         "Predict crop yield from soil and weather data using ML.",
         "hackathon","SIT",3,"agritech, ml, python, random-forest",
         [{"role_name":"ML dev","skills":"sklearn, python","slots":1}],
         {"close":False}),
        (carol,"Smart Vending Machine – Hackathon",
         "Cashless vending with UPI QR code and ESP32.",
         "hackathon","LCE",4,"esp32, upi, cashless, vending",
         [{"role_name":"Embedded","skills":"esp32","slots":1},
          {"role_name":"Backend","skills":"python","slots":1}],
         {"close":False}),
        (dave, "Waste Segregation Robot – Computer Vision",
         "Classify dry/wet waste using camera + CNN on Raspberry Pi.",
         "project","NFI",3,"opencv, cnn, raspberry-pi, robotics",
         [{"role_name":"CV dev","skills":"opencv, tensorflow","slots":1}],
         {"close":False}),
        (eve,  "Braille Translator Device",
         "Text-to-braille actuator device using servo motors and ESP32.",
         "project","SIT",3,"esp32, servo, braille, accessibility",
         [{"role_name":"Mechanical/Embedded","skills":"esp32, servo","slots":1}],
         {"close":False}),
        (alice,"Campus Bus Tracking App (GPS + ESP32)",
         "GPS module on bus broadcasts location; Flutter app shows on map.",
         "project","SIT",3,"esp32, gps, flutter, tracking",
         [{"role_name":"App dev","skills":"flutter, maps","slots":1}],
         {"close":False}),
        (bob,  "Peer Tutoring Marketplace",
         "Students offer and book tutoring sessions. Django + React.",
         "project","SIT",4,"django, react, web, tutoring",
         [{"role_name":"Backend","skills":"django, python","slots":1},
          {"role_name":"Frontend","skills":"react","slots":1}],
         {"close":False}),
        (carol,"Solar Energy Monitoring System",
         "Track panel voltage, current and efficiency with ESP32 + InfluxDB.",
         "project","LCE",3,"esp32, solar, influxdb, energy",
         [{"role_name":"IoT dev","skills":"esp32, python","slots":1}],
         {"close":False}),
        (dave, "Portable EEG Device",
         "Low-cost EEG headset using ADS1299 and ESP32. Need biomedical knowledge.",
         "project","NFI",4,"eeg, ads1299, esp32, biomedical",
         [{"role_name":"Biomedical eng","skills":"analog, bio-signals","slots":1}],
         {"close":False}),
        (eve,  "AI-Powered Resume Screener",
         "NLP pipeline to rank resumes against job descriptions.",
         "project","SIT",3,"nlp, python, bert, hr-tech",
         [{"role_name":"NLP dev","skills":"transformers, python","slots":1}],
         {"close":False}),
        (alice,"RISC-V CPU in Verilog",
         "Implementing a 5-stage pipelined RISC-V core for simulation.",
         "project","SIT",4,"riscv, verilog, cpu, fpga",
         [{"role_name":"RTL dev","skills":"verilog, systemverilog","slots":2}],
         {"close":False}),
        # Extra team posts to reach 50 total (v0:6 + v1:44)
        (carol,"Campus Energy Dashboard – ESP32 + InfluxDB + Grafana",
         "Real-time electricity consumption monitoring across campus buildings. "
         "Sensors on each floor send data over MQTT. Need a data visualisation dev.",
         "project","LCE",4,"esp32, mqtt, influxdb, grafana, energy",
         [{"role_name":"Data viz dev","skills":"grafana, python","slots":1}],
         {"close":False}),
        (dave, "AR Navigation App for College Campus",
         "Augmented reality indoor navigation using ARCore and a campus floor-plan map.",
         "hackathon","NFI",4,"ar, arcore, unity, navigation",
         [{"role_name":"Unity/AR dev","skills":"unity, arcore","slots":1},
          {"role_name":"Backend","skills":"fastapi, python","slots":1}],
         {"close":False}),
        (eve,  "Emotion-Aware Music Player (Facial Expression + ESP32)",
         "Detect facial emotion via camera; ESP32 controls Bluetooth speaker playlist. "
         "Project completed and submitted to college.",
         "project","SIT",3,"opencv, esp32, bluetooth, emotion",
         [{"role_name":"CV engineer","skills":"opencv, python","slots":1}],
         {"close":True}),
    ]

    for row in team_rows:
        owner, title, desc, ptype, col_key, size, tags, roles, kwargs = row
        _post(owner, title, desc, ptype, col_key, size, tags, roles, **kwargs)

    conn.commit()
    print(f"  team posts inserted: {len(team_rows) + 1}")  # +1 for full_team_post

    # ==================================================================
    # EVENTS  (34 new rows; 6 from seed_v0 → 40 total)
    # ==================================================================

    def _event(ptype, title, body, edate, link, tags, *, published=True, draft=False):
        ev = ev_repo.create(
            conn,
            admin_id=admin,
            post_type=ptype,
            title=title,
            body=body,
            event_date=edate,
            link=link,
            tags=tags,
        )
        if draft:
            return ev   # leave as draft (not indexed)
        if published:
            ev_repo.publish(conn, ev["id"])
        return ev

    event_rows = [
        # Published events (searchable)
        ("workshop","ESP32 Advanced Workshop – BLE and OTA",
         "Two-day hands-on workshop on Bluetooth LE scanning and over-the-air "
         "firmware updates with ESP32. Participants must bring their own ESP32 kit.",
         "2026-11-15","https://sit.edu/events/esp32-ble-ota",
         "esp32, ble, ota, workshop",{"published":True}),

        ("hackathon","National IoT Hackathon 2026",
         "48-hour hackathon themed 'Smart Infrastructure'. ESP32 boards provided. "
         "Top prize ₹1,00,000. Open to all college students.",
         "2026-12-01","https://iot-hack.example/2026",
         "iot, hackathon, esp32, national",{"published":True}),

        ("competition","Embedded Systems Design Contest",
         "Design a working prototype using any microcontroller. "
         "Judged on innovation, implementation and presentation.",
         "2026-11-20","https://lce.edu/events/embedded-contest",
         "embedded, contest, esp32, arduino, stm32",{"published":True}),

        ("tech_update","Tech Update: ESP32-S3 Released – Key Features",
         "ESP32-S3 adds USB OTG, AI acceleration (vector instructions) and "
         "supports up to 32 MB PSRAM. Comparison with ESP32-S2 and C3.",
         None,None,
         "esp32, esp32-s3, tech-update, usb-otg",{"published":True}),

        ("tech_update","Tech Update: MicroPython 1.23 for ESP32",
         "New MicroPython release adds asyncio improvements, faster boot and "
         "better memory management. Tested on ESP32-S3.",
         None,None,
         "micropython, esp32, python, firmware",{"published":True}),

        ("workshop","Python Machine Learning Bootcamp (3 days)",
         "Day 1: scikit-learn basics. Day 2: deep learning with Keras. "
         "Day 3: deployment with FastAPI and Docker.",
         "2026-10-18","https://sit.edu/events/ml-bootcamp",
         "python, ml, keras, docker, bootcamp",{"published":True}),

        ("seminar","Research Methods for Engineering Students",
         "How to identify a research problem, review literature, design experiments "
         "and write a conference paper. Useful for final-year students.",
         "2026-10-30","https://sit.edu/events/research-methods",
         "research, paper-writing, conference",{"published":True}),

        ("opportunity","Google Summer of Code 2027 – Information Session",
         "Learn how to apply for GSoC, choose projects and write proposals. "
         "Alumni who got selected in 2025 and 2026 will speak.",
         "2026-11-05","https://sit.edu/events/gsoc-info",
         "gsoc, open-source, internship, google",{"published":True}),

        ("opportunity","Microsoft Internship – SWE Roles (Apply by Nov 30)",
         "Microsoft is hiring SWE interns for Summer 2027. "
         "Requirements: DSA proficiency, OOP, one cloud platform. "
         "Apply via the portal before November 30.",
         "2026-11-30","https://careers.microsoft.com/intern",
         "microsoft, internship, swe, cloud",{"published":True}),

        ("hackathon","Smart Mobility Hackathon – EV Track",
         "Build solutions for electric vehicle charging infrastructure, "
         "range optimisation or ride-sharing using ESP32 or Raspberry Pi.",
         "2026-12-10","https://ev-hack.example",
         "ev, hackathon, esp32, mobility",{"published":True}),

        ("tech_update","Tech Update: Zephyr RTOS 3.7 Released",
         "Zephyr 3.7 adds ESP32-C6 target, improved BLE stack and "
         "Matter protocol support. Build system improvements reduce compile time.",
         None,None,
         "zephyr, rtos, esp32, ble",{"published":True}),

        ("workshop","Git and Open Source Contribution Workshop",
         "Fork, clone, branch, commit, PR workflow on GitHub. "
         "Live exercise: contribute to a real open-source project.",
         "2026-10-22","https://sit.edu/events/git-workshop",
         "git, open-source, github, workshop",{"published":True}),

        ("announcement","CampusConnect v2: New Features Released",
         "Version 2 adds the Marketplace, Team Finder and the Events section. "
         "Search now covers all four content types in grouped results.",
         None,None,
         "campusconnect, announcement, launch",{"published":True}),

        ("opportunity","DRDO Internship – Electronics and Embedded Systems",
         "DRDO is offering summer internships for Electronics and CS students. "
         "Work on real defence electronics projects. Apply by December 15.",
         "2026-12-15","https://drdo.gov.in/internships",
         "drdo, internship, embedded, electronics",{"published":True}),

        ("seminar","VLSI Design Flow – Industry Perspective",
         "A working VLSI engineer explains the RTL-to-GDS flow, "
         "tape-out process and career paths in semiconductor design.",
         "2026-11-12","https://lce.edu/events/vlsi-seminar",
         "vlsi, cmos, semiconductor, career",{"published":True}),

        ("tech_update","Tech Update: LLMs on Edge Devices (Llama 3.2)",
         "Running quantised Llama 3.2 on Raspberry Pi 5 and Jetson Nano. "
         "Memory requirements, tokens/sec and practical use cases.",
         None,None,
         "llm, edge-ai, jetson, raspberry-pi",{"published":True}),

        ("workshop","PCB Design Workshop – KiCad 8",
         "Schematic capture, component footprints, DRC and Gerber export. "
         "Bring a laptop with KiCad 8 installed.",
         "2026-11-08","https://nfi.edu/events/kicad-ws",
         "pcb, kicad, schematic, workshop",{"published":True}),

        ("hackathon","ClimaTech Hackathon – Environmental Sensors",
         "Build an environmental monitoring station using ESP32, "
         "PMS5003 (particulate matter) and BMP280 (pressure/temp).",
         "2026-12-05","https://climahack.example",
         "esp32, climate, sensors, hackathon, pms5003",{"published":True}),

        ("opportunity","TCS Digital – Campus Recruitment Drive",
         "TCS Digital role: Java/Python backend + cloud skills. "
         "Eligibility: 60% aggregate. Registration open until Nov 25.",
         "2026-11-25","https://tcs.com/campus",
         "tcs, placement, java, python, cloud",{"published":True}),

        ("tech_update","Tech Update: Rust for Embedded Systems",
         "Rust support for ESP32 and STM32 has matured. "
         "Comparing safety guarantees and binary size vs C with FreeRTOS.",
         None,None,
         "rust, embedded, esp32, stm32",{"published":True}),

        # Past events (Q3 test: published but date in the past)
        ("workshop","Past: ESP8266 Getting Started (2025)",
         "An older workshop on ESP8266 basics. This is a past event.",
         "2025-03-10","https://sit.edu/events/esp8266-old",
         "esp8266, past, workshop",{"published":True}),

        ("hackathon","Past: Smart India Hackathon 2025 – Campus Round",
         "SIH 2025 campus selection round results. All teams announced.",
         "2025-08-20","https://sih.gov.in/2025",
         "sih, hackathon, past, 2025",{"published":True}),

        # Unpublished events (Q3 test: must NOT appear in search)
        ("workshop","[UNPUBLISHED] Advanced FPGA Workshop – Coming Soon",
         "Will cover HLS and Vitis on Zynq. Not published yet.",
         None,None,
         "fpga, hls, vitis, unpublished",{"published":False}),

        # Draft events (Q3 test: must NOT appear in search)
        ("tech_update","[DRAFT] Tech Update: Upcoming RISC-V MCU Roundup",
         "Draft in progress. Do not publish yet.",
         None,None,
         "riscv, draft, tech-update",{"draft":True}),

        # More published
        ("opportunity","Amazon SDE Internship – Apply by Jan 2027",
         "Amazon SDE intern role. Online assessment + 2 coding rounds. "
         "Data structures and algorithms proficiency required.",
         "2027-01-15","https://amazon.jobs/intern",
         "amazon, internship, sde, dsa",{"published":True}),

        ("seminar","Cybersecurity in Critical Infrastructure",
         "ICS and SCADA security, industrial protocol vulnerabilities "
         "and real-world incident case studies.",
         "2026-11-18","https://sit.edu/events/ics-security",
         "cybersecurity, scada, ics, seminar",{"published":True}),

        ("tech_update","Tech Update: Raspberry Pi 5 – What's New",
         "RP1 south bridge chip, PCIe 2.0, faster GPIO and the new camera connector. "
         "Benchmarks vs Pi 4.",
         None,None,
         "raspberry-pi, pi5, benchmark",{"published":True}),

        ("workshop","Data Structures Bootcamp (C++ and Python)",
         "3-day intensive covering arrays, linked lists, trees, graphs, "
         "hashing and sorting algorithms with competitive programming exercises.",
         "2026-10-28","https://sit.edu/events/dsa-bootcamp",
         "dsa, algorithms, cpp, python, bootcamp",{"published":True}),

        ("hackathon","HealthHack 2026 – Wearable Tech Track",
         "Build a wearable health monitoring device or app. "
         "ESP32 and MAX30102 starter kits available.",
         "2026-11-22","https://healthhack.example",
         "healthcare, wearable, esp32, hackathon",{"published":True}),

        ("opportunity","ISRO Young Scientist Programme 2027",
         "6-week research internship at ISRO centres for B.E./B.Tech students. "
         "Apply by February 2027.",
         "2027-02-28","https://isro.gov.in/ysp",
         "isro, internship, research, space",{"published":True}),

        ("announcement","New: Semester-wise Resource Filter Now Live",
         "You can now filter academic resources by semester and college. "
         "Try the updated search bar.",
         None,None,
         "campusconnect, announcement, feature",{"published":True}),

        ("seminar","Entrepreneurship and Startup Ecosystem Talk",
         "Founders from local startups share their journey from college projects "
         "to funded companies. Q&A session included.",
         "2026-10-20","https://sit.edu/events/startup-talk",
         "startup, entrepreneurship, funding, seminar",{"published":True}),

        ("competition","Robotics Olympiad 2026",
         "Line-following, maze-solving and weight-carrying robot competitions. "
         "Open to all semesters.",
         "2026-11-30","https://lce.edu/events/robotics-olympiad",
         "robotics, competition, arduino, esp32",{"published":True}),

        ("tech_update","Tech Update: OpenAI Whisper for On-Device Speech",
         "Running Whisper tiny/base on Raspberry Pi 5 and Jetson for "
         "offline speech recognition in Indian accents.",
         None,None,
         "whisper, speech, edge-ai, raspberry-pi",{"published":True}),
    ]

    for row in event_rows:
        ptype, title, body, edate, link, tags, kwargs = row
        _event(ptype, title, body, edate, link, tags, **kwargs)

    conn.commit()
    print(f"  events inserted: {len(event_rows)}")

    ensure_kle_tech(conn)

    # ==================================================================
    # Summary
    # ==================================================================
    def _count(table):
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    print("seed_v1 complete.")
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


def ensure_kle_tech(conn) -> None:
    """
    Idempotently add KLE Technological University (Belagavi Campus),
    KLE Tech student accounts, and sample KLE Tech content across all four
    categories (resources, marketplace, team posts, events).
    """
    existing_kle = conn.execute(
        "SELECT id FROM colleges WHERE short_name = 'KLE'"
    ).fetchone()
    if existing_kle:
        return

    import bcrypt
    from datavault.repos import resources, listings, teams, events as ev_repo

    conn.execute(
        "INSERT INTO colleges (name, short_name) VALUES (?, ?)",
        ("KLE Technological University", "KLE"),
    )
    conn.commit()

    kle_id = conn.execute(
        "SELECT id FROM colleges WHERE short_name = 'KLE'"
    ).fetchone()["id"]

    _pw = bcrypt.hashpw(b"Password1!", bcrypt.gensalt(rounds=4)).decode()
    kle_users = [
        ("Aryan Patil",          "aryan@kletech.ac.in"),
        ("Namrata Suryavanshi",  "namrata@kletech.ac.in"),
        ("Vikas Betageri",       "vikas@kletech.ac.in"),
        ("Laviza Maniyar",       "laviza@kletech.ac.in"),
    ]
    for name, email in kle_users:
        exists = conn.execute(
            "SELECT id FROM users WHERE email = ?", (email,)
        ).fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO users (name, email, password_hash, role, college_id) "
                "VALUES (?, ?, ?, 'student', ?)",
                (name, email, _pw, kle_id),
            )
    conn.commit()

    u = {
        row["email"]: row["id"]
        for row in conn.execute("SELECT id, email FROM users").fetchall()
    }
    aryan   = u["aryan@kletech.ac.in"]
    namrata = u["namrata@kletech.ac.in"]
    vikas   = u["vikas@kletech.ac.in"]
    laviza  = u["laviza@kletech.ac.in"]
    admin_row = conn.execute(
        "SELECT id FROM users WHERE role = 'admin' ORDER BY id LIMIT 1"
    ).fetchone()
    admin_id = admin_row["id"] if admin_row else aryan

    def _sha(s: str) -> str:
        return hashlib.sha256(s.encode()).hexdigest()

    kle_resources = [
        (namrata, "Operating Systems Process & IPC Lab Manual (KLE Tech)",
         "Process lifecycle, pipes, shared memory heartbeats, and crash recovery labs.",
         "lab-manual", "CS501", "Operating Systems", 5, "CSE",
         "os, ipc, pipes, processcore, kle", "kle_os_ipc_manual.pdf"),
        (vikas, "Data Structures & Inverted Indexing – Lecture Notes",
         "Tokenization, postings lists, segment merge, and BM25F ranking notes.",
         "notes", "CS402", "Data Structures & Algorithms", 4, "CSE",
         "dsa, inverted-index, bm25, ranklogic, kle", "kle_dsa_index_notes.pdf"),
        (laviza, "DBMS ACID Transactions & Normalization Guide",
         "3NF schema design, SQLite WAL mode, and BEGIN IMMEDIATE concurrency safety.",
         "notes", "CS503", "DBMS", 5, "CSE",
         "dbms, sqlite, acid, normalization, kle", "kle_dbms_acid_notes.pdf"),
        (aryan, "ESP32 & FreeRTOS Capstone Project Report (KLE Belagavi)",
         "Multi-sensor IoT node built at KLE Tech Belagavi Campus with MQTT telemetry.",
         "project-report", "CS601", "IoT", 6, "CSE",
         "esp32, freertos, iot, mqtt, kle", "kle_esp32_capstone.pdf"),
    ]
    for idx, (uid, title, desc, rtype, code, subj, sem, dept, tags, fname) in enumerate(kle_resources):
        resources.create(
            conn,
            uploader_id=uid,
            title=title,
            description=desc,
            resource_type=rtype,
            course_code=code,
            subject=subj,
            semester=sem,
            department=dept,
            college_id=kle_id,
            tags=tags,
            file_path=f"storage/resources/2026/kle_{idx:02d}_{fname}",
            original_name=fname,
            size_bytes=(idx + 1) * 48000,
            sha256=_sha(f"v1-kle-resource-{idx}-{fname}"),
        )

    kle_listings = [
        (aryan, "ESP32-WROOM-32 DevKit + Breadboard (KLE Belagavi)",
         "Tested ESP32 board with USB cable and 830-point breadboard near KLE hostel.",
         "microcontroller", "like_new", "sell", 350,
         "esp32, devkit, iot, kle", "email", "aryan@kletech.ac.in"),
        (vikas, "8-Channel USB Logic Analyzer (24MHz)",
         "Works with PulseView for SPI, I2C, and UART debugging.",
         "tool", "used", "sell", 450,
         "logic-analyzer, spi, i2c, debug, kle", "email", "vikas@kletech.ac.in"),
        (laviza, "Database System Concepts (Silberschatz) – 7th Ed",
         "Clean copy, great for DBMS and Gate prep.",
         "book", "like_new", "sell", 500,
         "dbms, silberschatz, textbook, kle", "email", "laviza@kletech.ac.in"),
    ]
    for seller, title, desc, cat, cond, ltype, price, tags, method, val in kle_listings:
        listings.create(
            conn,
            seller_id=seller,
            title=title,
            description=desc,
            category=cat,
            condition=cond,
            listing_type=ltype,
            price_inr=price,
            college_id=kle_id,
            tags=tags,
            contact_method=method,
            contact_value=val,
        )

    kle_teams = [
        (aryan, "KLE Tech Campus Search & Indexing Engine",
         "Building a multi-process campus search engine with WAL recovery and BM25F.",
         "project", 4, "python, fastapi, sqlite, search, kle",
         [{"role_name": "Systems / OS Dev", "skills": "python, multiprocessing, ipc", "slots": 1},
          {"role_name": "Frontend Dev", "skills": "html, css, js", "slots": 1}]),
        (namrata, "SIH 2026 – Low-Power LoRaWAN Flood Alert System",
         "Smart Belagavi river-level monitoring node using ESP32 and LoRaWAN.",
         "hackathon", 4, "esp32, lorawan, iot, hackathon, kle",
         [{"role_name": "Embedded Dev", "skills": "esp32, c++", "slots": 1},
          {"role_name": "Backend Dev", "skills": "fastapi, sqlite", "slots": 1}]),
        (vikas, "Automated Lab Equipment Tracker (RFID + ESP32)",
         "Track lab kits across CSE labs at KLE Tech using RC522 RFID and ESP32.",
         "project", 3, "rfid, esp32, sqlite, kle",
         [{"role_name": "Hardware Dev", "skills": "esp32, rfid", "slots": 1}]),
    ]
    for owner, title, desc, ptype, size, tags, roles in kle_teams:
        teams.create_post(
            conn,
            owner_id=owner,
            title=title,
            description=desc,
            post_type=ptype,
            college_id=kle_id,
            team_size=size,
            tags=tags,
            roles=roles,
        )

    kle_events = [
        ("announcement", "KLE Tech CSE Mini-Project Gate 1 Review & Showcase",
         "Department of CSE, KLE Technological University Belagavi Campus Gate 1 project review.",
         "2026-11-28", "https://kletech.ac.in/cse/mini-project-showcase",
         "kle, cse, gate1, showcase, belagavi"),
        ("workshop", "KLE Belagavi IoT & Embedded Systems Bootcamp 2026",
         "Hands-on ESP32, FreeRTOS, and sensor interfacing workshop hosted at KLE Tech.",
         "2026-12-06", "https://kletech.ac.in/events/iot-bootcamp",
         "kle, esp32, iot, workshop, belagavi"),
    ]
    for ptype, title, body, edate, link, tags in kle_events:
        ev = ev_repo.create(
            conn,
            admin_id=admin_id,
            post_type=ptype,
            title=title,
            body=body,
            event_date=edate,
            link=link,
            tags=tags,
        )
        ev_repo.publish(conn, ev["id"])

    conn.commit()
    print("  KLE Tech seed data applied (1 college, 4 users, 12 content items).")
