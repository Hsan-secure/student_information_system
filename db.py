"""
Database access module with connection pooling and stored procedure helpers.
Handles MySQL connections, parameterization, transaction rollbacks, and pooling.
"""

import os
import time
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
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
_warmup_started = False
_pool_lock = threading.Lock()
_cache_lock = threading.Lock()
_query_cache = {}
_CACHE_TTL_SECONDS = 3600.0
_CACHE_MAX_ITEMS = 512
_TRANSIENT_CONN_ERRNOS = (2006, 2013, 2055)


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

        # Ensure Course.faculty_user_id exists for Faculty Course Ownership Isolation
        cur.execute("SHOW COLUMNS FROM Course LIKE 'faculty_user_id'")
        if not cur.fetchone():
            logger.info("Migrating Course table to support faculty course ownership (faculty_user_id)...")
            cur.execute("ALTER TABLE Course ADD COLUMN faculty_user_id INT NULL AFTER dept_id")
            try:
                cur.execute(
                    "ALTER TABLE Course ADD CONSTRAINT fk_course_faculty "
                    "FOREIGN KEY (faculty_user_id) REFERENCES Users (user_id) "
                    "ON DELETE SET NULL ON UPDATE CASCADE"
                )
            except Error:
                pass
            try:
                cur.execute("CREATE INDEX idx_course_faculty ON Course(faculty_user_id)")
            except Error:
                pass
            # Initial ownership mapping for existing courses & registered faculty accounts
            cur.execute(
                "UPDATE Course c JOIN Users u ON LOWER(u.username) = 'a komala' AND u.role = 'Faculty' "
                "SET c.faculty_user_id = u.user_id "
                "WHERE c.course_code = '25RBSCCTSU6' AND c.faculty_user_id IS NULL"
            )
            cur.execute(
                "UPDATE Course c JOIN Users u ON LOWER(u.username) = 'goli nageshwarao' AND u.role = 'Faculty' "
                "SET c.faculty_user_id = u.user_id "
                "WHERE c.course_code = '25SCRT92882' AND c.faculty_user_id IS NULL"
            )
            conn.commit()
            logger.info("Course.faculty_user_id migration completed.")

        # Ensure Users.is_registered exists for HOD-authorized faculty registration flow
        cur.execute("SHOW COLUMNS FROM Users LIKE 'is_registered'")
        if not cur.fetchone():
            logger.info("Migrating Users table to add is_registered flag...")
            cur.execute("ALTER TABLE Users ADD COLUMN is_registered TINYINT(1) NOT NULL DEFAULT 1 AFTER role")
            conn.commit()
            logger.info("Users.is_registered migration completed.")

        # V3 Sync: Only faculty with an explicit REGISTER or ADMIN_RESET event in Audit_Log
        # are marked Registered (if holding a valid hash); seeded/unregistered faculty like
        # A komala start cleanly in First-Time Setup mode.
        cur.execute(
            "SELECT 1 FROM Audit_Log WHERE action = 'MIGRATION' "
            "AND record_id = 'FACULTY_CREDENTIALS_SYNC_V3' LIMIT 1"
        )
        if not cur.fetchone():
            cur.execute(
                "UPDATE Users SET is_registered = 0, password_hash = '!PENDING_FACULTY_REGISTRATION!' "
                "WHERE role = 'Faculty' "
                "AND user_id NOT IN ("
                "  SELECT reg_id FROM ("
                "    SELECT CAST(record_id AS UNSIGNED) AS reg_id "
                "    FROM Audit_Log "
                "    WHERE table_name = 'Users' "
                "      AND action IN ('REGISTER', 'ADMIN_RESET') "
                "      AND record_id REGEXP '^[0-9]+$'"
                "  ) AS reg_users"
                ")"
            )
            cur.execute(
                "UPDATE Users SET is_registered = 1 "
                "WHERE role = 'Faculty' "
                "AND password_hash IS NOT NULL "
                "AND password_hash != '!PENDING_FACULTY_REGISTRATION!' "
                "AND (password_hash LIKE 'scrypt:%' OR password_hash LIKE 'pbkdf2:%') "
                "AND user_id IN ("
                "  SELECT reg_id FROM ("
                "    SELECT CAST(record_id AS UNSIGNED) AS reg_id "
                "    FROM Audit_Log "
                "    WHERE table_name = 'Users' "
                "      AND action IN ('REGISTER', 'ADMIN_RESET') "
                "      AND record_id REGEXP '^[0-9]+$'"
                "  ) AS reg_users"
                ")"
            )
            cur.execute(
                "INSERT INTO Audit_Log (action, table_name, record_id, details) "
                "VALUES ('MIGRATION', 'Users', 'FACULTY_CREDENTIALS_SYNC_V3', "
                "'Aligned faculty registration status strictly with custom-registered Audit_Log records')"
            )
            conn.commit()
            logger.info("Synchronized faculty registration flags cleanly (FACULTY_CREDENTIALS_SYNC_V3).")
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
        for attempt in range(50):
            try:
                conn = pool.get_connection()
                break
            except Error as pool_err:
                if "pool exhausted" in str(pool_err).lower() and attempt < 49:
                    time.sleep(0.1)
                    continue
                raise
        if not conn.is_connected():
            conn.reconnect(attempts=2, delay=0)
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
            try:
                conn.rollback()
            except Error:
                pass
            conn.close()

