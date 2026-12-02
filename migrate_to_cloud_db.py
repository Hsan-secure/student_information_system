#!/usr/bin/env python3
"""
Cloud MySQL Migration & Data Sync Utility for Render Deployment.
Reads schema.sql + all live records from your local MySQL database and pushes them
cleanly to your remote Cloud MySQL database (Aiven, TiDB, Railway, etc.).

Usage:
    python migrate_to_cloud_db.py "mysql://user:pass@host:port/dbname?ssl-mode=REQUIRED"
"""

import os
import sys
import json
import socket
from urllib.parse import urlparse, unquote
from urllib.request import urlopen
from dotenv import load_dotenv
import mysql.connector
from mysql.connector import Error

load_dotenv()

TABLES_ORDER = [
    "Department",
    "Course",
    "Student",
    "Enrollment",
    "Attendance",
    "Marks",
    "Users",
    "Audit_Log",
]


def _resolve_host_with_fallback(host, port):
    """Checks local DNS and falls back to DNS-over-HTTPS if local DNS cache returns NXDOMAIN."""
    try:
        socket.getaddrinfo(host, port)
        return host
    except socket.gaierror:
        print(f"  [!] Local DNS did not resolve '{host}' yet (often due to new cloud DB propagation or Windows DNS cache). Trying public DoH lookup...")
        try:
            with urlopen(f"https://dns.google/resolve?name={host}&type=A", timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                for ans in data.get("Answer", []):
                    if ans.get("type") == 1 and ans.get("data"):
                        ip = ans["data"]
                        print(f"  [+] Resolved '{host}' -> {ip}")
                        return ip
        except Exception:
            pass
        raise RuntimeError(
            f"DNS could not resolve '{host}'. Ensure your Aiven service status shows 'Running' (not 'Rebuilding'), "
            f"run 'ipconfig /flushdns' in Command Prompt, and retry."
        )


def parse_mysql_uri(uri):
    parsed = urlparse(uri)
    raw_host = parsed.hostname
    port = int(parsed.port or 3306)
    resolved_host = _resolve_host_with_fallback(raw_host, port) if raw_host else raw_host
    cfg = {
        "host": resolved_host,
        "port": port,
        "user": unquote(parsed.username or ""),
        "password": unquote(parsed.password or ""),
        "database": parsed.path.lstrip("/") or "defaultdb",
        "charset": "utf8mb4",
        "collation": "utf8mb4_unicode_ci",
        "connection_timeout": 15,
    }
    if "ssl" in (parsed.query or "").lower() or raw_host != "localhost":
        cfg["ssl_disabled"] = False
    return cfg, raw_host


def parse_schema_statements(schema_path="schema.sql"):
    with open(schema_path, "r", encoding="utf-8") as f:
        content = f.read()

    statements = []
    current_delimiter = ";"
    current_stmt = []

    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("--") or not stripped:
            continue
        if stripped.upper().startswith("DELIMITER"):
            parts = stripped.split()
            if len(parts) >= 2:
                current_delimiter = parts[1]
            continue
        current_stmt.append(line)
        if stripped.endswith(current_delimiter):
            full_stmt = "\n".join(current_stmt)
            if full_stmt.endswith(current_delimiter):
                full_stmt = full_stmt[:-len(current_delimiter)].strip()
            if full_stmt:
                statements.append(full_stmt)
            current_stmt = []
    return statements


def migrate(target_uri):
    local_cfg = {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", 3306)),
        "user": os.getenv("DB_USER", "root"),
        "password": os.getenv("DB_PASSWORD", ""),
        "database": os.getenv("DB_NAME", "sis_db"),
        "charset": "utf8mb4",
        "collation": "utf8mb4_unicode_ci",
    }
    remote_cfg, display_host = parse_mysql_uri(target_uri)

    print(f"[*] Connecting to LOCAL MySQL ({local_cfg['host']}:{local_cfg['port']}/{local_cfg['database']})...")
    local_conn = mysql.connector.connect(**local_cfg)
    local_cur = local_conn.cursor(dictionary=True)

    print(f"[*] Connecting to REMOTE Cloud MySQL ({display_host}:{remote_cfg['port']}/{remote_cfg['database']})...")
    remote_conn = mysql.connector.connect(**remote_cfg)
    remote_cur = remote_conn.cursor()

    # 1. Execute schema.sql (skip CREATE DATABASE / USE statements on managed DBs)
    print("[*] Applying schema.sql tables, procedures & triggers to remote database...")
    for idx, stmt in enumerate(parse_schema_statements("schema.sql"), 1):
        upper = stmt.lstrip().upper()
        if upper.startswith("CREATE DATABASE") or upper.startswith("USE "):
            continue
        try:
            remote_cur.execute(stmt)
        except Error as e:
            print(f"  [!] Notice on statement {idx}: {e.msg}")
    remote_conn.commit()

    # 2. Disable FK checks & copy live data cleanly in dependency order
    remote_cur.execute("SET FOREIGN_KEY_CHECKS = 0")
    for table in TABLES_ORDER:
        local_cur.execute(f"SELECT * FROM `{table}`")
        rows = local_cur.fetchall()
        if not rows:
            print(f"  [=] {table}: 0 rows (skipped)")
            continue

        cols = list(rows[0].keys())
        col_list = ", ".join(f"`{c}`" for c in cols)
        placeholders = ", ".join(["%s"] * len(cols))
        insert_sql = f"REPLACE INTO `{table}` ({col_list}) VALUES ({placeholders})"

        values = [tuple(r[c] for c in cols) for r in rows]
        remote_cur.executemany(insert_sql, values)
        print(f"  [+] {table}: migrated {len(rows)} row(s)")

    remote_cur.execute("SET FOREIGN_KEY_CHECKS = 1")
    remote_conn.commit()

    local_cur.close()
    local_conn.close()
    remote_cur.close()
    remote_conn.close()
    print("\n[SUCCESS] Local MySQL schema + all live student/HOD/faculty data synced to Cloud MySQL!")


if __name__ == "__main__":
    uri = sys.argv[1] if len(sys.argv) > 1 else os.getenv("TARGET_MYSQL_URL")
    if not uri:
        print("Usage: python migrate_to_cloud_db.py \"mysql://user:pass@host:port/dbname?ssl-mode=REQUIRED\"")
        sys.exit(1)
    migrate(uri)
