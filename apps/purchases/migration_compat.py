"""Frozen PostgreSQL bridge for the purchases schema at MVet 2.0 PR 150."""
from copy import copy
from importlib import import_module

from django.db import migrations, models
from django.db.migrations.exceptions import IrreversibleError
from django.db.migrations.recorder import MigrationRecorder


SOURCE = {
    '0008_purchaseitem_difal_purchaseitem_fiscal_components_and_more',
    '0009_purchase_taxes_reviewed_and_more',
    '0010_purchaseitem_expense_date_and_more',
}


def from_legacy(editor):
    recorded = set(MigrationRecorder(editor.connection).migration_qs.filter(
        app='purchases', name__in=SOURCE).values_list('name', flat=True))
    if recorded and recorded != SOURCE:
        raise RuntimeError('Cópia incompleta do MVet 2.0. Atualize a cópia de origem até a PR 150.')
    return bool(recorded)


def check_fields(editor, model, fields):
    with editor.connection.cursor() as cursor:
        cursor.execute("""
            SELECT attname, format_type(atttypid, atttypmod), NOT attnotnull
            FROM pg_attribute WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped
        """, [model._meta.db_table])
        actual = {name: (kind, nullable) for name, kind, nullable in cursor}
    for field in fields:
        kind = field.db_type(editor.connection).replace('varchar(', 'character varying(').replace(', ', ',')
        if actual.get(field.column) != (kind, field.null):
            raise RuntimeError(f'Schema histórico incompatível: {model._meta.db_table}.{field.column}; '
                               f'esperado {(kind, field.null)}, encontrado {actual.get(field.column)}')


class LegacyOrigin:
    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        if from_legacy(schema_editor):
            raise IrreversibleError('Retorne ao checkpoint da cópia anterior à migração.')
        super().database_backwards(app_label, schema_editor, from_state, to_state)


class HistoricalField(LegacyOrigin, migrations.AddField):
    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        if from_legacy(schema_editor):
            model = to_state.apps.get_model(app_label, self.model_name)
            check_fields(schema_editor, model, [model._meta.get_field(self.name)])
        else:
            super().database_forwards(app_label, schema_editor, from_state, to_state)


class HistoricalCheck(LegacyOrigin, migrations.AddConstraint):
    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        if from_legacy(schema_editor):
            model = to_state.apps.get_model(app_label, self.model_name)
            # Replace the known legacy check atomically and validate every existing row.
            schema_editor.remove_constraint(model, self.constraint)
        super().database_forwards(app_label, schema_editor, from_state, to_state)


class HistoricalModel(LegacyOrigin, migrations.CreateModel):
    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        if not from_legacy(schema_editor):
            return super().database_forwards(app_label, schema_editor, from_state, to_state)
        model = to_state.apps.get_model(app_label, self.name)
        fields = [f for f in model._meta.local_fields if f.name != 'company']
        check_fields(schema_editor, model, fields)
        with schema_editor.connection.cursor() as cursor:
            keys = list(schema_editor.connection.introspection.get_constraints(cursor, model._meta.db_table).values())
        for field in fields:
            column_keys = [k for k in keys if k['columns'] == [field.column]]
            if field.primary_key and not any(k['primary_key'] for k in column_keys):
                raise RuntimeError(f'Chave primária histórica ausente: {field.column}')
            if field.unique and not any(k['unique'] for k in column_keys):
                raise RuntimeError(f'Unicidade histórica ausente: {field.column}')
            if field.many_to_one or field.one_to_one:
                target = field.target_field
                if not any(k['foreign_key'] == (target.model._meta.db_table, target.column) for k in column_keys):
                    raise RuntimeError(f'Chave estrangeira histórica ausente: {field.column}')
        owner = copy(model._meta.get_field('company'))
        owner.default = 1
        schema_editor.add_field(model, owner)
        for constraint in model._meta.constraints:
            if isinstance(constraint, models.UniqueConstraint):
                if not any(k['unique'] and k['columns'] == [model._meta.get_field(f).column for f in constraint.fields] for k in keys):
                    raise RuntimeError(f'Unicidade histórica ausente: {constraint.name}')
            else:
                schema_editor.add_constraint(model, constraint)


def bridge(original_name):
    original = import_module('apps.purchases.migrations.' + original_name).Migration
    adapters = {migrations.AddField: HistoricalField, migrations.CreateModel: HistoricalModel,
                migrations.AddConstraint: HistoricalCheck}
    operations = []
    for operation in original.operations:
        adapter = adapters.get(type(operation))
        if adapter:
            _, args, kwargs = operation.deconstruct()
            operation = adapter(*args, **kwargs)
        operations.append(operation)
    return operations
