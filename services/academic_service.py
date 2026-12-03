from datetime import date, datetime, timezone

import database

DEMO_SOURCE = "DEMO / SIMULATED"
AT_RISK_ATTENDANCE_PERCENT = 75
ATTENDANCE_STATUSES = {"Present", "Absent", "Late", "Excused"}


def _percentage(numerator, denominator):
    return round(numerator * 100 / denominator, 1) if denominator else 0


def _class_details(class_ids):
    classes = database.find(
        "academic_classes",
        {"id": {"$in": class_ids}},
        sort=[("course_code", 1)],
    ) if class_ids else []
    rooms = {
        room["id"]: room
        for room in database.find("rooms", {"id": {"$in": [
            item.get("room_id") for item in classes if item.get("room_id") is not None
        ]}})
    }
    buildings = {
        building["id"]: building
        for building in database.find("buildings", {"id": {"$in": [
            item.get("building_id") for item in classes if item.get("building_id") is not None
        ]}})
    }
    for item in classes:
        room = rooms.get(item.get("room_id"), {})
        item["room_name"] = room.get("name", "Room not assigned")
        item["building_name"] = buildings.get(item.get("building_id"), {}).get(
            "name", "Building not assigned",
        )
    return classes


def student_dashboard(username):
    student = database.find_one("students", {"username": username})
    if not student:
        return None

    student_id = student["id"]
    enrollments = database.find("class_enrollments", {"student_id": student_id})
    class_ids = [item["class_id"] for item in enrollments]
    classes = _class_details(class_ids)
    class_names = {item["id"]: item for item in classes}
    attendance = database.find(
        "attendance",
        {"student_id": student_id},
        sort=[("session_date", -1)],
        limit=500,
    )
    total_classes = len(attendance)
    attended_classes = sum(
        1 for item in attendance if item.get("status") in {"Present", "Late"}
    )
    assignments = database.find(
        "assignments",
        {"class_id": {"$in": class_ids}},
        sort=[("due_at", 1)],
    ) if class_ids else []
    submissions = {
        item["assignment_id"]: item
        for item in database.find("assignment_submissions", {"student_id": student_id})
    }
    for assignment in assignments:
        assignment["class_name"] = class_names.get(
            assignment["class_id"], {},
        ).get("name", "Class")
        assignment["submission_status"] = submissions.get(
            assignment["id"], {},
        ).get("status", "Not submitted")
    results = database.find(
        "exam_results",
        {"student_id": student_id},
        sort=[("semester", 1), ("subject", 1)],
    )
    semester_totals = {}
    for result in results:
        bucket = semester_totals.setdefault(result["semester"], {"score": 0, "maximum": 0, "subjects": 0})
        bucket["score"] += result["score"]
        bucket["maximum"] += result["maximum_score"]
        bucket["subjects"] += 1
    semester_performance = [
        {
            "semester": semester,
            "percentage": _percentage(item["score"], item["maximum"]),
            "subjects": item["subjects"],
        }
        for semester, item in sorted(semester_totals.items())
    ]
    suggestions = database.find(
        "academic_suggestions",
        {"student_id": student_id},
        sort=[("created_at", -1)],
    )
    timetable = database.find(
        "timetables",
        {"class_id": {"$in": class_ids}},
        sort=[("day_of_week", 1), ("start_time", 1)],
    ) if class_ids else []
    for item in timetable:
        item["class_name"] = class_names.get(item["class_id"], {}).get("name", "Class")
        room = database.find_one("rooms", {"id": item.get("room_id")}, {"name": 1}) or {}
        item["room_name"] = room.get("name", "Room not assigned")
    facilities = database.find(
        "campus_facilities",
        {"campus_id": student.get("campus_id")},
        sort=[("name", 1)],
    )

    return {
        "profile": student,
        "classes": classes,
        "attendance": {
            "total_classes": total_classes,
            "attended_classes": attended_classes,
            "absent_classes": sum(1 for item in attendance if item.get("status") == "Absent"),
            "percentage": _percentage(attended_classes, total_classes),
            "source": DEMO_SOURCE if student.get("data_classification") == "simulated_demo" else "Institutional records",
        },
        "attendance_records": attendance[:20],
        "semester_performance": semester_performance,
        "assignments": assignments,
        "results": results,
        "timetable": timetable,
        "suggestions": suggestions,
        "campus_facilities": facilities,
    }


