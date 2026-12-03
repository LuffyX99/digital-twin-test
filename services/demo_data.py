from datetime import datetime, timezone

from pymongo.errors import DuplicateKeyError

import database

DEMO_SOURCE = "DEMO / SIMULATED"
DEMO_CAMPUS_KEY = "smart-campus-demo-v1"


def _ensure_document(collection, seed_key, fields):
    existing = database.find_one(collection, {"demo_seed_key": seed_key}, {"id": 1})
    if existing:
        return existing["id"]

    record = {
        **fields,
        "demo_seed_key": seed_key,
        "data_classification": "simulated_demo",
        "data_source": DEMO_SOURCE,
        "verification_status": "Demo only",
    }
    try:
        return database.insert(collection, record)
    except DuplicateKeyError:
        existing = database.find_one(collection, {"demo_seed_key": seed_key}, {"id": 1})
        if existing:
            return existing["id"]
        raise


def ensure_demo_data():
    now = datetime.now(timezone.utc).isoformat()
    campus_id = _ensure_document("campuses", DEMO_CAMPUS_KEY, {
        "name": "Smart Campus Sandbox",
        "university": "Synthetic development dataset",
        "address": "Synthetic location; not a real institution",
        "city": "Demo Campus",
        "state": "Demo",
        "country": "Not applicable",
        "latitude": None,
        "longitude": None,
        "status": "DEMO / SIMULATED",
        "source": DEMO_SOURCE,
        "demo_seed_key": DEMO_CAMPUS_KEY,
        "created_at": now,
    })
    database.update_one("campuses", {"id": campus_id}, {"$set": {
        "college_id": f"demo-campus-{campus_id}",
        "college_key": f"demo-campus-{campus_id}",
    }})

    department_id = _ensure_document("departments", "department:computing", {
        "name": "Computing and Digital Systems",
        "campus_id": campus_id,
    })

    buildings = {}
    floors = {}
    rooms = {}
    locations = (
        ("North Academic Block", "Academic", (
            ("Ground Floor", 0, (
                ("NAB-101", "Classroom", 60),
                ("NAB-102", "Computer Lab", 32),
            )),
            ("First Floor", 1, (
                ("NAB-201", "Lecture Hall", 90),
                ("NAB-202", "Project Lab", 28),
            )),
        )),
        ("Learning Commons", "Learning", (
            ("Ground Floor", 0, (
                ("LC-101", "Library", 120),
                ("LC-102", "Study Room", 24),
            )),
            ("First Floor", 1, (
                ("LC-201", "Seminar Room", 48),
                ("LC-202", "Classroom", 54),
            )),
        )),
        ("Campus Operations Centre", "Administration", (
            ("Ground Floor", 0, (
                ("COC-101", "Security Office", 12),
                ("COC-102", "Facilities Office", 18),
            )),
        )),
    )
    for building_index, (building_name, category, building_floors) in enumerate(locations):
        building_key = f"building:{building_name}"
        building_id = _ensure_document("buildings", building_key, {
            "campus_id": campus_id,
            "name": building_name,
            "name_key": " ".join(building_name.casefold().split()),
            "category": category,
            "floors": len(building_floors),
            "map_x": 25 + building_index * 25,
            "map_y": 35 + (building_index % 2) * 25,
            "status": "DEMO / SIMULATED",
            "created_at": now,
        })
        database.update_one("buildings", {"id": building_id}, {"$set": {
            "name_key": " ".join(building_name.casefold().split()),
            "map_x": 25 + building_index * 25,
            "map_y": 35 + (building_index % 2) * 25,
        }})
        buildings[building_name] = building_id
        for floor_name, floor_number, floor_rooms in building_floors:
            floor_id = _ensure_document("floors", f"floor:{building_key}:{floor_number}", {
                "campus_id": campus_id,
                "building_id": building_id,
                "floor_number": floor_number,
                "name": floor_name,
            })
            floors[(building_name, floor_number)] = floor_id
            for room_name, room_type, capacity in floor_rooms:
                room_id = _ensure_document("rooms", f"room:{room_name}", {
                    "campus_id": campus_id,
                    "building_id": building_id,
                    "floor_id": floor_id,
                    "name": room_name,
                    "name_key": " ".join(room_name.casefold().split()),
                    "room_type": room_type,
                    "capacity": capacity,
                    "occupancy": None,
                    "created_at": now,
                })
                database.update_one("rooms", {"id": room_id}, {"$set": {
                    "name_key": " ".join(room_name.casefold().split()),
                }})
                rooms[room_name] = room_id
                device_types = (
                    ("Temperature", "C", "Environmental Sensor"),
                    ("Humidity", "%", "Environmental Sensor"),
                    ("Air Quality", "AQI", "Air Quality Sensor"),
                    ("CO2", "ppm", "Air Quality Sensor"),
                    ("Electricity", "kWh", "Energy Meter"),
                    ("Water", "L", "Water Meter"),
                    ("Occupancy", "people", "Occupancy Sensor"),
                )
                for sensor_type, unit, equipment_type in device_types:
                    device_key = f"device:{room_name}:{sensor_type}"
                    equipment_id = _ensure_document("equipment", device_key, {
                        "campus_id": campus_id,
                        "building_id": building_id,
                        "floor_id": floor_id,
                        "room_id": room_id,
                        "device_id": f"DEMO-{room_name}-{sensor_type.upper().replace(' ', '-')}",
                        "name": f"{sensor_type} sensor · {room_name}",
                        "equipment_type": equipment_type,
                        "status": "Offline",
                        "last_communication_at": None,
                        "maintenance_status": "Not assessed",
                        "created_at": now,
                    })
                    _ensure_document("sensors", f"sensor:{room_name}:{sensor_type}", {
                        "campus_id": campus_id,
                        "building_id": building_id,
                        "floor_id": floor_id,
                        "room_id": room_id,
                        "equipment_id": equipment_id,
                        "device_id": f"DEMO-{room_name}-{sensor_type.upper().replace(' ', '-')}",
                        "sensor_type": sensor_type,
                        "unit": unit,
                        "status": "Offline",
                        "last_value": None,
                        "updated_at": now,
                        "last_seen_at": None,
                        "source": "Simulated",
                    })

    _ensure_document("campus_facilities", "facility:central-library", {
        "campus_id": campus_id,
        "building_id": buildings["Learning Commons"],
        "room_id": rooms["LC-101"],
        "name": "Central Library",
        "facility_type": "Library",
        "status": "DEMO / SIMULATED",
    })
    _ensure_document("campus_facilities", "facility:security-office", {
        "campus_id": campus_id,
        "building_id": buildings["Campus Operations Centre"],
        "room_id": rooms["COC-101"],
        "name": "Security Office",
        "facility_type": "Security",
        "status": "DEMO / SIMULATED",
    })

    faculty_id = _ensure_document("faculty", "faculty:faculty", {
        "username": "faculty",
        "name": "Dr. Priya Nair",
        "department_id": department_id,
        "department": "Computing and Digital Systems",
        "title": "Faculty",
        "email": "priya.nair@example.invalid",
        "campus_id": campus_id,
    })
    students = {}
    student_records = (
        ("student", "Alex Morgan", "CS-2026-001", 18),
        (None, "Maya Patel", "CS-2026-002", 14),
        (None, "Nikhil Rao", "CS-2026-003", 11),
        (None, "Samira Khan", "CS-2026-004", 9),
    )
    for username, name, student_number, attended_sessions in student_records:
        student_key = f"student:{student_number}"
        student_fields = {
            "name": name,
            "student_number": student_number,
            "course": "BSc Computer Science",
            "semester": 4,
            "department_id": department_id,
            "department": "Computing and Digital Systems",
            "email": f"{student_number.lower()}@example.invalid",
            "campus_id": campus_id,
        }
        if username:
            student_fields["username"] = username
        student_id = _ensure_document("students", student_key, student_fields)
        students[student_number] = student_id
        if username:
            database.update_one("students", {"id": student_id}, {"$set": {
                "username": username,
            }})

    class_definitions = (
        ("CS204", "Data Structures and Algorithms", "NAB-101", "Monday", "09:00", "10:30"),
        ("CS248", "Internet of Things Systems", "NAB-102", "Wednesday", "11:00", "12:30"),
    )
    class_ids = []
    for code, name, room_name, day, start_time, end_time in class_definitions:
        class_id = _ensure_document("academic_classes", f"class:{code}", {
            "campus_id": campus_id,
            "department_id": department_id,
            "faculty_id": faculty_id,
            "course_code": code,
            "name": name,
            "building_id": buildings["North Academic Block"],
            "room_id": rooms[room_name],
            "semester": 4,
            "schedule": {"day": day, "start_time": start_time, "end_time": end_time},
        })
        class_ids.append(class_id)
        enrolled_students = list(students.items()) if code == "CS204" else list(students.items())[:3]
        for student_number, student_id in enrolled_students:
            _ensure_document("class_enrollments", f"enrollment:{code}:{student_number}", {
                "campus_id": campus_id,
                "class_id": class_id,
                "student_id": student_id,
                "student_number": student_number,
            })
            attended_sessions = next(
                count for _, _, number, count in student_records if number == student_number
            )
            for session_number in range(20):
                session_date = f"2026-10-{session_number + 1:02d}"
                _ensure_document(
                    "attendance",
                    f"attendance:{code}:{student_number}:{session_date}",
                    {
                        "campus_id": campus_id,
                        "class_id": class_id,
                        "student_id": student_id,
                        "student_number": student_number,
                        "session_date": session_date,
                        "status": "Present" if session_number < attended_sessions else "Absent",
                    },
                )

        for index, (assignment_name, due_at) in enumerate((
            ("Algorithm analysis worksheet", "2026-12-01T23:59:00+00:00"),
            ("Applied systems mini-project", "2026-12-10T23:59:00+00:00"),
        ), start=1):
            assignment_id = _ensure_document(
                "assignments",
                f"assignment:{code}:{index}",
                {
                    "campus_id": campus_id,
                    "class_id": class_id,
                    "faculty_id": faculty_id,
                    "title": assignment_name,
                    "description": "Synthetic demo coursework; not an official institution assignment.",
                    "due_at": due_at,
                    "created_at": "2026-11-01T09:00:00+00:00",
                },
            )
            _ensure_document(
                "assignment_submissions",
                f"submission:{assignment_id}:student",
                {
                    "campus_id": campus_id,
                    "assignment_id": assignment_id,
                    "student_id": students["CS-2026-001"],
                    "status": "Submitted" if index == 1 else "Pending",
                    "submitted_at": "2026-11-12T10:00:00+00:00" if index == 1 else None,
                },
            )

        _ensure_document("timetables", f"timetable:{code}", {
            "campus_id": campus_id,
            "class_id": class_id,
            "day_of_week": day,
            "start_time": start_time,
            "end_time": end_time,
            "room_id": rooms[room_name],
            "building_id": buildings["North Academic Block"],
        })

    for student_number, student_id in students.items():
        for semester in (3, 4):
            for subject_index, subject in enumerate((
                "Programming", "Mathematics", "Systems Design", "Networks",
            )):
                score = max(45, 93 - subject_index * 4 - (semester - 3) * 3 - (student_id % 3) * 2)
                _ensure_document(
                    "exam_results",
                    f"result:{student_number}:{semester}:{subject_index}",
                    {
                        "campus_id": campus_id,
                        "student_id": student_id,
                        "semester": semester,
                        "subject": subject,
                        "score": score,
                        "maximum_score": 100,
                    },
                )

    _ensure_document("academic_suggestions", "suggestion:student:attendance", {
        "campus_id": campus_id,
        "student_id": students["CS-2026-001"],
        "category": "Academic",
        "message": "Keep your strong attendance routine and review the weekly practice problems.",
    })
    _ensure_document("academic_suggestions", "suggestion:student:wellbeing", {
        "campus_id": campus_id,
        "student_id": students["CS-2026-001"],
        "category": "Learning",
        "message": "Use the learning commons timetable to plan focused study sessions.",
    })

    for index, room_name in enumerate(("NAB-101", "LC-101", "COC-101"), start=1):
        _ensure_document("security_devices", f"camera:{index}", {
            "campus_id": campus_id,
            "building_id": (
                buildings["Campus Operations Centre"] if room_name == "COC-101"
                else buildings["Learning Commons"] if room_name == "LC-101"
                else buildings["North Academic Block"]
            ),
            "room_id": rooms[room_name],
            "device_id": f"DEMO-CCTV-{index:02d}",
            "name": f"Demo camera {index}",
            "device_type": "CCTV",
            "status": "Offline",
            "last_communication_at": None,
        })

    _ensure_document("security_events", "security-event:demo-entry", {
        "campus_id": campus_id,
        "occurred_at": "2026-11-20T08:15:00+00:00",
        "event_type": "Access granted",
        "location": "North Academic Block · Demo entry",
        "actor_label": "Demo badge A-104",
        "source": DEMO_SOURCE,
    })
    _ensure_document("security_incidents", "security-incident:demo-review", {
        "campus_id": campus_id,
        "title": "Demo access-control review",
        "description": "Synthetic training record; no real security event occurred.",
        "severity": "Low",
        "status": "Resolved",
        "created_at": "2026-11-19T13:00:00+00:00",
        "resolved_at": "2026-11-19T15:00:00+00:00",
    })

    maintenance_records = (
        ("maintenance:demo-pending", "NAB-102", "Inspect lab ventilation sensor", "Assigned", "High"),
        ("maintenance:demo-completed", "LC-101", "Replace demo reading-room meter", "Closed", "Low"),
    )
    for seed_key, room_name, title, status, priority in maintenance_records:
        _ensure_document("maintenance_requests", seed_key, {
            "campus_id": campus_id,
            "building_id": buildings["North Academic Block"] if room_name.startswith("NAB") else buildings["Learning Commons"],
            "room_id": rooms[room_name],
            "title": title,
            "description": "Synthetic demo maintenance record.",
            "category": "Equipment",
            "assigned_to": "faculty",
            "priority": priority,
            "status": status,
            "created_at": "2026-11-18T09:00:00+00:00",
            "completion_verified_at": "2026-11-20T15:00:00+00:00" if status == "Closed" else None,
            "verified_by": "Admin" if status == "Closed" else None,
        })

    return {
        "campus_id": campus_id,
        "building_ids": buildings,
        "floor_ids": floors,
        "room_ids": rooms,
        "class_ids": class_ids,
        "student_ids": students,
        "faculty_id": faculty_id,
    }
