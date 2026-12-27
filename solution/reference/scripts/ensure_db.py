"""Create the application database if it does not exist."""
import argparse
import sys

import psycopg


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="dispatch", help="database name")
    parser.add_argument("--pg-url", default=None, help="admin DSN (default: postgresql://postgres@127.0.0.1:54329/postgres)")
    args = parser.parse_args()
    admin = args.pg_url or "postgresql://postgres@127.0.0.1:54329/postgres"
    conn = psycopg.connect(admin, autocommit=True)
    exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (args.db,)).fetchone()
    if not exists:
        conn.execute(f'CREATE DATABASE "{args.db}"')
        print(f"created database {args.db}")
    else:
        print(f"database {args.db} already exists")
    return 0


if __name__ == "__main__":
    sys.exit(main())
