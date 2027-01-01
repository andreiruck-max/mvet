from datetime import date
from decimal import Decimal as D
from unittest.mock import patch
from uuid import uuid4
from xml.etree.ElementTree import Element, SubElement, tostring

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.company_context import CompanyScope
from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from apps.finance.models import FinancialEntry, FinancialTitle
from apps.integrations import purchase_services
from apps.integrations.models import BlingConnection
from apps.integrations.test_purchase_buyer import enriched
from apps.integrations.test_purchase_import import SUPPLIER, incoming
from apps.integrations.tests import ISSUER
from apps.inventory.models import StockMovement
from apps.inventory.services import execute
from apps.products.models import Product
from apps.purchases.models import Supplier
from apps.reporting.selectors import dre
from .supply import allocate_supply, reverse_supply
from .supply_invoices import preview_invoice
from .tests import Fixture


class SupplyInvoiceFixture(Fixture):
    sold_on = date(2026, 11, 14)
    invoiced_on = date(2026, 12, 2)

    def make_origin(self):
        self.company.cnpj = ISSUER
        self.company.save(update_fields=['cnpj'])
        self.supplier_company, _ = Company.objects.update_or_create(pk=2, defaults={'cnpj': SUPPLIER, 'active': False})
        self.component = Product.objects.create(sku='SINT-FORN', name='Componente de fornecimento')
        with patch('django.utils.timezone.localdate', return_value=self.sold_on):
            execute(actor=self.actor, key=uuid4(), kind='REVALUE', date=self.sold_on, reason='Custo de referência',
                    product_id=self.component.pk, location_id=self.location.pk, quantity=D(0), cost=D(50))
            self.sale = self.confirmed(date=self.sold_on, items=[(self.component.pk, D(1))])
        self.origin = allocate_supply(actor=self.actor, sale_id=self.sale.pk, movement_id=self.sale.stock_operation.movements.get().pk,
                                     supplier_id=self.supplier_company.pk, quantity=D(1), key=uuid4(), reference='Origem comprovada')

    def make_invoice(self, prices=(56,), own_entry=False, legacy=False, installments=None):
        connection = BlingConnection.objects.create(pk=1, issuer=ISSUER, company=self.company)
        supplier = Supplier.objects.create(legal_name='Fornecedora sintética', document=SUPPLIER)
        issuer, recipient = (ISSUER, SUPPLIER) if own_entry else (SUPPLIER, ISSUER)
        key = '412612' + issuer + '550010000001231000000019'
        rows = [dict(codigo=self.component.sku, descricao='Produto sintético', quantidade=1, unidade='UN',
                     valor=str(price), tipo='P', cfop='5102') for price in prices]
        data = incoming(chaveAcesso=key, dataEmissao=str(self.invoiced_on), valorNota=str(sum(prices)), itens=rows)
        root = Element('nfeProc', xmlns='http://www.portalfiscal.inf.br/nfe')
        info = SubElement(SubElement(root, 'NFe'), 'infNFe', Id='NFe' + key)
        SubElement(SubElement(info, 'ide'), 'tpNF').text = '0' if own_entry else '1'
        SubElement(SubElement(info, 'emit'), 'CNPJ').text = issuer
        SubElement(SubElement(info, 'dest'), 'CNPJ').text = recipient
        for pos, price in enumerate(prices, 1):
            product = SubElement(SubElement(info, 'det', nItem=str(pos)), 'prod')
            for name, value in [('cProd', self.component.sku), ('qCom', '1'), ('vUnCom', price),
                                ('vProd', price), ('NCM', '12345678'), ('CFOP', '5102')]:
                SubElement(product, name).text = str(value)
        header = SubElement(SubElement(info, 'total'), 'ICMSTot')
        for name, value in [('vNF', sum(prices)), ('vProd', sum(prices)), ('vDesc', 0)]:
            SubElement(header, name).text = str(value)
        self.xml = tostring(root)
        self.payload = data
        staged = enriched(data, self.xml)
        if legacy:
            # Older imports stored the XML amounts without the fiscal line number.
            staged['_xml_discounts'].pop('line_numbers')
        with patch('django.utils.timezone.localdate', return_value=self.invoiced_on):
            self.invoice = purchase_services.stage(actor=self.actor, connection=connection, payload=staged)
            self.purchase = purchase_services.create_draft(
                actor=self.actor, invoice_id=self.invoice.pk, revision=self.invoice.revision, supplier=supplier,
                location=self.location, products=[self.component] * len(rows), discount=D(0), freight=D(0), other_costs=D(0),
                installments=installments or [(self.invoiced_on, D(sum(prices)), '')], reviewed=True,
            )
        self.invoice.refresh_from_db()

    def preview(self, **changes):
        args = dict(actor=self.actor, sale_id=self.sale.pk, allocation_id=self.origin.pk, access_key=self.invoice.access_key,
                    position=1, quantity=D(1))
        return preview_invoice(**{**args, **changes})


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class SupplyInvoiceTests(SupplyInvoiceFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.make_origin()

    def test_november_sale_december_invoice_and_partial_preview_keep_ledger_unchanged(self):
        self.make_invoice()
        movements = StockMovement.objects.count()
        for q, expected in [('1', (50, 56, 6)), ('0.5', (25, 28, 3)), ('1', (50, 56, 6))]:
            result = self.preview(quantity=D(q))
            self.assertEqual((result['provisional'], result['documented'], result['adjustment']), expected)
            self.assertEqual((result['competence'], result['issued_on']), (self.sold_on, self.invoiced_on))
        self.assertEqual(dre(dict(start=self.sold_on, end=self.sold_on))['sales']['cmv'], 50)
        self.assertEqual(dre(dict(start=self.invoiced_on, end=self.invoiced_on))['expenses']['OPERATING'], 0)
        self.assertEqual(StockMovement.objects.count(), movements)
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertFalse(FinancialEntry.objects.exists())

    def test_fiscal_line_distinguishes_identical_skus_in_self_issued_invoice(self):
        self.make_invoice(prices=(49, 49), own_entry=True)
        lines = list(self.purchase.items.all())
        self.assertEqual([line.fiscal_components['xml_line_number'] for line in lines], [1, 2])
        for position, line in enumerate(lines, 1):
            result = self.preview(position=position)
            self.assertEqual(result['line'], line)
            self.assertEqual(result['adjustment'], -1)
        for changes in ({'position': 3}, {'quantity': D('1.001')}, {'access_key': '1' * 44}):
            with self.assertRaises(ValidationError):
                self.preview(**changes)

    def test_partial_documentary_matches_replay_release_and_reuse(self):
        from .supply_matches import confirm_match, match_token, release_match
        self.make_invoice()
        preview = self.preview(quantity=D('0.5'))
        def confirm(token):
            return confirm_match(self.actor, self.sale.pk, self.origin.pk, token)
        token = match_token(self.actor, preview, self.invoice.access_key)
        match = confirm(token)
        self.assertEqual(confirm(token), match)
        remainder = self.preview(quantity=D('0.5'))
        self.assertEqual((remainder['origin_remaining'], remainder['line_remaining']), (D('0.5'), D('0.5')))
        self.assertEqual((match.provisional, match.documented), (25, 28))
        confirm(match_token(self.actor, preview, self.invoice.access_key))
        with self.assertRaisesMessage(ValidationError, 'saldo documental'):
            confirm(match_token(self.actor, preview, self.invoice.access_key))
        release_match(self.actor, self.sale.pk, match.pk, 'Corrigir associação')
        self.assertEqual(confirm(token), match)
        confirm(match_token(self.actor, preview, self.invoice.access_key))
        self.assertEqual(dre(dict(start=self.sold_on, end=self.sold_on))['sales']['cmv'], 50)
        self.assertFalse(FinancialTitle.objects.exists())

    def seed_supplier_stock(self):
        from apps.inventory.models import StockOperation
        from apps.inventory.services import _apply
        from apps.core.companies import set_agro_active
        self.supplier_company = set_agro_active(actor=self.actor, active=True, revision=self.supplier_company.revision)
        self.component.refresh_from_db()
        operation = StockOperation.objects.create(company=self.supplier_company, kind='OPENING',
            date=self.sold_on, reason='Abertura sintética', actor=self.actor, fingerprint='synthetic')
        _apply(operation, self.component, self.location, D(2), D(100))

    def test_transfer_and_reversal_reconcile_ownership_and_both_months(self):
        from .supply_matches import match_token, confirm_match, release_match
        from .supply_postings import settle
        from apps.inventory.models import StockBalance
        self.seed_supplier_stock()
        self.make_invoice()
        match = confirm_match(self.actor, self.sale.pk, self.origin.pk,
                              match_token(self.actor, self.preview(), self.invoice.access_key))
        def inventory(day):
            from apps.inventory.history_group import consolidate
            return consolidate([self.company,self.supplier_company],
                dict(day=day,mode='owners',sku=self.component.sku,signs=['positive','negative','zero']),True)
        def quantity(owner):
            return StockBalance.objects.get(company=owner, product=self.component, location=self.location).quantity
        def results():
            return (dre({'start':self.sold_on, 'end':self.sold_on})['sales']['cmv'],
                    dre({'start':self.invoiced_on,'end':self.invoiced_on})['expenses']['OPERATING'])
        with patch('django.utils.timezone.localdate', return_value=self.invoiced_on):
            posting = settle(self.actor, self.sale.pk, match.pk)
            self.assertEqual(settle(self.actor, self.sale.pk, match.pk), posting)
            self.assertEqual((quantity(self.company), quantity(self.supplier_company)), (0, 1))
            self.component.refresh_from_db()
            self.assertEqual(self.component.quantity, 1)
            self.assertEqual(results(), (56, 0))
            from apps.reporting.intercompany import invoices, trace
            docs = invoices()
            self.assertEqual(docs[self.invoice.access_key].seller, 2)
            self.assertEqual(trace(docs).realized[self.sold_on], 6)
            past = inventory(self.sold_on)
            current = inventory(self.invoiced_on)
            self.assertEqual((past['quantity'],past['negative'],past['net']), (1,1,50))
            self.assertEqual((current['quantity'],current['negative'],current['net']), (1,0,50))
            self.sale.refresh_from_db()
            self.assertEqual(self.sale.cmv, 50)
            with self.assertRaises(ValidationError):
                release_match(self.actor, self.sale.pk, match.pk, 'Prematuro')
            reversal = settle(self.actor, self.sale.pk, match.pk, reverse=True, reason='NF incorreta')
            self.assertEqual(settle(self.actor, self.sale.pk, match.pk, reverse=True, reason='NF incorreta'), reversal)
            self.assertEqual((quantity(self.company), quantity(self.supplier_company)), (-1, 2))
            self.assertEqual(results(), (50, 0))
            self.assertFalse(invoices())
            restored = inventory(self.invoiced_on)
            self.assertEqual((restored['quantity'],restored['negative'],restored['net']), (1,1,50))
            self.assertFalse(FinancialEntry.objects.exists())

    def test_payables_require_entire_invoice_and_survive_stock_reversal(self):
        from .supply_matches import confirm_match, match_token
        from .supply_postings import book_invoice_payables, settle
        from apps.purchases.services import cancel
        self.seed_supplier_stock()
        due = date(2027, 1, 5)
        self.make_invoice(installments=[(self.invoiced_on, D(20), ''), (due, D(36), '')])
        matches = []
        with patch('django.utils.timezone.localdate', return_value=self.invoiced_on):
            for _ in range(2):
                token = match_token(self.actor, self.preview(quantity=D('0.5')), self.invoice.access_key)
                match = confirm_match(self.actor, self.sale.pk, self.origin.pk, token)
                settle(self.actor, self.sale.pk, match.pk)
                matches.append(match)
                if len(matches) == 1:
                    with self.assertRaisesMessage(ValidationError, 'todas as linhas'):
                        book_invoice_payables(self.actor, self.sale.pk, match.pk)
                    self.assertFalse(FinancialTitle.objects.exists())
            self.client.force_login(self.actor)
            url = reverse('book_supply_payables', args=[self.sale.pk, match.pk])
            for _ in range(2):
                self.assertEqual(self.client.post(url).status_code, 302)
            titles = FinancialTitle.objects.order_by('due_date')
            self.assertEqual(list(titles.values_list('company_id', 'direction', 'amount', 'due_date')), [
                (self.company.pk, 'PAY', D(20), self.invoiced_on), (self.company.pk, 'PAY', D(36), due),
            ])
            self.assertFalse(FinancialEntry.objects.exists())
            for posted in reversed(matches):
                settle(self.actor, self.sale.pk, posted.pk, reverse=True, reason='Correção')
            self.assertEqual(titles.filter(status='OPEN').count(), 2)
            cancel(actor=self.actor, purchase_id=self.purchase.pk, reason='Nota cancelada')
            self.assertEqual(titles.filter(status='CANCELLED').count(), 2)

    def test_intermediate_external_receipt_rolls_back_both_transfer_legs(self):
        from .supply_matches import confirm_match, match_token
        from .supply_postings import settle
        from apps.inventory.models import StockOperation
        self.seed_supplier_stock()
        self.make_invoice()
        match = confirm_match(self.actor, self.sale.pk, self.origin.pk,
                              match_token(self.actor, self.preview(), self.invoice.access_key))
        with patch('django.utils.timezone.localdate', return_value=self.invoiced_on):
            self.receive(self.component, D(1), D(54))
            counts = (StockOperation.objects.count(), StockMovement.objects.count())
            with self.assertRaisesMessage(ValidationError, 'reposições intermediárias'):
                settle(self.actor, self.sale.pk, match.pk)
            self.assertEqual((StockOperation.objects.count(), StockMovement.objects.count()), counts)
            self.assertFalse(match.postings.exists())
            self.assertEqual(dre({'start':self.sold_on, 'end':self.sold_on})['sales']['cmv'], 50)

    def test_posting_requires_master_and_active_supplier(self):
        from .supply_matches import confirm_match, match_token
        from .supply_postings import settle
        self.make_invoice()
        match = confirm_match(self.actor, self.sale.pk, self.origin.pk,
                              match_token(self.actor, self.preview(), self.invoice.access_key))
        with self.assertRaises(PermissionDenied):
            settle(self.operator, self.sale.pk, match.pk)
        with self.assertRaisesMessage(ValidationError, 'ativos'):
            settle(self.actor, self.sale.pk, match.pk)
        self.assertFalse(match.postings.exists())

    def test_legacy_draft_preserves_its_unique_match_after_xml_refresh(self):
        self.make_invoice(prices=(56, 57), legacy=True)
        refreshed = purchase_services.stage(
            actor=self.actor, connection=self.invoice.connection, payload=enriched(self.payload, self.xml),
        )
        self.assertFalse(refreshed.discrepancy)
        self.assertEqual(self.preview(position=2)['documented'], 57)

    def test_legacy_draft_with_indistinguishable_lines_cannot_pick_one_by_position(self):
        self.make_invoice(prices=(56, 56), legacy=True)
        for position in (1, 2):
            with self.assertRaisesMessage(ValidationError, 'não distingue'):
                self.preview(position=position)

    def test_self_issued_xml_with_new_counterparty_evidence_invalidates_preview(self):
        self.make_invoice(own_entry=True)
        # A missing download preserves the original evidence.
        connection = self.invoice.connection
        purchase_services.stage(actor=self.actor, connection=connection, payload=self.payload)
        self.assertEqual(self.preview()['adjustment'], 6)
        changed_xml = self.xml.replace(
            f'<CNPJ>{SUPPLIER}</CNPJ>'.encode(), b'<CPF>11111111111</CPF>',
        )
        refreshed = purchase_services.stage(
            actor=self.actor, connection=connection, payload=enriched(self.payload, changed_xml),
        )
        self.assertNotIn('xml_supplier_cnpj', refreshed.source)
        self.assertTrue(refreshed.discrepancy)
        with self.assertRaisesMessage(ValidationError, 'indisponível'):
            self.preview()

    def test_company_permissions_xml_discrepancy_and_reversal_prevent_preview(self):
        self.make_invoice()
        grant = UserCompanyAccess.objects.update_or_create(user=self.operator, company=self.company, defaults={
            'active': True, 'inherit_legacy': False,
            'rules': {'core.view_sales': True, 'core.view_stock': True, 'core.allocate_sale_origin': True,
                      'core.operate_purchases': True},
        })[0]
        with self.assertRaises(PermissionDenied):
            self.preview(actor=self.operator)
        self.actor._mvet_company_scope = CompanyScope((1,), group=True)
        with self.assertRaises(PermissionDenied):
            self.preview()
        del self.actor._mvet_company_scope
        page = reverse('sale_supply_invoice', args=(self.sale.pk, self.origin.pk))
        self.client.force_login(self.operator)
        self.assertEqual(self.client.post(page, {'position': 1, 'access_key': self.invoice.access_key, 'quantity': 1}).status_code, 403)
        grant.rules['core.view_costs'] = True
        grant.save(update_fields=['rules'])
        self.assertEqual(self.client.get(page).status_code, 404)
        self.invoice.discrepancy = True
        self.invoice.save(update_fields=['discrepancy'])
        with self.assertRaisesMessage(ValidationError, 'indisponível'):
            self.preview()
        self.invoice.discrepancy = False
        self.invoice.save(update_fields=['discrepancy'])
        reverse_supply(actor=self.actor, sale_id=self.sale.pk, allocation_id=self.origin.pk, key=uuid4(), reason='Referência errada')
        with self.assertRaises(Http404):
            self.preview()