def _clone_cache_val(val, one):
    if val is None:
        return None
    if one:
        return dict(val)
    return [dict(r) for r in val]


def query_db(query, params=None, one=False, commit=False):
    """
    Executes a parameterized SQL query safely with write-invalidated read caching
    and automatic single retry on stale/dropped cloud connections.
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

    for attempt in range(2):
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
                try:
                    conn.rollback()
                except Error:
                    pass
                if attempt == 0 and getattr(err, "errno", None) in _TRANSIENT_CONN_ERRNOS:
                    try:
                        conn.reconnect(attempts=2, delay=0)
                        continue
                    except Error:
                        pass
                logger.error(f"Database query error: {err} | Query: {query} | Params: {params}")
                raise
            finally:
                cursor.close()


def execute_batch(query, params_list):
    """
    Executes a parameterized write query for many rows inside a single transaction
    using cursor.executemany(), minimizing network round-trips on cloud MySQL.
    """
    if not params_list:
        return 0
    for attempt in range(2):
        with get_db_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.executemany(query, params_list)
                conn.commit()
                invalidate_db_cache()
                return cursor.rowcount
            except Error as err:
                try:
                    conn.rollback()
                except Error:
                    pass
                if attempt == 0 and getattr(err, "errno", None) in _TRANSIENT_CONN_ERRNOS:
                    try:
                        conn.reconnect(attempts=2, delay=0)
                        continue
                    except Error:
                        pass
                logger.error(f"Database batch error: {err} | Query: {query}")
                raise
            finally:
                cursor.close()


def query_parallel(tasks):
    """
    Executes multiple read-only `(query, params, one)` tasks concurrently across pooled
    connections after resolving cached entries instantaneously in memory.
    """
    if not tasks:
        return []
    results = [None] * len(tasks)
    uncached_indices = []
    now = time.monotonic()

    with _cache_lock:
        for idx, task in enumerate(tasks):
            q, p, one = task[0], (tuple(task[1]) if len(task) > 1 and task[1] else ()), (task[2] if len(task) > 2 else False)
            if q.lstrip().upper().startswith("SELECT"):
                hit = _query_cache.get((q, p, one))
                if hit and (now - hit[0]) < _CACHE_TTL_SECONDS:
                    results[idx] = _clone_cache_val(hit[1], one)
                    continue
            uncached_indices.append((idx, q, p, one))

    if not uncached_indices:
        return results

    if len(uncached_indices) == 1:
        idx, q, p, one = uncached_indices[0]
        results[idx] = query_db(q, p, one=one)
        return results

    workers = min(2, len(uncached_indices))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(query_db, q, p, one=one): idx
            for idx, q, p, one in uncached_indices
        }
        for future, idx in futures.items():
            results[idx] = future.result()

    return results


LOGIN_FACULTY_SQL = (
    "SELECT u.user_id, u.username, "
    "CASE WHEN u.password_hash = '!PENDING_FACULTY_REGISTRATION!' THEN 0 "
    "ELSE COALESCE(u.is_registered, 1) END AS is_registered, "
    "GROUP_CONCAT(CONCAT(c.course_code, ' — ', c.title) ORDER BY c.course_code SEPARATOR ', ') AS assigned_courses "
    "FROM Users u "
    "LEFT JOIN Course c ON u.user_id = c.faculty_user_id "
    "WHERE u.role = 'Faculty' "
    "GROUP BY u.user_id, u.username, u.password_hash, u.is_registered "
    "ORDER BY u.username ASC"
)


def warm_startup_cache():
    """
    Pre-warms the MySQL connection pool, cloud collation alignment, and core
    read-only institutional caches safely using sequential single-connection queries
    so incoming HTTP requests keep free connections available in the pool.
    """
    global _warmup_started
    if _warmup_started:
        return
    with _pool_lock:
        if _warmup_started:
            return
        _warmup_started = True

    warmup_queries = [
        (LOGIN_FACULTY_SQL, None, False),
        ("SELECT dept_id, dept_name, dept_head FROM Department ORDER BY dept_name ASC", None, False),
        ("SELECT course_code, title, credits, dept_id FROM Course ORDER BY course_code ASC", None, False),
        (
            "SELECT s.*, d.dept_name, d.dept_head FROM Student s "
            "JOIN Department d ON s.dept_id = d.dept_id ORDER BY s.full_name ASC, s.student_id ASC",
            None,
            False,
        ),
        (
            "SELECT e.enrollment_id, e.student_id, c.course_code, c.title AS course_title, c.credits, e.semester, "
            "(SELECT COUNT(a1.attendance_id) FROM Attendance a1 WHERE a1.enrollment_id = e.enrollment_id) AS rec_sessions, "
            "(SELECT COALESCE(SUM(CASE WHEN a2.status = 'Present' THEN 1 ELSE 0 END), 0) "
            " FROM Attendance a2 WHERE a2.enrollment_id = e.enrollment_id) AS attended_classes, "
            "(SELECT COUNT(DISTINCT a3.att_date) FROM Attendance a3 "
            " JOIN Enrollment e3 ON a3.enrollment_id = e3.enrollment_id "
            " WHERE e3.course_code = e.course_code) AS course_total_sessions, "
            "(SELECT m1.score FROM Marks m1 WHERE m1.enrollment_id = e.enrollment_id AND m1.exam_type = 'Midterm' LIMIT 1) AS midterm_score, "
            "(SELECT m2.score FROM Marks m2 WHERE m2.enrollment_id = e.enrollment_id AND m2.exam_type = 'Final' LIMIT 1) AS final_score "
            "FROM Enrollment e "
            "JOIN Course c ON e.course_code = c.course_code "
            "ORDER BY c.course_code ASC",
            None,
            False,
        ),
        (
            "SELECT "
            "(SELECT COUNT(*) FROM Student) AS total_students, "
            "(SELECT COUNT(*) FROM Course) AS total_courses, "
            "(SELECT COUNT(*) FROM Department) AS total_depts, "
            "COALESCE((SELECT ROUND((SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) / "
            "NULLIF(COUNT(*), 0)) * 100, 1) FROM Attendance), 0.0) AS avg_attendance",
            None,
            True,
        ),
        (
            "SELECT d.dept_name, COUNT(s.student_id) AS count "
            "FROM Department d LEFT JOIN Student s ON d.dept_id = s.dept_id "
            "GROUP BY d.dept_id, d.dept_name ORDER BY count DESC",
            None,
            False,
        ),
    ]

    def _runner():
        try:
            get_pool()
            for sql, params, fetch_one in warmup_queries:
                try:
                    query_db(sql, params, one=fetch_one)
                except Exception as exc:
                    logger.warning(f"Warmup query skipped: {exc}")
            logger.info("Background connection pool and institutional cache warmed.")
        except Exception as exc:
            logger.warning(f"Background warmup skipped: {exc}")

    threading.Thread(target=_runner, daemon=True, name="db-warmup").start()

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
