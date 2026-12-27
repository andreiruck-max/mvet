"""Two separate invocations around a restart of a disposable PostgreSQL cluster."""
import os
import sys
from uuid import UUID

import psycopg
from psycopg import sql

from cdc_lab import drain


def run(phase, token):
    source, target, slot = ['test_cdc_' + prefix + token for prefix in ('src_', 'dst_', 'slot_')]
    if phase == 'prepare':
        with psycopg.connect(dbname='postgres', autocommit=True) as admin:
            for name in (source, target):
                admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
    with (psycopg.connect(dbname=source, autocommit=True) as src,
          psycopg.connect(dbname=target, autocommit=True) as dst):
        if phase == 'prepare':
            src.execute("""CREATE TABLE customer(id bigint PRIMARY KEY,name text);
                ALTER TABLE customer REPLICA IDENTITY FULL;
                CREATE PUBLICATION lab_pub FOR TABLE customer""")
            pos = src.execute("SELECT lsn FROM pg_create_logical_replication_slot(%s,'pgoutput')", (slot,)).fetchone()[0]
            dst.execute("""CREATE TABLE checkpoint(pos pg_lsn NOT NULL);
                CREATE TABLE journal(pos pg_lsn,relation text,action text,id bigint);
                CREATE TABLE rejection(pos pg_lsn,reason text);
                CREATE TABLE customer(company_id int,synced boolean,id bigint,name text,PRIMARY KEY(company_id,id));
                CREATE TABLE boot AS SELECT pg_postmaster_start_time() AS started;
                INSERT INTO customer VALUES (2,false,1,'Agro'),(1,false,0,'Local')""")
            dst.execute('INSERT INTO checkpoint VALUES (%s)', (pos,))
            src.execute("INSERT INTO customer SELECT i,'Inicial' FROM generate_series(1,1000) i")
            drain(src, dst, slot, interrupt=True)
            assert dst.execute('SELECT count(*) FROM journal').fetchone() == (1000,)
            src.execute("UPDATE customer SET name='Revisto' WHERE id=1; DELETE FROM customer WHERE id=2")
            return
        assert dst.execute('SELECT started < pg_postmaster_start_time() FROM boot').fetchone() == (True,)
        assert src.execute('SELECT confirmed_flush_lsn FROM pg_replication_slots WHERE slot_name=%s AND database=current_database()', (slot,)).fetchone()
        for _ in range(3):
            drain(src, dst, slot)
        assert dst.execute('SELECT count(*) FROM journal').fetchone() == (1002,)
        assert dst.execute('SELECT count(*) FROM rejection').fetchone() == (0,)
        assert dst.execute('SELECT company_id,id,name FROM customer WHERE NOT synced ORDER BY company_id').fetchall() == [
            (1,0,'Local'), (2,1,'Agro')]
        assert dst.execute('SELECT id,name FROM customer WHERE synced AND company_id=1 ORDER BY id').fetchall() == (
            src.execute('SELECT id,name FROM customer ORDER BY id').fetchall())
        src.execute('SELECT pg_drop_replication_slot(%s)', (slot,))
    print('OK PostgreSQL restart, durable checkpoint, pending update and delete, 1002 unique changes')


if __name__ == '__main__':
    if (not __debug__ or os.environ.get('PGHOST') != '127.0.0.1' or os.environ.get('PGPORT') != '56320'
            or os.environ.get('MVET_SYNTHETIC_CDC') != '1' or sys.argv[1:] not in (['prepare'], ['resume'])):
        raise SystemExit('Requires disposable local cluster and prepare/resume')
    run(sys.argv[1], UUID(os.environ['CDC_RUN']).hex)
