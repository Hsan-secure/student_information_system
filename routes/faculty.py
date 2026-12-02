"""
Faculty Blueprint for MITS SIS.
Provides the dedicated Faculty Course & Student Monitoring Station, allowing faculty members
and academic administrators to monitor enrolled students, live attendance velocities, examination
performance, academic standing, and export course roster analytics.
"""

from io import StringIO
from datetime import datetime, date
from flask import Blueprint, render_template, request, redirect, url_for, flash, make_response, session, jsonify
import pandas as pd
from db import query_db, call_proc
from routes.auth import login_required, role_required

faculty_bp = Blueprint("faculty", __name__, url_prefix="/faculty")

def to_float(val, default=0.0):
    """Safely converts any value (including Decimal, str, int) to float."""
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default

def to_int(val, default=0):
    """Safely converts any value (including Decimal, str, float) to int."""
    if val is None:
        return default
    try:
        return int(val)
    except (ValueError, TypeError):
        return default

def compute_letter_grade(score):
    """Computes academic letter grade based on percentage score."""
    if score is None:
        return "N/A"
    try:
        val = to_float(score)
        if val >= 90.0:
            return "A+"
        elif val >= 80.0:
            return "A"
        elif val >= 70.0:
            return "B"
        elif val >= 60.0:
            return "C"
        elif val >= 50.0:
            return "D"
        else:
            return "F"
    except (ValueError, TypeError):
        return "N/A"

def get_demo_courses():
    """Fallback courses when database is offline or empty."""
    return [
        {
            "course_code": "25RBSCCTSU6",
            "title": "Database concepts and applications",
            "credits": 3,
            "dept_id": 1,
            "dept_name": "Computer Science Engineering in CyberSecurity",
            "enrolled_count": 2
        },
        {
            "course_code": "25CS101",
            "title": "Advanced Data Structures & Algorithms",
            "credits": 4,
            "dept_id": 1,
            "dept_name": "Computer Science Engineering in CyberSecurity",
            "enrolled_count": 4
        },
        {
            "course_code": "25CY204",
            "title": "Network Defense & Ethical Hacking",
            "credits": 3,
            "dept_id": 1,
            "dept_name": "Computer Science Engineering in CyberSecurity",
            "enrolled_count": 3
        }
    ]

