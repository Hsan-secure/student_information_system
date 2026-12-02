"""
Database access module with connection pooling and stored procedure helpers.
Handles MySQL connections, parameterization, transaction rollbacks, and pooling.
"""

import os
import logging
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
        "pool_size": int(os.getenv("DB_POOL_SIZE", 5)),
        "pool_reset_session": True,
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

# Connection pool singleton
_pool = None

def get_pool():
    """Initializes or returns the MySQL connection pool."""
    global _pool
    if _pool is None:
        try:
            _pool = pooling.MySQLConnectionPool(**_resolve_db_config())
            logger.info("Database connection pool initialized successfully.")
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

def query_db(query, params=None, one=False, commit=False):
    """
    Executes a parameterized SQL query safely.
    
    Args:
        query (str): Parameterized SQL string with %s placeholders.
        params (tuple|list, optional): Parameters for the query.
        one (bool): If True, returns a single dictionary row or None.
        commit (bool): If True, commits the transaction and returns lastrowid or affected rows.
        
    Returns:
        list of dicts, single dict, or int (for commits).
    """
    with get_db_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(query, params or ())
            if commit:
                conn.commit()
                return cursor.lastrowid if cursor.lastrowid else cursor.rowcount
            result = cursor.fetchall()
            return (result[0] if result else None) if one else result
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
