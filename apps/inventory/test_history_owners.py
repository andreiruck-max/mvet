from datetime import date
from decimal import Decimal as D
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.company_context import CompanyScope
from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from .history import position, restore
from .models import InventorySnapshot, StockMovement, StockOperation
from .services import _apply
from .test_history import filters
from .tests import DAY, StockFixtures


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class OwnerHistory(StockFixtures, TestCase):
    def setUp(self):
        super().setUp()
        Company.objects.filter(pk=1).update(name='Mercadovet sintética', cnpj='11111111000100')
        Company.objects.update_or_create(pk=2,defaults=dict(name='MVet Agro sintética',active=True,cnpj='22222222000100'))
        self.client.force_login(self.actor)
        self.url = reverse('inventory_report')

    def select(self, owner):
        self.actor._mvet_company_scope = CompanyScope((owner,)) if owner else CompanyScope((1,2), True)
        session = self.client.session
        session['company_selection'] = str(owner or 'group')
        session.save()

    def test_reference_two_owners(self):
        oct,nov,dec,jan = [date.fromisoformat(d) for d in ('2026-10-31','2026-11-30','2026-12-31','2027-01-05')]
        with patch('django.utils.timezone.localdate',return_value=jan):
            for owner in (1,2):
                self.select(owner)
                self.op('OPENING',company_id=owner,quantity=D(100),cost=D(10))
                self.op(company_id=owner,date=oct,quantity=D(50),cost=D(16))
                self.op('ISSUE',company_id=owner,date=oct,quantity=D(30))
                self.op(company_id=owner,date=nov,quantity=D(80),cost=D(17))
                self.op('ISSUE',company_id=owner,date=dec,quantity=D(40))
                self.op(company_id=owner,date=jan,quantity=D(100),cost=D(20))
                for day,q,c,v in [(oct,120,12,1440),(nov,200,14,2800),(dec,160,14,2240),(jan,260,D('16.307692'),4240)]:
                    row, = position(self.actor,filters(day))['summary']
                    self.assertEqual((row['quantity'],row['cost'],row['value']),(q,c,v))
                    self.select(None)
                    group, = position(self.actor,filters(day))['summary']
                    self.assertEqual((group['quantity'],group['cost'],group['value']),(owner*q,c,owner*v))
                    self.select(owner)

    def test_depots_versions_and_exports(self):
        for owner, qty, cost in [(1,60,10),(2,40,12)]:
            self.select(owner)
            self.op(company_id=owner,quantity=D(qty),cost=D(cost))
            self.op(company_id=owner,location_id=self.full.pk,quantity=D(3),cost=D(5))
        start = StockMovement.objects.count()
        for owner in (1,2,None):
            self.select(owner)
            data = filters(DAY,location=self.loc.pk,mode='cells' if not owner else 'detail')
            saved = position(self.actor,data,True)
            self.assertEqual(saved.version,1)
            self.assertEqual(restore(saved,self.actor)['net'], {1:600,2:480,None:1080}[owner])
            if not owner:
                self.assertEqual(restore(saved,self.actor)['summary'][0]['cost'],D('10.8'))
            link = reverse('inventory_saved',args=[saved.pk])
            for fmt in ('pdf','xlsx'):
                response=self.client.get(link,{'export':fmt})
                self.assertEqual(response.status_code,200)
                if fmt=='xlsx':
                    with ZipFile(BytesIO(response.content)) as book:
                        self.assertEqual(len([i for i in book.namelist() if i.startswith('xl/worksheets/sheet')]),4 if owner else 7)
                        if owner:
                            self.assertNotIn((b'22222222000100' if owner==1 else b'11111111000100'),book.read('xl/worksheets/sheet1.xml'))
                else:
                    self.assertTrue(response.content.startswith(b'%PDF'))
            self.assertEqual(position(self.actor,data,True).version,2)
        self.select(1)
        self.assertEqual(self.client.get(link).status_code,404)
        with self.assertRaises(PermissionDenied):
            restore(saved,self.actor)
        with self.assertRaises(DatabaseError), transaction.atomic():
            InventorySnapshot.objects.filter(pk=saved.pk).delete()
        self.assertEqual(StockMovement.objects.count(),start)

    def test_negative_and_residual(self):
        self.op(quantity=D(10),cost=D(5))
        self.select(None)
        for kind,qty,value in [('REVALUE',0,0),('SALE_OUT',-2,-14),('SALE_OUT',-8,-56)]:
            self.select(2)
            op=StockOperation.objects.create(company_id=2,key=uuid4(),actor=self.actor,date=DAY,
                                              kind=kind,reason='Teste negativo',fingerprint='syn')
            self.p.refresh_from_db()
            _apply(op,self.p,self.loc,D(qty),D(value),unit_cost=D(7) if not qty else None)
            if qty:
                self.select(None)
                result = position(self.actor,filters(DAY))
                self.assertEqual(result['quantity'],8 if qty==-2 else 0)
                self.assertEqual(result['negative'],1)
                self.assertIn('custo provisório',str(result['summary']))
        self.assertIsNone(result['summary'][0]['cost'])
        self.assertEqual(result['net'],-20)

    def test_scope_and_revocation(self):
        self.op()
        user=User.objects.create_user('agro-history')
        grant=UserCompanyAccess.objects.create(user=user,company_id=2,can_view_group=True,
            rules={'core.view_stock':True})
        self.client.force_login(user)
        self.select(2)
        self.assertEqual(self.client.get(self.url,dict(export='xlsx')).status_code,403)
        self.assertNotContains(self.client.get(self.url), 'Mercadovet sintética')
        self.assertEqual(self.client.post(self.url,dict(inventory_company='1')).status_code,409)
        self.select(None)
        self.assertEqual(self.client.get(self.url).status_code,403)
        self.select(2)
        grant.active=False
        grant.save()
        self.assertEqual(self.client.get(self.url).status_code,403)

    def test_group_only_agro_and_physical_mismatch(self):
        from apps.products.models import Product
        self.select(2)
        self.op(company_id=2)
        self.select(None)
        self.assertEqual(position(self.actor,filters(DAY))['net'],50)
        Product.objects.filter(pk=self.p.pk).update(quantity=11,value=55)
        warnings = str(position(self.actor,filters(DAY))['warnings'])
        self.assertIn('estoque físico diverge',warnings)
        self.assertIn('valor patrimonial diverge',warnings)
        self.p.refresh_from_db()
        self.assertEqual((self.p.quantity,self.p.value),(11,55))

    def test_high_volume_constant_queries(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from apps.products.models import Product
        self.op('OPENING')
        self.select(None)
        with CaptureQueriesContext(connection) as baseline:
            position(self.actor,filters(DAY))
        from .models import StockBalance
        items = Product.objects.bulk_create([Product(sku=f'V{i}',name='Carga',quantity=10,value=50,
                                                      average_cost=5) for i in range(1000)])
        StockBalance.objects.bulk_create([StockBalance(product=item,location=self.loc,quantity=10,
                                                       value=50,average_cost=5) for item in items])
        op = StockOperation.objects.get()
        sample = StockMovement.objects.get()
        def movement(item):
            from copy import copy
            row = copy(sample)
            row.pk = None
            row.product = item
            row.operation = op
            return row
        StockMovement.objects.bulk_create([movement(item) for item in items])
        with CaptureQueriesContext(connection) as queries:
            result = position(self.actor,filters(DAY))
        self.assertLessEqual(len(queries),len(baseline)+2)
        self.assertEqual(result['skus'],1001)
        self.assertEqual(result['quantity'],10010)