def get_demo_students(course_code):
    """Fallback enrolled student roster with attendance & marks telemetry."""
    if course_code == "25RBSCCTSU6":
        return [
            {
                "enrollment_id": 1,
                "student_id": "26MLA08013",
                "full_name": "Hussain",
                "email": "hussain.cse@mits.ac.in",
                "phone": "+91 98765 43210",
                "photo_path": "photos/26MLA08013.webp",
                "dept_name": "CSE CyberSecurity",
                "semester": "Fall 2026",
                "enrolled_at": "2026-11-23",
                "total_sessions": 24,
                "attended_sessions": 22,
                "attendance_pct": 91.7,
                "attendance_badge": "Optimal",
                "midterm_score": 88.5,
                "final_score": 92.0,
                "weighted_score": 90.6,
                "letter_grade": "A+",
                "academic_standing": "Dean's List",
                "status_color": "success"
            },
            {
                "enrollment_id": 2,
                "student_id": "26MLA08017",
                "full_name": "Bepari Umar",
                "email": "umar.bepari@mits.ac.in",
                "phone": "+91 98765 43211",
                "photo_path": "photos/26MLA08017.webp",
                "dept_name": "CSE CyberSecurity",
                "semester": "Fall 2026",
                "enrolled_at": "2026-11-23",
                "total_sessions": 24,
                "attended_sessions": 23,
                "attendance_pct": 95.8,
                "attendance_badge": "Optimal",
                "midterm_score": 84.0,
                "final_score": 88.0,
                "weighted_score": 86.4,
                "letter_grade": "A",
                "academic_standing": "Good Standing",
                "status_color": "success"
            }
        ]
    elif course_code == "25CS101":
        return [
            {
                "enrollment_id": 3,
                "student_id": "26MLA08013",
                "full_name": "Hussain",
                "email": "hussain.cse@mits.ac.in",
                "phone": "+91 98765 43210",
                "photo_path": "photos/26MLA08013.webp",
                "dept_name": "CSE CyberSecurity",
                "semester": "Fall 2026",
                "enrolled_at": "2026-11-23",
                "total_sessions": 20,
                "attended_sessions": 19,
                "attendance_pct": 95.0,
                "attendance_badge": "Optimal",
                "midterm_score": 91.0,
                "final_score": 94.0,
                "weighted_score": 92.8,
                "letter_grade": "A+",
                "academic_standing": "Dean's List",
                "status_color": "success"
            },
            {
                "enrollment_id": 4,
                "student_id": "26MLA08017",
                "full_name": "Bepari Umar",
                "email": "umar.bepari@mits.ac.in",
                "phone": "+91 98765 43211",
                "photo_path": "photos/26MLA08017.webp",
                "dept_name": "CSE CyberSecurity",
                "semester": "Fall 2026",
                "enrolled_at": "2026-11-23",
                "total_sessions": 20,
                "attended_sessions": 18,
                "attendance_pct": 90.0,
                "attendance_badge": "Optimal",
                "midterm_score": 79.0,
                "final_score": 85.0,
                "weighted_score": 82.6,
                "letter_grade": "A",
                "academic_standing": "Good Standing",
                "status_color": "success"
            },
            {
                "enrollment_id": 5,
                "student_id": "26MLA08022",
                "full_name": "Farhan Akhtar",
                "email": "farhan.akhtar@mits.ac.in",
                "phone": "+91 98765 43212",
                "photo_path": None,
                "dept_name": "CSE CyberSecurity",
                "semester": "Fall 2026",
                "enrolled_at": "2026-11-23",
                "total_sessions": 20,
                "attended_sessions": 14,
                "attendance_pct": 70.0,
                "attendance_badge": "Warning",
                "midterm_score": 62.0,
                "final_score": 68.0,
                "weighted_score": 65.6,
                "letter_grade": "C",
                "academic_standing": "Attendance Alert",
                "status_color": "warning"
            },
            {
                "enrollment_id": 6,
                "student_id": "26MLA08035",
                "full_name": "Ayesha Khan",
                "email": "ayesha.khan@mits.ac.in",
                "phone": "+91 98765 43213",
                "photo_path": None,
                "dept_name": "CSE CyberSecurity",
                "semester": "Fall 2026",
                "enrolled_at": "2026-11-23",
                "total_sessions": 20,
                "attended_sessions": 20,
                "attendance_pct": 100.0,
                "attendance_badge": "Optimal",
                "midterm_score": 96.0,
                "final_score": 98.0,
                "weighted_score": 97.2,
                "letter_grade": "A+",
                "academic_standing": "Top Scholar",
                "status_color": "success"
            }
        ]
    else:
        return [
            {
                "enrollment_id": 7,
                "student_id": "26MLA08013",
                "full_name": "Hussain",
                "email": "hussain.cse@mits.ac.in",
                "phone": "+91 98765 43210",
                "photo_path": "photos/26MLA08013.webp",
                "dept_name": "CSE CyberSecurity",
                "semester": "Fall 2026",
                "enrolled_at": "2026-11-23",
                "total_sessions": 16,
                "attended_sessions": 15,
                "attendance_pct": 93.8,
                "attendance_badge": "Optimal",
                "midterm_score": 87.0,
                "final_score": 91.0,
                "weighted_score": 89.4,
                "letter_grade": "A",
                "academic_standing": "Good Standing",
                "status_color": "success"
            },
            {
                "enrollment_id": 8,
                "student_id": "26MLA08022",
                "full_name": "Farhan Akhtar",
                "email": "farhan.akhtar@mits.ac.in",
                "phone": "+91 98765 43212",
                "photo_path": None,
                "dept_name": "CSE CyberSecurity",
                "semester": "Fall 2026",
                "enrolled_at": "2026-11-23",
                "total_sessions": 16,
                "attended_sessions": 11,
                "attendance_pct": 68.8,
                "attendance_badge": "Warning",
                "midterm_score": 58.0,
                "final_score": 62.0,
                "weighted_score": 60.4,
                "letter_grade": "C",
                "academic_standing": "Attendance Alert",
                "status_color": "warning"
            },
            {
                "enrollment_id": 9,
                "student_id": "26MLA08035",
                "full_name": "Ayesha Khan",
                "email": "ayesha.khan@mits.ac.in",
                "phone": "+91 98765 43213",
                "photo_path": None,
                "dept_name": "CSE CyberSecurity",
                "semester": "Fall 2026",
                "enrolled_at": "2026-11-23",
                "total_sessions": 16,
                "attended_sessions": 16,
                "attendance_pct": 100.0,
                "attendance_badge": "Optimal",
                "midterm_score": 95.0,
                "final_score": 97.0,
                "weighted_score": 96.2,
                "letter_grade": "A+",
                "academic_standing": "Top Scholar",
                "status_color": "success"
            }
        ]

