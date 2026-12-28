"""Restart only the disposable PostgreSQL container created by the CDC CI job."""
import os
import subprocess
import time

import psycopg
from django.db import connection, transaction

from .tax_feed import guard


def measure(src, slot, phase):
    row = src.execute("""SELECT pg_postmaster_start_time(), confirmed_flush_lsn::text,
        pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)::bigint, wal_status, pg_wal_lsn_diff(restart_lsn,'0/0')
        FROM pg_replication_slots WHERE database=current_database() AND slot_name=%s
        AND plugin='pgoutput' AND NOT active""", (slot,)).fetchone()
    if not row or row[2] is None or row[3] not in ('reserved', 'extended'):
        raise RuntimeError('Synthetic slot unavailable')
    print(f'CDC {phase}: WAL distance={row[2]} bytes, status={row[3]}', flush=True)
    return row


def restart(src, admin):
    with transaction.atomic():
        guard()
    if (not src.info.dbname.startswith('test_mvet_cdc_') or src.info.host != '127.0.0.1'
            or os.environ.get('BLING_NETWORK_ENABLED') != '0'):
        raise RuntimeError('Disposable source required')
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        return False
    if src.info.port != 56320 or os.environ.get('GITHUB_WORKFLOW') != 'MVet 3 CDC laboratory':
        raise RuntimeError('Unexpected CI environment')
    query = 'SELECT system_identifier FROM pg_control_system()'
    expected = str(src.execute(query).fetchone()[0])
    container = subprocess.check_output(
        ['docker', 'inspect', '--format', '{{.Id}}', 'synthetic-cdc'], text=True, timeout=10).strip()
    actual = subprocess.check_output(
        ['docker', 'exec', container, 'psql', '-U', 'postgres', '-Atc', query],
        text=True, timeout=10).strip()
    if actual != expected:
        raise RuntimeError('Wrong PostgreSQL cluster')
    connection.close()
    src.close()
    admin.close()
    subprocess.run(['docker', 'restart', container], check=True, timeout=60)
    for _ in range(60):
        try:
            with psycopg.connect(dbname='postgres', connect_timeout=2) as probe:
                if str(probe.execute(query).fetchone()[0]) != expected:
                    raise RuntimeError('PostgreSQL cluster changed')
                return True
        except psycopg.OperationalError:
            time.sleep(1)
    raise RuntimeError('Synthetic PostgreSQL did not recover')
