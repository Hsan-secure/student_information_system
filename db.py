"""
Database access module with connection pooling and stored procedure helpers.
Handles MySQL connections, parameterization, transaction rollbacks, and pooling.
"""

import os
import time
import logging
import threading
from urllib.parse import urlparse, unquote
from contextlib import contextmanager
from dotenv import load_dotenv
import mysql.connector
from mysql.connector import pooling, Error

# Load environment variables
load_dotenv()


def _resolve_db_config():
    """Resolves MySQL configuration from MYSQL_URL/DATABASE_URL or individual DB_* env vars."""
    db_url = os.getenv("MYSQL_URL") or os.getenv("DATABASE_URL")
    host = os.getenv("DB_HOST", "localhost")
    port = int(os.getenv("DB_PORT", 3306))
    user = os.getenv("DB_USER", "root")
    password = os.getenv("DB_PASSWORD", "")
    database = os.getenv("DB_NAME", "sis_db")
    use_ssl = os.getenv("DB_SSL", "").strip().lower() in ("1", "true", "yes", "required")

    if db_url and db_url.startswith("mysql"):
        parsed = urlparse(db_url)
        if parsed.hostname:
            host = parsed.hostname
        if parsed.port:
            port = int(parsed.port)
        if parsed.username:
            user = unquote(parsed.username)
        if parsed.password:
            password = unquote(parsed.password)
        if parsed.path and len(parsed.path) > 1:
            database = parsed.path.lstrip("/")
        if parsed.query and "ssl" in parsed.query.lower():
            use_ssl = True

    cfg = {
        "pool_name": "sis_pool",
        "pool_size": int(os.getenv("DB_POOL_SIZE", 3)),
        "pool_reset_session": False,
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "database": database,
        "charset": "utf8mb4",
        "collation": "utf8mb4_unicode_ci",
        "autocommit": False,
        "connection_timeout": 10,
    }
    if use_ssl:
        cfg["ssl_disabled"] = False
        ssl_ca = os.getenv("DB_SSL_CA")
        if ssl_ca and os.path.exists(ssl_ca):
            cfg["ssl_ca"] = ssl_ca
            cfg["ssl_verify_cert"] = True
    return cfg


logger = logging.getLogger(__name__)

# Connection pool singleton & write-invalidated read cache
_pool = None
_collation_checked = False
_pool_lock = threading.Lock()
_cache_lock = threading.Lock()
_query_cache = {}
_CACHE_TTL_SECONDS = 60.0
_CACHE_MAX_ITEMS = 256


def invalidate_db_cache():
    """Clears all cached read results immediately after any database mutation."""
    with _cache_lock:
        _query_cache.clear()


