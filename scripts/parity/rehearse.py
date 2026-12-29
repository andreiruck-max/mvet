"""CI fixture and comparisons. Run only against a new, disposable PostgreSQL database."""
import argparse
from datetime import date
from decimal import Decimal
import importlib.util
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
DAY = date(2026, 12, 2)


def seed():
    from apps.reporting.tests import ReportingFixture
    from apps.commissions import services as commissions
    from apps.commissions.models import Payee
    from apps.purchases import services as purchases
    from apps.purchases.models import Supplier
    from apps.purchases.expense_classification import correct
    fixture = ReportingFixture()
    fixture.setUp()
    from apps.integrations.models import BlingSchedule
    BlingSchedule.objects.create(kind='SALE', actor=fixture.actor, enabled=False,
                                 interval_hours=6, revision=3,
                                 cursor={'page': 2, 'status': 0})
    sale = fixture.confirmed()
    partner = Payee.objects.create(kind='PARTNER_PROFIT', name='Parceiro de teste', default_rate=Decimal(10))
    plan = commissions.create_plan(actor=fixture.actor, sale_id=sale.pk, payee_id=partner.pk, customer='Teste',
        rate=None, installments=[(DAY, sale.revenue)], key=uuid4(), reason='Ensaio sintético')
    commissions.receive(actor=fixture.actor, installment_id=plan.installments.get().pk,
        amount=sale.revenue, date=DAY, key=uuid4(), reason='Recebimento sintético')
    commissions.pay(actor=fixture.actor, payee_id=partner.pk, amount=Decimal('1.00'), date=DAY,
        period=DAY, method='PIX', key=uuid4(), reason='Pagamento sintético')
    fixture.pay(fixture.expense().title)
    purchase = purchases.save_draft(actor=fixture.actor,key=uuid4(),data=dict(
        supplier=Supplier.objects.create(legal_name='Fornecedor de teste'), document='NF-1',series='1',
        date=DAY, location=fixture.location,notes='',discount=Decimal(0),freight=Decimal(0),other_costs=Decimal(0),taxes_reviewed=True),
        items=[dict(moves_stock=False,name='Embalagem',product_id=None,category_id=fixture.category.pk,
                    quantity=Decimal(1),unit_cost=Decimal(20),st=Decimal(5),expense_date=DAY)],
        installments=[(DAY,Decimal(20),'')])
    purchases.confirm_and_receive(actor=fixture.actor,purchase_id=purchase.pk,revision=purchase.revision,date=DAY)
    tax = purchases.create_tax_obligation(actor=fixture.actor,purchase_id=purchase.pk,kind='ST',
        counterparty='Credor sintético',due_date=DAY)
    fixture.pay(tax)
    correct(actor=fixture.actor,item_id=purchase.items.get().pk,category=fixture.fin_category,
            competence=DAY,revision=0,reason='Correção sintética')
    if os.environ.get('CHECK_CDC_SCHEMA') == '1':
        from bling_copy_scenario import exercise_copy
        exercise_copy(fixture)


def metrics():
    from apps.products.models import Product
    from apps.inventory.models import StockBalance
    from apps.finance.selectors import cash_summary
    from apps.reporting.selectors import dre
    from apps.commissions.services import balance
    from apps.commissions.models import Payee
    from apps.reporting.datasets import build
    from django.contrib.auth.models import User
    from django.http import QueryDict
    data = dict(start=DAY,end=DAY)
    report = dre(data)
    actor = User.objects.get(username='owner')
    query = QueryDict('', mutable=True)
    query.update(dict(start=DAY.isoformat(),end=DAY.isoformat(),status='all'))
    stock = StockBalance.objects.order_by('product__sku', 'location_id').values_list(
        'product__sku', 'location_id', 'quantity', 'value', 'average_cost')
    exports = {}
    for kind in ('cash', 'titles', 'expenses', 'sales', 'purchases', 'stock', 'dre', 'dashboard'):
        filters = query.copy()
        if kind not in ('titles', 'expenses', 'cash'):
            filters.pop('status')
        dataset = build(kind, actor, filters)
        exports[kind] = dict(headers=dataset.headers, rows=dataset.rows, totals=dataset.totals)
    return dict(products=Product.objects.count(), stock=list(stock),
                dre={key: report[key] for key in ('sales','expenses','ebitda','result','financial')},
                cash=cash_summary(DAY, DAY), partner=balance(Payee.objects.get()), exports=exports)


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=['source','target'])
    parser.add_argument('evidence', type=Path)
    args = parser.parse_args()
    # Import the models and services from the selected checkout, including the operational source.
    sys.path.insert(0, os.getcwd())
    os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings')
    import django
    django.setup()
    from django.db import connection, transaction
    from django.core.management import call_command
    with connection.cursor() as cursor:
        cursor.execute('SELECT current_database()')
        if cursor.fetchone()[0] != 'test_mvet_history':
            raise RuntimeError('O ensaio exige o banco descartável test_mvet_history.')
    baseline = args.evidence / 'history.json'
    output = args.evidence / 'metrics.json'
    with patch('django.utils.timezone.localdate', return_value=DAY):
        if args.phase == 'source':
            from coverage_schema import source_schema
            (args.evidence / 'schema.json').write_text(json.dumps(source_schema()))
            with transaction.atomic():
                seed()
            path = ROOT / 'apps/core/management/commands/check_company_history.py'
            spec = importlib.util.spec_from_file_location('history_command', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            call_command(module.Command(), upgrade_baseline=baseline)
            with output.open('x', encoding='utf-8') as file:
                json.dump(metrics(),file,default=str,sort_keys=True)
        else:
            if os.environ.get('CHECK_CDC_SCHEMA') == '1':
                from scripts.parity.coverage_schema import check
                check(json.loads((args.evidence / 'schema.json').read_text()))
                from bling_copy_scenario import verify_upgrade
                verify_upgrade()
            call_command('check_company_history',compare=baseline)
            actual = json.loads(json.dumps(metrics(),default=str))
            expected = json.loads(output.read_text())
            if actual != expected:
                raise RuntimeError('Indicadores divergentes: '+', '.join(k for k in actual if actual[k]!=expected[k]))
            print('Indicadores e exportações coincidem com a origem.')


if __name__ == '__main__':
    run()
