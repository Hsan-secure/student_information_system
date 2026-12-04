"""
Courses Blueprint for EPICS SIS.
Manages academic curriculum, course credits, department associations,
and dynamic curriculum filtering.
"""

from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from db import query_db, query_parallel
from routes.auth import login_required, role_required
from mysql.connector import Error

courses_bp = Blueprint("courses", __name__, url_prefix="/courses")

@courses_bp.route("/")
@login_required
def index():
    """Renders the course catalog with department filter tabs and faculty assignment."""
    try:
        courses, departments, faculties = query_parallel([
            (
                "SELECT c.course_code, c.title, c.credits, c.dept_id, c.faculty_user_id, "
                "d.dept_name, u.username AS faculty_name, COUNT(e.enrollment_id) AS enrolled_count "
                "FROM Course c "
                "JOIN Department d ON c.dept_id = d.dept_id "
                "LEFT JOIN Users u ON c.faculty_user_id = u.user_id "
                "LEFT JOIN Enrollment e ON c.course_code = e.course_code "
                "GROUP BY c.course_code, c.title, c.credits, c.dept_id, c.faculty_user_id, d.dept_name, u.username "
                "ORDER BY c.course_code ASC",
                None,
                False,
            ),
            ("SELECT dept_id, dept_name FROM Department ORDER BY dept_name ASC", None, False),
            ("SELECT user_id, username FROM Users WHERE role = 'Faculty' ORDER BY username ASC", None, False),
        ])
        courses = courses or []
        departments = departments or []
        faculties = faculties or []
    except Exception as e:
        flash(f"Error loading curriculum: {e}", "danger")
        courses = []
        departments = []
        faculties = []

    return render_template(
        "courses.html",
        courses=courses,
        departments=departments,
        faculties=faculties
    )

@courses_bp.route("/add", methods=["POST"])
@login_required
@role_required(["Admin"])
def add():
    """Adds a new course to the university catalog."""
    course_code = request.form.get("course_code", "").strip().upper()
    title = request.form.get("title", "").strip()
    credits = request.form.get("credits", "").strip()
    dept_id = request.form.get("dept_id", "").strip()
    faculty_user_id = request.form.get("faculty_user_id", "").strip()

    if not course_code or not title or not credits or not dept_id:
        flash("All course fields are required.", "danger")
        return redirect(url_for("courses.index"))

    try:
        credits_int = int(credits)
        if credits_int <= 0:
            flash("Credits must be a positive integer.", "warning")
            return redirect(url_for("courses.index"))

        fac_id_val = int(faculty_user_id) if faculty_user_id.isdigit() else None
        query_db(
            "INSERT INTO Course (course_code, title, credits, dept_id, faculty_user_id) VALUES (%s, %s, %s, %s, %s)",
            (course_code, title, credits_int, int(dept_id), fac_id_val),
            commit=True
        )
        flash(f"Course '{course_code} - {title}' registered successfully.", "success")
    except ValueError:
        flash("Invalid numerical value for credits or department ID.", "danger")
    except Error as e:
        if e.errno == 1062:
            flash(f"Course code '{course_code}' already exists.", "warning")
        else:
            flash(f"Database error: {e.msg}", "danger")

    return redirect(url_for("courses.index"))

@courses_bp.route("/edit/<course_code>", methods=["POST"])
@login_required
@role_required(["Admin"])
def edit(course_code):
    """Updates course title, credits, department, or assigned faculty."""
    title = request.form.get("title", "").strip()
    credits = request.form.get("credits", "").strip()
    dept_id = request.form.get("dept_id", "").strip()
    faculty_user_id = request.form.get("faculty_user_id", "").strip()

    if not title or not credits or not dept_id:
        flash("Title, credits, and department are mandatory.", "danger")
        return redirect(url_for("courses.index"))

    try:
        fac_id_val = int(faculty_user_id) if faculty_user_id.isdigit() else None
        query_db(
            "UPDATE Course SET title = %s, credits = %s, dept_id = %s, faculty_user_id = %s WHERE course_code = %s",
            (title, int(credits), int(dept_id), fac_id_val, course_code),
            commit=True
        )
        flash(f"Course '{course_code}' updated successfully.", "success")
    except Error as e:
        flash(f"Update failed: {e.msg}", "danger")

    return redirect(url_for("courses.index"))

@courses_bp.route("/delete/<course_code>", methods=["POST"])
@login_required
@role_required(["Admin"])
def delete(course_code):
    """Deletes course if no students have enrolled."""
    try:
        query_db("DELETE FROM Course WHERE course_code = %s", (course_code,), commit=True)
        flash(f"Course '{course_code}' removed from catalog.", "success")
    except Error as e:
        if e.errno == 1451:
            flash(f"Cannot delete course '{course_code}': Students are actively enrolled.", "warning")
        else:
            flash(f"Deletion error: {e.msg}", "danger")

    return redirect(url_for("courses.index"))

@courses_bp.route("/api/by-department/<int:dept_id>")
@login_required
def api_by_dept(dept_id):
    """Returns courses associated with a given department."""
    try:
        courses = query_db(
            "SELECT course_code, title, credits FROM Course WHERE dept_id = %s ORDER BY course_code ASC",
            (dept_id,)
        ) or []
        return jsonify({"courses": courses})
    except Exception as e:
        return jsonify({"error": str(e)}), 500