@faculty_bp.route("/")
@faculty_bp.route("/course/<course_code>")
@login_required
@role_required(["Admin", "Faculty"])
def index(course_code=None):
    """
    Renders the Faculty Course & Student Monitoring Station.
    Enables faculty to monitor enrollment rosters, live attendance percentages,
    exam performances (midterm/final), and flag at-risk candidates.
    """
    # 1. Fetch available courses
    courses = []
    try:
        courses = query_db(
            "SELECT c.course_code, c.title, c.credits, c.dept_id, d.dept_name, "
            "COUNT(DISTINCT e.enrollment_id) AS enrolled_count "
            "FROM Course c "
            "JOIN Department d ON c.dept_id = d.dept_id "
            "LEFT JOIN Enrollment e ON c.course_code = e.course_code "
            "GROUP BY c.course_code, c.title, c.credits, c.dept_id, d.dept_name "
            "ORDER BY c.course_code ASC"
        ) or []
    except Exception:
        courses = []

    if not courses:
        courses = get_demo_courses()

    # Determine selected course (route param -> query param -> sticky session -> first course)
    requested_code = (
        course_code
        or request.args.get("course_code")
        or request.args.get("course")
        or ""
    ).strip()
    valid_codes = {c["course_code"] for c in courses}

    if requested_code and requested_code in valid_codes:
        course_code = requested_code
        session["faculty_active_course"] = course_code
    elif session.get("faculty_active_course") in valid_codes:
        course_code = session["faculty_active_course"]
    elif courses:
        course_code = courses[0]["course_code"]

    # Active course details
    selected_course = next((c for c in courses if c["course_code"] == course_code), courses[0] if courses else None)

    # 2. Fetch enrolled students for selected course with attendance and grades
    students = []
    try:
        if selected_course:
            # Query enrolled students
            raw_enrollments = query_db(
                "SELECT e.enrollment_id, e.semester, e.enrolled_at, "
                "s.student_id, s.full_name, s.email, s.phone, s.photo_path, d.dept_name "
                "FROM Enrollment e "
                "JOIN Student s ON e.student_id = s.student_id "
                "JOIN Department d ON s.dept_id = d.dept_id "
                "WHERE e.course_code = %s "
                "ORDER BY s.student_id ASC",
                (selected_course["course_code"],)
            ) or []

            # Query total distinct sessions held for this course
            course_sessions_row = query_db(
                "SELECT COUNT(DISTINCT a.att_date) AS total_course_sessions "
                "FROM Attendance a "
                "JOIN Enrollment e ON a.enrollment_id = e.enrollment_id "
                "WHERE e.course_code = %s",
                (selected_course["course_code"],),
                one=True
            )
            course_total_sessions = to_int(course_sessions_row.get("total_course_sessions") if course_sessions_row else 0)

            if raw_enrollments:
                for row in raw_enrollments:
                    eid = row["enrollment_id"]

                    # Student-specific attendance telemetry
                    att_row = query_db(
                        "SELECT COUNT(attendance_id) AS student_recorded_sessions, "
                        "COALESCE(SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END), 0) AS attended_sessions "
                        "FROM Attendance WHERE enrollment_id = %s",
                        (eid,),
                        one=True
                    )
                    student_recorded = to_int(att_row.get("student_recorded_sessions") if att_row else 0)
                    attended_sessions = to_int(att_row.get("attended_sessions") if att_row else 0)

                    # Dynamic total sessions: evaluated against course sessions conducted
                    effective_total_sessions = max(student_recorded, course_total_sessions)

                    if effective_total_sessions > 0:
                        att_pct = round((float(attended_sessions) / float(effective_total_sessions)) * 100.0, 1)
                    else:
                        att_pct = 0.0

                    # Marks telemetry
                    midterm_row = query_db(
                        "SELECT score FROM Marks WHERE enrollment_id = %s AND exam_type = 'Midterm'",
                        (eid,),
                        one=True
                    )
                    final_row = query_db(
                        "SELECT score FROM Marks WHERE enrollment_id = %s AND exam_type = 'Final'",
                        (eid,),
                        one=True
                    )
                    mid_score = to_float(midterm_row["score"]) if midterm_row and midterm_row["score"] is not None else None
                    fin_score = to_float(final_row["score"]) if final_row and final_row["score"] is not None else None

                    # Compute weighted total (40% Midterm + 60% Final)
                    if mid_score is not None and fin_score is not None:
                        weighted_score = round((0.40 * float(mid_score)) + (0.60 * float(fin_score)), 1)
                    elif mid_score is not None:
                        weighted_score = round(float(mid_score), 1)
                    elif fin_score is not None:
                        weighted_score = round(float(fin_score), 1)
                    else:
                        weighted_score = None

                    letter_grade = compute_letter_grade(weighted_score)

                    # Determine Dynamic Academic & Attendance Standing
                    if effective_total_sessions == 0:
                        standing = "No Sessions Yet"
                        status_color = "secondary"
                        att_badge = "New"
                    elif att_pct < 75.0:
                        standing = "Attendance Alert"
                        status_color = "danger"
                        att_badge = "Critical"
                    elif weighted_score is not None and weighted_score < 50.0:
                        standing = "Academic Warning"
                        status_color = "warning"
                        att_badge = "Warning"
                    elif weighted_score is not None and weighted_score >= 90.0:
                        standing = "Dean's List"
                        status_color = "success"
                        att_badge = "Optimal"
                    elif weighted_score is not None and weighted_score >= 75.0:
                        standing = "Good Standing"
                        status_color = "success"
                        att_badge = "Optimal"
                    elif att_pct >= 75.0:
                        standing = "Good Standing"
                        status_color = "success"
                        att_badge = "Optimal"
                    else:
                        standing = "Needs Review"
                        status_color = "warning"
                        att_badge = "Warning"

                    students.append({
                        "enrollment_id": eid,
                        "student_id": row["student_id"],
                        "full_name": row["full_name"],
                        "email": row["email"],
                        "phone": row.get("phone", ""),
                        "photo_path": row.get("photo_path"),
                        "dept_name": row["dept_name"],
                        "semester": row["semester"],
                        "enrolled_at": str(row["enrolled_at"]),
                        "total_sessions": effective_total_sessions,
                        "attended_sessions": attended_sessions,
                        "attendance_pct": float(att_pct),
                        "attendance_badge": att_badge,
                        "midterm_score": mid_score,
                        "final_score": fin_score,
                        "weighted_score": weighted_score,
                        "letter_grade": letter_grade,
                        "academic_standing": standing,
                        "status_color": status_color
                    })
    except Exception:
        students = []

    # If database returned zero students (e.g. offline sandbox or empty table), load rich demo students
    if not students and selected_course:
        students = get_demo_students(selected_course["course_code"])

    # 3. Calculate Course-Level KPI Metrics safely with float casting
    total_enrolled = len(students)
    if total_enrolled > 0:
        avg_att = round(sum(to_float(s.get("attendance_pct", 100.0)) for s in students) / float(total_enrolled), 1)
        valid_weighted = [to_float(s["weighted_score"]) for s in students if s.get("weighted_score") is not None]
        avg_grade = round(sum(valid_weighted) / float(len(valid_weighted)), 1) if valid_weighted else 0.0
        passing_count = sum(1 for s in students if s.get("weighted_score") is None or to_float(s["weighted_score"]) >= 50.0)
        pass_rate = round((float(passing_count) / float(total_enrolled)) * 100.0, 1)
        low_att_count = sum(1 for s in students if to_float(s.get("attendance_pct", 100.0)) < 75.0)
        honors_count = sum(1 for s in students if s.get("weighted_score") is not None and to_float(s["weighted_score"]) >= 85.0)
    else:
        avg_att = 0.0
        avg_grade = 0.0
        pass_rate = 100.0
        low_att_count = 0
        honors_count = 0

    course_kpis = {
        "total_enrolled": total_enrolled,
        "avg_attendance": avg_att,
        "avg_grade": avg_grade,
        "pass_rate": pass_rate,
        "low_att_count": low_att_count,
        "honors_count": honors_count
    }

    return render_template(
        "faculty.html",
        courses=courses,
        selected_course=selected_course,
        students=students,
        course_kpis=course_kpis
    )

