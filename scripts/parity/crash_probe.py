"""Terminate only a disposable child reader at the destination commit boundary."""
import os
import subprocess
import sys


def interrupt(database, slot, phase):
    from django.db import connection
    target = connection.settings_dict['NAME']
    if not target.startswith('test_') or os.environ.get('MVET_SYNTHETIC_CDC') != '1':
        raise RuntimeError('Synthetic destination required')
    result = subprocess.run(
        [sys.executable, '-m', 'scripts.parity.crash_probe', database, slot, phase],
        env={**os.environ, 'DJANGO_SETTINGS_MODULE': 'config.settings', 'POSTGRES_DB': target},
        timeout=90, check=False)
    if result.returncode != {'before': 81, 'after': 82}[phase]:
        raise AssertionError(f'Unexpected reader exit {result.returncode} at {phase}')


def child(database, slot, phase):
    import django
    from unittest.mock import patch
    django.setup()
    from django.db import transaction
    from .worker import cycle

    register = transaction.on_commit

    def intercept(callback, *args, **kwargs):
        if callback.__module__ == 'scripts.parity.tax_feed' and callback.__name__ == 'acknowledge':
            if phase == 'before':
                os._exit(81)
            if phase == 'after':
                return register(lambda: os._exit(82))
        return register(callback, *args, **kwargs)

    with patch.object(transaction, 'on_commit', intercept):
        cycle(database, slot)


if __name__ == '__main__':
    child(*sys.argv[1:])
