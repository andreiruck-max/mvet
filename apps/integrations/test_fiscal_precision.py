from decimal import Decimal as D
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.finance.models import FinancialTitle, FinancialEntry
from apps.purchases import services as purchases
from apps.purchases.models import Supplier
from apps.sales.tests import Fixture
from . import bling, bulk, purchase_services
from .models import BlingConnection, PurchaseImportIssue, PurchaseInvoiceImport
from .test_purchase_import import incoming, SUPPLIER
from .tests import ISSUER


class FiscalPrecisionTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        self.connection = BlingConnection.objects.create(pk=1, issuer=ISSUER, tokens='synthetic')
        self.supplier = Supplier.objects.create(legal_name='Fornecedor sintético', document=SUPPLIER)
        self.today = timezone.localdate()
        self.doc = incoming(id=27687902483, numero='034983', serie='10',
                            chaveAcesso='412609'+SUPPLIER+'550100000349831000000019',
                            valorNota='1363.96', parcelas=[dict(data=str(self.today), valor='1363.96')])
        item = self.doc['itens'][0]
        self.doc['itens'] = [dict(item, codigo=code, quantidade=qty, valor=price) for code, qty, price in
                             [('970', 6, '102.3066666667'), ('', 4, '67.0875'), ('974', 10, '48.177')]]

    def draft(self, total):
        row = purchase_services.stage(actor=self.actor, connection=self.connection, payload=self.doc)
        return purchase_services.create_draft(actor=self.actor, invoice_id=row.pk, revision=row.revision,
            supplier=self.supplier, location=self.location, products=[self.product]*len(self.doc['itens']),
            discount=D(0), freight=D(0), other_costs=D(0),
            installments=[(self.today,D(total),'')], reviewed=True)

    def test_fiscal_invoice_and_stock(self):
        purchase = self.draft('1363.96')
        self.assertEqual(purchase.total, D('1363.96'))
        first = purchase.items.order_by('pk').first()
        self.assertEqual(first.unit_cost, D('102.306667'))
        self.assertEqual(first.fiscal_components['fiscal_price'], '102.3066666667')
        self.assertEqual(first.subtotal, D('613.84'))
        self.assertEqual(bulk.filtered_rows('PURCHASE', {'q':'034983', 'status':'imported'}).count(), 1)
        purchase = purchases.confirm(actor=self.actor, purchase_id=purchase.pk, revision=purchase.revision)
        purchases.receive(actor=self.actor, purchase_id=purchase.pk, date=self.today, revision=purchase.revision)
        self.assertEqual(FinancialTitle.objects.get().amount, purchase.total)
        self.product.refresh_from_db()
        self.assertEqual(self.product.value, D('1413.96'))
        self.assertFalse(FinancialEntry.objects.exists())

    def test_large_quantity_and_real_difference(self):
        self.doc['itens'] = [dict(self.doc['itens'][0], quantidade=100000, valor='1.2345675000')]
        self.doc['valorNota'] = '123456.80'
        with self.assertRaises(ValidationError):
            self.draft('123456.80')
        self.doc['valorNota'] = '123456.75'
        self.doc['parcelas'][0]['valor'] = '123456.75'
        line = self.draft('123456.75').items.get()
        self.assertEqual(line.unit_cost, D('1.234568'))
        self.assertEqual(line.fiscal_components['rounding_delta'], '-0.05')
        self.assertEqual(line.allocated_total, D('123456.75'))

    def query(self, **kwargs):
        return bling.sync_page(actor=self.actor, start=self.today, end=self.today,
                               kind='PURCHASE', source_status=7, **kwargs)

    def test_individual_retry_and_duplicates(self):
        bad = dict(self.doc, itens=[dict(self.doc['itens'][0], valor='1.12345678901')])
        with patch.object(bling, 'read', side_effect=[{'data':[bad, incoming()]}, {'data':bad}, {'data':incoming()}]):
            run = self.query()
        self.assertEqual((run.processed, run.errors, run.message), (1, 1, ''))
        issue = PurchaseImportIssue.objects.get()
        for part in ('034983', 'Fornecedor sintético', '970', 'valor'):
            self.assertIn(part, issue.message)
        self.client.force_login(self.actor)
        self.assertContains(self.client.get(reverse('bling_purchase_queue')), 'Reprocessar nota')
        with patch.object(bling, 'read', return_value={'data':self.doc}) as read:
            result = self.client.post(reverse('bling_purchase_query'), dict(start=self.today, end=self.today,
                page=1, source_status=7, external_id=issue.external_id))
            self.assertEqual(result.json()['errors'], 0)
            self.assertEqual(read.call_args.args[0], '/nfe/27687902483')
        self.assertFalse(PurchaseImportIssue.objects.exists())
        with patch.object(bling, 'read', return_value={'data':dict(self.doc,id=999)}):
            self.query(external_id='999')
        self.assertIn('Chave fiscal', PurchaseImportIssue.objects.get().message)
        self.assertEqual(PurchaseInvoiceImport.objects.count(), 2)

    def test_access_key_and_invalid_values(self):
        with patch.object(bling, 'read', side_effect=[{'data':[incoming(), self.doc]}, {'data':incoming()}, {'data':self.doc}]):
            self.assertEqual(self.query(access_key=self.doc['chaveAcesso']).processed, 1)
        for value in ('NaN', '-1', 'abc'):
            with self.assertRaises(ValidationError):
                purchase_services.normalize_purchase(dict(self.doc, itens=[dict(self.doc['itens'][0], valor=value)]), ISSUER)
        with self.assertRaises(ValidationError):
            purchase_services.normalize_purchase(dict(self.doc, valorNota='1363.961'), ISSUER)

    def test_number_with_leading_zero_and_fallback(self):
        self.client.force_login(self.actor)
        with patch.object(bling, 'read', side_effect=[{'data':[]}, {'data':[self.doc]}, {'data':self.doc}]) as read:
            result = self.client.post(reverse('bling_purchase_query'), dict(start=self.today, end=self.today,
                page=1, source_status=7, number='034983', series='10'))
            self.assertEqual(result.json()['processed'], 1)
            self.assertIn('numero=034983', read.call_args_list[0].args[0])
            self.assertIn('numero=34983', read.call_args_list[1].args[0])
        self.assertEqual(PurchaseInvoiceImport.objects.get().number, '34983')

    def test_xml_keeps_discount_and_ipi_on_fiscal_gross(self):
        from .xml_discounts import extract
        self.doc['itens'] = self.doc['itens'][:1]
        self.doc['valorNota'] = self.doc['parcelas'][0]['valor'] = '612.84'
        raw = f"""<NFe xmlns="http://www.portalfiscal.inf.br/nfe"><infNFe Id="NFe{self.doc['chaveAcesso']}">
        <det nItem="1"><prod><cProd>970</cProd><CFOP>5102</CFOP><qCom>6</qCom>
        <vUnCom>102.3066666667</vUnCom><vProd>613.84</vProd><vDesc>3.00</vDesc></prod>
        <imposto><IPI><IPITrib><vIPI>2.00</vIPI></IPITrib></IPI></imposto></det>
        <total><ICMSTot><vProd>613.84</vProd><vDesc>3.00</vDesc><vIPI>2.00</vIPI>
        <vNF>612.84</vNF></ICMSTot></total></infNFe></NFe>""".encode()
        self.doc['_xml_discounts'] = extract(raw, self.doc)
        line = self.draft('612.84').items.get()
        self.assertEqual((line.discount, line.ipi, line.allocated_total), (D(3), D(2), D('612.84')))