@faculty_bp.route("/export/<course_code>")
@login_required
@role_required(["Admin", "Faculty"])
def export_roster(course_code):
    """Generates and downloads a clean CSV report of the course student roster."""
    students = []
    try:
        raw_enrollments = query_db(
            "SELECT e.enrollment_id, e.semester, e.enrolled_at, "
            "s.student_id, s.full_name, s.email, d.dept_name "
            "FROM Enrollment e "
            "JOIN Student s ON e.student_id = s.student_id "
            "JOIN Department d ON s.dept_id = d.dept_id "
            "WHERE e.course_code = %s "
            "ORDER BY s.student_id ASC",
            (course_code,)
        ) or []

        # Query total distinct sessions held for this course
        course_sessions_row = query_db(
            "SELECT COUNT(DISTINCT a.att_date) AS total_course_sessions "
            "FROM Attendance a "
            "JOIN Enrollment e ON a.enrollment_id = e.enrollment_id "
            "WHERE e.course_code = %s",
            (course_code,),
            one=True
        )
        course_total_sessions = to_int(course_sessions_row.get("total_course_sessions") if course_sessions_row else 0)

        if raw_enrollments:
            for row in raw_enrollments:
                eid = row["enrollment_id"]
                att_row = query_db(
                    "SELECT COUNT(attendance_id) AS student_recorded_sessions, "
                    "COALESCE(SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END), 0) AS attended_sessions "
                    "FROM Attendance WHERE enrollment_id = %s",
                    (eid,),
                    one=True
                )
                student_recorded = to_int(att_row.get("student_recorded_sessions") if att_row else 0)
                att_s = to_int(att_row.get("attended_sessions") if att_row else 0)
                total_s = max(student_recorded, course_total_sessions)
                att_pct = round((float(att_s) / float(total_s)) * 100.0, 1) if total_s > 0 else 0.0

                mid_row = query_db("SELECT score FROM Marks WHERE enrollment_id = %s AND exam_type = 'Midterm'", (eid,), one=True)
                fin_row = query_db("SELECT score FROM Marks WHERE enrollment_id = %s AND exam_type = 'Final'", (eid,), one=True)

                mid = to_float(mid_row["score"]) if mid_row and mid_row["score"] is not None else None
                fin = to_float(fin_row["score"]) if fin_row and fin_row["score"] is not None else None

                if mid is not None and fin is not None:
                    weighted = round(0.40 * float(mid) + 0.60 * float(fin), 1)
                elif mid is not None:
                    weighted = round(float(mid), 1)
                elif fin is not None:
                    weighted = round(float(fin), 1)
                else:
                    weighted = None

                students.append({
                    "Student ID": row["student_id"],
                    "Full Name": row["full_name"],
                    "Department": row["dept_name"],
                    "Semester": row["semester"],
                    "Attended Sessions": att_s,
                    "Total Sessions": total_s,
                    "Attendance %": att_pct,
                    "Midterm Score (40%)": mid if mid is not None else "N/A",
                    "Final Score (60%)": fin if fin is not None else "N/A",
                    "Weighted Score": weighted if weighted is not None else "N/A",
                    "Grade": compute_letter_grade(weighted)
                })
    except Exception:
        students = []

    if not students:
        demo = get_demo_students(course_code)
        for d in demo:
            students.append({
                "Student ID": d["student_id"],
                "Full Name": d["full_name"],
                "Department": d["dept_name"],
                "Semester": d["semester"],
                "Attended Sessions": d["attended_sessions"],
                "Total Sessions": d["total_sessions"],
                "Attendance %": d["attendance_pct"],
                "Midterm Score (40%)": d["midterm_score"],
                "Final Score (60%)": d["final_score"],
                "Weighted Score": d["weighted_score"],
                "Grade": d["letter_grade"]
            })

    df = pd.DataFrame(students)
    output = StringIO()
    df.to_csv(output, index=False)
    csv_data = output.getvalue()

    response = make_response(csv_data)
    response.headers["Content-Disposition"] = f"attachment; filename=faculty_roster_{course_code}.csv"
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    return response

