import os, sqlite3
from contextlib import contextmanager

class PgAdapter:
    def __init__(self, conn): self.conn=conn
    def execute(self, sql, params=()): return self.conn.execute(sql.replace('?', '%s'),params)

@contextmanager
def connect(path):
    url=os.environ.get('DATABASE_URL')
    if url:
        import psycopg
        with psycopg.connect(url, sslmode='require', connect_timeout=15) as conn:
            # Keep tables outside the public Data API schema.
            conn.execute('CREATE SCHEMA IF NOT EXISTS statsbet_private')
            conn.execute('SET LOCAL search_path TO statsbet_private, pg_catalog')
            c=PgAdapter(conn)
            c.execute('CREATE TABLE IF NOT EXISTS ops (dt TEXT NOT NULL, kind TEXT NOT NULL, cents BIGINT NOT NULL, UNIQUE(dt,kind,cents))')
            c.execute('CREATE TABLE IF NOT EXISTS coupons (dt TEXT NOT NULL, kind TEXT NOT NULL, outcome TEXT NOT NULL, stake BIGINT NOT NULL, payout BIGINT NOT NULL, odds TEXT NOT NULL, UNIQUE(dt,kind,outcome,stake,payout,odds))')
            yield c
    else:
        c=sqlite3.connect(path,timeout=30)
        try:
            with c:
                c.execute('CREATE TABLE IF NOT EXISTS ops (dt TEXT, kind TEXT, cents INTEGER, UNIQUE(dt,kind,cents))')
                c.execute('CREATE TABLE IF NOT EXISTS coupons (dt TEXT, kind TEXT, outcome TEXT, stake INTEGER, payout INTEGER, odds TEXT, UNIQUE(dt,kind,outcome,stake,payout,odds))')
                yield c
        finally: c.close()
