"""Compare application column names only. This is not a production readiness check."""
import json
from pathlib import Path


def source_schema():
    from django.apps import apps
    from django.db import connection
    result = {}
    with connection.cursor() as cursor:
        for model in apps.get_models(include_auto_created=True):
            meta = model._meta
            if not meta.app_config.name.startswith('apps.') or not meta.managed or meta.proxy:
                continue
            cursor.execute("""SELECT attname FROM pg_attribute
                WHERE attrelid=%s::regclass AND attnum>0 AND NOT attisdropped ORDER BY attnum""",
                [meta.db_table])
            result[meta.db_table] = [name for name, in cursor.fetchall()]
            if not result[meta.db_table]:
                raise RuntimeError('Tabela sem colunas: ' + meta.db_table)
    return result


def contracts():
    from .tax_feed import CONTRACT, TABLES, CATALOG, LEDGER, SALES
    return CONTRACT | TABLES | CATALOG | LEDGER | SALES


def review(schema, mapped, pending):
    overlap = mapped.keys() & pending.keys()
    expected = pending | mapped
    changed = [name for name in schema.keys() & expected.keys()
               if sorted(schema[name]) != sorted(expected[name])]
    problems = {
        'sem classificação': schema.keys() - expected.keys(),
        'ausentes na origem': expected.keys() - schema.keys(),
        'colunas divergentes': changed,
        'classificação duplicada': overlap,
    }
    errors = [f"{label}: {', '.join(sorted(names))}" for label, names in problems.items() if names]
    if errors:
        raise ValueError(' | '.join(errors))


def check(schema):
    from .sales_feed import destination
    mapped = contracts()
    pending = json.loads(Path(__file__).with_name('pending_tables.json').read_text())
    review(schema, mapped, pending)
    archived = sorted(name for name in mapped if destination(name) != name)
    reordered = sorted(name for name in mapped if list(mapped[name]) != schema[name])
    print(f'CDC de laboratório: {len(schema)} tabelas, {len(mapped)} contratos, '
          f'{len(archived)} destinos de arquivo, {len(pending)} pendentes.')
    print('Arquivos isolados:', ', '.join(archived))
    print('Ordem física diferente:', ', '.join(reordered) or 'nenhuma')
    print('Sem contrato:', ', '.join(sorted(pending)))
