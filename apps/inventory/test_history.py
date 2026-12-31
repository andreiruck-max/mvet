from datetime import date, timedelta
from decimal import Decimal as D
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile
from uuid import uuid4

from django.contrib.auth.models import User, Permission
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.test import TestCase
from django.urls import reverse as url
from apps.products.models import Product
from apps.purchases.tests import Fixture as PurchaseFixture
from .history import position, restore
from .models import StockBalance, StockMovement, InventorySnapshot
from .services import reverse
from .tests import StockFixtures, DAY


def filters(day,**kw):
    return dict(dict(day=day,mode='summary',signs=['positive','negative']),**kw)


class InventoryReportTests(StockFixtures,TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.actor)
        self.url = url('inventory_report')

    def report(self,day=DAY,**kw):
        return position(self.actor,filters(day,**kw))

    def test_month_ends_and_future_purchase(self):
        oct_end,nov_end,dec_end,jan = [date.fromisoformat(s) for s in
            ('2026-10-31','2026-11-30','2026-12-31','2027-01-05')]
        with patch('django.utils.timezone.localdate',return_value=jan):
            self.op('OPENING',quantity=D(100),cost=D(10))
            self.op(date=oct_end,quantity=D(50),cost=D(16))
            self.op('ISSUE',date=oct_end,quantity=D(30))
            self.op(date=nov_end,quantity=D(80),cost=D(17))
            self.op('ISSUE',date=dec_end,quantity=D(40))
            self.op(date=jan,quantity=D(100),cost=D(20))
            for day,q,c,v in [(oct_end,120,12,1440),(nov_end,200,14,2800),(dec_end,160,14,2240)]:
                row, = self.report(day)['summary']
                self.assertEqual((row['quantity'],row['cost'],row['value']),(q,c,v))
            self.assertEqual(self.report(jan)['net'],4240)

    def test_transfer_inactive_local_cost_and_reversal(self):
        self.op('OPENING')
        self.op('TRANSFER',target_location_id=self.full.pk,quantity=D(3))
        tomorrow=DAY+timedelta(days=1)
        change=self.op('REVALUE',location_id=self.full.pk,date=tomorrow,quantity=D(0),cost=D('6.123456'))
        reverse(actor=self.actor,operation_id=change.pk,date=tomorrow+timedelta(days=1),key=uuid4(),reason='Estorno')
        self.full.active=False
        self.full.save()
        Product.objects.filter(pk=self.p.pk).update(active=False)
        self.op(product_id=Product.objects.create(sku='NEW',name='Novo').pk,date=tomorrow)
        Product.objects.create(sku='KIT',name='Virtual',kind='KIT')
        self.assertEqual(self.report()['net'],50)
        self.assertEqual(self.report(tomorrow,sku=self.p.sku)['net'],D('53.370368'))
        self.assertEqual(self.report(tomorrow,location=self.full.pk)['net'],D('18.370368'))
        self.assertEqual(self.report(tomorrow,sku=self.p.sku)['summary'][0]['cost'],D('5.337037'))
        current=self.report(DAY+timedelta(days=5))
        self.assertEqual({(r['id'],r['location_id'],r['quantity'],r['value'],r['cost']) for r in current['detail']},
                         set(StockBalance.objects.values_list('product_id','location_id','quantity','value','average_cost')))

    def test_limits_and_missing_history(self):
        with self.assertRaises(ValidationError):
            self.report()
        self.op()
        self.assertTrue(self.report()['warnings'])
        for day in (DAY-timedelta(days=1),DAY+timedelta(days=6)):
            self.assertEqual(self.client.get(self.url,{'day':day,'export':'xlsx'}).status_code,400)
        StockBalance.objects.update(value=D(555))
        self.assertIn('Histórico',str(self.report()['summary'][0]['alerts']))

    def test_snapshot_reissue_and_access(self):
        self.op('OPENING')
        self.assertContains(self.client.get(self.url),'Salvar posição de estoque')
        self.assertContains(self.client.get(self.url),'id="id_day"',count=1)
        params=filters(DAY)
        response=self.client.post(self.url,dict(params,save='yes'))
        saved=InventorySnapshot.objects.get()
        link=url('inventory_saved',args=[saved.pk])
        self.assertRedirects(response,link)
        self.op()
        new=position(self.actor,params,save=True)
        self.assertEqual((new.version,restore(saved,self.actor)['net'],self.report()['net']),(2,50,100))
        with self.assertRaises(DatabaseError),transaction.atomic():
            InventorySnapshot.objects.filter(pk=saved.pk).update(payload={})
        for fmt in ('xlsx','pdf'):
            r=self.client.get(link,{'export':fmt})
            self.assertTrue(r.content.startswith(b'PK' if fmt=='xlsx' else b'%PDF'))
        user=User.objects.create_user('physical')
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url).status_code,403)
        user.user_permissions.add(*Permission.objects.filter(codename__in=['view_stock','export_stock']))
        self.assertNotContains(self.client.get(self.url),'Custo médio')
        self.assertEqual(self.client.get(link).status_code,403)
        self.assertEqual(self.client.post(self.url,dict(params,save='yes')).status_code,403)
        with ZipFile(BytesIO(self.client.get(self.url,{'export':'xlsx'}).content)) as book:
            raw=b''.join(book.read(n) for n in book.namelist())
            self.assertNotIn(b'Custo',raw)
            self.assertNotIn(b'Valor total',raw)
        self.assertEqual(StockMovement.objects.count(),2)

    def test_pagination_and_numeric_export(self):
        self.op('OPENING',cost=D('0'))
        for i in range(81):
            self.op(product_id=Product.objects.create(sku=f'T{i:03}',name='Produto').pk)
        self.assertEqual(len(self.client.get(self.url).context['page']),80)
        with ZipFile(BytesIO(self.client.get(self.url,{'export':'xlsx'}).content)) as book:
            xml=book.read('xl/worksheets/sheet2.xml')
            self.assertIn(b'T080',xml)
            self.assertIn(b'<v>50.000000</v>',xml)
            self.assertIn(b'Custo zerado',book.read('xl/worksheets/sheet4.xml'))
        self.assertEqual(self.report()['net'],4050)