def faculty_dashboard(username):
    faculty_member = database.find_one("faculty", {"username": username})
    if not faculty_member:
        return None

    classes = database.find(
        "academic_classes",
        {"faculty_id": faculty_member["id"]},
        sort=[("course_code", 1)],
    )
    class_ids = [item["id"] for item in classes]
    classes = _class_details(class_ids)
    enrollments = database.find(
        "class_enrollments",
        {"class_id": {"$in": class_ids}},
    ) if class_ids else []
    student_ids = sorted({item["student_id"] for item in enrollments})
    students = database.find(
        "students",
        {"id": {"$in": student_ids}},
        sort=[("name", 1)],
    ) if student_ids else []
    student_by_id = {item["id"]: item for item in students}
    attendance = database.find(
        "attendance",
        {"class_id": {"$in": class_ids}},
        sort=[("session_date", -1)],
        limit=2000,
    ) if class_ids else []
    today = date.today().isoformat()
    present_today = {
        item["student_id"] for item in attendance
        if item.get("session_date") == today and item.get("status") in {"Present", "Late"}
    }
    attendance_by_student = {}
    for item in attendance:
        counts = attendance_by_student.setdefault(item["student_id"], {"attended": 0, "total": 0})
        counts["total"] += 1
        if item.get("status") in {"Present", "Late"}:
            counts["attended"] += 1
    at_risk_students = []
    for student in students:
        counts = attendance_by_student.get(student["id"], {"attended": 0, "total": 0})
        student["attendance_percentage"] = _percentage(counts["attended"], counts["total"])
        student["attendance_total"] = counts["total"]
        if counts["total"] and student["attendance_percentage"] < AT_RISK_ATTENDANCE_PERCENT:
            at_risk_students.append(student)

    results = database.find(
        "exam_results",
        {"student_id": {"$in": student_ids}},
    ) if student_ids else []
    performance = {}
    for result in results:
        bucket = performance.setdefault(result["semester"], {"score": 0, "maximum": 0, "subjects": 0})
        bucket["score"] += result["score"]
        bucket["maximum"] += result["maximum_score"]
        bucket["subjects"] += 1
    class_performance = [
        {
            "semester": semester,
            "percentage": _percentage(item["score"], item["maximum"]),
            "subjects": item["subjects"],
        }
        for semester, item in sorted(performance.items())
    ]
    for item in classes:
        item["student_count"] = sum(1 for record in enrollments if record["class_id"] == item["id"])
        class_students = [
            student_by_id[record["student_id"]]
            for record in enrollments
            if record["class_id"] == item["id"] and record["student_id"] in student_by_id
        ]
        item["students"] = class_students
        item["performance"] = _percentage(
            sum(
                result["score"]
                for result in results
                if result["student_id"] in {
                    student["id"] for student in class_students
                }
            ),
            sum(
                result["maximum_score"]
                for result in results
                if result["student_id"] in {
                    student["id"] for student in class_students
                }
            ),
        )

    recent_assignments = database.find(
        "assignments",
        {"faculty_id": faculty_member["id"]},
        sort=[("created_at", -1)],
        limit=5,
    )
    return {
        "profile": faculty_member,
        "classes": classes,
        "students": students,
        "at_risk_students": at_risk_students,
        "class_performance": class_performance,
        "recent_assignments": recent_assignments,
        "recent_attendance": attendance[:10],
        "campus_facilities": database.find(
            "campus_facilities",
            {"campus_id": faculty_member.get("campus_id")},
            sort=[("name", 1)],
        ),
        "summary": {
            "class_count": len(classes),
            "student_count": len(student_ids),
            "present_today": len(present_today),
            "at_risk_count": len(at_risk_students),
            "data_source": DEMO_SOURCE if faculty_member.get("data_classification") == "simulated_demo" else "Institutional records",
        },
    }


def mark_attendance(username, class_id, records):
    faculty_member = database.find_one("faculty", {"username": username})
    if not faculty_member:
        return None, ("Faculty profile not found.", 404)
    try:
        class_id = int(class_id)
    except (TypeError, ValueError):
        return None, ("class_id must be an integer.", 400)
    class_record = database.find_one(
        "academic_classes",
        {"id": class_id, "faculty_id": faculty_member["id"]},
    )
    if not class_record:
        return None, ("You are not assigned to this class.", 403)
    if not isinstance(records, list) or not records or len(records) > 200:
        return None, ("records must contain between 1 and 200 attendance entries.", 400)

    today = date.today().isoformat()
    enrollments = database.find("class_enrollments", {"class_id": class_id})
    enrolled_ids = {item["student_id"] for item in enrollments}
    updates = []
    seen = set()
    for entry in records:
        if not isinstance(entry, dict):
            return None, ("Each attendance entry must be an object.", 400)
        try:
            student_id = int(entry.get("student_id"))
        except (TypeError, ValueError):
            return None, ("Each entry requires an integer student_id.", 400)
        status = entry.get("status")
        if student_id not in enrolled_ids:
            return None, ("A student is not enrolled in this class.", 400)
        if student_id in seen:
            return None, ("A student may appear only once per attendance submission.", 400)
        if status not in ATTENDANCE_STATUSES:
            return None, ("status must be Present, Absent, Late, or Excused.", 400)
        seen.add(student_id)
        updates.append((student_id, status))

    for student_id, status in updates:
        student = database.find_one("students", {"id": student_id}, {"student_number": 1})
        record = database.find_one("attendance", {
            "class_id": class_id,
            "student_id": student_id,
            "session_date": today,
        })
        fields = {
            "campus_id": class_record["campus_id"],
            "class_id": class_id,
            "student_id": student_id,
            "student_number": student.get("student_number") if student else None,
            "session_date": today,
            "status": status,
            "marked_by": username,
            "marked_at": datetime.now(timezone.utc).isoformat(),
            "data_source": "Faculty attendance entry",
        }
        if record:
            database.update_one("attendance", {"id": record["id"]}, {"$set": fields})
        else:
            database.insert("attendance", fields)
    return {
        "class_id": class_id,
        "session_date": today,
        "updated": [{"student_id": student_id, "status": status} for student_id, status in updates],
    }, None


