from uuid import uuid4

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from apps.finance.models import FinancialTitle
from apps.inventory.models import StockBalance, StockMovement
from .models import Sale, SalesChannel, TaxRule
from .tests import Fixture


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class ManualAgroTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        Company.objects.update_or_create(pk=2, defaults={'active': True, 'cnpj': '12345678000299'})
        channel = SalesChannel.objects.create(company_id=2, name='Loja Agro')
        rule = TaxRule.objects.create(company_id=2, name='Regra Agro', rate=7,
                                      starts_on=self.company.cutover_date, base='REVENUE')
        self.balance = StockBalance.objects.create(company_id=2, location=self.location,
            product=self.product, quantity=3, value=30, average_cost=10)
        self.client.force_login(self.actor)
        self.select('2')
        self.url = reverse('agro_manual_new')
        self.data = {'sales_company': '2', 'key': str(uuid4()), 'revision': 0,
            'channel': channel.pk, 'location': self.location.pk, 'products_amount': '100',
            'tax_rule': rule.pk, 'form-TOTAL_FORMS': 1, 'form-INITIAL_FORMS': 0,
            'form-0-product': self.product.pk, 'form-0-quantity': '2',
            'extras-TOTAL_FORMS': 1, 'extras-INITIAL_FORMS': 0,
            'extras-0-name': 'MDR', 'extras-0-amount': '3'}

    def select(self, value):
        session = self.client.session
        session['company_selection'] = value
        session.save()

    def create(self):
        response = self.client.post(self.url, self.data)
        self.assertEqual(response.status_code, 302, response.content[-1500:])
        self.sale = Sale.objects.get(company_id=2)
        self.detail = reverse('agro_manual_detail', args=[self.sale.pk])
        self.assertRedirects(response, self.detail)
        self.post = {'sales_company': '2', 'revision': 1, 'action': 'confirm'}

    def test_lifecycle(self):
        form = self.client.get(self.url).context['form']
        self.assertEqual(form['channel'].value(), self.data['channel'])
        self.assertEqual(form['tax_rule'].value(), self.data['tax_rule'])
        self.assertNotContains(self.client.get(self.url), self.channel.name)
        self.create()
        self.assertRedirects(self.client.post(self.url, self.data), self.detail)
        self.assertContains(self.client.get(reverse('agro_manual')), self.detail)
        self.assertFalse(StockMovement.objects.filter(company_id=2).exists())
        self.assertRedirects(self.client.post(self.detail, self.post), self.detail)
        self.client.post(self.detail, self.post)
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.cmv, self.sale.tax_amount, self.sale.contribution), (20, 7, 70))
        self.assertEqual(StockMovement.objects.filter(company_id=2).count(), 1)
        self.client.post(self.detail, dict(self.post, revision=2, action='cancel', reason='Devolução'))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, 'CANCELLED')
        self.balance.refresh_from_db()
        self.assertEqual((self.balance.quantity, self.balance.value), (3, 30))
        self.assertEqual(StockBalance.objects.get(company_id=1).quantity, 10)
        self.assertFalse(FinancialTitle.objects.exists())

    def test_cost_preview(self):
        self.create()
        self.client.post(self.detail, self.post)
        url = reverse('agro_manual_cost', args=[self.sale.pk])
        data = {'key': str(uuid4()), 'revision': 2, 'reason': 'Correção', 'sales_company': '2',
                f'cost_{self.sale.items.get().pk}': '12'}
        page = self.client.post(url, data)
        self.assertRedirects(self.client.post(url, dict(data, confirm=1,
            preview_token=page.context['preview_token'])), self.detail)
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.cmv, self.sale.effective_cmv), (20, 24))
        self.balance.refresh_from_db()
        self.assertEqual(self.balance.value, 10)

    def test_isolation(self):
        self.assertEqual(self.client.post(self.url, dict(self.data, sales_company=1)).status_code, 409)
        for key, value in [('channel', self.channel.pk), ('tax_rule', self.rule.pk)]:
            self.assertEqual(self.client.post(self.url, {**self.data, key: value}).status_code, 200)
        self.assertFalse(Sale.objects.exists())
        self.create()
        for selection in ['1', 'group']:
            self.select(selection)
            self.assertEqual(self.client.get(self.detail).status_code, 403)
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True,
                                        rules={'core.view_sales': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertNotContains(self.client.get(self.detail), 'Confirmar venda')
        self.assertEqual(self.client.post(self.detail, self.post).status_code, 403)
        self.assertEqual(self.client.get(reverse('agro_manual_products')).status_code, 403)

    def test_operator_without_bling_grants_and_tax_recalculation(self):
        from django.utils import timezone
        from datetime import timedelta
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True,
            rules={'core.view_sales': True, 'core.operate_sales': True, 'core.confirm_sales': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.data['date'] = timezone.localdate()
        self.create()
        self.client.post(self.detail, self.post)
        self.assertNotContains(self.client.get(self.detail), 'CMV original')
        self.assertEqual(self.client.post(self.detail, dict(self.post, action='cancel',
            revision=2, reason='Teste')).status_code, 403)
        self.client.force_login(self.actor)
        self.select('2')
        url = reverse('agro_tax_change', args=[self.data['tax_rule']])
        self.client.post(url, {'sales_company': '2', 'effective_from': timezone.localdate() - timedelta(days=1),
            'rate': '8', 'base': 'REVENUE', 'reason': 'Revisão da alíquota', 'revision': 0})
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.tax_amount, 8)
        self.assertEqual(self.sale.tax_revisions.get().before_amount, 7)

    def test_no_cost_and_stale_edit(self):
        self.balance.delete()
        self.create()
        self.client.post(self.detail, self.post)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, 'DRAFT')
        url = reverse('agro_manual_edit', args=[self.sale.pk])
        self.assertRedirects(self.client.post(url, dict(self.data, revision=1, customer_name='Cliente')), self.detail)
        self.client.post(url, dict(self.data, revision=1, customer_name='Alteração antiga'))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.customer_name, 'Cliente')
        self.assertFalse(StockMovement.objects.filter(company_id=2).exists())
