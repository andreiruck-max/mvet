"""Read-only fingerprints for the staged company attribution migrations."""
import hashlib
from datetime import datetime, time
import json
from pathlib import Path

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction


DOMAINS = {
    'core', 'accounts', 'products', 'inventory', 'sales', 'purchases',
    'finance', 'expenses', 'commissions', 'crm', 'integrations', 'notifications',
    'reporting', 'auth',
}


class HistoryEncoder(DjangoJSONEncoder):
    def default(self, value):
        # Django's default JSON encoder truncates timestamps to milliseconds.
        # Preserve full database precision when proving history unchanged.
        if isinstance(value, (datetime, time)):
            return value.isoformat()
        return super().default(value)


def inventory():
    return {model._meta.label_lower: model for model in apps.get_models(include_auto_created=True)
            if model._meta.app_label in DOMAINS and model._meta.managed
            and not model._meta.proxy}


def fingerprint(model, fields, rows=None):
    digest = hashlib.sha256()
    count = 0
    if rows is None:
        rows = model._base_manager.all()
    for row in rows.order_by(model._meta.pk.attname).values_list(*fields).iterator(chunk_size=2000):
        encoded = json.dumps(row, cls=HistoryEncoder, sort_keys=True,
                             ensure_ascii=True, separators=(',', ':')).encode()
        digest.update(len(encoded).to_bytes(8, 'big'))
        digest.update(encoded)
        count += 1
    return {'fields': fields, 'count': count, 'sha256': digest.hexdigest()}


class Command(BaseCommand):
    help = 'Registra/compara histórico por hashes, sem alterar dados (somente PostgreSQL).'

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument('--baseline', type=Path)
        group.add_argument('--compare', type=Path)
        group.add_argument('--upgrade-baseline', type=Path, help='Baseline da cópia 2.0 antes de atribuir empresa.')

    def handle(self, *args, **options):
        if connection.vendor != 'postgresql':
            raise CommandError('A verificação exige PostgreSQL.')
        models = inventory()
        baseline = None
        if options['compare']:
            try:
                baseline = json.loads(options['compare'].read_text())
                if baseline['version'] not in (1, 2) or not baseline['models']:
                    raise ValueError()
                for label, record in baseline['models'].items():
                    if label not in models:
                        raise ValueError()
                    available = {f.attname for f in models[label]._meta.concrete_fields}
                    if not record['fields'] or not set(record['fields']) <= available:
                        raise ValueError()
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                raise CommandError('Baseline inválido ou schema histórico incompatível.')
        upgrade = bool(options.get('upgrade_baseline') or (baseline and baseline['version'] == 2))
        snapshot = {'version': 2 if upgrade else 1, 'models': {}}
        differences = []
        # One consistent database snapshot; no writes, trigger changes or migrations.
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            labels = sorted(baseline['models'] if baseline else models)
            for label in labels:
                model = models[label]
                fields = (baseline['models'][label]['fields'] if baseline else
                          sorted(f.attname for f in model._meta.concrete_fields))
                rows = model._base_manager.all()
                maximum = None
                if upgrade and label in ('auth.permission', 'core.company'):
                    # post_migrate seeds permissions; company foundation adds Agro at pk=2.
                    if baseline:
                        maximum = baseline['models'][label]['max_pk']
                        if label == 'core.company':
                            rows = rows.exclude(pk=2)
                        else:
                            rows = rows.filter(pk__lte=maximum)
                    else:
                        maximum = rows.order_by('-pk').values_list('pk', flat=True).first() or 0
                        if label == 'core.company' and rows.exclude(pk=1).exists():
                            raise CommandError('A cópia de origem deve conter somente a Mercadovet.')
                record = fingerprint(model, fields, rows)
                if maximum is not None:
                    record['max_pk'] = maximum
                snapshot['models'][label] = record
                if baseline and record != baseline['models'][label]:
                    differences.append(label)
                # Newly added ownership must attribute every historical row to Mercadovet.
                available = {f.attname for f in model._meta.concrete_fields}
                for owner_field in ('company_id', 'owning_company_id'):
                    if baseline and owner_field in available and owner_field not in fields:
                        if model._base_manager.exclude(**{owner_field: 1}).exists():
                            differences.append(label + ': empresa histórica diferente de Mercadovet')
        destination = options.get('upgrade_baseline') or options['baseline']
        if destination:
            try:
                with destination.open('x') as output:
                    json.dump(snapshot, output, ensure_ascii=True, sort_keys=True, indent=2)
            except OSError as exc:
                raise CommandError('Não foi possível criar o baseline; arquivo existente não será substituído.') from exc
            self.stdout.write(self.style.SUCCESS(f'Baseline criado: {len(snapshot["models"])} modelos.'))
        elif differences:
            raise CommandError('Divergências no histórico: ' + ', '.join(differences))
        else:
            self.stdout.write(self.style.SUCCESS(f'Histórico preservado: {len(snapshot["models"])} modelos; zero diferenças.'))
