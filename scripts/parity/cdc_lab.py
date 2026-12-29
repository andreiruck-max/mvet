"""Disposable PostgreSQL logical replication rehearsal. Never targets existing business databases."""
from contextlib import contextmanager
from io import BytesIO
from uuid import uuid4
import os

import psycopg
from psycopg import sql

# Explicit synthetic contract. Unknown relations, DDL changes and TOAST gaps stop replay.
TABLES = {'customer': ('id', 'name'), 'title': ('id', 'customer_id', 'amount', 'status')}


def read(buf, n):
    value = buf.read(n)
    if len(value) != n:
        raise ValueError('Truncated pgoutput')
    return value


def integer(buf, n):
    return int.from_bytes(read(buf, n), 'big')


def string(buf):
    value = bytearray()
    while (byte := read(buf, 1)) != b'\0':
        value.extend(byte)
    return value.decode()


def row(buf, columns):
    if integer(buf, 2) != len(columns):
        raise ValueError('Column count changed')
    values = []
    for _ in columns:
        kind = read(buf, 1)
        if kind == b'n':
            values.append(None)
        elif kind == b't':
            values.append(read(buf, integer(buf, 4)).decode())
        else:
            raise ValueError('Unsupported tuple value')
    return values


def transactions(messages, tables=TABLES):
    relations = {}
    batch = None
    for lsn, data in messages:
        buf = BytesIO(data)
        tag = read(buf, 1)
        if tag == b'B' and batch is None:
            read(buf, 20)
            batch = []
        elif tag == b'C' and batch is not None:
            read(buf, 25)
            if buf.read():
                raise ValueError('Unexpected commit extension')
            yield lsn, batch
            batch = None
        elif tag == b'R':
            oid = integer(buf, 4)
            schema, table = string(buf), string(buf)
            if schema != 'public' or read(buf, 1) != b'f' or table not in tables:
                raise ValueError('Unknown relation or missing full replica identity')
            names = []
            for _ in range(integer(buf, 2)):
                read(buf, 1)
                names.append(string(buf))
                read(buf, 8)
            expected = tables[table]
            if len(set(names)) != len(names) or sorted(names) != sorted(expected):
                raise ValueError('Schema changed')
            relations[oid] = table, tuple(names.index(column) for column in expected)
        elif tag in (b'I', b'U', b'D') and batch is not None:
            table, order = relations[integer(buf, 4)]
            old = new = None
            if tag != b'I':
                if read(buf, 1) != b'O':
                    raise ValueError('Missing old row')
                values = row(buf, order)
                old = [values[i] for i in order]
            if tag != b'D':
                if read(buf, 1) != b'N':
                    raise ValueError('Missing new row')
                values = row(buf, order)
                new = [values[i] for i in order]
            batch.append((table, old, new))
        else:
            raise ValueError('Unexpected pgoutput message')
        if buf.read():
            raise ValueError('Unexpected message extension')
    if batch is not None:
        raise ValueError('Missing commit')


class Conflict(Exception):
    pass


def apply(db, lsn, events):
    with db.transaction():
        if db.execute('SELECT pos >= %s::pg_lsn FROM checkpoint FOR UPDATE', (lsn,)).fetchone()[0]:
            return
        for table, old, new in events:
            cols = TABLES[table]
            # Names come only from TABLES, never from arbitrary SQL in the feed.
            if old is None:
                stmt = f"INSERT INTO {table} VALUES (1,true,{','.join(['%s']*len(cols))}) ON CONFLICT DO NOTHING"
                args = new
            else:
                predicate = ' AND '.join(f'{c} IS NOT DISTINCT FROM %s' for c in cols)
                where = f' WHERE company_id=1 AND synced AND {predicate}'
                if new is None:
                    stmt, args = f'DELETE FROM {table}'+where, old
                else:
                    if old[0] != new[0]:
                        raise Conflict('Changed identifier')
                    stmt = f"UPDATE {table} SET "+','.join(f'{c}=%s' for c in cols[1:])+where
                    args = new[1:] + old
            if db.execute(stmt,args).rowcount != 1:
                raise Conflict(table)
            db.execute('INSERT INTO journal VALUES (%s,%s,%s,%s)',(lsn,table,
                'I' if old is None else 'D' if new is None else 'U',(new or old)[0]))
        db.execute('UPDATE checkpoint SET pos=%s',(lsn,))


def drain(src,dst,slot,interrupt=False):
    rows = src.execute("""SELECT lsn::text,data FROM pg_logical_slot_peek_binary_changes(
        %s,NULL,500,'proto_version','1','publication_names','lab_pub')""",(slot,))
    for lsn, events in transactions(rows):
        try:
            apply(dst,lsn,events)
        except (Conflict,psycopg.IntegrityError) as exc:
            dst.execute('INSERT INTO rejection VALUES (%s,%s)',(lsn,type(exc).__name__))
            raise
        if interrupt:
            return
        src.execute('SELECT pg_replication_slot_advance(%s,%s)',(slot,lsn))


