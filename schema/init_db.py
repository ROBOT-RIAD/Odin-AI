"""Initialize database tables in PostgreSQL from schema/schema.sql.

Usage (from project root): python schema/init_db.py
Safe to rerun: the supplied schema uses CREATE ... IF NOT EXISTS.
"""
from pathlib import Path
import sys
import psycopg
from odin.config import settings

# ROOT is the project root (one level up from schema/ folder)
ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / 'schema' / 'schema.sql'
REQUIRED = ('documents', 'feedback', 'audit_events', 'approvals', 'chat_messages')

def main():
    s = settings()
    # Construct the connection string using the configuration settings
    url = f"postgresql://{s.DB_USER}:{s.DB_PASSWORD}@{s.DB_HOST}:{s.DB_PORT}/{s.DB_NAME}"

    if not SCHEMA.is_file():
        print(f'ERROR: Schema not found: {SCHEMA}')
        return 1

    print(f'Connecting to database {s.DB_NAME!r} at {s.DB_HOST}...')
    try:
        with psycopg.connect(url, connect_timeout=15) as conn:
            # Execute as one transaction: either the schema succeeds or it rolls back.
            with conn.transaction():
                conn.execute(SCHEMA.read_text(encoding='utf-8'))

            with conn.cursor() as cur:
                cur.execute('SELECT current_database()')
                dbname = cur.fetchone()[0]

                for table in REQUIRED:
                    cur.execute('SELECT to_regclass(%s)', (f'public.{table}',))
                    if cur.fetchone()[0] is None:
                        raise RuntimeError(f'Missing table: {table}')

        print(f'SUCCESS: Database {dbname!r} initialized; verified {len(REQUIRED)} tables.')
        print('You can safely rerun this script. Existing rows are preserved.')
        return 0
    except Exception as exc:
        print(f'ERROR: Database initialization failed: {type(exc).__name__}: {exc}')
        return 1

if __name__ == '__main__':
    sys.exit(main())
