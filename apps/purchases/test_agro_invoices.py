from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company, AuditLog
from apps.finance.models import FinancialTitle
from apps.inventory.models import StockMovement
from .models import GroupInvoiceDocument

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