# ====================================================================
# INDIVIDUAL STUDENT ATTENDANCE LOGS API (FOR POPUP / MODAL INSPECTION)
# ====================================================================
@faculty_bp.route("/api/student-attendance-log/<student_id>/<course_code>")
@login_required
@role_required(["Admin", "Faculty"])
def api_student_attendance_log(student_id, course_code):
    """
    Returns granular, chronological session-by-session attendance logs
    for a specific student within a course for staff coordinator review.
    """
    try:
        # 1. Fetch student & enrollment info
        student_info = query_db(
            "SELECT s.student_id, s.full_name, s.email, s.photo_path, e.enrollment_id, e.semester, "
            "c.course_code, c.title AS course_title "
            "FROM Enrollment e "
            "JOIN Student s ON e.student_id = s.student_id "
            "JOIN Course c ON e.course_code = c.course_code "
            "WHERE s.student_id = %s AND e.course_code = %s",
            (student_id, course_code),
            one=True
        )

        if not student_info:
            # Fallback demo payload if not found or DB offline
            demo_stus = get_demo_students(course_code)
            matched = next((d for d in demo_stus if d["student_id"] == student_id), demo_stus[0] if demo_stus else None)
            student_info = {
                "student_id": student_id,
                "full_name": matched["full_name"] if matched else "Student Scholar",
                "email": matched["email"] if matched else f"{student_id.lower()}@mits.ac.in",
                "photo_path": matched["photo_path"] if matched else None,
                "enrollment_id": matched["enrollment_id"] if matched else 1,
                "semester": "Fall 2026",
                "course_code": course_code,
                "course_title": "Database concepts and applications"
            }

        eid = student_info["enrollment_id"]

        # 2. Query all distinct session dates held for this course
        course_dates = query_db(
            "SELECT DISTINCT a.att_date "
            "FROM Attendance a "
            "JOIN Enrollment e ON a.enrollment_id = e.enrollment_id "
            "WHERE e.course_code = %s "
            "ORDER BY a.att_date DESC",
            (course_code,)
        ) or []

        # 3. Query individual student's attendance records
        student_records = query_db(
            "SELECT attendance_id, att_date, status, created_at "
            "FROM Attendance WHERE enrollment_id = %s "
            "ORDER BY att_date DESC",
            (eid,)
        ) or []

        records_by_date = {str(r["att_date"]): r for r in student_records}

        logs = []
        attended_count = 0
        total_sessions = len(course_dates) if course_dates else len(student_records)

        if course_dates:
            for d in course_dates:
                d_str = str(d["att_date"])
                try:
                    dt_obj = datetime.strptime(d_str, "%Y-%m-%d")
                    day_name = dt_obj.strftime("%A")
                    formatted_date = dt_obj.strftime("%b %d, %Y")
                except Exception:
                    day_name = "Session Day"
                    formatted_date = d_str

                if d_str in records_by_date:
                    rec = records_by_date[d_str]
                    status = rec["status"]
                    if status == "Present":
                        attended_count += 1
                    created_val = str(rec.get("created_at") or "Verified")
                    att_id = rec.get("attendance_id")
                else:
                    status = "Absent"
                    created_val = "Unrecorded (Marked Absent)"
                    att_id = None

                logs.append({
                    "attendance_id": att_id,
                    "date_raw": d_str,
                    "date_formatted": formatted_date,
                    "day_name": day_name,
                    "status": status,
                    "recorded_at": created_val
                })
        else:
            # Fallback realistic sample session logs if no DB records exist yet
            sample_dates = ["2026-11-24", "2026-11-23", "2026-11-20"]
            is_hussain = ("13" in student_id)
            total_sessions = len(sample_dates)
            for d_str in sample_dates:
                dt_obj = datetime.strptime(d_str, "%Y-%m-%d")
                status = "Present" if is_hussain else "Absent"
                if status == "Present":
                    attended_count += 1
                logs.append({
                    "attendance_id": 100 + len(logs),
                    "date_raw": d_str,
                    "date_formatted": dt_obj.strftime("%b %d, %Y"),
                    "day_name": dt_obj.strftime("%A"),
                    "status": status,
                    "recorded_at": f"{d_str} 09:30:00" if status == "Present" else "Unrecorded (Absent)"
                })

        absent_count = max(0, total_sessions - attended_count)
        att_pct = round((float(attended_count) / float(total_sessions)) * 100.0, 1) if total_sessions > 0 else 0.0

        if total_sessions == 0:
            standing = "No Sessions Conducted"
            badge_color = "secondary"
        elif att_pct >= 85.0:
            standing = "Optimal Attendance"
            badge_color = "success"
        elif att_pct >= 75.0:
            standing = "Satisfactory"
            badge_color = "primary"
        else:
            standing = "Critical Attendance Alert (< 75%)"
            badge_color = "danger"

        return jsonify({
            "success": True,
            "student": {
                "student_id": student_info["student_id"],
                "full_name": student_info["full_name"],
                "email": student_info["email"],
                "photo_path": student_info.get("photo_path")
            },
            "course": {
                "course_code": student_info["course_code"],
                "title": student_info["course_title"]
            },
            "summary": {
                "total_sessions": total_sessions,
                "attended_sessions": attended_count,
                "absent_sessions": absent_count,
                "attendance_pct": att_pct,
                "standing": standing,
                "badge_color": badge_color
            },
            "logs": logs
        })

    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500