def _repair_cloud_collation(pool):
    """Ensures database & stored procedures match utf8mb4_unicode_ci on Cloud MySQL (e.g. Aiven MySQL 8)."""
    global _collation_checked
    if _collation_checked:
        return
    _collation_checked = True
    conn = None
    cur = None
    try:
        conn = pool.get_connection()
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT @@collation_database AS db_col")
        row = cur.fetchone()
        db_col = (row or {}).get("db_col", "")
        if db_col != "utf8mb4_unicode_ci":
            logger.info(f"Aligning Cloud MySQL collation ({db_col} -> utf8mb4_unicode_ci)...")
            cur.execute("ALTER DATABASE CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
            cur.execute("DROP PROCEDURE IF EXISTS enroll_student")
            cur.execute(
                "CREATE PROCEDURE enroll_student ("
                "IN p_student_id VARCHAR(30) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci, "
                "IN p_course_code VARCHAR(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci, "
                "IN p_semester VARCHAR(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                ") BEGIN "
                "DECLARE v_student_exists INT DEFAULT 0; "
                "DECLARE v_course_exists INT DEFAULT 0; "
                "SELECT COUNT(*) INTO v_student_exists FROM Student WHERE student_id = p_student_id; "
                "IF v_student_exists = 0 THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Student ID does not exist in records.'; END IF; "
                "SELECT COUNT(*) INTO v_course_exists FROM Course WHERE course_code = p_course_code; "
                "IF v_course_exists = 0 THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Course Code does not exist in catalog.'; END IF; "
                "INSERT INTO Enrollment (student_id, course_code, semester) VALUES (p_student_id, p_course_code, p_semester); "
                "INSERT INTO Audit_Log (action, table_name, record_id, details) "
                "VALUES ('ENROLL', 'Enrollment', LAST_INSERT_ID(), CONCAT('Enrolled student ', p_student_id, ' in course ', p_course_code, ' (', p_semester, ')')); "
                "END"
            )
            cur.execute("DROP PROCEDURE IF EXISTS attendance_percentage")
            cur.execute(
                "CREATE PROCEDURE attendance_percentage ("
                "IN p_student_id VARCHAR(30) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci, "
                "IN p_course_code VARCHAR(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                ") BEGIN "
                "SELECT s.student_id, s.full_name, c.course_code, c.title AS course_title, e.semester, "
                "COUNT(a.attendance_id) AS total_classes, "
                "COALESCE(SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END), 0) AS attended_classes, "
                "CASE WHEN COUNT(a.attendance_id) = 0 THEN 0.00 "
                "ELSE ROUND((COALESCE(SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END), 0) / COUNT(a.attendance_id)) * 100, 2) END AS attendance_pct "
                "FROM Enrollment e "
                "JOIN Student s ON e.student_id = s.student_id "
                "JOIN Course c ON e.course_code = c.course_code "
                "LEFT JOIN Attendance a ON e.enrollment_id = a.enrollment_id "
                "WHERE e.student_id = p_student_id AND (p_course_code IS NULL OR p_course_code = '' OR e.course_code = p_course_code) "
                "GROUP BY s.student_id, s.full_name, c.course_code, c.title, e.semester, e.enrollment_id; "
                "END"
            )
            cur.execute("DROP PROCEDURE IF EXISTS student_marksheet")
            cur.execute(
                "CREATE PROCEDURE student_marksheet ("
                "IN p_student_id VARCHAR(30) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                ") BEGIN "
                "SELECT e.enrollment_id, c.course_code, c.title AS course_title, c.credits, e.semester, "
                "MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) AS midterm_score, "
                "MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) AS final_score, "
                "CASE "
                "WHEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) IS NOT NULL "
                "AND MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) IS NOT NULL "
                "THEN ROUND((MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) * 0.40) + "
                "(MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) * 0.60), 2) "
                "WHEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) IS NOT NULL "
                "THEN ROUND(MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END), 2) "
                "WHEN MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) IS NOT NULL "
                "THEN ROUND(MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END), 2) "
                "ELSE NULL END AS weighted_total, "
                "CASE "
                "WHEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) IS NULL "
                "AND MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) IS NULL THEN 'N/A' "
                "WHEN COALESCE( "
                "CASE "
                "WHEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) IS NOT NULL "
                "AND MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) IS NOT NULL "
                "THEN (MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) * 0.40) + "
                "(MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) * 0.60) "
                "WHEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) IS NOT NULL "
                "THEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) "
                "ELSE MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) END, 0) >= 90 THEN 'A+' "
                "WHEN COALESCE( "
                "CASE "
                "WHEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) IS NOT NULL "
                "AND MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) IS NOT NULL "
                "THEN (MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) * 0.40) + "
                "(MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) * 0.60) "
                "WHEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) IS NOT NULL "
                "THEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) "
                "ELSE MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) END, 0) >= 80 THEN 'A' "
                "WHEN COALESCE( "
                "CASE "
                "WHEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) IS NOT NULL "
                "AND MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) IS NOT NULL "
                "THEN (MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) * 0.40) + "
                "(MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) * 0.60) "
                "WHEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) IS NOT NULL "
                "THEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) "
                "ELSE MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) END, 0) >= 70 THEN 'B' "
                "WHEN COALESCE( "
                "CASE "
                "WHEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) IS NOT NULL "
                "AND MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) IS NOT NULL "
                "THEN (MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) * 0.40) + "
                "(MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) * 0.60) "
                "WHEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) IS NOT NULL "
                "THEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) "
                "ELSE MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) END, 0) >= 60 THEN 'C' "
                "WHEN COALESCE( "
                "CASE "
                "WHEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) IS NOT NULL "
                "AND MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) IS NOT NULL "
                "THEN (MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) * 0.40) + "
                "(MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) * 0.60) "
                "WHEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) IS NOT NULL "
                "THEN MAX(CASE WHEN m.exam_type = 'Midterm' THEN m.score ELSE NULL END) "
                "ELSE MAX(CASE WHEN m.exam_type = 'Final' THEN m.score ELSE NULL END) END, 0) >= 50 THEN 'D' "
                "ELSE 'F' END AS letter_grade "
                "FROM Enrollment e JOIN Course c ON e.course_code = c.course_code "
                "LEFT JOIN Marks m ON e.enrollment_id = m.enrollment_id "
                "WHERE e.student_id = p_student_id "
                "GROUP BY e.enrollment_id, c.course_code, c.title, c.credits, e.semester "
                "ORDER BY c.course_code; "
                "END"
            )
            conn.commit()
            logger.info("Cloud MySQL collation & stored procedures aligned successfully.")
    except Error as err:
        logger.warning(f"Collation auto-check skipped/notice: {err}")
        if conn:
            try:
                conn.rollback()
            except Error:
                pass
    finally:
        if cur:
            try:
                cur.close()
            except Error:
                pass
        if conn and conn.is_connected():
            conn.close()