def create_assignment(username, class_id, payload):
    faculty_member = database.find_one("faculty", {"username": username})
    if not faculty_member:
        return None, ("Faculty profile not found.", 404)
    try:
        class_id = int(class_id)
    except (TypeError, ValueError):
        return None, ("class_id must be an integer.", 400)
    class_record = database.find_one(
        "academic_classes",
        {"id": class_id, "faculty_id": faculty_member["id"]},
    )
    if not class_record:
        return None, ("You are not assigned to this class.", 403)
    if not isinstance(payload, dict):
        return None, ("A JSON request body is required.", 400)
    title = payload.get("title")
    description = payload.get("description", "")
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 120:
        return None, ("title is required and must be 120 characters or fewer.", 400)
    if not isinstance(description, str) or len(description) > 2000:
        return None, ("description must be 2000 characters or fewer.", 400)
    due_at = payload.get("due_at")
    if not isinstance(due_at, str):
        return None, ("due_at must be an ISO 8601 timestamp.", 400)
    try:
        due_date = datetime.fromisoformat(due_at.replace("Z", "+00:00"))
    except ValueError:
        return None, ("due_at must be an ISO 8601 timestamp.", 400)
    if due_date.tzinfo is None:
        return None, ("due_at must include a timezone.", 400)
    now = datetime.now(timezone.utc)
    if due_date.astimezone(timezone.utc) <= now:
        return None, ("due_at must be in the future.", 400)
    assignment_id = database.insert("assignments", {
        "campus_id": class_record["campus_id"],
        "class_id": class_id,
        "faculty_id": faculty_member["id"],
        "title": title.strip(),
        "description": description.strip(),
        "due_at": due_date.astimezone(timezone.utc).isoformat(),
        "created_at": now.isoformat(),
        "created_by": username,
        "data_source": "Faculty-created assignment",
    })
    return database.find_one("assignments", {"id": assignment_id}), None


def add_student_suggestion(username, student_id, payload):
    faculty_member = database.find_one("faculty", {"username": username})
    if not faculty_member:
        return None, ("Faculty profile not found.", 404)
    try:
        student_id = int(student_id)
    except (TypeError, ValueError):
        return None, ("student_id must be an integer.", 400)
    class_ids = [
        item["id"] for item in database.find(
            "academic_classes", {"faculty_id": faculty_member["id"]}, {"id": 1},
        )
    ]
    enrolled = database.find_one("class_enrollments", {
        "student_id": student_id,
        "class_id": {"$in": class_ids},
    })
    if not enrolled:
        return None, ("Student is not enrolled in one of your classes.", 403)
    if not isinstance(payload, dict):
        return None, ("A JSON request body is required.", 400)
    message = payload.get("message")
    category = payload.get("category", "Academic")
    if not isinstance(message, str) or not message.strip() or len(message.strip()) > 1000:
        return None, ("message is required and must be 1000 characters or fewer.", 400)
    if category not in {"Academic", "Attendance", "Wellbeing", "Learning"}:
        return None, ("category must be Academic, Attendance, Wellbeing, or Learning.", 400)
    student = database.find_one("students", {"id": student_id}, {"campus_id": 1})
    suggestion_id = database.insert("academic_suggestions", {
        "campus_id": student.get("campus_id") if student else None,
        "student_id": student_id,
        "faculty_id": faculty_member["id"],
        "category": category,
        "message": message.strip(),
        "created_by": username,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "data_source": "Faculty guidance",
    })
    return database.find_one("academic_suggestions", {"id": suggestion_id}), None