@contextmanager
def database(admin):
    name = 'test_mvet_cdc_'+uuid4().hex
    admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
    try:
        with psycopg.connect(dbname=name,autocommit=True) as db:
            yield db
    finally:
        drop = sql.SQL('DROP DATABASE {}').format(sql.Identifier(name))
        if admin.closed:
            with psycopg.connect(dbname='postgres', autocommit=True) as cleanup:
                cleanup.execute(drop)
        else:
            admin.execute(drop)


def rehearse(src,dst):
    src.execute("""CREATE TABLE customer(id bigint PRIMARY KEY,name text);
        CREATE TABLE title(id bigint PRIMARY KEY,customer_id bigint REFERENCES customer,amount numeric(18,2),status text);
        ALTER TABLE customer REPLICA IDENTITY FULL; ALTER TABLE title REPLICA IDENTITY FULL;
        INSERT INTO customer VALUES (1,'Histórico');
        INSERT INTO title VALUES (1,1,10,'open');
        CREATE PUBLICATION lab_pub FOR TABLE customer,title""")
    dst.execute("""CREATE TABLE customer(company_id int,synced boolean,id bigint,name text,PRIMARY KEY(company_id,id));
        CREATE TABLE title(company_id int,synced boolean,id bigint,customer_id bigint,amount numeric(18,2),status text,
            PRIMARY KEY(company_id,id),FOREIGN KEY(company_id,customer_id) REFERENCES customer);
        CREATE TABLE checkpoint(pos pg_lsn NOT NULL);
        CREATE TABLE journal(pos pg_lsn,relation text,action text,id bigint);
        CREATE TABLE rejection(pos pg_lsn,reason text);
        INSERT INTO customer VALUES (2,false,1,'Agro'),(1,false,99,'Local')""")
    slot = 'lab_'+uuid4().hex
    try:
        with psycopg.connect(dbname=src.info.dbname,replication='database',autocommit=True) as repl:
            _,pos,snapshot,_ = repl.execute(f"CREATE_REPLICATION_SLOT {slot} LOGICAL pgoutput (SNAPSHOT 'export')").fetchone()
            with psycopg.connect(dbname=src.info.dbname) as copy:
                copy.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                copy.execute(sql.SQL('SET TRANSACTION SNAPSHOT {}').format(sql.Literal(snapshot)))
                src.execute("INSERT INTO customer VALUES(2,'Durante'); INSERT INTO title VALUES(2,2,5,'open')")
                with dst.transaction():
                    dst.execute('INSERT INTO checkpoint VALUES (%s)',(pos,))
                    for table,cols in TABLES.items():
                        for record in copy.execute(f'SELECT * FROM {table}'):
                            dst.execute(f"INSERT INTO {table} VALUES(1,true,{','.join(['%s']*len(cols))})",record)
                    assert dst.execute('SELECT count(*) FROM title').fetchone()==(1,)
        src.execute("UPDATE title SET amount=12,status='cancelled' WHERE id=1")
        src.execute("DELETE FROM title WHERE id=2; DELETE FROM customer WHERE id=2")
        src.execute("BEGIN; DELETE FROM title; ROLLBACK")
        drain(src,dst,slot,interrupt=True)
        with psycopg.connect(dbname=dst.info.dbname,autocommit=True) as restarted:
            drain(src,restarted,slot)
        assert dst.execute("SELECT id,amount,status FROM title").fetchall()==[(1,12,'cancelled')]
        assert dst.execute('SELECT count(*) FROM journal').fetchone()==(5,)
        src.execute("UPDATE title SET amount=20; INSERT INTO customer VALUES(99,'Conflito')")
        try:
            drain(src,dst,slot)
        except Conflict:
            pass
        else:
            raise AssertionError('Expected collision')
        assert dst.execute('SELECT amount FROM title').fetchone()==(12,)
        assert dst.execute('SELECT count(*) FROM rejection').fetchone()==(1,)
        assert dst.execute('SELECT name FROM customer WHERE NOT synced ORDER BY company_id').fetchall()==[('Local',),('Agro',)]
        assert src.execute('SELECT count(*) FROM customer').fetchone()==(2,)
        dst.execute('UPDATE customer SET id=100 WHERE company_id=1 AND id=99 AND NOT synced')
        drain(src,dst,slot)
        assert dst.execute('SELECT amount FROM title').fetchone()==(20,)
        assert dst.execute('SELECT count(*) FROM journal').fetchone()==(7,)
        print('OK snapshot, ordered replay, rollback, collision isolation and retry')
    finally:
        src.execute('SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots WHERE slot_name=%s AND database=current_database() AND NOT active',(slot,))


if __name__ == '__main__':
    if not __debug__ or os.environ.get('PGHOST')!='127.0.0.1' or os.environ.get('MVET_SYNTHETIC_CDC')!='1':
        raise SystemExit('Requires disposable local PostgreSQL with logical WAL')
    with psycopg.connect(dbname='postgres',autocommit=True) as admin, database(admin) as src, database(admin) as dst:
        rehearse(src,dst)