def get_pool():
    """Initializes or returns the MySQL connection pool (thread-safe)."""
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                try:
                    _pool = pooling.MySQLConnectionPool(**_resolve_db_config())
                    logger.info("Database connection pool initialized successfully.")
                    _repair_cloud_collation(_pool)
                except Error as err:
                    logger.error(f"Failed to initialize connection pool: {err}")
                    raise
    return _pool

@contextmanager
def get_db_connection():
    """Context manager for acquiring and releasing pool connections safely."""
    conn = None
    try:
        pool = get_pool()
        conn = pool.get_connection()
        if not conn.is_connected():
            conn.reconnect(attempts=2, delay=1)
        yield conn
    except Error as err:
        if conn:
            try:
                conn.rollback()
            except Error:
                pass
        logger.error(f"Database connection error: {err}")
        raise
    finally:
        if conn and conn.is_connected():
            conn.close()

def _clone_cache_val(val, one):
    if val is None:
        return None
    if one:
        return dict(val)
    return [dict(r) for r in val]


def query_db(query, params=None, one=False, commit=False):
    """
    Executes a parameterized SQL query safely with write-invalidated read caching.
    """
    norm_params = tuple(params) if params else ()
    cache_key = None
    if not commit:
        q_upper = query.lstrip().upper()
        if q_upper.startswith("SELECT"):
            cache_key = (query, norm_params, one)
            now = time.monotonic()
            with _cache_lock:
                hit = _query_cache.get(cache_key)
                if hit and (now - hit[0]) < _CACHE_TTL_SECONDS:
                    return _clone_cache_val(hit[1], one)

    with get_db_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(query, norm_params)
            if commit:
                conn.commit()
                invalidate_db_cache()
                return cursor.lastrowid if cursor.lastrowid else cursor.rowcount
            result = cursor.fetchall()
            out = (result[0] if result else None) if one else result
            if cache_key is not None:
                with _cache_lock:
                    if len(_query_cache) >= _CACHE_MAX_ITEMS:
                        _query_cache.clear()
                    _query_cache[cache_key] = (time.monotonic(), _clone_cache_val(out, one))
            return out
        except Error as err:
            conn.rollback()
            logger.error(f"Database query error: {err} | Query: {query} | Params: {params}")
            raise
        finally:
            cursor.close()

def call_proc(proc_name, params=None):
    """
    Calls a stored procedure and returns all resulting record sets as dictionaries.
    
    Args:
        proc_name (str): Name of stored procedure.
        params (list|tuple, optional): Procedure arguments.
        
    Returns:
        list of dicts: Result rows from the procedure's primary result set.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.callproc(proc_name, params or ())
            records = []
            for result_cursor in cursor.stored_results():
                records.extend(result_cursor.fetchall())
            conn.commit()
            invalidate_db_cache()
            return records
        except Error as err:
            conn.rollback()
            logger.error(f"Stored procedure error in '{proc_name}': {err}")
            raise
        finally:
            cursor.close()

def check_db_health():
    """Checks whether the database connection is live and returns status."""
    try:
        res = query_db("SELECT 1 AS alive", one=True)
        if res and res.get('alive') == 1:
            return True, "Database online and responsive."
        return False, "Unexpected response from database."
    except Exception as e:
        return False, str(e)
