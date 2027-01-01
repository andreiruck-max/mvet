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
    if os.environ.get("CHECK_CDC_SCHEMA") == "1":
        fixture.company.cutover_date = date(2026,9,15)
        fixture.company.save(update_fields=["cutover_date"])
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


def inventory_evidence(source):
    """Compare projections on the same disposable copy before and after migration."""
    from django.contrib.auth.models import User
    from apps.inventory.history import position, restore
    from apps.inventory.models import InventorySnapshot
    from apps.core.models import Company
    from apps.inventory.services import execute
    from apps.products.models import Product
    from apps.inventory.models import StockLocation
    actor = User.objects.get(username='owner')
    product = Product.objects.get(sku='HIST-REF') if not source else Product.objects.create(sku='HIST-REF',name='Referência')
    location = StockLocation.objects.order_by('pk').first()
    start = Company.objects.get(pk=1).cutover_date
    days = [start,date(2026,9,30),date(2026,10,31),date(2026,11,30),date(2026,12,31),date(2027,1,5)]
    if source:
        for index,qty,cost in [(0,100,10),(2,50,16),(2,30,None),(3,80,17),(4,40,None),(5,100,20)]:
            execute(actor=actor,key=uuid4(),kind='RECEIPT' if cost else 'ISSUE',date=days[index],
                    product_id=product.pk,location_id=location.pk,quantity=Decimal(qty),
                    cost=Decimal(cost) if cost else None,reason='Referência de inventário')
        product.active = False
        product.save(update_fields=['active'])
    results = []
    for day in days:
        filters = dict(day=day,mode='detail',signs=['positive','negative','zero'])
        data = position(actor,filters)
        if not source:
            from apps.inventory.history_group import consolidate
            from django.db import transaction
            with transaction.atomic():
                agro, _ = Company.objects.get_or_create(pk=2, defaults={'name':'Agro sintética'})
                group = consolidate([Company.objects.get(pk=1), agro], filters, True)
                def cells(report):
                    return sorted(tuple(r[k] for k in ('sku','location_id','quantity','cost','value','count','active'))
                                  for r in report['detail'])
                if cells(group) != cells(data) or group['net'] != data['net'] or group['agro'] or group['elimination']:
                    raise RuntimeError(f'Inventário do Grupo diverge da titular em {day}')
                transaction.set_rollback(True)
        if day==days[4] and source:
            for _ in range(2):
                position(actor,filters,save=True)
        active = dict(Product.objects.values_list('sku','active'))
        rows = [[active[r['sku']]] + [r[k] for k in ('sku','location_id','quantity','cost','value','count','alerts')]
                for r in data['detail']]
        results.append([day,sorted(rows),data['negative'],data['net'],data['warnings']])
    for saved in InventorySnapshot.objects.order_by('pk'):
        restored = restore(saved,actor)
        results.append([saved.pk,saved.version,saved.digest,restored['net']])
    return json.loads(json.dumps(results,default=str))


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
                if os.environ.get('CHECK_CDC_SCHEMA') == '1':
                    with patch('django.utils.timezone.localdate', return_value=date(2027,1,5)):
                        evidence = inventory_evidence(True)
                        (args.evidence / 'inventory.json').write_text(json.dumps(evidence))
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
            if (args.evidence / 'inventory.json').exists():
                with patch('django.utils.timezone.localdate', return_value=date(2027,1,5)):
                    if inventory_evidence(False) != json.loads((args.evidence / 'inventory.json').read_text()):
                        raise RuntimeError('Divergência de inventário por data, SKU, depósito ou versão.')
            actual = json.loads(json.dumps(metrics(),default=str))
            expected = json.loads(output.read_text())
            if actual != expected:
                raise RuntimeError('Indicadores divergentes: '+', '.join(k for k in actual if actual[k]!=expected[k]))
            print('Indicadores e exportações coincidem com a origem.')


if __name__ == '__main__':
    run()
