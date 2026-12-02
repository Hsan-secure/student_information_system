"""
Dashboard Blueprint for EPICS SIS.
Renders the Asymmetric Bento Grid, KPI metrics, Chart.js telemetry,
live audit activity feed, and instant global search API.
"""

from flask import Blueprint, render_template, jsonify, request
from db import query_db
from routes.auth import login_required

dashboard_bp = Blueprint("dashboard", __name__)

def _build_charts_payload():
    """Collects Chart.js telemetry payload."""
    dept_data = query_db(
        "SELECT d.dept_name, COUNT(s.student_id) AS count "
        "FROM Department d "
        "LEFT JOIN Student s ON d.dept_id = s.dept_id "
        "GROUP BY d.dept_id, d.dept_name ORDER BY count DESC"
    ) or []

    course_marks = query_db(
        "SELECT c.course_code, c.title, ROUND(AVG(m.score), 1) AS avg_score "
        "FROM Course c "
        "JOIN Enrollment e ON c.course_code = e.course_code "
        "JOIN Marks m ON e.enrollment_id = m.enrollment_id "
        "GROUP BY c.course_code, c.title "
        "ORDER BY avg_score DESC LIMIT 8"
    ) or []

    attendance_trend = query_db(
        "SELECT DATE_FORMAT(att_date, '%Y-%m-%d') AS session_date, "
        "ROUND((SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) / COUNT(*)) * 100, 1) AS rate "
        "FROM Attendance "
        "GROUP BY att_date ORDER BY att_date ASC LIMIT 12"
    ) or []

    return {
        "dept_distribution": {
            "labels": [d["dept_name"] for d in dept_data],
            "data": [d["count"] for d in dept_data]
        },
        "course_performance": {
            "labels": [c["course_code"] for c in course_marks],
            "tooltips": [c["title"] for c in course_marks],
            "data": [float(c["avg_score"]) for c in course_marks]
        },
        "attendance_trend": {
            "labels": [a["session_date"] for a in attendance_trend],
            "data": [float(a["rate"]) for a in attendance_trend]
        }
    }


@dashboard_bp.route("/")
@login_required
def index():
    """Renders the central Bento Grid SaaS Dashboard."""
    try:
        # 1. All 4 KPI Aggregates in a single query
        kpi_row = query_db(
            "SELECT "
            "(SELECT COUNT(*) FROM Student) AS total_students, "
            "(SELECT COUNT(*) FROM Course) AS total_courses, "
            "(SELECT COUNT(*) FROM Department) AS total_depts, "
            "COALESCE((SELECT ROUND((SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) / "
            "NULLIF(COUNT(*), 0)) * 100, 1) FROM Attendance), 0.0) AS avg_attendance",
            one=True
        ) or {}

        kpis = {
            "total_students": kpi_row.get("total_students", 0),
            "total_courses": kpi_row.get("total_courses", 0),
            "total_depts": kpi_row.get("total_depts", 0),
            "avg_attendance": kpi_row.get("avg_attendance", 0.0)
        }

        # 2. Live Audit Feed (Last 8 operations)
        audit_logs = query_db(
            "SELECT log_id, action, table_name, record_id, details, performed_at "
            "FROM Audit_Log ORDER BY performed_at DESC LIMIT 8"
        ) or []

        # 3. Quick Department Metrics preview
        dept_summary = query_db(
            "SELECT d.dept_name, COUNT(s.student_id) AS student_count "
            "FROM Department d "
            "LEFT JOIN Student s ON d.dept_id = s.dept_id "
            "GROUP BY d.dept_id, d.dept_name ORDER BY student_count DESC LIMIT 5"
        ) or []

        initial_charts = _build_charts_payload()

    except Exception:
        kpis = {"total_students": 0, "total_courses": 0, "total_depts": 0, "avg_attendance": 0.0}
        audit_logs = []
        dept_summary = []
        initial_charts = {
            "dept_distribution": {"labels": [], "data": []},
            "course_performance": {"labels": [], "tooltips": [], "data": []},
            "attendance_trend": {"labels": [], "data": []}
        }

    return render_template(
        "dashboard.html",
        kpis=kpis,
        audit_logs=audit_logs,
        dept_summary=dept_summary,
        initial_charts=initial_charts
    )

@dashboard_bp.route("/api/dashboard-charts")
@login_required
def dashboard_charts_api():
    """Returns serialized telemetry data for dynamic Chart.js rendering."""
    try:
        return jsonify(_build_charts_payload())
    except Exception as e:
        return jsonify({
            "status": "fallback",
            "message": str(e),
            "dept_distribution": {"labels": [], "data": []},
            "course_performance": {"labels": [], "data": []},
            "attendance_trend": {"labels": [], "data": []}
        }), 200

@dashboard_bp.route("/api/global-search")
@login_required
def global_search_api():
    """Provides rapid fuzzy search across Students, Courses, and Departments."""
    query = request.args.get("q", "").strip()
    if not query or len(query) < 2:
        return jsonify({"results": []})

    param = f"%{query}%"
    results = []

    try:
        # Search Students
        students = query_db(
            "SELECT student_id, full_name, email FROM Student "
            "WHERE student_id LIKE %s OR full_name LIKE %s OR email LIKE %s LIMIT 5",
            (param, param, param)
        ) or []
        for s in students:
            results.append({
                "category": "Student",
                "title": s["full_name"],
                "subtitle": f"ID: {s['student_id']} • {s['email']}",
                "url": f"/students/profile/{s['student_id']}"
            })

        # Search Courses
        courses = query_db(
            "SELECT course_code, title, credits FROM Course "
            "WHERE course_code LIKE %s OR title LIKE %s LIMIT 5",
            (param, param)
        ) or []
        for c in courses:
            results.append({
                "category": "Course",
                "title": f"{c['course_code']} - {c['title']}",
                "subtitle": f"{c['credits']} Academic Credits",
                "url": "/courses"
            })

        # Search Departments
        departments = query_db(
            "SELECT dept_id, dept_name, dept_head FROM Department "
            "WHERE dept_name LIKE %s OR dept_head LIKE %s LIMIT 3",
            (param, param)
        ) or []
        for d in departments:
            results.append({
                "category": "Department",
                "title": d["dept_name"],
                "subtitle": f"Head: {d['dept_head'] or 'N/A'}",
                "url": "/departments"
            })

    except Exception:
        pass

    return jsonify({"results": results})
