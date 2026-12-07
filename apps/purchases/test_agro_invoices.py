from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company, AuditLog
from apps.finance.models import FinancialTitle
from apps.inventory.models import StockMovement
from apps.products.models import Product
from .models import GroupInvoiceDocument, GroupInvoiceProduct

SELLER = '12345678000199'
BUYER = '45678901000188'
KEY = '412612' + SELLER + '550010000001231000000019'
XML = f"""<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe><infNFe Id="NFe{KEY}">
<ide><mod>55</mod><tpAmb>2</tpAmb><tpNF>1</tpNF><finNFe>1</finNFe><nNF>123</nNF><serie>1</serie>
<dhEmi>2026-12-02T09:00:00-03:00</dhEmi></ide><emit><CNPJ>{SELLER}</CNPJ></emit><dest><CNPJ>{BUYER}</CNPJ></dest>
<det nItem="1"><prod><cProd>SKU42</cProd><xProd>Produto sintético</xProd><uCom>UN</uCom>
<qCom>2</qCom><vUnCom>12.50</vUnCom><vProd>25.00</vProd><CFOP>5102</CFOP><NCM>12345678</NCM></prod></det>
<total><ICMSTot><vProd>25.00</vProd><vDesc>0</vDesc><vNF>25.00</vNF></ICMSTot></total>
<cobr><dup><nDup>001</nDup><dVenc>2027-01-02</dVenc><vDup>25.00</vDup></dup></cobr></infNFe></NFe>
<protNFe><infProt><tpAmb>2</tpAmb><cStat>100</cStat><nProt>123456789012345</nProt><chNFe>{KEY}</chNFe></infProt></protNFe></nfeProc>"""


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class AgroInvoiceTests(TestCase):
    def setUp(self):
        Company.objects.update_or_create(pk=1, defaults={'cnpj': SELLER})
        Company.objects.update_or_create(pk=2, defaults={'cnpj': BUYER, 'active': True})
        self.user = User.objects.create_user('agro-purchases')
        self.grant = UserCompanyAccess.objects.create(user=self.user, company_id=2,
                                                     rules={'core.operate_purchases': True})
        self.client.force_login(self.user)
        self.url = reverse('agro_invoice_intake')
        self.client.post(reverse('company_context'), {'company': '2'})

    def send(self, xml):
        return self.client.post(self.url, {'xml': SimpleUploadedFile('nota.xml', xml.encode())})

    def test_import_display_retry_and_conflicting_document(self):
        self.assertContains(self.client.get(reverse('company_context')), self.url)
        self.assertEqual(self.send(XML).status_code, 302)
        self.assertEqual(self.send(XML.replace('<ide>', '\n<ide>')).status_code, 302)
        self.assertContains(self.send(XML.replace('Produto sintético', 'Descrição divergente')), 'dados diferentes')
        doc = GroupInvoiceDocument.objects.get()
        self.assertEqual((doc.buyer_id, doc.supplier_id, doc.actor_id), (2, 1, self.user.pk))
        self.assertEqual(AuditLog.objects.filter(operation='receive_group_invoice').count(), 1)
        with self.assertRaises(DatabaseError), transaction.atomic():
            GroupInvoiceDocument.objects.filter(pk=doc.pk).update(evidence={})
        page = self.client.get(self.url)
        for value in (KEY, 'SKU42', '2027-01-02', 'Produto sintético', 'Homologação'):
            self.assertContains(page, value)
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertFalse(StockMovement.objects.exists())

    def test_wrong_recipient_protocol_amount_and_restricted_context(self):
        for xml in (XML.replace(BUYER, SELLER), XML.replace('>100<', '>101<'),
                    XML.replace('<vNF>25', '<vNF>35'), XML[:-20]):
            self.assertTrue(self.send(xml).context['form'].errors)
        self.assertFalse(GroupInvoiceDocument.objects.exists())
        self.grant.rules = {}
        self.grant.save()
        self.assertEqual(self.send(XML).status_code, 403)
        self.client.force_login(User.objects.create_superuser('primary'))
        self.assertEqual(self.send(XML).status_code, 403)
        self.client.post(reverse('company_context'), {'company': 'group'})
        self.assertEqual(self.send(XML).status_code, 403)

    def test_exact_sku_unit_and_each_xml_position_are_preserved(self):
        product = Product.objects.create(sku='SKU42', name='Produto interno', unit='un')
        start = XML.index('<det ')
        end = XML.index('</det>') + len('</det>')
        xml = XML[:end] + XML[start:end].replace('nItem="1"', 'nItem="7"') + XML[end:]
        xml = xml.replace('<total><ICMSTot><vProd>25.00', '<total><ICMSTot><vProd>50.00').replace('<vNF>25', '<vNF>50')
        self.assertEqual(self.send(xml).status_code, 302)
        doc = GroupInvoiceDocument.objects.get()
        url = reverse('agro_invoice_reconcile', args=[doc.pk])
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertEqual(self.send(xml).status_code, 302)
        self.assertEqual(list(doc.product_links.order_by('position').values_list('position','product_id')),
                         [(1, product.pk), (7, product.pk)])
        self.assertContains(self.client.get(self.url), 'Produto interno', count=2)
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertFalse(StockMovement.objects.exists())
        with self.assertRaises(DatabaseError), transaction.atomic():
            doc.product_links.update(position=3)

        from django.core.exceptions import ValidationError
        from apps.products.services import save_product, remove_product
        admin = User.objects.create_superuser('catalog-admin')
        with self.assertRaises(ValidationError):
            save_product(actor=admin, data={'unit': 'CX'}, pk=product.pk)
        remove_product(actor=admin, pk=product.pk)
        product.refresh_from_db()
        self.assertFalse(product.active)
        self.assertEqual(doc.product_links.count(), 2)

    def test_pending_line_can_be_matched_after_correcting_catalog(self):
        self.assertEqual(self.send(XML).status_code, 302)
        doc = GroupInvoiceDocument.objects.get()
        url = reverse('agro_invoice_reconcile', args=[doc.pk])
        product = Product.objects.create(sku='SKU42', name='Produto teste', unit='CX')
        for changes in ({'unit':'CX'}, {'unit':'UN','active':False}, {'active':True,'kind':'KIT'}):
            Product.objects.filter(pk=product.pk).update(**changes)
            self.assertEqual(self.client.post(url).status_code, 302)
            self.assertFalse(doc.product_links.exists())
        with self.assertRaises(DatabaseError), transaction.atomic():
            GroupInvoiceProduct.objects.create(document=doc, position=1, product=product,
                                               actor=self.user, name_snapshot=product.name)
        Product.objects.filter(pk=product.pk).update(kind='SIMPLE')
        self.grant.rules = {}
        self.grant.save()
        self.assertEqual(self.client.post(url).status_code, 403)
        self.grant.rules = {'core.operate_purchases':True}
        self.grant.save()
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertEqual(doc.product_links.get().product, product)

    def test_installment_review_displays_all_discrepancies_without_posting(self):
        term = '<dup><nDup>001</nDup><dVenc>2026-12-01</dVenc><vDup>5.01</vDup></dup>'
        self.assertEqual(self.send(XML.replace('</cobr>', term + '</cobr>')).status_code, 302)
        page = self.client.get(self.url)
        for message in ('5,01 a mais', 'número 001 repetido', 'vencimento anterior à emissão'):
            self.assertContains(page, message)
        self.assertFalse(FinancialTitle.objects.exists())

    def test_transfer_preserves_physical_quantity_and_reverses_both_owners(self):
        from decimal import Decimal as D
        from datetime import date
        from unittest.mock import patch
        from apps.inventory.models import StockLocation, StockOperation
        from apps.inventory.services import _apply
        actor = User.objects.create_superuser('transfer-master')
        product = Product.objects.create(sku='SKU42', name='Produto')
        location = StockLocation.objects.create(name='Compartilhado')
        day = date(2026, 12, 3)
        op = StockOperation.objects.create(company_id=1, kind='RECEIPT', actor=actor, date=day, reason='Teste')
        _apply(op, product, location, D(3), D(30))
        xml = XML.replace('<vDup>25.00</vDup>', '<vDup>10.00</vDup>').replace('</cobr>',
            '<dup><nDup>002</nDup><dVenc>2027-02-02</dVenc><vDup>15.00</vDup></dup></cobr>')
        self.send(xml)
        doc = GroupInvoiceDocument.objects.get()
        url = reverse('agro_transfer', args=[doc.pk])
        payload = {'action':'transfer','location':location.pk}
        self.assertEqual(self.client.post(url,payload).status_code,403)
        self.client.force_login(actor)
        self.client.post(reverse('company_context'), {'company':'2'})
        def balances():
            return list(product.balances.order_by('company_id').values_list('quantity','value'))
        with patch('django.utils.timezone.localdate', return_value=day):
            for _ in range(2):
                self.assertEqual(self.client.post(url,payload).status_code,302)
            self.assertEqual(balances(), [(1,10),(2,25)])
            product.refresh_from_db()
            self.assertEqual(product.quantity,3)
            payable_url = reverse('agro_payables', args=[doc.pk])
            for _ in range(2):
                self.assertEqual(self.client.post(payable_url, {'action':'book'}).status_code,302)
            titles = FinancialTitle.objects.order_by('due_date')
            self.assertEqual(list(titles.values_list('company_id','direction','amount','due_date')), [
                (2,'PAY',10,date(2027,1,2)), (2,'PAY',15,date(2027,2,2))])
            self.assertContains(self.client.get(reverse('company_payables')), 'parcela 2')
            from apps.finance.models import FinancialAccount, FinancialEntry
            from uuid import uuid4
            bank = FinancialAccount.objects.create(company_id=2, name='Banco Agro', kind='BANK', opening_date=day)
            other = FinancialAccount.objects.create(company_id=1, name='Banco principal', kind='BANK', opening_date=day)
            title = titles.first()
            payment = reverse('agro_payment', args=[title.pk])
            payload_payment = dict(date=day, principal='10', interest='1', discount='0',
                actual='11', notes='Juros de teste', account=other.pk, revision=0, key=uuid4())
            self.assertContains(self.client.get(payment), 'Banco Agro')
            self.assertNotContains(self.client.get(payment), 'Banco principal')
            self.assertEqual(self.client.post(payment, payload_payment).status_code, 200)
            self.assertFalse(FinancialEntry.objects.exists())
            payload_payment['account'] = bank.pk
            for _ in range(2):
                self.assertEqual(self.client.post(payment, payload_payment).status_code, 302)
            op = title.operations.get()
            self.assertEqual((op.company_id, op.entries.get().amount), (2, -11))
            self.assertContains(self.client.get(reverse('company_payables'), {'status':'paid'}), title.description)
            self.client.post(payable_url, {'action':'cancel', 'reason':'Pagamento ativo'})
            self.client.post(url, {'action':'reverse', 'reason':'Pagamento ativo'})
            self.assertEqual(balances(), [(1,10),(2,25)])
            self.client.post(reverse('company_context'), {'company':'1'})
            self.assertEqual(self.client.get(reverse('financial_operation', args=[op.pk])).status_code,404)
            self.assertEqual(self.client.get(payment).status_code,403)
            self.client.post(reverse('company_context'), {'company':'2'})
            undo = reverse('agro_payment_reverse', args=[title.pk, op.pk])
            for _ in range(2):
                self.assertEqual(self.client.post(undo, {'reason':'Conta incorreta', 'date':day}).status_code,302)
            title.refresh_from_db()
            self.assertEqual(title.remaining, 10)
            self.assertEqual(list(bank.entries.order_by('pk').values_list('amount',flat=True)), [-11,11])
            self.assertFalse(other.entries.exists())
            statement = reverse('agro_statement', args=[bank.pk])
            response = self.client.get(statement, {'period':'today'})
            self.assertContains(response, 'Estorno')
            self.assertContains(response, title.description)
            self.assertEqual(response.context['closing'], 0)
            self.assertEqual([row.running_balance for row in response.context['page']], [0,-11])
            self.assertEqual(self.client.get(reverse('agro_statement',args=[other.pk])).status_code, 404)
            self.assertContains(self.client.get(statement, {'period':'yesterday'}), 'Nenhum movimento')

            for _ in range(2):
                self.client.post(url, {'action':'reverse','reason':'Depósito incorreto'})
            self.assertEqual(balances(), [(3,30),(0,0)])
            self.assertEqual(StockMovement.objects.count(),5)
            self.assertEqual(titles.filter(status='OPEN').count(),2)
            self.client.post(payable_url, {'action':'cancel','reason':'Documento cancelado'})
            self.assertEqual(titles.filter(status='CANCELLED').count(),2)
            self.assertFalse(FinancialTitle.objects.filter(company_id=1).exists())
