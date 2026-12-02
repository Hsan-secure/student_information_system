"""
Departments Blueprint for EPICS SIS.
Provides full CRUD management for academic departments, department head tracking,
and aggregate performance analytics powered by the `department_summary` stored procedure.
"""

from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from db import query_db, call_proc
from routes.auth import login_required, role_required
from mysql.connector import Error

departments_bp = Blueprint("departments", __name__, url_prefix="/departments")

@departments_bp.route("/")
@login_required
def index():
    """Lists all academic departments with summary statistics."""
    try:
        # Retrieve all departments joined with aggregate counts
        departments = query_db(
            "SELECT d.dept_id, d.dept_name, d.dept_head, "
            "COUNT(DISTINCT s.student_id) AS student_count, "
            "COUNT(DISTINCT c.course_code) AS course_count "
            "FROM Department d "
            "LEFT JOIN Student s ON d.dept_id = s.dept_id "
            "LEFT JOIN Course c ON d.dept_id = c.dept_id "
            "GROUP BY d.dept_id, d.dept_name, d.dept_head "
            "ORDER BY d.dept_name ASC"
        ) or []
    except Exception as e:
        flash(f"Error fetching departments: {e}", "danger")
        departments = []

    return render_template("departments.html", departments=departments)

@departments_bp.route("/add", methods=["POST"])
@login_required
@role_required(["Admin"])
def add():
    """Creates a new academic department."""
    dept_name = request.form.get("dept_name", "").strip()
    dept_head = request.form.get("dept_head", "").strip()

    if not dept_name:
        flash("Department name is required.", "danger")
        return redirect(url_for("departments.index"))

    try:
        query_db(
            "INSERT INTO Department (dept_name, dept_head) VALUES (%s, %s)",
            (dept_name, dept_head or None),
            commit=True
        )
        flash(f"Department '{dept_name}' successfully created.", "success")
    except Error as e:
        if e.errno == 1062:
            flash(f"Department '{dept_name}' already exists.", "warning")
        else:
            flash(f"Failed to create department: {e.msg}", "danger")

    return redirect(url_for("departments.index"))

@departments_bp.route("/edit/<int:dept_id>", methods=["POST"])
@login_required
@role_required(["Admin"])
def edit(dept_id):
    """Updates an existing academic department."""
    dept_name = request.form.get("dept_name", "").strip()
    dept_head = request.form.get("dept_head", "").strip()

    if not dept_name:
        flash("Department name is required.", "danger")
        return redirect(url_for("departments.index"))

    try:
        query_db(
            "UPDATE Department SET dept_name = %s, dept_head = %s WHERE dept_id = %s",
            (dept_name, dept_head or None, dept_id),
            commit=True
        )
        flash("Department details updated successfully.", "success")
    except Error as e:
        flash(f"Failed to update department: {e.msg}", "danger")

    return redirect(url_for("departments.index"))

@departments_bp.route("/delete/<int:dept_id>", methods=["POST"])
@login_required
@role_required(["Admin"])
def delete(dept_id):
    """Safely removes a department if no courses or students are bound to it."""
    try:
        query_db("DELETE FROM Department WHERE dept_id = %s", (dept_id,), commit=True)
        flash("Department removed successfully.", "success")
    except Error as e:
        if e.errno == 1451:  # Foreign key constraint failure
            flash("Cannot delete department: Active students or courses are linked to this department.", "warning")
        else:
            flash(f"Error deleting department: {e.msg}", "danger")

    return redirect(url_for("departments.index"))

@departments_bp.route("/api/summary/<int:dept_id>")
@login_required
def api_summary(dept_id):
    """Invokes stored procedure `department_summary` to return deep metrics."""
    try:
        summary_rows = call_proc("department_summary", [dept_id])
        if summary_rows:
            return jsonify({"success": True, "data": summary_rows[0]})
        return jsonify({"success": False, "message": "No data found for this department."}), 404
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500