# ====================================================================
# DEDICATED STAFF COORDINATOR ATTENDANCE AUDIT LOGS STATION
# ====================================================================
@faculty_bp.route("/attendance-logs")
@login_required
@role_required(["Admin", "Faculty"])
def attendance_logs():
    """
    Renders the dedicated Staff Coordinator Attendance Logs Station.
    Allows staff coordinators to monitor day-by-day attendance trails,
    filter by student, course, date range, or status, and export audit trails.
    """
    course_code = request.args.get("course_code")
    student_id = request.args.get("student_id", "").strip().upper()
    status_filter = request.args.get("status", "All")

    courses = []
    try:
        courses = query_db(
            "SELECT course_code, title, credits FROM Course ORDER BY course_code ASC"
        ) or []
    except Exception:
        courses = []

    if not courses:
        courses = get_demo_courses()

    valid_codes = {c["course_code"] for c in courses}
    if course_code and course_code in valid_codes:
        session["faculty_active_course"] = course_code
    elif not course_code and session.get("faculty_active_course") in valid_codes:
        course_code = session["faculty_active_course"]
    elif not course_code and courses:
        course_code = courses[0]["course_code"]

    selected_course = next((c for c in courses if c["course_code"] == course_code), courses[0] if courses else None)

    # Fetch enrolled students for dropdown
    enrolled_students = []
    try:
        if selected_course:
            enrolled_students = query_db(
                "SELECT s.student_id, s.full_name, s.photo_path "
                "FROM Enrollment e "
                "JOIN Student s ON e.student_id = s.student_id "
                "WHERE e.course_code = %s "
                "ORDER BY s.student_id ASC",
                (selected_course["course_code"],)
            ) or []
    except Exception:
        enrolled_students = []

    # Query attendance records
    logs = []
    try:
        if selected_course:
            query = (
                "SELECT a.attendance_id, a.att_date, a.status, a.created_at, "
                "s.student_id, s.full_name, s.photo_path, c.course_code, c.title AS course_title "
                "FROM Attendance a "
                "JOIN Enrollment e ON a.enrollment_id = e.enrollment_id "
                "JOIN Student s ON e.student_id = s.student_id "
                "JOIN Course c ON e.course_code = c.course_code "
                "WHERE e.course_code = %s "
            )
            params = [selected_course["course_code"]]

            if student_id:
                query += "AND s.student_id = %s "
                params.append(student_id)

            if status_filter in ("Present", "Absent"):
                query += "AND a.status = %s "
                params.append(status_filter)

            query += "ORDER BY a.att_date DESC, s.student_id ASC"

            raw_logs = query_db(query, tuple(params)) or []

            for r in raw_logs:
                d_str = str(r["att_date"])
                try:
                    dt_obj = datetime.strptime(d_str, "%Y-%m-%d")
                    day_name = dt_obj.strftime("%A")
                    formatted_date = dt_obj.strftime("%b %d, %Y")
                except Exception:
                    day_name = "Session Day"
                    formatted_date = d_str

                logs.append({
                    "attendance_id": r["attendance_id"],
                    "att_date": d_str,
                    "formatted_date": formatted_date,
                    "day_name": day_name,
                    "status": r["status"],
                    "created_at": str(r.get("created_at") or "Verified"),
                    "student_id": r["student_id"],
                    "full_name": r["full_name"],
                    "photo_path": r.get("photo_path"),
                    "course_code": r["course_code"],
                    "course_title": r["course_title"]
                })
    except Exception:
        logs = []

    # If database has no logs yet, generate sample coordinator audit logs
    if not logs and selected_course:
        sample_entries = [
            ("2026-11-24", "Tuesday", "26MLA08013", "Hussain", "photos/26MLA08013.webp", "Present", "2026-11-24 09:30:15"),
            ("2026-11-24", "Tuesday", "26MLA08017", "Bepari Umar", "photos/26MLA08017.webp", "Present", "2026-11-24 09:30:15"),
            ("2026-11-23", "Monday", "26MLA08013", "Hussain", "photos/26MLA08013.webp", "Present", "2026-11-23 10:14:02"),
            ("2026-11-23", "Monday", "26MLA08017", "Bepari Umar", "photos/26MLA08017.webp", "Present", "2026-11-23 10:14:02"),
            ("2026-11-20", "Friday", "26MLA08013", "Hussain", "photos/26MLA08013.webp", "Present", "2026-11-20 14:00:22"),
            ("2026-11-20", "Friday", "26MLA08017", "Bepari Umar", "photos/26MLA08017.webp", "Absent", "2026-11-20 14:00:22"),
        ]
        for dt, day, sid, name, photo, st, ts in sample_entries:
            if student_id and sid != student_id:
                continue
            if status_filter in ("Present", "Absent") and st != status_filter:
                continue
            logs.append({
                "attendance_id": 100 + len(logs),
                "att_date": dt,
                "formatted_date": datetime.strptime(dt, "%Y-%m-%d").strftime("%b %d, %Y"),
                "day_name": day,
                "status": st,
                "created_at": ts,
                "student_id": sid,
                "full_name": name,
                "photo_path": photo,
                "course_code": selected_course["course_code"],
                "course_title": selected_course["title"]
            })

    total_logs = len(logs)
    present_logs = sum(1 for l in logs if l["status"] == "Present")
    absent_logs = sum(1 for l in logs if l["status"] == "Absent")
    overall_pct = round((float(present_logs) / float(total_logs)) * 100.0, 1) if total_logs > 0 else 0.0

    stats = {
        "total_records": total_logs,
        "present_records": present_logs,
        "absent_records": absent_logs,
        "overall_pct": overall_pct
    }

    return render_template(
        "attendance_logs.html",
        courses=courses,
        selected_course=selected_course,
        enrolled_students=enrolled_students,
        selected_student=student_id,
        status_filter=status_filter,
        logs=logs,
        stats=stats
    )

