"""Request-scoped PostgreSQL connection. Only Wishlist writers share this lock."""
from threading import Lock
from psycopg_pool import ConnectionPool
from app.telemetry import measured, operation


class Row(dict):
    def __getitem__(self, key):
        return tuple(self.values())[key] if isinstance(key, int) else super().__getitem__(key)


def row_factory(cursor):
    columns = [c.name for c in cursor.description or ()]
    return lambda values: Row(zip(columns, values))


_pool = None
_pool_lock = Lock()


def close_pool():
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None


class Postgres:
    def __init__(self, url):
        global _pool
        with _pool_lock:
            if _pool is None:
                _pool = ConnectionPool(url, min_size=2, max_size=8, timeout=5,
                                       kwargs={'row_factory': row_factory, 'connect_timeout': 4}, open=True)
            self.pool = _pool
        self.raw = self.pool.getconn()

    def execute(self, sql, parameters=()):
        verb = sql.lstrip().split(None, 1)[0].lower()
        with operation('db.' + verb):
            if sql == 'BEGIN IMMEDIATE' or verb in ('insert', 'update', 'delete'):
                with operation('db.advisory_lock'):
                    lock = self.raw.execute('SELECT pg_advisory_xact_lock(1464617288)')
                if sql == 'BEGIN IMMEDIATE':
                    return lock
                lock.close()
            return self.raw.execute(sql.replace('?', '%s'), parameters)

    @measured('db.commit')
    def commit(self):
        return self.raw.commit()

    @measured('db.rollback')
    def rollback(self):
        return self.raw.rollback()

    def close(self):
        self.pool.putconn(self.raw)
