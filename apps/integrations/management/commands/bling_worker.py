import signal
from threading import Event
from time import monotonic
from django.core.management.base import BaseCommand
from django.db import close_old_connections, connections
from apps.finance.due_payments import tick as payment_tick
from apps.integrations.scheduling import tick
from apps.integrations.bank_services import refresh_accounts, tick as bank_tick


class Command(BaseCommand):
    help = 'Executa a busca periódica de notas Bling em processo separado; nunca confirma documentos.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true')

    def handle(self, *args, **options):
        stop = Event()
        if not options['once']:
            signal.signal(signal.SIGTERM, lambda *_: stop.set())
            signal.signal(signal.SIGINT, lambda *_: stop.set())
        next_cycle = next_banks = 0
        while not stop.is_set():
            bank_work = False
            if monotonic() >= next_cycle:
                runners = (payment_tick, bank_tick, tick)
                next_cycle = monotonic() + 10
            else:
                runners = (bank_tick,)
            if monotonic() >= next_banks:
                runners = (refresh_accounts, *runners)
                next_banks = monotonic() + 60
            for runner in runners:
                close_old_connections()
                try:
                    processed = runner()
                    if runner is bank_tick:
                        bank_work = processed
                except Exception:
                    # No credentials, payloads or customer data in container logs.
                    connections.close_all()
                    self.stderr.write('Busca automática indisponível; nova tentativa em 10 segundos. Confira banco, migrações e configuração.')
                    if options['once']:
                        raise
            if options['once']:
                return
            stop.wait(min(1 if bank_work else 10, max(0, next_cycle - monotonic())))
