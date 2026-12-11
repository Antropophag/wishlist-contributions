"""Opt-in PostgreSQL regression: WISHLIST_TEST_POSTGRES_URL points to a disposable server."""
import os
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import pytest

from app.db import connect
from migrations.import_wishlist import transfer


@pytest.mark.parametrize('source_schema', ['current', 'legacy', 'reordered'])
def test_saved_wishlist_postgres_import_and_startup(tmp_path, monkeypatch, source_schema):
    legacy = source_schema == 'legacy'
    url = os.getenv('WISHLIST_TEST_POSTGRES_URL')
    if not url:
        pytest.skip('Set WISHLIST_TEST_POSTGRES_URL for isolated PostgreSQL coverage')
    schema = 'saved_test_' + uuid4().hex
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    scoped_url = make_conninfo(url, options=f'-c search_path={schema}')
    try:
        path = tmp_path / 'source.sqlite'
        source = connect(path)
        source.execute("INSERT INTO users(id, sub, username) VALUES (1, 'a', 'Alice'), (2, 'b', 'Bob')")
        if legacy:
            source.execute('DROP TABLE saved_wishlists')
        else:
            if source_schema == 'reordered':
                source.execute('DROP TABLE saved_wishlists')
                source.execute('CREATE TABLE saved_wishlists (owner_id INTEGER NOT NULL REFERENCES users(id), user_id INTEGER NOT NULL REFERENCES users(id), PRIMARY KEY(user_id, owner_id))')
            source.execute('INSERT INTO saved_wishlists(user_id, owner_id) VALUES (1, 2)')
        source.commit()
        source.close()
        transfer(path, scoped_url)
        if legacy:
            with psycopg.connect(scoped_url) as raw:
                raw.execute('DROP TABLE saved_wishlists')
        monkeypatch.setenv('WISHLIST_DATABASE_URL', scoped_url)
        from fastapi.testclient import TestClient
        from app.main import app
        for _ in range(2):
            with TestClient(app) as visitor:
                response = visitor.get('/api/wishlists/Bob')
                assert response.status_code == 200 and response.json()['saved'] is False
            target = connect(Path('unused'), initialize=False)
            assert target.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 2
            assert target.execute('SELECT COUNT(*) FROM saved_wishlists').fetchone()[0] == (0 if legacy else 1)
            target.close()
        from app.main import app, get_db
        from test_saved_wishlists import account
        def pg_connection():
            connection = connect(Path('unused'), initialize=False)
            try:
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()
        app.dependency_overrides[get_db] = pg_connection
        try:
            with account('a') as alice:
                for _ in range(2):
                    assert alice.put('/api/saved-wishlists/bob').status_code == 200
                assert alice.get('/api/saved-wishlists').json() == {'wishlists': [{'username': 'Bob', 'name': ''}]}
                assert alice.get('/api/wishlists/Bob').json()['saved'] is True
                assert alice.delete('/api/saved-wishlists/Bob').json() == {'saved': False}
                assert alice.get('/api/saved-wishlists').json() == {'wishlists': []}
        finally:
            app.dependency_overrides.pop(get_db, None)
    finally:
        with psycopg.connect(url, autocommit=True) as admin:
            admin.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