class AcquisitionTests(PurchaseFixture,TestCase):
    def test_bonus_and_freight(self):
        self.received(items=[(self.product.pk,D(1),D(0)),(self.product.pk,D(5),D(10))],
                      freight=D(5),other_costs=D(2),installments=[(self.date,D(57),'')])
        result=position(self.admin,filters(self.date))
        self.assertEqual((result['summary'][0]['quantity'],result['net']),(6,57))


from django.test import TransactionTestCase
from apps.sales.tests import Fixture as SalesFixture


class LedgerTests(SalesFixture, TestCase):
    def test_previous_sale_negative_then_receipt_variance(self):
        from django.utils import timezone
        day = timezone.localdate()
        self.confirmed(items=[(self.product.pk,D(12))])
        with patch('django.utils.timezone.localdate',return_value=day+timedelta(days=1)):
            movement = self.receive(self.product,D(3),D(8)).movements.get()
            self.assertEqual(movement.cost_variance,6)
            self.assertEqual(position(self.actor,filters(day))['net'],-10)
            self.assertEqual(position(self.actor,filters(day+timedelta(days=1)))['net'],8)

    def test_compensating_locations_and_later_cancellation(self):
        from django.utils import timezone
        from apps.sales.services import cancel
        from .models import StockLocation
        from .services import execute
        day = timezone.localdate()
        sale = self.confirmed(items=[(self.product.pk,D(20))])
        full = StockLocation.objects.create(name='Full Mercado Livre',active=True)
        execute(actor=self.actor,key=uuid4(),kind='RECEIPT',date=day,reason='Entrada Full',
                product_id=self.product.pk,location_id=full.pk,quantity=D(10),cost=D(9))
        with patch('django.utils.timezone.localdate',return_value=day+timedelta(days=1)):
            cancel(actor=self.actor,sale_id=sale.pk,reason='Cancelamento posterior')
            data = position(self.actor,filters(day))
            self.assertEqual((data['positive'],data['losses'],data['net'],data['negative']),(90,-50,40,1))
            self.assertIsNone(data['summary'][0]['cost'])
            self.assertEqual(position(self.actor,filters(day+timedelta(days=1)))['net'],140)


class SimultaneousReport(StockFixtures,TransactionTestCase):
    def test_consistent_transfer(self):
        from concurrent.futures import ThreadPoolExecutor
        from django.db import connections
        from threading import Event
        transfer_started = Event()
        self.op('OPENING')

        def read():
            try:
                transfer_started.set()
                return position(self.actor,filters(DAY))
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                self.op('TRANSFER',target_location_id=self.full.pk,quantity=D(3))
                future=pool.submit(read)
                self.assertTrue(transfer_started.wait(5))
            self.assertEqual(future.result(timeout=10)['deposits'],{'Loja':35,'Full':15})