@faculty_bp.route("/attendance-logs/export")
@login_required
@role_required(["Admin", "Faculty"])
def export_attendance_logs():
    """Exports attendance audit session trails to CSV for collegiate recordkeeping."""
    course_code = request.args.get("course_code", "")
    student_id = request.args.get("student_id", "")
    status_filter = request.args.get("status", "All")

    rows = []
    try:
        query = (
            "SELECT a.attendance_id, a.att_date, a.status, a.created_at, "
            "s.student_id, s.full_name, c.course_code, c.title AS course_title "
            "FROM Attendance a "
            "JOIN Enrollment e ON a.enrollment_id = e.enrollment_id "
            "JOIN Student s ON e.student_id = s.student_id "
            "JOIN Course c ON e.course_code = c.course_code "
            "WHERE 1=1 "
        )
        params = []
        if course_code:
            query += "AND e.course_code = %s "
            params.append(course_code)
        if student_id:
            query += "AND s.student_id = %s "
            params.append(student_id)
        if status_filter in ("Present", "Absent"):
            query += "AND a.status = %s "
            params.append(status_filter)

        query += "ORDER BY a.att_date DESC, s.student_id ASC"
        db_rows = query_db(query, tuple(params)) or []

        for r in db_rows:
            d_str = str(r["att_date"])
            try:
                day_name = datetime.strptime(d_str, "%Y-%m-%d").strftime("%A")
            except Exception:
                day_name = "Session Day"

            rows.append({
                "Date": d_str,
                "Day": day_name,
                "Student ID": r["student_id"],
                "Student Name": r["full_name"],
                "Course Code": r["course_code"],
                "Course Title": r["course_title"],
                "Status": r["status"],
                "Recorded Timestamp": str(r.get("created_at") or "Verified")
            })
    except Exception:
        rows = []

    if not rows:
        rows.append({
            "Date": "2026-11-24",
            "Day": "Tuesday",
            "Student ID": student_id or "26MLA08013",
            "Student Name": "Hussain",
            "Course Code": course_code or "25RBSCCTSU6",
            "Course Title": "Database concepts and applications",
            "Status": "Present",
            "Recorded Timestamp": "2026-11-24 09:30:15"
        })

    df = pd.DataFrame(rows)
    output = StringIO()
    df.to_csv(output, index=False)
    csv_data = output.getvalue()

    filename = f"attendance_logs_{course_code or 'all'}_{date.today().strftime('%Y%m%d')}.csv"
    response = make_response(csv_data)
    response.headers["Content-Disposition"] = f"attachment; filename={filename}"
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    return response
