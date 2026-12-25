import json
from contextlib import contextmanager
import psycopg
from psycopg.rows import dict_row
from odin.config import settings

@contextmanager
def connection():
    s = settings()
    with psycopg.connect(
        host=s.DB_HOST,
        port=s.DB_PORT,
        dbname=s.DB_NAME,
        user=s.DB_USER,
        password=s.DB_PASSWORD,
        row_factory=dict_row,
        connect_timeout=10,
    ) as conn:
        yield conn

def audit(conn, actor, tenant, action, detail):
    conn.execute('INSERT INTO audit_events (actor,tenant_id,action,detail) VALUES (%s,%s,%s,%s)',
                 (actor, tenant, action, json.dumps(detail)))
