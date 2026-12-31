from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.company_context import CompanyScope
from apps.core.models import Company
from apps.finance.models import FinancialTitle
from apps.inventory.models import StockMovement
from apps.purchases.models import Purchase
from apps.sales.models import Sale
from apps.sales.tests import Fixture
from . import bling, services, purchase_services
from .models import BlingConnection, PurchaseInvoiceImport
from .test_purchase_import import incoming
from .tests import ISSUER, payload


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class AgroReviewTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        issuer = '12345678000299'
        Company.objects.update_or_create(pk=2, defaults={'cnpj': issuer, 'active': True})
        primary = BlingConnection.objects.create(pk=1, issuer=ISSUER)
        self.other = services.stage(actor=self.actor, connection=primary, payload=payload())
        self.other_purchase = purchase_services.stage(actor=self.actor, connection=primary, payload=incoming())
        conn = BlingConnection.objects.create(pk=2, company_id=2, issuer=issuer, tokens='synthetic')
        self.actor._mvet_company_scope = CompanyScope((2,))
        self.outgoing = payload(contato={'nome': 'Cliente Agro'})
        self.outgoing['chaveAcesso'] = self.outgoing['chaveAcesso'].replace(ISSUER, issuer)
        self.entry = incoming()
        self.entry['itens'][0]['valor'] = '102.3066666667'
        self.sale = services.stage(actor=self.actor, connection=conn, payload=self.outgoing)
        self.buy = purchase_services.stage(actor=self.actor, connection=conn, payload=self.entry)
        self.client.force_login(self.actor)
        self.select('2')

    def select(self, company):
        session = self.client.session
        session['company_selection'] = company
        session.save()

    def test_review_refresh_and_no_posting(self):
        count = StockMovement.objects.count()
        for kind, queue, invoice, document, label in [
            ('venda', 'bling_queue', self.sale, self.outgoing, 'Cliente Agro'),
            ('compra', 'bling_purchase_queue', self.buy, self.entry, '102.3066666667'),
        ]:
            url = reverse('bling_agro_review', args=[kind, invoice.pk])
            self.assertContains(self.client.get(reverse(queue)), url)
            page = self.client.get(url)
            self.assertContains(page, label)
            if kind == 'compra':
                self.assertContains(page, '102.306667')
            with patch.object(bling, 'read', return_value={'data': document}) as remote:
                self.assertRedirects(self.client.post(url, {'bling_company': '2'}), url)
                remote.assert_called_once_with('/nfe/1000', company_id=2)
            self.assertEqual(type(invoice).objects.count(), 2)
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(Purchase.objects.exists())
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertEqual(StockMovement.objects.count(), count)

    def test_other_company_group_and_stale_tab(self):
        with patch.object(bling, 'read') as remote:
            for kind, obj in [('venda', self.other), ('compra', self.other_purchase)]:
                url = reverse('bling_agro_review', args=[kind, obj.pk])
                self.assertEqual(self.client.get(url).status_code, 404)
                self.assertEqual(self.client.post(url, {'bling_company': '2'}).status_code, 404)
            url = reverse('bling_agro_review', args=['venda', self.sale.pk])
            self.select('1')
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url, {'bling_company': '2'}).status_code, 409)
            self.select('group')
            self.assertEqual(self.client.get(url).status_code, 403)
            remote.assert_not_called()

    def test_mismatched_buyer_hides_commercial_details(self):
        self.buy.buyer_check = PurchaseInvoiceImport.BuyerCheck.MISMATCH
        self.buy.save()
        page = self.client.get(reverse('bling_agro_review', args=['compra', self.buy.pk]))
        self.assertContains(page, 'Compradora divergente')
        self.assertNotContains(page, '102.3066666667')
        self.assertNotContains(page, 'Fornecedor sintético')

    def test_read_permission_does_not_grant_refresh_or_purchases(self):
        from django.contrib.auth.models import User
        from apps.accounts.models import UserCompanyAccess
        user = User.objects.create_user('agro-review')
        grant = UserCompanyAccess.objects.create(user=user, company_id=2, rules={'core.review_bling': True})
        self.client.force_login(user)
        self.select('2')
        url = reverse('bling_agro_review', args=['venda', self.sale.pk])
        page = self.client.get(url)
        self.assertContains(page, 'Cliente Agro')
        self.assertNotContains(page, 'Consultar novamente')
        with patch.object(bling, 'read') as remote:
            self.assertEqual(self.client.post(url, {'bling_company': '2'}).status_code, 403)
            remote.assert_not_called()
        purchase = reverse('bling_agro_review', args=['compra', self.buy.pk])
        self.assertEqual(self.client.get(purchase).status_code, 403)
        grant.active = False
        grant.save()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_error_is_visible_in_sales_queue_and_foreign_response_is_ignored(self):
        self.sale.status = 'ERROR'
        self.sale.error = 'Revisão necessária'
        self.sale.save()
        self.assertContains(self.client.get(reverse('bling_queue')), 'Revisão necessária')
        url = reverse('bling_agro_review', args=['venda', self.sale.pk])
        with patch.object(bling, 'read', return_value={'data': dict(self.outgoing, id=9999)}):
            self.assertRedirects(self.client.post(url, {'bling_company': '2'}), url)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.error, 'Revisão necessária')
        self.assertEqual(type(self.sale).objects.count(), 2)

    def draft_data(self):
        from apps.purchases.models import Supplier
        from .test_purchase_import import SUPPLIER
        Supplier.objects.create(legal_name='Fornecedor sintético', document=SUPPLIER)
        data = incoming(_xml_buyer={'issuer': SUPPLIER, 'direction': '1', 'recipient': self.buy.connection.issuer})
        self.buy = purchase_services.stage(actor=self.actor, connection=self.buy.connection, payload=data)
        return reverse('bling_agro_review', args=['compra', self.buy.pk]), {
            'action':'draft', 'location':self.location.pk, 'revision':self.buy.revision, 'bling_company':'2'}

    def test_purchase_draft_is_scoped_idempotent_and_has_no_posting(self):
        from django.db import transaction, IntegrityError
        url, data = self.draft_data()
        count = StockMovement.objects.count()
        self.assertContains(self.client.get(url), 'Criar rascunho na Agro')
        for _ in range(2):
            self.assertRedirects(self.client.post(url, data), url)
        self.buy.refresh_from_db()
        order = Purchase.objects.get()
        self.assertEqual(self.buy.purchase_id, order.pk)
        self.assertEqual(self.buy.approved_source, self.buy.source)
        self.assertEqual((order.company_id,order.source,order.status,order.total), (2,'bling','DRAFT',100))
        self.assertEqual(order.items.get().company_id,2)
        self.assertEqual(order.installments.get().company_id,2)
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertEqual(StockMovement.objects.count(),count)
        self.assertNotContains(self.client.get(url), 'Criar rascunho na Agro')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Purchase.objects.filter(pk=order.pk).update(status='ORDERED')

    def test_draft_guardrails(self):
        url, data = self.draft_data()
        self.assertEqual(self.client.post(reverse('bling_agro_review',args=['venda',self.sale.pk]),data).status_code,403)
        self.client.post(url,dict(data,revision=self.buy.revision+1))
        self.assertFalse(Purchase.objects.exists())
        self.product.unit='KG'
        self.product.save()
        self.assertContains(self.client.post(url,data,follow=True),'Confira o SKU')
        self.product.unit='UN'
        self.product.save()
        self.buy.buyer_check='UNKNOWN'
        self.buy.save()
        self.client.post(url,data)
        self.select('1')
        self.assertEqual(self.client.post(url,data).status_code,409)
        self.assertFalse(Purchase.objects.exists())

    def test_reconciliation_failure_rolls_back_and_group_supplier_is_blocked(self):
        from .test_purchase_import import SUPPLIER
        url, data = self.draft_data()
        self.buy.source['total'] = '101.00'
        self.buy.save()
        self.assertContains(self.client.post(url,data,follow=True), 'Divergência')
        self.assertFalse(Purchase.objects.exists())
        self.buy.refresh_from_db()
        self.assertIsNone(self.buy.purchase_id)
        self.buy.source['total'] = '100.00'
        self.buy.save()
        Company.objects.filter(pk=1).update(cnpj=SUPPLIER)
        self.assertContains(self.client.post(url,data,follow=True), 'regularização interempresa')
        self.assertFalse(Purchase.objects.exists())

    def test_refresh_keeps_the_approved_draft_and_warns_about_difference(self):
        from .test_purchase_import import SUPPLIER
        url, data = self.draft_data()
        self.client.post(url,data)
        changed = incoming(_xml_buyer={'issuer':SUPPLIER, 'direction':'1', 'recipient':self.buy.connection.issuer})
        changed['itens'][0]['valor']='51'
        purchase_services.stage(actor=self.actor, connection=self.buy.connection, payload=changed)
        self.assertContains(self.client.get(url), 'A nota mudou após a importação')
        self.buy.refresh_from_db()
        self.assertEqual(self.buy.purchase.total,100)
        self.assertNotEqual(self.buy.approved_source,self.buy.source)

    def edit_data(self):
        url, create = self.draft_data()
        self.client.post(url, create)
        self.buy.refresh_from_db()
        order = self.buy.purchase
        due = order.installments.get().due_date.isoformat()
        return url, dict(create, action='edit', revision=self.buy.revision, purchase_revision=order.revision,
                         external_freight='12.50', notes='Entrega no depósito', **{
            'installments-TOTAL_FORMS': '2', 'installments-INITIAL_FORMS': '1',
            'installments-0-amount': '60', 'installments-0-due_date': due,
            'installments-1-amount': '40', 'installments-1-due_date': due})

    def test_edit_preserves_fiscal_totals_and_apportions_external_freight(self):
        from decimal import Decimal
        from apps.finance.models import FinancialAccount
        from apps.inventory.models import StockLocation
        count = StockMovement.objects.count()
        url, data = self.edit_data()
        account = FinancialAccount.objects.create(company_id=2, name='Banco Agro', kind='BANK',
                                                  opening_date=self.buy.issued_on)
        location = StockLocation.objects.create(name='Depósito novo')
        data.update(location=location.pk, account=account.pk, total='999', unit_cost='1', company_id=1)
        self.assertRedirects(self.client.post(url, data), url)
        order = Purchase.objects.get()
        self.assertEqual((order.company_id, order.location, order.account, order.notes),
                         (2, location, account, 'Entrega no depósito'))
        self.assertEqual((order.total, order.acquisition_total), (100, Decimal('112.50')))
        self.assertEqual(order.items.get().landed_unit_cost, Decimal('56.25'))
        self.assertEqual(list(order.installments.values_list('company_id', 'amount')), [(2, 60), (2, 40)])
        self.assertContains(self.client.post(url, dict(data, notes='antiga')), 'O rascunho mudou')
        order.refresh_from_db()
        self.assertEqual(order.notes, 'Entrega no depósito')
        self.buy.refresh_from_db()
        self.assertEqual(self.buy.approved_source, self.buy.source)
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertEqual(StockMovement.objects.count(), count)

    def test_edit_rejects_wrong_bank_invalid_total_discrepancy_and_stale_context(self):
        from apps.finance.models import FinancialAccount
        url, data = self.edit_data()
        other = FinancialAccount.objects.create(company_id=1, name='Conta exclusiva Mercadovet',
                                               kind='BANK', opening_date=self.buy.issued_on)
        page = self.client.post(url, dict(data, account=other.pk))
        self.assertNotContains(page, other.name)
        self.assertIn('account', page.context['editor'].errors)
        self.assertContains(self.client.post(url, {**data, 'installments-0-amount': '59.99'}), 'Divergência')
        self.assertContains(self.client.post(url, {**data, 'installments-TOTAL_FORMS': '0'}), 'ao menos uma parcela')
        self.buy.discrepancy = True
        self.buy.save()
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.select('1')
        self.assertEqual(self.client.post(url, data).status_code, 409)
        order = Purchase.objects.get()
        self.assertEqual((order.revision, order.external_freight, order.installments.get().amount), (1, 0, 100))

    def test_confirm_agro_pay_and_reverse(self):
        from uuid import uuid4
        from apps.finance.models import FinancialAccount, FinancialEntry
        url, data = self.edit_data()
        account = FinancialAccount.objects.create(company_id=2, name='Banco de teste', kind='BANK',
                                                  opening_date=self.buy.issued_on)
        data.update(account=account.pk)
        count = StockMovement.objects.count()
        self.assertRedirects(self.client.post(url, data), url)
        data.update(action='confirm')
        self.client.post(url, data)
        self.assertFalse(FinancialTitle.objects.exists())
        data['purchase_revision'] += 1
        for _ in range(2):
            self.assertContains(self.client.post(url, data, follow=True), 'Recebimento físico pendente')
        self.assertEqual(list(FinancialTitle.objects.values_list('company_id','amount','account_id')),
                         [(2,60,account.pk),(2,40,account.pk)])
        self.assertEqual(StockMovement.objects.count(),count)
        self.assertFalse(FinancialEntry.objects.exists())
        title = FinancialTitle.objects.get(amount=60)
        pay = reverse('agro_payment', args=[title.pk])
        self.assertContains(self.client.get(reverse('company_payables')),pay)
        post = dict(key=uuid4(),revision=title.revision,account=account.pk,date=title.date,
                    principal='25',actual='25',discount='0',interest='0')
        for _ in range(2):
            self.assertRedirects(self.client.post(pay,post),pay)
        title.refresh_from_db()
        self.assertEqual(title.remaining,35)
        self.assertContains(self.client.post(url, dict(data, action='receive', purchase_revision=3,
                                                      date=title.date), follow=True), 'Recebida em')
        self.assertContains(self.client.get(reverse('company_payables')), pay)
        entry = FinancialEntry.objects.get()
        self.assertEqual((entry.company_id,entry.amount),(2,-25))
        undo = reverse('agro_payment_reverse',args=[title.pk,entry.operation_id])
        self.assertRedirects(self.client.post(undo,dict(date=title.date,reason='Estorno teste')),pay)
        title.refresh_from_db()
        self.assertEqual(title.remaining,60)
        self.assertEqual(sum(FinancialEntry.objects.values_list('amount',flat=True)),0)
        self.assertRedirects(self.client.post(pay, dict(post, key=uuid4(), revision=title.revision,
                                                        principal='60', actual='60')), pay)
        title.refresh_from_db()
        self.assertEqual(title.remaining, 0)

    def test_confirmation_rejects_wrong_context_and_buyer(self):
        url, data = self.edit_data()
        data.update(action='confirm')
        self.select('1')
        self.assertEqual(self.client.post(url,data).status_code,409)
        self.select('2')
        self.buy.buyer_check='MISMATCH'
        self.buy.save()
        self.client.post(url,data)
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertEqual(Purchase.objects.get().status,'DRAFT')

    def test_confirm_rolls_back_when_second_title_fails(self):
        from django.core.exceptions import ValidationError
        url, data = self.edit_data()
        self.client.post(url, data)
        data.update(action='confirm', purchase_revision=2)
        original = FinancialTitle.objects.get_or_create

        def fail_second(**kwargs):
            if kwargs['purchase_installment'].number == 2:
                raise ValidationError('Segunda parcela inválida')
            return original(**kwargs)

        with patch.object(FinancialTitle.objects, 'get_or_create', side_effect=fail_second):
            self.assertContains(self.client.post(url, data, follow=True), 'Segunda parcela inválida')
        self.assertEqual(Purchase.objects.get().status, 'DRAFT')
        self.assertFalse(FinancialTitle.objects.exists())

    def test_operator_without_confirmation_grant(self):
        from django.contrib.auth.models import User
        from apps.accounts.models import UserCompanyAccess
        url, data = self.edit_data()
        user = User.objects.create_user('agro-buyer-only')
        UserCompanyAccess.objects.create(user=user, company_id=2, rules={'core.operate_purchases': True})
        self.client.force_login(user)
        self.select('2')
        self.assertNotContains(self.client.get(url), 'Confirmar compra e gerar títulos')
        self.assertEqual(self.client.post(url, dict(data, action='confirm')).status_code, 403)
        self.assertFalse(FinancialTitle.objects.exists())

    def receipt_data(self):
        url, data = self.edit_data()
        self.client.post(url, data)
        data.update(action='confirm', purchase_revision=2)
        self.client.post(url, data)
        order = Purchase.objects.get()
        self.assertEqual(order.status, 'ORDERED')
        return url, dict(action='receive', date=order.date, revision=self.buy.revision,
                         purchase_revision=order.revision, bling_company='2')

    def test_planning_counts_order_only_until_receipt(self):
        from apps.products.models import CompanyProductPolicy
        from apps.purchases.models import Supplier
        url, data = self.receipt_data()
        order = Purchase.objects.get()
        Supplier.objects.create(legal_name='Fornecedor sem entradas Agro')
        CompanyProductPolicy.objects.create(company_id=2, product=self.product, minimum=8)
        plan = reverse('agro_purchase_planning')
        params = {'location': self.location.pk, 'grouping': 'supplier'}
        pending = self.client.get(plan, params)
        row = pending.context['page'][0]
        self.assertEqual((row['pending'], row['suggested'], row['last_purchase']), (2, 6, None))
        self.assertContains(self.client.post(url, data, follow=True), 'Recebida em')
        params['supplier'] = order.supplier_id
        received = self.client.get(plan, params)
        self.assertNotContains(received, 'Fornecedor sem entradas Agro')
        row = received.context['page'][0]
        self.assertEqual((row['pending'], row['suggested'], row['product'].stock_quantity), (0, 6, 2))
        self.assertEqual(row['last_purchase'], order.items.get())

    def test_receive_once_preserves_primary_balance_and_supplier_debt(self):
        from decimal import Decimal
        from apps.inventory.models import StockBalance
        from apps.finance.models import FinancialEntry
        url, data = self.receipt_data()
        titles = list(FinancialTitle.objects.values_list('pk', 'amount', 'settled'))
        for _ in range(2):
            self.assertContains(self.client.post(url, data, follow=True), 'Recebida em')
        order = Purchase.objects.get()
        self.assertEqual(order.status, 'RECEIVED')
        self.assertEqual(order.receipt.movements.get(), order.items.get().movement)
        self.assertEqual(StockMovement.objects.filter(company_id=2).count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 12)
        primary = StockBalance.objects.get(company_id=1)
        agro = StockBalance.objects.get(company_id=2)
        self.assertEqual((primary.quantity, primary.value, primary.average_cost), (10, 50, 5))
        self.assertEqual((agro.quantity, agro.value, agro.average_cost),
                         (2, Decimal('112.50'), Decimal('56.25')))
        self.assertEqual(list(FinancialTitle.objects.values_list('pk','amount','settled')), titles)
        self.assertFalse(FinancialEntry.objects.exists())
        self.assertNotContains(self.client.get(url), 'Receber compra no estoque')

    def test_receipt_checks_date_revision_discrepancy_and_session(self):
        from datetime import timedelta
        url, data = self.receipt_data()
        for invalid in (dict(purchase_revision=1), dict(revision=999),
                        dict(date=data['date']-timedelta(days=1)), dict(date=data['date']+timedelta(days=1))):
            self.client.post(url,dict(data, **invalid))
        self.select('1')
        self.assertEqual(self.client.post(url,data).status_code,409)
        self.select('2')
        self.buy.discrepancy=True
        self.buy.save(update_fields=['discrepancy'])
        self.client.post(url,data)
        self.assertEqual(Purchase.objects.get().status,'ORDERED')
        self.assertFalse(StockMovement.objects.filter(company_id=2).exists())

    def test_receipt_failure_after_stock_update_rolls_back(self):
        from django.core.exceptions import ValidationError
        from apps.purchases import services as purchases
        from apps.inventory.models import StockBalance
        url, data = self.receipt_data()
        apply = purchases._apply

        def fail(*args, **kwargs):
            apply(*args, **kwargs)
            raise ValidationError('Falha simulada após entrada')

        with patch.object(purchases, '_apply', side_effect=fail):
            self.assertContains(self.client.post(url,data,follow=True), 'Falha simulada após entrada')
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity,10)
        self.assertFalse(StockBalance.objects.filter(company_id=2).exists())
        self.assertFalse(StockMovement.objects.filter(company_id=2).exists())
        self.assertEqual(Purchase.objects.get().status,'ORDERED')

    def two_receipts(self):
        from .test_purchase_import import SUPPLIER
        url, data = self.receipt_data()
        self.client.post(url, data)
        incoming_data = incoming(id=1001, numero='124', valorNota='120.00',
                                 _xml_buyer={'issuer': SUPPLIER, 'direction': '1',
                                             'recipient': self.buy.connection.issuer})
        incoming_data['chaveAcesso'] = incoming_data['chaveAcesso'].replace('1231','1241')
        incoming_data['itens'][0]['valor'] = '60'
        incoming_data['parcelas'][0]['valor'] = '120.00'
        invoice = purchase_services.stage(actor=self.actor, connection=self.buy.connection, payload=incoming_data)
        order = purchase_services.agro_draft(actor=self.actor, invoice_id=invoice.pk,
                                              revision=invoice.revision, location=self.location)
        invoice.refresh_from_db()
        args = dict(actor=self.actor, invoice_id=invoice.pk, revision=invoice.revision)
        order = purchase_services.confirm_agro_draft(**args, purchase_revision=order.revision)
        purchase_services.receive_agro_purchase(**args, purchase_revision=order.revision, date=order.date)
        return url, invoice

    def test_cancel_later_receipt_first_restores_prior_cost(self):
        from decimal import Decimal
        from apps.inventory.models import StockBalance
        url, invoice = self.two_receipts()
        first = Purchase.objects.get(pk=self.buy.purchase_id)
        data = dict(action='cancel', bling_company='2', reason='Conferência', revision=self.buy.revision,
                    purchase_revision=first.revision)
        self.assertContains(self.client.post(url, data, follow=True), 'movimento posterior')
        self.assertEqual(FinancialTitle.objects.filter(status='OPEN').count(), 3)
        second = Purchase.objects.get(pk=invoice.purchase_id)
        purchase_services.cancel_agro_purchase(actor=self.actor, invoice_id=invoice.pk, revision=invoice.revision,
                                              purchase_revision=second.revision, reason='Segunda compra')
        balance = StockBalance.objects.get(company_id=2)
        self.assertEqual((balance.quantity, balance.value, balance.average_cost),
                         (2, Decimal('112.50'), Decimal('56.25')))
        self.client.post(url, data)
        balance.refresh_from_db()
        self.assertEqual((balance.quantity, balance.value, balance.average_cost), (0, 0, 0))

    def test_weighted_cost_for_two_receipts_in_shared_depot(self):
        from decimal import Decimal
        from django.core.management import call_command
        from django.db import connection
        from apps.inventory.models import StockBalance
        self.two_receipts()
        with connection.cursor() as cursor:
            cursor.execute('SET CONSTRAINTS agro_item_receipt IMMEDIATE')
        balance = StockBalance.objects.get(company_id=2)
        self.assertEqual((balance.quantity, balance.value, balance.average_cost),
                         (4, Decimal('232.50'), Decimal('58.125000')))
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity,14)
        self.assertEqual(StockBalance.objects.get(company_id=1).average_cost,5)
        call_command('check_inventory')

    def test_confirmation_permission_does_not_grant_receipt(self):
        from django.contrib.auth.models import User
        from apps.accounts.models import UserCompanyAccess
        url, data = self.receipt_data()
        user = User.objects.create_user('agro-confirm-only')
        UserCompanyAccess.objects.create(user=user, company_id=2,
            rules={'core.operate_purchases': True, 'core.confirm_purchases': True})
        self.client.force_login(user)
        self.select('2')
        self.assertNotContains(self.client.get(url), 'Receber compra no estoque')
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertFalse(StockMovement.objects.filter(company_id=2).exists())

    def test_manual_link_survives_edit_confirmation_and_receipt(self):
        from .test_purchase_import import SUPPLIER
        url, data = self.draft_data()
        raw = incoming(_xml_buyer={'issuer': SUPPLIER, 'direction': '1', 'recipient': self.buy.connection.issuer})
        raw['itens'][0]['codigo'] = ''
        invoice = purchase_services.stage(actor=self.actor, connection=self.buy.connection, payload=raw)
        data.update(revision=invoice.revision)
        self.assertContains(self.client.get(url), 'name="sku_0"')
        self.client.post(url, data)
        self.assertFalse(Purchase.objects.exists())
        data['sku_0'] = self.product.sku
        for _ in range(2):
            self.client.post(url, data)
        invoice.refresh_from_db()
        self.assertEqual(invoice.approved_source['items'][0]['code'], '')
        self.assertEqual(invoice.review_overrides['agro_products']['0']['id'], self.product.pk)
        self.assertContains(self.client.get(url), 'Produto local vinculado')
        order = Purchase.objects.get()
        data.update(revision=invoice.revision, purchase_revision=order.revision, action='edit',
                    external_freight='0', **{'installments-TOTAL_FORMS':'1','installments-INITIAL_FORMS':'1',
                    'installments-0-amount':'100', 'installments-0-due_date':order.installments.get().due_date.isoformat()})
        self.client.post(url, data)
        order.refresh_from_db()
        self.assertEqual(order.revision, 2)
        self.client.post(url, dict(data, action='confirm', purchase_revision=2))
        order.refresh_from_db()
        self.assertEqual(order.status, 'ORDERED')
        self.client.post(url, dict(data, action='receive', purchase_revision=order.revision, date=order.date))
        self.assertEqual(StockMovement.objects.get(company_id=2).product_id, self.product.pk)

    def test_link_cannot_replace_exact_match_or_bypass_unit_check(self):
        url, data = self.draft_data()
        self.client.post(url, dict(data, sku_0=self.product.sku))
        self.assertFalse(Purchase.objects.exists())
        self.product.unit = 'KG'
        self.product.save()
        self.client.post(url, dict(data, sku_0=self.product.sku))
        self.assertFalse(Purchase.objects.exists())

    def cancel_data(self, received=False):
        url, data = self.receipt_data()
        if received:
            self.client.post(url, data)
        order = Purchase.objects.get()
        return url, dict(data, action='cancel', purchase_revision=order.revision, reason='Entrada indevida')

    def test_cancel_before_receipt_keeps_origin_and_cancels_both_titles(self):
        from apps.core.models import AuditLog
        url, data = self.cancel_data()
        self.assertContains(self.client.get(url), 'Cancelar compra da Agro')
        for _ in range(2):
            response = self.client.post(url, data, follow=True)
            self.assertContains(response, 'Entrada indevida')
            self.assertNotContains(response, 'Cancelar compra da Agro')
        order = Purchase.objects.get()
        self.assertEqual((order.status, order.cancelled_by, order.reversal_id), ('CANCELLED', self.actor, None))
        self.assertEqual(order.installments.filter(status='CANCELLED').count(), 2)
        self.assertEqual(FinancialTitle.objects.filter(company_id=2, status='CANCELLED').count(), 2)
        self.assertFalse(StockMovement.objects.filter(company_id=2).exists())
        self.assertEqual(AuditLog.objects.filter(operation='cancel_purchase').count(), 1)
        self.buy.refresh_from_db()
        self.assertEqual(self.buy.purchase_id, order.pk)
        self.assertNotContains(self.client.get(reverse('company_payables')), 'Compra 123')
        self.client.post(url, dict(data, action='receive', purchase_revision=order.revision))
        self.assertFalse(StockMovement.objects.filter(company_id=2).exists())

    def test_cancel_after_receipt_reverses_the_exact_agro_cost_once(self):
        from django.core.management import call_command
        from apps.inventory.models import StockBalance
        url, data = self.cancel_data(received=True)
        primary = StockBalance.objects.filter(company_id=1)
        before = list(primary.values())
        for _ in range(2):
            self.assertContains(self.client.post(url, data, follow=True), 'estornada pelo movimento')
        order = Purchase.objects.get()
        self.assertEqual(order.reversal.reversal_of_id, order.receipt_id)
        original, undo = order.receipt.movements.get(), order.reversal.movements.get()
        self.assertEqual((undo.quantity, undo.value, undo.cost_variance, undo.company_id),
                         (-original.quantity, -original.value, -original.cost_variance, 2))
        self.assertEqual(StockMovement.objects.filter(company_id=2).count(), 2)
        balance = StockBalance.objects.get(company_id=2)
        self.assertEqual((balance.quantity, balance.value, balance.average_cost), (0, 0, 0))
        self.assertEqual(before, list(primary.values()))
        self.product.refresh_from_db()
        self.assertEqual((self.product.quantity, self.product.average_cost), (10, 5))
        call_command('check_inventory')

    def test_cancel_validates_permissions_reason_revisions_and_company(self):
        from django.contrib.auth.models import User
        from apps.accounts.models import UserCompanyAccess
        url, data = self.cancel_data()
        for changes in ({'reason':'  '}, {'reason':'x'*501}, {'revision':999}, {'purchase_revision':999}):
            self.client.post(url, dict(data, **changes))
        self.assertEqual(self.client.post(reverse('bling_agro_review', args=['venda', self.sale.pk]), data).status_code, 403)
        self.select('1')
        self.assertEqual(self.client.post(url, data).status_code, 409)
        user = User.objects.create_user('no-cancel')
        UserCompanyAccess.objects.create(user=user, company_id=2, rules={'core.operate_purchases': True})
        self.client.force_login(user)
        self.select('2')
        self.assertNotContains(self.client.get(url), 'Cancelar compra da Agro')
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertEqual(Purchase.objects.get().status, 'ORDERED')
        self.assertEqual(FinancialTitle.objects.filter(status='OPEN').count(), 2)

    def test_cancel_requires_reversal_of_partial_payment(self):
        from uuid import uuid4
        from apps.finance.models import FinancialAccount, FinancialEntry
        url, data = self.cancel_data(received=True)
        title = FinancialTitle.objects.get(amount=40)
        account = FinancialAccount.objects.create(company_id=2, name='Banco', kind='BANK', opening_date=title.date)
        pay = reverse('agro_payment', args=[title.pk])
        self.client.post(pay, dict(key=uuid4(), revision=title.revision, account=account.pk, date=title.date,
                                  principal='25', actual='25', discount='0', interest='0'))
        self.assertContains(self.client.post(url, data, follow=True), 'estorne pagamentos')
        self.assertEqual(FinancialTitle.objects.filter(status='OPEN').count(), 2)
        self.assertEqual(Purchase.objects.get().status, 'RECEIVED')
        entry = FinancialEntry.objects.get()
        self.client.post(reverse('agro_payment_reverse', args=[title.pk, entry.operation_id]),
                         dict(date=title.date, reason='Pagamento indevido'))
        self.client.post(url, data)
        self.assertEqual(Purchase.objects.get().status, 'CANCELLED')
        self.assertEqual(sorted(FinancialEntry.objects.values_list('amount', flat=True)), [-25,25])

    def test_cancel_rolls_back_after_stock_writes(self):
        from django.core.exceptions import ValidationError
        from apps.purchases import services as purchases
        url, data = self.cancel_data(received=True)
        apply = purchases._apply

        def fail(*args, **kwargs):
            apply(*args, **kwargs)
            raise ValidationError('Falha simulada')

        with patch.object(purchases, '_apply', side_effect=fail):
            self.assertContains(self.client.post(url, data, follow=True), 'Falha simulada')
        self.assertEqual(FinancialTitle.objects.filter(status='OPEN').count(), 2)
        self.assertEqual(Purchase.objects.get().status, 'RECEIVED')
        self.assertEqual(StockMovement.objects.filter(company_id=2).count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 12)

    def test_database_rejects_unlinked_cancellation(self):
        from django.db import IntegrityError, connection, transaction
        from django.utils import timezone
        self.cancel_data()
        order = Purchase.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Purchase.objects.filter(pk=order.pk).update(status='CANCELLED', cancelled_by=self.actor,
                cancelled_at=timezone.now(), cancellation_reason='Teste', revision=order.revision+1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            order.installments.update(status='CANCELLED')
            with connection.cursor() as cursor:
                cursor.execute('SET CONSTRAINTS agro_cancel_term IMMEDIATE')

    def bonus_data(self):
        from .test_purchase_import import SUPPLIER
        url, data = self.draft_data()
        raw = incoming(_xml_buyer={'issuer': SUPPLIER, 'direction': '1', 'recipient': self.buy.connection.issuer})
        raw['itens'][0]['cfop'] = '5910'
        self.buy = purchase_services.stage(actor=self.actor, connection=self.buy.connection, payload=raw)
        return url, dict(data, revision=self.buy.revision, bonus='yes')

    def test_bonus_needs_explicit_choice_and_no_payable(self):
        from django.db import IntegrityError, transaction
        from apps.inventory.models import StockBalance
        url, data = self.bonus_data()
        self.assertContains(self.client.get(url), 'confirmo a bonificação sem cobrança')
        self.client.post(url, dict(data, bonus=''))
        self.assertFalse(Purchase.objects.exists())
        for _ in range(2):
            self.client.post(url, data)
        self.buy.refresh_from_db()
        order = Purchase.objects.get()
        self.assertEqual((order.acquisition_kind, order.total, order.products_total), ('BONUS', 0, 100))
        self.assertEqual(self.buy.approved_source['total'], '100.00')
        self.assertEqual(len(self.buy.approved_source['installments']), 1)
        self.assertFalse(order.installments.exists())
        with self.assertRaises(IntegrityError), transaction.atomic():
            order.installments.create(company_id=2, number=1, amount=10, due_date=order.date)
        data.update(revision=self.buy.revision, purchase_revision=order.revision, notes='Amostra')
        response = self.client.post(url, dict(data, action='edit'), follow=True)
        self.assertContains(response, 'Confirmar bonificação sem financeiro')
        self.assertNotContains(response, 'Adicionar parcela')
        order.refresh_from_db()
        self.assertEqual(order.notes, 'Amostra')
        for action, expected in [('confirm', 'ORDERED'), ('receive', 'RECEIVED'), ('cancel', 'CANCELLED')]:
            post = dict(data, action=action, purchase_revision=order.revision, date=order.date, reason='Teste')
            for _ in range(2):
                self.client.post(url, post)
            order.refresh_from_db()
            self.assertEqual(order.status, expected)
            self.assertFalse(FinancialTitle.objects.exists())
            self.assertFalse(order.installments.exists())
            self.product.refresh_from_db()
            self.assertEqual((self.product.quantity, self.product.value), (12 if action=='receive' else 10, 50))
            if action == 'receive':
                balance = StockBalance.objects.get(company_id=2)
                self.assertEqual((balance.quantity, balance.value), (2, 0))
                self.assertEqual(order.receipt.movements.get().value, 0)

    def test_normal_invoice_cannot_be_treated_as_bonus(self):
        url, data = self.draft_data()
        self.assertNotContains(self.client.get(url), 'confirmo a bonificação sem cobrança')
        self.client.post(url, dict(data, bonus='yes'))
        self.assertFalse(Purchase.objects.exists())

    def test_bonus_rejects_financial_changes_and_freight(self):
        from decimal import Decimal
        from django.core.exceptions import ValidationError
        url, data = self.bonus_data()
        self.client.post(url, data)
        self.buy.refresh_from_db()
        order = self.buy.purchase
        args = dict(actor=self.actor, invoice_id=self.buy.pk, revision=self.buy.revision,
                    purchase_revision=order.revision, location=self.location, account=None, notes='')
        for freight, terms in [(Decimal('10'), []), (Decimal('0'), [(order.date, Decimal('10'), '')])]:
            with self.assertRaises(ValidationError):
                purchase_services.edit_agro_draft(**args, external_freight=freight, installments=terms)
        self.assertFalse(order.installments.exists())

    def test_bonus_dilutes_only_agro_cost_and_cancel_restores_it(self):
        from decimal import Decimal
        from apps.inventory.models import StockBalance
        from .test_purchase_import import SUPPLIER
        url, data = self.receipt_data()
        self.client.post(url, data)
        raw = incoming(id=1001, numero='124', parcelas=[],
                       _xml_buyer={'issuer': SUPPLIER, 'direction': '1', 'recipient': self.buy.connection.issuer})
        raw['chaveAcesso'] = raw['chaveAcesso'].replace('1231','1241')
        raw['itens'][0]['cfop'] = '6910'
        invoice = purchase_services.stage(actor=self.actor, connection=self.buy.connection, payload=raw)
        order = purchase_services.agro_draft(actor=self.actor, invoice_id=invoice.pk,
                                             revision=invoice.revision, location=self.location, bonus=True)
        invoice.refresh_from_db()
        args = dict(actor=self.actor, invoice_id=invoice.pk, revision=invoice.revision)
        order = purchase_services.confirm_agro_draft(**args, purchase_revision=order.revision)
        order = purchase_services.receive_agro_purchase(**args, purchase_revision=order.revision, date=order.date)
        balance = StockBalance.objects.get(company_id=2)
        self.assertEqual((balance.quantity, balance.value, balance.average_cost),
                         (4, Decimal('112.50'), Decimal('28.125')))
        self.assertEqual(StockBalance.objects.get(company_id=1).average_cost, 5)
        purchase_services.cancel_agro_purchase(**args, purchase_revision=order.revision, reason='Teste')
        balance.refresh_from_db()
        self.assertEqual((balance.quantity, balance.value, balance.average_cost),
                         (2, Decimal('112.50'), Decimal('56.25')))
        self.assertEqual(FinancialTitle.objects.filter(status='OPEN').count(), 2)

    def consumption(self, mixed=True):
        from apps.expenses.models import ChartOfAccount
        from .test_purchase_import import SUPPLIER
        url, data = self.draft_data()
        category = ChartOfAccount.objects.create(company_id=2, code='02.06', name='Embalagens', nature='OPERATING')
        if mixed:
            raw = incoming(valorNota='150', _xml_buyer={'issuer': SUPPLIER, 'direction': '1',
                                                       'recipient':self.buy.connection.issuer})
            raw['itens'].append(dict(raw['itens'][0],codigo='',descricao='Caixas',quantidade=1,valor=50))
            raw['parcelas'][0]['valor']='150'
            self.buy = purchase_services.stage(actor=self.actor, connection=self.buy.connection, payload=raw)
        index = int(mixed)
        data.update(revision=self.buy.revision, **{f'category_{index}':category.pk,
                    f'competence_{index}':self.buy.issued_on.isoformat()})
        return url, data

    def test_mixed_receipt_and_cancel_limit_stock_to_resale(self):
        from apps.inventory.models import StockBalance
        from apps.expenses.models import Expense
        url, data = self.consumption()
        self.assertContains(self.client.get(url), 'Despesa · 02.06')
        self.client.post(url, data)
        order = Purchase.objects.get()
        self.buy.refresh_from_db()
        data.update(revision=self.buy.revision, purchase_revision=order.revision)
        self.client.post(url, dict(data, action='edit', external_freight='12', **{
            'installments-TOTAL_FORMS':'1','installments-INITIAL_FORMS':'1',
            'installments-0-amount':'150', 'installments-0-due_date':order.installments.get().due_date.isoformat()}))
        order.refresh_from_db()
        self.assertEqual(order.revision, 2)
        data.update(purchase_revision=order.revision)
        self.client.post(url, dict(data,action='confirm'))
        order.refresh_from_db()
        self.assertEqual((order.total,order.status), (150,'ORDERED'))
        title = FinancialTitle.objects.get()
        self.assertEqual((title.amount,title.category,title.company_id),(150,'OTHER',2))
        self.assertFalse(Expense.objects.exists())
        self.client.post(url,dict(data,action='receive',purchase_revision=order.revision,date=order.date))
        order.refresh_from_db()
        self.assertEqual(order.status,'RECEIVED')
        item = order.items.get(moves_stock=False)
        self.assertEqual((item.product_id,item.nonstock_total,item.movement_id),(None,50,None))
        balance = StockBalance.objects.get(company_id=2)
        self.assertEqual((balance.quantity,balance.value),(2,112))
        self.client.post(url,dict(data,action='cancel',purchase_revision=order.revision,reason='Teste'))
        balance.refresh_from_db()
        title.refresh_from_db()
        self.assertEqual((balance.quantity,balance.value,title.status),(0,0,'CANCELLED'))

    def test_consumption_only_has_one_title_and_no_stock(self):
        url, data = self.consumption(False)
        self.client.post(url,data)
        order = Purchase.objects.get()
        self.buy.refresh_from_db()
        data.update(revision=self.buy.revision, purchase_revision=order.revision)
        response = self.client.post(url,dict(data,action='confirm'),follow=True)
        self.assertContains(response,'Sem entrada de estoque')
        self.assertNotContains(response,'Receber compra no estoque')
        order.refresh_from_db()
        self.assertEqual(FinancialTitle.objects.get().category,'OPERATING')
        self.client.post(url,dict(data,action='receive',date=order.date,purchase_revision=order.revision))
        self.assertFalse(StockMovement.objects.filter(company_id=2).exists())
        self.client.post(url,dict(data,action='cancel',reason='Teste',purchase_revision=order.revision))
        self.assertEqual(FinancialTitle.objects.get().status,'CANCELLED')

    def test_consumption_scope_and_competence(self):
        from apps.expenses.models import ChartOfAccount
        from django.contrib.auth.models import User
        from apps.accounts.models import UserCompanyAccess
        from datetime import timedelta
        url, data = self.consumption(False)
        other = ChartOfAccount.objects.create(company_id=1,code='02.06',name='Outro',nature='OPERATING')
        self.client.post(url,dict(data,category_0=other.pk))
        self.client.post(url,dict(data,competence_0='invalida'))
        self.client.post(url,dict(data,competence_0=Company.objects.get(pk=2).cutover_date-timedelta(days=1)))
        user = User.objects.create_user('agro-stock-only')
        UserCompanyAccess.objects.create(user=user,company_id=2,rules={'core.operate_purchases':True})
        self.client.force_login(user)
        self.select('2')
        self.assertNotContains(self.client.get(url), 'Despesa · 02.06')
        self.assertEqual(self.client.post(url,data).status_code,403)
        self.assertFalse(Purchase.objects.exists())

    def test_agro_expense_report_partial_settlement_and_isolation(self):
        from uuid import uuid4
        from apps.finance.models import FinancialAccount, FinancialEntry
        from apps.expenses.purchase_rows import items
        url, data = self.consumption()
        report = reverse('agro_expenses')
        self.client.post(url,data)
        self.assertNotContains(self.client.get(report),'Caixas')
        order = Purchase.objects.get()
        self.buy.refresh_from_db()
        self.client.post(url,dict(data, action='confirm', revision=self.buy.revision, purchase_revision=order.revision))
        self.assertFalse(items().exists())
        title = FinancialTitle.objects.get()
        account = FinancialAccount.objects.create(company_id=2,name='Banco Agro',kind='BANK',opening_date=title.date)
        self.client.post(reverse('agro_payment',args=[title.pk]),dict(key=uuid4(),revision=title.revision,
                         account=account.pk,date=title.date,principal='60',actual='60',discount='0',interest='0'))
        self.assertEqual(FinancialEntry.objects.get().amount,-60)
        result = self.client.get(report)
        self.assertContains(result,'Caixas')
        self.assertContains(result,url)
        self.assertEqual([result.context[k] for k in ('amount','paid','pending')],[50,20,30])
        self.assertNotContains(self.client.get(report,{'status':'paid'}),'Caixas')
        self.assertNotContains(self.client.get(report,{'invoice':order.pk+1}),'Caixas')
        batch = reverse('agro_expense_bulk')
        review = self.client.post(batch, dict(company='2', action='review', date=title.date,
            account=account.pk, purchase_titles=[title.pk, title.pk]))
        self.assertEqual(review.context['total'], 90)
        self.assertRedirects(self.client.post(batch, dict(company='2', action='confirm',
            preview=review.context['preview'])), report)
        self.assertEqual(FinancialEntry.objects.count(), 2)
        self.assertContains(self.client.get(report, {'status':'paid'}), 'Caixas')
        self.select('1')
        self.assertEqual(self.client.get(report).status_code,403)

    def test_audited_agro_expense_correction_preserves_payment_and_original(self):
        from datetime import timedelta
        from uuid import uuid4
        from apps.core.models import AuditLog
        from apps.expenses.models import ChartOfAccount
        from apps.finance.models import FinancialAccount, FinancialEntry
        url, data = self.consumption()
        self.client.post(url,data)
        order = Purchase.objects.get()
        self.buy.refresh_from_db()
        self.client.post(url,dict(data,action='confirm',revision=self.buy.revision,purchase_revision=order.revision))
        order.refresh_from_db()
        self.client.post(url,dict(data,action='receive',revision=self.buy.revision,
                                  purchase_revision=order.revision,date=order.date))
        title = FinancialTitle.objects.get()
        account = FinancialAccount.objects.create(company_id=2,name='Banco Agro',kind='BANK',opening_date=title.date)
        self.client.post(reverse('agro_payment',args=[title.pk]),dict(key=uuid4(),revision=title.revision,
                         account=account.pk,date=title.date,principal='60',actual='60',discount='0',interest='0'))
        self.assertEqual(FinancialEntry.objects.get().amount,-60)
        def snapshot():
            return [list(model.objects.order_by('pk').values()) for model in (
                StockMovement, FinancialTitle, FinancialEntry, Purchase, PurchaseInvoiceImport)]
        before = snapshot()

        def result_on(day):
            page = self.client.get(reverse('agro_dre'), dict(start=day, end=day))
            return page.context['columns'][0][1]['result']

        self.assertEqual(result_on(order.date), -50)
        item = order.items.get(moves_stock=False)
        edit = reverse('agro_expense_edit',args=[item.pk])
        new = ChartOfAccount.objects.create(company_id=2,code='04.05',name='Material de uso',nature='OPERATING')
        original = item.category_id
        other = ChartOfAccount.objects.create(company_id=1,code='04.05',name='Inacessível',nature='OPERATING')
        post = dict(company='2',category=new.pk,reason='Consumo no mês seguinte',revision=0,
                    competence=order.date+timedelta(days=32))
        self.assertNotContains(self.client.get(edit), 'Inacessível')
        self.assertEqual(self.client.post(edit,dict(post,company='1')).status_code,409)
        self.client.post(edit,dict(post,category=other.pk))
        self.client.post(edit,dict(post,reason=' '))
        self.assertNotContains(self.client.get(url),'(corrigida)')
        result = self.client.post(edit,post,follow=True)
        self.assertContains(result,'Material de uso')
        self.assertEqual(result.context['paid'],20)
        self.assertEqual(result_on(order.date), 0)
        self.assertEqual(result_on(post['competence']), -50)
        self.assertContains(self.client.get(url),'(corrigida)')
        self.assertContains(self.client.post(edit,post),'outra sessão')
        self.assertContains(self.client.get(edit),post['reason'])
        self.assertEqual(self.client.get(reverse('agro_expenses')).context['amount'],0)
        item.refresh_from_db()
        self.assertEqual((item.category_id,item.expense_override.category_id),(original,new.pk))
        log = AuditLog.objects.get(operation='purchase_expense_classification')
        self.assertEqual((log.actor_id,log.after['reason'],log.before['category']),(self.actor.pk,post['reason'],original))
        self.assertEqual(before,snapshot())
        self.select('1')
        self.assertEqual(self.client.get(edit).status_code,403)
        self.assertEqual(self.client.get(reverse('purchase_expense_edit',args=[item.pk])).status_code,404)

    def test_operator_cannot_reclassify_agro_and_cancelled_items_are_locked(self):
        from django.contrib.auth.models import User
        from apps.accounts.models import UserCompanyAccess
        url, data = self.consumption(False)
        self.client.post(url,data)
        order = Purchase.objects.get()
        self.buy.refresh_from_db()
        self.client.post(url,dict(data,action='confirm',revision=self.buy.revision,purchase_revision=order.revision))
        order.refresh_from_db()
        edit = reverse('agro_expense_edit', args=[order.items.get().pk])
        user = User.objects.create_user('agro-expense-operator')
        UserCompanyAccess.objects.create(user=user,company_id=2,rules={'core.operate_expenses':True})
        self.client.force_login(user)
        self.select('2')
        self.assertNotContains(self.client.get(reverse('agro_expenses')), 'Corrigir classificação')
        self.assertEqual(self.client.get(edit).status_code,403)
        self.client.force_login(self.actor)
        self.select('2')
        self.client.post(url,dict(data,action='cancel',revision=self.buy.revision,
                                  purchase_revision=order.revision,reason='Teste'))
        self.assertEqual(self.client.get(edit).status_code,404)

    def sale_alias_data(self):
        self.outgoing['itens'][0]['codigo'] = 'AGRO-EXT'
        self.sale = services.stage(actor=self.actor,connection=self.sale.connection,payload=self.outgoing)
        return reverse('bling_agro_review',args=['venda',self.sale.pk]),dict(
            bling_company='2',action='alias',code='AGRO-EXT',product=self.product.pk,revision=self.sale.revision)

    def test_agro_alias_reused_only_within_connection(self):
        from .models import ProductAlias
        from apps.core.models import AuditLog
        url, data = self.sale_alias_data()
        count = StockMovement.objects.count()
        self.assertContains(self.client.get(url),'Vincular código na Agro')
        self.client.post(url,dict(data,code='DESCONHECIDO'))
        self.assertFalse(ProductAlias.objects.exists())
        for _ in range(2):
            self.client.post(url,data)
        alias = ProductAlias.objects.get()
        self.assertEqual((alias.connection_id,alias.product_id),(2,self.product.pk))
        self.assertEqual(AuditLog.objects.filter(operation='bling_map_product').count(),1)
        self.assertNotContains(self.client.get(url),'Vincular código na Agro')
        next_data = dict(self.outgoing,id=1001,numero='124')
        next_data['chaveAcesso'] = next_data['chaveAcesso'].replace('1231','1241')
        next_invoice = services.stage(actor=self.actor,connection=self.sale.connection,payload=next_data)
        row = next_invoice.source['items'][0]
        self.assertEqual(services.resolve(next_invoice.connection,row),self.product)
        self.assertIsNone(services.resolve(self.other.connection,row))
        self.assertEqual(StockMovement.objects.count(),count)
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(FinancialTitle.objects.exists())

    def test_ignore_reopen_agro_sale_requires_reason_and_current_revision(self):
        from apps.core.models import AuditLog
        from .models import ProductAlias
        url,data = self.sale_alias_data()
        decision = dict(data,action='ignore',reason='Remessa sem venda')
        self.client.post(url,dict(decision,reason='  '))
        self.client.post(url,dict(decision,revision=999))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status,'PENDING')
        self.client.post(url,decision)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status,'IGNORED')
        self.assertNotContains(self.client.get(reverse('bling_queue'),{'status':'PENDING'}),url)
        self.assertContains(self.client.get(reverse('bling_queue'),{'status':'IGNORED'}),url)
        self.client.post(url,dict(data,revision=self.sale.revision))
        self.assertFalse(ProductAlias.objects.exists())
        self.client.post(url,dict(decision,action='reopen',revision=self.sale.revision,reason='Revisão'))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status,'PENDING')
        self.assertEqual(AuditLog.objects.get(operation='bling_ignore').after['reason'],decision['reason'])
        self.assertEqual(AuditLog.objects.get(operation='bling_reopen').after['reason'],'Revisão')
        self.assertFalse(Sale.objects.exists())

    def test_agro_alias_and_decision_scope_permissions_and_units(self):
        from django.contrib.auth.models import User
        from apps.accounts.models import UserCompanyAccess
        from django.core.exceptions import PermissionDenied
        from .models import ProductAlias
        url,data = self.sale_alias_data()
        self.product.unit='KG'
        self.product.save()
        self.assertContains(self.client.post(url,data,follow=True),'Unidade divergente')
        with self.assertRaises(PermissionDenied):
            services.set_ignored(actor=self.actor,invoice_id=self.other.pk,company_id=2,
                                 revision=self.other.revision,ignored=True,reason='Teste')
        user = User.objects.create_user('read-only-sales')
        UserCompanyAccess.objects.create(user=user,company_id=2,rules={'core.review_bling': True})
        self.client.force_login(user)
        self.select('2')
        self.assertNotContains(self.client.get(url),'Vincular código na Agro')
        for action in ('alias','ignore','reopen'):
            self.assertEqual(self.client.post(url,dict(data,action=action,reason='Teste')).status_code,403)
        self.assertFalse(ProductAlias.objects.exists())

    def sale_preparation(self):
        from apps.sales.models import SalesChannel, TaxRule
        channel = SalesChannel.objects.create(company_id=2, name='Loja Agro')
        rule = TaxRule.objects.create(company_id=2, name='Agro local', rate='6.5',
                                      starts_on=self.sale.issued_on, base='PRODUCTS')
        url = reverse('bling_agro_review', args=['venda', self.sale.pk])
        return url, dict(bling_company='2', action='prepare_sale', revision=self.sale.revision,
                         channel=channel.pk, location=self.location.pk, tax_rule=rule.pk,
                         discount='10,00', shipping_received='5,00', shipping_paid='7', fees='1', difal='0')

    def test_prepare_agro_sale_and_revise_without_posting(self):
        from apps.core.models import AuditLog
        from apps.sales.models import TaxRateChange
        url, data = self.sale_preparation()
        moves = StockMovement.objects.count()
        TaxRateChange.objects.create(company_id=2, rule_id=data['tax_rule'], effective_from=self.sale.issued_on,
                                     rate='8.5', base='REVENUE', actor=self.actor, reason='Teste')
        page = self.client.post(url, data, follow=True)
        self.assertContains(page, 'Imposto estimado R$ 8,08')
        self.sale.refresh_from_db()
        saved = self.sale.review_overrides['agro_sale']
        self.assertEqual(saved['difference'], '-5.00')
        self.assertEqual(saved['products'], [self.product.pk])
        self.assertEqual(self.sale.status, 'PENDING')
        self.client.post(url, dict(data, fees='9'))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.review_overrides['agro_sale'], saved)
        self.assertEqual(AuditLog.objects.filter(operation='bling_prepare_agro_sale').count(), 1)
        self.client.post(url, dict(data, revision=self.sale.revision, discount='0'))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.review_overrides['agro_sale']['tax'], '8.93')
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertEqual(StockMovement.objects.count(), moves)

    def test_agro_preparation_rejects_foreign_choices_and_bad_units(self):
        url, data = self.sale_preparation()
        for change in [dict(channel=self.channel.pk), dict(tax_rule=self.rule.pk), dict(discount='101'),
                       dict(fees='-1'), dict(bling_company='1')]:
            self.client.post(url, dict(data, **change))
            self.sale.refresh_from_db()
            self.assertFalse(self.sale.review_overrides)
        self.outgoing['itens'][0]['unidade'] = 'CX'
        updated = services.stage(actor=self.actor, connection=self.sale.connection, payload=self.outgoing)
        self.client.post(url, dict(data, revision=updated.revision))
        updated.refresh_from_db()
        self.assertFalse(updated.review_overrides)

    def test_agro_preparation_invalidated_by_changed_source(self):
        url, data = self.sale_preparation()
        self.assertContains(self.client.post(url, data, follow=True), 'Imposto estimado R$ 5,85')
        self.outgoing['valorNota'] = '110'
        services.stage(actor=self.actor, connection=self.sale.connection, payload=self.outgoing)
        page = self.client.get(url)
        self.assertContains(page, 'A NF-e mudou')
        self.assertNotContains(page, 'Imposto estimado')
        self.assertIsNone(page.context['preparation'].initial.get('channel'))

    def test_preparation_requires_sales_grant_and_current_company(self):
        from django.contrib.auth.models import User
        from apps.accounts.models import UserCompanyAccess
        url, data = self.sale_preparation()
        self.assertEqual(self.client.post(url, dict(data, bling_company='1')).status_code, 409)
        self.assertEqual(self.client.post(reverse('bling_agro_review', args=['venda', self.other.pk]), data).status_code, 404)
        user = User.objects.create_user('agro-review-only')
        UserCompanyAccess.objects.create(user=user, company_id=2,
                                         rules={'core.review_bling': True, 'core.approve_bling': True})
        self.client.force_login(user)
        self.select('2')
        self.assertNotContains(self.client.get(url), 'Preparação comercial')
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.sale.refresh_from_db()
        self.assertFalse(self.sale.review_overrides)

    def ready_sale(self, quantity='2'):
        receive_url, receive = self.receipt_data()
        self.client.post(receive_url, receive)
        self.outgoing['itens'][0]['quantidade'] = quantity
        self.sale = services.stage(actor=self.actor, connection=self.sale.connection, payload=self.outgoing)
        url, data = self.sale_preparation()
        self.client.post(url, data)
        self.sale.refresh_from_db()
        return url, dict(data, revision=self.sale.revision, action='confirm_sale')

    def test_agro_sale_confirm_repeat_and_cancel(self):
        from decimal import Decimal
        from apps.inventory.models import StockBalance
        from apps.reporting.selectors import sale_rows
        from apps.sales.selectors import sales
        url, data = self.ready_sale()
        titles = FinancialTitle.objects.count()
        page = self.client.post(url, data, follow=True)
        self.assertContains(page, 'Venda confirmada e estoque baixado')
        self.client.post(url, data)
        sale = Sale.objects.get()
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.sale_id, sale.pk)
        self.assertEqual((sale.company_id, sale.cmv, sale.tax_amount), (2, Decimal('112.50'), Decimal('5.85')))
        self.assertEqual(sale.items.get().consumptions.get().company_id, 2)
        self.assertEqual(StockBalance.objects.get(company_id=1).quantity, 10)
        self.assertEqual(StockBalance.objects.get(company_id=2).quantity, 0)
        self.assertFalse(sale_rows(dict(start=sale.date, end=sale.date)).exists())
        self.assertFalse(sales({}).exists())
        cancel = dict(bling_company='2', action='cancel_sale', revision=self.sale.revision,
                      sale_revision=sale.revision, reason='Duplicidade externa')
        for _ in range(2):
            self.client.post(url, cancel)
        sale.refresh_from_db()
        self.assertEqual(sale.status, 'CANCELLED')
        self.assertEqual(StockBalance.objects.get(company_id=2).value, Decimal('112.50'))
        self.assertEqual(StockBalance.objects.get(company_id=1).value, 50)
        self.assertEqual(StockMovement.objects.filter(company_id=2).count(), 3)
        self.assertEqual(FinancialTitle.objects.count(), titles)
        self.assertEqual(self.client.get(url).context['invoice'].sale_id, sale.pk)

    def test_agro_sale_shortage_uses_own_reference(self):
        from decimal import Decimal
        from apps.inventory.models import StockBalance
        url, data = self.ready_sale('3')
        self.client.post(url, data)
        self.assertEqual(Sale.objects.get().cmv, Decimal('168.75'))
        self.assertEqual(StockBalance.objects.get(company_id=2).quantity, -1)
        self.assertEqual(StockBalance.objects.get(company_id=1).value, 50)

    def test_agro_sale_no_cost_cannot_borrow_primary(self):
        url, data = self.sale_preparation()
        self.client.post(url, data)
        self.sale.refresh_from_db()
        self.client.post(url, dict(data, action='confirm_sale', revision=self.sale.revision))
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(StockMovement.objects.filter(company_id=2).exists())

    def test_agro_sale_stale_input_and_tax(self):
        from apps.sales.models import TaxRateChange
        url, data = self.ready_sale()
        for changes in [dict(fees='10'), dict(revision=0), dict(channel=self.channel.pk)]:
            self.client.post(url, dict(data, **changes))
            self.assertFalse(Sale.objects.exists())
        TaxRateChange.objects.create(company_id=2, rule_id=data['tax_rule'], effective_from=self.sale.issued_on,
                                     rate='9', base='REVENUE', actor=self.actor, reason='Teste')
        self.client.post(url, data)
        self.assertFalse(Sale.objects.exists())

    def test_agro_sale_explicit_permission_and_company(self):
        from django.contrib.auth.models import User
        from apps.accounts.models import UserCompanyAccess
        url, data = self.ready_sale()
        self.assertEqual(self.client.post(url, dict(data, bling_company='1')).status_code, 409)
        user = User.objects.create_user('agro-prepare-only')
        rules = {'core.review_bling': True, 'core.operate_sales': True, 'core.approve_bling': True}
        grant = UserCompanyAccess.objects.create(user=user, company_id=2, rules=rules)
        self.client.force_login(user)
        self.select('2')
        self.assertNotContains(self.client.get(url), 'Confirmar venda e baixar')
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertFalse(Sale.objects.exists())
        grant.rules['core.confirm_sales'] = True
        grant.save()
        self.assertContains(self.client.post(url, data, follow=True), 'Venda confirmada e estoque baixado')
        sale = Sale.objects.get()
        self.assertEqual(sale.created_by, user)
        self.assertEqual(self.client.post(url, dict(data, action='cancel_sale', sale_revision=sale.revision,
                                                   reason='Teste')).status_code, 403)

    def test_agro_sale_database_links_and_rate_revision(self):
        from decimal import Decimal
        from django.db import transaction, IntegrityError
        from apps.sales.taxes import change_rate
        from apps.sales.models import SaleItem
        self.actor._mvet_company_scope = CompanyScope((1,))
        draft = self.draft(invoice_number='123', invoice_series='1')
        self.actor._mvet_company_scope = CompanyScope((2,))
        url, data = self.ready_sale()
        self.client.post(url, data)
        sale = Sale.objects.get(company_id=2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            type(self.other).objects.filter(pk=self.other.pk).update(sale=sale, status='IMPORTED')
        with self.assertRaises(IntegrityError), transaction.atomic():
            SaleItem.objects.create(sale=draft, company_id=2, product=self.product, quantity=1)
        change_rate(actor=self.actor, company_id=2, rule_id=sale.tax_rule_id, rate=Decimal('10'),
                    revision=0, effective_from=sale.date, base='PRODUCTS', reason='Ajuste de teste')
        sale.refresh_from_db()
        self.assertEqual(sale.tax_amount, 9)
        self.assertEqual(sale.tax_revisions.get().company_id, 2)
        self.assertContains(self.client.get(reverse('bling_queue'), {'status':'IMPORTED'}), url)

    def test_agro_sale_failure_after_stock_rolls_back(self):
        from apps.inventory.models import StockBalance
        url, data = self.ready_sale()
        with patch('apps.integrations.agro_sales.audit', side_effect=RuntimeError('failed audit')):
            with self.assertRaises(RuntimeError):
                self.client.post(url, data)
        self.sale.refresh_from_db()
        self.assertFalse(Sale.objects.exists())
        self.assertEqual(self.sale.status, 'PENDING')
        self.assertEqual(StockBalance.objects.get(company_id=2).quantity, 2)

    def test_agro_report_isolated_totals_filters_and_exports(self):
        from decimal import Decimal
        from io import BytesIO
        from zipfile import ZipFile
        self.actor._mvet_company_scope = CompanyScope((1,))
        self.confirmed(customer_name='Cliente primário')
        self.actor._mvet_company_scope = CompanyScope((2,))
        url, data = self.ready_sale()
        self.client.post(url, data)
        report = reverse('agro_sales_report')
        self.assertContains(self.client.get(reverse('company_context')), report)
        for q in ['123', 'Cliente Agro', self.product.sku]:
            page = self.client.get(report, {'q': q})
            self.assertContains(page, url)
            self.assertNotContains(page, 'Cliente primário')
            self.assertEqual(page.context['totals']['count'], 1)
            self.assertEqual(page.context['totals']['revenue'], 95)
            self.assertEqual(page.context['totals']['contribution'], Decimal('-31.35'))
        self.assertEqual(self.client.get(report, {'channel':self.channel.pk}).status_code, 400)
        self.assertContains(self.client.get(report, {'period':'previous_month'}), 'Nenhuma venda encontrada')
        book = self.client.get(report, {'export':'xlsx'})
        with ZipFile(BytesIO(book.content)) as archive:
            sheet = archive.read('xl/worksheets/sheet1.xml').decode()
            self.assertIn('Cliente Agro', sheet)
            self.assertNotIn('Cliente primário', sheet)
            self.assertIn('CMV', sheet)
        self.assertTrue(self.client.get(report, {'export':'pdf'}).content.startswith(b'%PDF'))
        self.sale.refresh_from_db()
        self.client.post(url, dict(action='cancel_sale', reason='Teste', bling_company='2',
                                    revision=self.sale.revision, sale_revision=self.sale.sale.revision))
        page = self.client.get(report, {'status':'all'})
        self.assertContains(page, 'Fora do resultado')
        self.assertEqual(page.context['totals']['revenue'], 0)
        self.assertNotContains(self.client.get(report), 'Cliente Agro')
        for scope in ('1', 'group'):
            self.select(scope)
            self.assertEqual(self.client.get(report).status_code, 403)

    def test_agro_report_permission_projection(self):
        from io import BytesIO
        from zipfile import ZipFile
        from apps.accounts.models import UserCompanyAccess
        url, data = self.ready_sale()
        self.client.post(url, data)
        report = reverse('agro_sales_report')
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2,
                                                 rules={'core.view_sales_report': True})
        self.client.force_login(self.operator)
        self.select('2')
        page = self.client.get(report)
        self.assertContains(page, 'Cliente Agro')
        for term in ['CMV', 'Contribuição', 'Exportar Excel', url]:
            self.assertNotContains(page, term)
        self.assertEqual(self.client.get(report, {'export':'xlsx'}).status_code, 403)
        grant.rules['core.export_sales'] = True
        grant.save()
        with ZipFile(BytesIO(self.client.get(report, {'export':'xlsx'}).content)) as archive:
            for path in archive.namelist():
                content = archive.read(path).decode()
                self.assertNotIn('CMV', content)
                self.assertNotIn('Contribuição', content)
        grant.rules = {'core.export_sales': True}
        grant.save()
        self.assertEqual(self.client.get(report, {'export':'pdf'}).status_code, 403)

    def coverage_case(self, quantity='4'):
        from apps.purchases.test_agro_invoices import XML, SELLER, BUYER
        from apps.purchases.agro_invoices import receive_document
        from apps.purchases.models import GroupInvoiceDocument
        sale_url, data = self.ready_sale(quantity)
        self.client.post(sale_url, data)
        self.sale.refresh_from_db()
        Company.objects.filter(pk=1).update(cnpj=SELLER)
        raw = XML.replace(BUYER, self.sale.connection.issuer).replace('SKU42', self.product.sku)
        receive_document(self.actor, raw.encode())
        doc = GroupInvoiceDocument.objects.get()
        url = reverse('agro_transfer', args=[doc.pk])
        params = dict(action='transfer', location=self.location.pk)
        preview = self.client.post(url, params)
        self.assertContains(preview, 'Confirmar vínculos e transferir')
        self.assertFalse(hasattr(doc, 'transfer'))
        return url, dict(params, approval=preview.context['approval'])

    def test_coverage_full_repeat_cancel_and_reversal(self):
        from decimal import Decimal as D
        from apps.sales.models import AgroCoverage
        from apps.inventory.models import StockBalance
        from django.db import DatabaseError, transaction
        url, params = self.coverage_case()
        sale = Sale.objects.get()
        self.assertEqual(sale.cmv, 225)
        for _ in range(2):
            self.assertEqual(self.client.post(url, params).status_code, 302)
        sale.refresh_from_db()
        link = AgroCoverage.objects.get()
        self.assertEqual(link.quantity, 2)
        self.assertEqual(link.revision.company_id, 2)
        from uuid import uuid4
        from apps.sales.corrections import FIELDS
        post = {name: getattr(sale, name) for name in FIELDS}
        post.update(key=uuid4(), revision=sale.revision, fees=9, reason='Taxa', sales_company='2',
                    channel=sale.channel_id, location=sale.location_id)
        count = StockMovement.objects.count()
        response = self.client.post(reverse('sale_correct', args=[sale.pk]), post)
        self.assertContains(response, 'regularização interempresas')
        self.assertEqual(StockMovement.objects.count(), count)
        self.assertFalse(sale.corrections.filter(key=post['key']).exists())
        self.assertEqual(sale.effective_cmv, D('137.50'))
        self.assertEqual(sale.cmv, 225)
        self.assertEqual(StockBalance.objects.get(company_id=2).quantity, 0)
        self.assertEqual(StockBalance.objects.get(company_id=1).quantity, 8)
        self.assertFalse(FinancialTitle.objects.filter(group_transfer=link.transfer).exists())
        with self.assertRaises(DatabaseError), transaction.atomic():
            AgroCoverage.objects.update(quantity=5)
        self.client.post(reverse('bling_agro_review', args=['venda', self.sale.pk]),
            dict(bling_company='2', action='cancel_sale', reason='Teste', revision=self.sale.revision,
                 sale_revision=sale.revision))
        sale.refresh_from_db()
        self.assertEqual(sale.status, 'CONFIRMED')
        for _ in range(2):
            self.client.post(url, dict(action='reverse', reason='Conferência'))
        sale.refresh_from_db()
        self.assertEqual(sale.effective_cmv, 225)
        self.assertEqual(StockBalance.objects.get(company_id=2).value, D('-112.50'))
        self.assertEqual(StockBalance.objects.get(company_id=1).value, 50)
        self.assertEqual(sale.cost_revisions.count(), 2)

    def test_coverage_surplus_and_invalid_approval(self):
        from decimal import Decimal as D
        from apps.inventory.models import StockBalance
        from apps.sales.models import AgroCoverage
        url, params = self.coverage_case('3')
        self.assertContains(self.client.post(url, dict(params, approval='outro')), 'A prévia mudou')
        self.assertFalse(AgroCoverage.objects.exists())
        self.client.post(url, params)
        self.assertEqual(AgroCoverage.objects.get().quantity, 1)
        self.assertEqual(Sale.objects.get().effective_cmv, 125)
        self.assertEqual(StockBalance.objects.get(company_id=2).value, D('12.50'))

    def test_coverage_partial_and_failure_rolls_back(self):
        from decimal import Decimal as D
        from apps.inventory.models import StockBalance
        from apps.sales.models import AgroCoverage
        url, params = self.coverage_case('5')
        with patch('apps.purchases.agro_coverage.revise', side_effect=RuntimeError('Teste')):
            with self.assertRaises(RuntimeError):
                self.client.post(url, params)
        self.assertEqual(StockBalance.objects.get(company_id=1).quantity, 10)
        self.assertFalse(AgroCoverage.objects.exists())
        self.client.post(url, params)
        self.assertEqual(Sale.objects.get().effective_cmv, D('193.75'))
        balance = StockBalance.objects.get(company_id=2)
        self.assertEqual((balance.quantity, balance.value), (-1, D('-56.25')))

    def test_coverage_multiple_sales_rechecks_preview_and_preserves_month(self):
        from decimal import Decimal as D
        from datetime import date
        from apps.sales.models import AgroCoverage
        from apps.reporting.selectors import sales_summary
        self.outgoing['dataEmissao'] = '2026-11-26 09:00:00'
        url, params = self.coverage_case('3')
        first = Sale.objects.get()
        self.outgoing.update(id=2001, numero='124', chaveAcesso=self.outgoing['chaveAcesso'].replace(
            '000000123', '000000124'), dataEmissao='2026-12-01 10:00:00')
        self.outgoing['itens'][0]['quantidade'] = '2'
        second = services.stage(actor=self.actor, connection=self.sale.connection, payload=self.outgoing)
        review = reverse('bling_agro_review', args=['venda', second.pk])
        sale_params = dict(bling_company='2', action='prepare_sale', revision=second.revision,
                           channel=first.channel_id, location=first.location_id, tax_rule=first.tax_rule_id,
                           discount='0', shipping_received='0', shipping_paid='0', fees='0', difal='0')
        self.client.post(review, sale_params)
        second.refresh_from_db()
        self.client.post(review, dict(sale_params, action='confirm_sale', revision=second.revision))
        self.assertEqual(Sale.objects.count(), 2)
        changed = self.client.post(url, params)
        self.assertContains(changed, 'A prévia mudou')
        self.assertFalse(AgroCoverage.objects.exists())
        self.assertEqual([r['date'] for r in changed.context['rows']], [date(2026,11,26), date(2026,12,1)])
        self.client.post(url, dict(params, approval=changed.context['approval']))
        self.assertEqual(AgroCoverage.objects.count(), 2)
        self.assertEqual(sales_summary(Sale.objects.filter(company_id=2, date__month=11))['cmv'], 125)
        self.assertEqual(sales_summary(Sale.objects.filter(company_id=2, date__month=12))['cmv'], D('68.75'))
        self.client.post(url, dict(action='reverse', reason='Conferência'))
        self.assertEqual(sales_summary(Sale.objects.filter(company_id=2))['cmv'], D('281.25'))

    def test_agro_needs_quote_scope_and_resolution(self):
        from decimal import Decimal as D
        url, params = self.coverage_case()
        needs = reverse('agro_needs')
        count = StockMovement.objects.count()
        self.assertNotContains(self.client.get(needs), 'Fornecimento estimado')
        page = self.client.get(needs, {'rule':self.rule.pk, 'q':self.product.sku})
        self.assertContains(page, 'NF já importada sem transferência')
        self.assertContains(page, reverse('bling_agro_review', args=['venda', self.sale.pk]))
        self.assertEqual(page.context['total_cost'], 10)
        self.assertEqual(page.context['total_gross'], D('10.53'))
        self.assertEqual(page.context['total_tax'], D('0.53'))
        self.assertEqual(page.context['residual'], 0)
        self.assertEqual(self.client.get(needs, {'rule':Sale.objects.get().tax_rule_id}).status_code, 400)
        self.assertEqual(count, StockMovement.objects.count())
        self.client.post(url, params)
        self.assertContains(self.client.get(needs), 'Nenhum saldo negativo')
        self.client.post(url, dict(action='reverse', reason='Teste'))
        self.assertEqual(self.client.get(needs).context['rows'][0]['shortage'], 2)
        for scope in ('1','group'):
            self.select(scope)
            self.assertEqual(self.client.get(needs).status_code, 403)

    def test_agro_needs_limits_to_same_location_and_explicit_access(self):
        from apps.accounts.models import UserCompanyAccess
        from apps.sales.models import TaxRateChange
        from decimal import Decimal as D
        url, params = self.ready_sale('15')
        self.client.post(url, params)
        needs = reverse('agro_needs')
        TaxRateChange.objects.create(company_id=1, rule=self.rule, effective_from=self.sale.issued_on,
                                     rate='10', base='REVENUE', actor=self.actor, reason='Teste')
        page = self.client.get(needs, {'rule': self.rule.pk, 'location':self.location.pk})
        row = page.context['rows'][0]
        self.assertEqual((row['shortage'], row['quantity'], row['missing']), (13, 10, 3))
        self.assertEqual((row['cost'], row['gross'], row['tax']), (50, D('55.56'), D('5.56')))
        UserCompanyAccess.objects.create(user=self.operator, company_id=2,
                                         rules={'core.operate_purchases':True, 'core.view_stock':True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.get(needs).status_code, 403)
        self.assertNotContains(self.client.get(reverse('agro_invoice_intake')), needs)

    def test_dre_coverage_competence_and_group(self):
        from decimal import Decimal as D
        from django.utils import timezone
        self.outgoing['dataEmissao'] = '2026-11-26 09:00:00'
        url, params = self.coverage_case()
        period = dict(start='2026-11-01', end='2026-11-30')
        agro = reverse('agro_dre')
        group = reverse('group_dre')
        before = self.client.get(agro, period).context['columns'][0][1]
        self.assertEqual(before['sales']['cmv'], 225)
        self.client.post(url, params)
        page = self.client.get(agro, period)
        self.assertContains(page, 'CMV efetivo')
        after = page.context['columns'][0][1]
        self.assertEqual(after['sales']['cmv'], D('137.50'))
        from apps.reporting.intercompany import invoices, trace
        self.assertEqual(trace(invoices()).realized[Sale.objects.get().date], 15)
        self.select('1')
        doc = next(iter(invoices().values()))
        tax = dict(owner=1, key=doc.key, digest=doc.digest, previous=0,
                   decision='TAX', amount='2.50', evidence='Apuração de dezembro')
        self.assertEqual(self.client.post(reverse('group_review'), tax).status_code, 302)
        self.select('group')
        nov = self.client.get(group, period)
        self.assertEqual(nov.context['display'][-1][1][-1], after['result'] + 15)
        dec = self.client.get(group, dict(start='2026-12-01', end='2026-12-31'))
        self.assertEqual(dec.context['display'][-1][1][-1], D('-2.50'))
        self.select('2')
        self.assertEqual(after['result'] - before['result'], D('87.50'))
        today = dict(start=timezone.localdate(), end=timezone.localdate())
        self.assertEqual(self.client.get(agro, today).context['columns'][0][1]['expenses']['OPERATING'], 0)
        self.assertEqual(self.client.get(group).status_code, 403)
        self.select('group')
        page = self.client.get(group, period)
        self.assertContains(page, 'Soma do grupo')
        self.assertEqual(page.context['rows'][-1][1], [0, after['result'], after['result']])
        self.assertEqual(self.client.get(agro).status_code, 403)
        self.select('2')
        self.client.post(url, dict(action='reverse', reason='Teste de competência'))
        self.assertEqual(self.client.get(agro, period).context['columns'][0][1], before)
        self.assertEqual(self.client.get(agro, today).context['columns'][0][1]['expenses']['OPERATING'], 0)

    def test_dre_expense_and_grants(self):
        from apps.accounts.models import UserCompanyAccess
        url, data = self.consumption()
        self.client.post(url, data)
        order = Purchase.objects.get()
        self.buy.refresh_from_db()
        self.client.post(url, dict(data, action='confirm', revision=self.buy.revision, purchase_revision=order.revision))
        period = dict(start=self.buy.issued_on, end=self.buy.issued_on)
        agro = reverse('agro_dre')
        group = reverse('group_dre')
        self.client.force_login(self.operator)
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2, can_view_group=True,
                                                 rules={'core.view_sales_report': True})
        self.select('2')
        self.assertEqual(self.client.get(agro).status_code, 403)
        grant.rules = {'core.view_dre': True}
        grant.save()
        page = self.client.get(agro, period)
        self.assertContains(page, 'Embalagens')
        self.assertEqual(page.context['columns'][0][1]['result'], -50)
        self.assertEqual(self.client.get(agro, {'start':'inválido'}).status_code, 400)
        self.assertEqual(self.client.post(agro).status_code, 405)
        self.select('group')
        self.assertEqual(self.client.get(group).status_code, 403)
        UserCompanyAccess.objects.update_or_create(user=self.operator, company_id=1,
            defaults=dict(active=True, can_view_group=True, inherit_legacy=False, rules={'core.view_dre': True}))
        page = self.client.get(group, period)
        self.assertEqual(page.context['rows'][-1][1], [0, -50, -50])
        self.select('1')
        self.assertEqual(self.client.get(agro).status_code, 403)
        self.assertEqual(self.client.get(group).status_code, 403)
        with override_settings(COMPANY_CONTEXT_ENABLED=False):
            self.assertEqual(self.client.get(group).status_code, 403)

    def test_group_dre_suspends_sum_only_on_matching_key(self):
        from apps.purchases.agro_invoices import receive_document
        from apps.purchases.test_agro_invoices import XML, SELLER, BUYER, KEY
        self.actor._mvet_company_scope = CompanyScope((1,))
        sale = services.approve(actor=self.actor, invoice_id=self.other.pk, revision=self.other.revision,
                                data=self.data(), extra_costs=[], reviewed=True)
        self.actor._mvet_company_scope = CompanyScope((2,))
        Company.objects.filter(pk=1).update(cnpj=SELLER)
        xml = XML.replace(BUYER, self.sale.connection.issuer)
        receive_document(self.actor, xml.encode())
        self.select('group')
        url = reverse('group_dre')
        period = dict(start=sale.date, end=sale.date)
        self.assertContains(self.client.get(url, period), 'Soma do grupo')
        receive_document(self.actor, xml.replace(KEY, self.other.access_key).encode())
        page = self.client.get(url, period)
        self.assertContains(page, 'Soma suspensa')
        self.assertNotContains(page, 'Soma do grupo')
        self.assertEqual(page.context['rows'][-1][1], [sale.contribution, 0])

    def test_explicit_receivable_follows_bling_cancellation(self):
        url, data = self.ready_sale()
        self.client.post(url, data)
        self.sale.refresh_from_db()
        sale = self.sale.sale
        self.assertFalse(FinancialTitle.objects.filter(sale=sale).exists())
        receipt = reverse('agro_receivable', args=[sale.pk])
        self.assertRedirects(self.client.post(receipt, dict(sales_company='2', action='register',
                             revision=sale.revision, due_date=sale.date)), receipt)
        self.client.post(url, dict(bling_company='2', action='cancel_sale', revision=self.sale.revision,
                                   sale_revision=sale.revision, reason='Cancelamento de teste'))
        self.assertEqual(FinancialTitle.objects.get(sale=sale).status, 'CANCELLED')

    def test_agro_bling_commission_setup_freezes_at_confirmation(self):
        from apps.commissions.models import AgroPlan
        url, data = self.ready_sale()
        config = reverse('agro_commission_channel', args=[data['channel']])
        rule = dict(sales_company='2', previous=0, name='Vendedor Agro', percent=10, basis='PRODUCTS')
        self.assertRedirects(self.client.post(config, rule), reverse('agro_commissions'))
        self.client.post(url, data)
        self.client.post(url, data)
        plan = AgroPlan.objects.get()
        self.assertEqual((plan.sale.company_id, plan.sale.commission, plan.original), (2, 9, 9))
        self.assertEqual(self.client.get(reverse('agro_sales_report')).context['totals']['commission'], 9)
        self.assertFalse(FinancialTitle.objects.filter(sale=plan.sale).exists())
        self.assertRedirects(self.client.post(config, dict(rule, previous=plan.rule_id, name='', percent=0)),
                             reverse('agro_commissions'))
        plan.sale.refresh_from_db()
        self.assertEqual(plan.sale.commission, 9)

    def test_partial_return_agro(self):
        from decimal import Decimal
        from uuid import uuid4
        from apps.inventory.models import StockBalance
        url, data = self.ready_sale()
        self.client.post(url, data)
        sale = Sale.objects.get(company_id=2)
        route = reverse('agro_return', args=[sale.pk])
        self.assertContains(self.client.get(url), route)
        form = dict(sales_company='2', key=str(uuid4()), revision=sale.revision, item_id=sale.items.get().pk,
                    quantity='1', amount='45', reason='Devolução de uma unidade')
        preview = self.client.post(route, form)
        self.assertContains(preview, 'Confirmar devolução')
        self.assertRedirects(self.client.post(route, dict(form, action='confirm', token=preview.context['token'])), route)
        sale.refresh_from_db()
        self.assertEqual((sale.effective_cmv, sale.tax_amount), (Decimal('56.25'), Decimal('2.93')))
        self.assertEqual(StockBalance.objects.get(company_id=1).quantity, 10)
        self.assertEqual(StockBalance.objects.get(company_id=2).quantity, 1)

    def test_dashboard_purchase_sources(self):
        from datetime import timedelta
        self.receipt_data()
        order = Purchase.objects.get()
        purchase = reverse('agro_dashboard_purchases')
        debts = reverse('agro_dashboard_payables')
        day = dict(start=order.date,end=order.date)
        card = self.client.get(reverse('dashboard'),day)
        self.assertContains(card,purchase)
        self.assertContains(card,debts)
        self.assertEqual(self.client.get(purchase,day).context['total'],card.context['purchases']['amount'])
        self.assertEqual(self.client.get(purchase,day).context['total'],order.total)
        first = FinancialTitle.objects.order_by('due_date').first()
        dates = dict(start=first.due_date,end=first.due_date)
        detail = self.client.get(debts,dates)
        self.assertContains(detail,reverse('agro_payment',args=[first.pk]))
        self.assertEqual(detail.context['total'],self.client.get(reverse('dashboard'),dates).context['payables']['pending'])
        before = order.date-timedelta(days=1)
        self.assertEqual(self.client.get(purchase,dict(start=before,end=before)).context['total'],0)
        self.select('1')
        for url in (purchase,debts):
            self.assertEqual(self.client.get(url).status_code,403)

    def test_agro_bling_register(self):
        from decimal import Decimal
        url, data = self.ready_sale()
        self.client.post(url, data)
        sale = Sale.objects.get(company_id=2)
        listing = reverse('sales')
        detail = reverse('sale_detail', args=[sale.pk])
        api = reverse('sale_result', args=[sale.pk])
        counts = StockMovement.objects.count(), FinancialTitle.objects.count()
        for term in (sale.items.first().sku_snapshot, 'Cliente Agro', sale.invoice_number):
            response = self.client.get(listing, dict(source='bling', q=term, channel=sale.channel_id))
            self.assertContains(response, detail)
            self.assertEqual(response.context['page'].paginator.count, 1)
        self.assertNotContains(self.client.get(listing, dict(source='manual')), detail)
        self.assertEqual(self.client.get(listing, dict(channel=self.channel.pk)).status_code, 400)
        self.assertContains(self.client.get(detail), url)
        self.assertEqual(Decimal(self.client.get(api).json()['cmv']), sale.effective_cmv)
        self.select('1')
        self.assertNotContains(self.client.get(listing), detail)
        for path in (detail, api):
            self.assertEqual(self.client.get(path).status_code, 404)
        self.select('group')
        for path in (listing, detail, api):
            self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(counts, (StockMovement.objects.count(), FinancialTitle.objects.count()))

    def test_agro_bling_recovery(self):
        from uuid import uuid4
        url, data = self.ready_sale()
        self.client.post(url, data)
        sale = Sale.objects.get()
        self.sale.refresh_from_db()
        self.client.post(url, dict(bling_company='2', action='cancel_sale', revision=self.sale.revision,
            sale_revision=sale.revision, reason='Cancelamento indevido'))
        sale.refresh_from_db()
        self.sale.refresh_from_db()
        revision = self.sale.revision
        recovery = reverse('sale_recover', args=[sale.pk])
        post = dict(sales_company='2', key=uuid4(), revision=sale.revision, fees='1', reason='Restaurar NF')
        count = StockMovement.objects.count()
        status = self.sale.source_status
        self.sale.source_status = '2'
        self.sale.save(update_fields=['source_status'])
        self.assertContains(self.client.post(recovery, post), 'Confira o Bling')
        self.assertEqual(StockMovement.objects.count(), count)
        self.sale.source_status = status
        self.sale.save(update_fields=['source_status'])
        for _ in range(2):
            self.assertRedirects(self.client.post(recovery, post), reverse('sale_detail', args=[sale.pk]))
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.revision, self.sale.sale_id), (revision + 1, sale.pk))
        self.assertEqual(StockMovement.objects.count(), count + 1)
        self.assertFalse(FinancialTitle.objects.filter(sale=sale).exists())

    def test_agro_bling_commercial_cost(self):
        from uuid import uuid4
        from apps.sales.corrections import FIELDS
        url, data = self.ready_sale()
        self.client.post(url, data)
        sale = Sale.objects.get()
        approved = type(self.sale).objects.values().get(pk=self.sale.pk)
        counts = StockMovement.objects.count(), FinancialTitle.objects.count()
        detail = reverse('sale_detail', args=[sale.pk])
        correct = reverse('sale_correct', args=[sale.pk])
        cost = reverse('sale_correct_cost', args=[sale.pk])
        post = {name: getattr(sale, name) for name in FIELDS}
        post.update(key=uuid4(), revision=sale.revision, fees=9, reason='Taxa real', sales_company='2',
                    channel=sale.channel_id, location=sale.location_id)
        self.assertRedirects(self.client.post(correct, post), detail)
        sale.refresh_from_db()
        data = {'key': uuid4(), 'revision': sale.revision, 'reason': 'Custo real', 'sales_company': '2',
                f'cost_{sale.items.get().pk}': '45'}
        preview = self.client.post(cost, data)
        self.assertEqual(preview.status_code, 200, preview.content[:200])
        self.assertRedirects(self.client.post(cost, dict(data, confirm=1,
            preview_token=preview.context['preview_token'])), detail)
        sale.refresh_from_db()
        self.assertEqual((sale.fees, sale.effective_cmv), (9, 90))
        self.assertEqual(type(self.sale).objects.values().get(pk=self.sale.pk), approved)
        self.assertEqual((StockMovement.objects.count(), FinancialTitle.objects.count()), counts)

    def test_agro_bling_explicit_fixed(self):
        from apps.commissions.models import AgroPartner, AgroPlan
        url, data = self.ready_sale()
        self.client.post(reverse('agro_commission_settings'), dict(sales_company=2, name='Bling Agro',
            kind='PARTNER_PROFIT', active='on', revision=0, percent=10, reason='Cadastro'))
        person = AgroPartner.objects.get()
        data.update(agro_partner=person.pk, agro_fix='on', agro_fixed='4.25')
        self.client.post(url, data)
        self.assertFalse(Sale.objects.exists())
        self.client.post(url, dict(data, action='prepare_sale'))
        self.sale.refresh_from_db()
        data['revision'] = self.sale.revision
        self.client.post(url, dict(data, agro_fixed='5'))
        self.assertFalse(Sale.objects.exists())
        self.client.post(url, data)
        plan = AgroPlan.objects.get()
        self.assertEqual((plan.rule.partner, plan.rule.source, str(plan.original)), (person, 'FIXED', '4.25'))
        from uuid import uuid4
        correction = dict(key=uuid4(), sales_company=2, sale_revision=plan.sale.revision,
                          revision=0, rate=10, override_total=0, reason='Novo acordo')
        self.assertRedirects(self.client.post(reverse('agro_commission_adjust', args=[plan.pk]), correction),
                             reverse('agro_commission_partner', args=[person.pk]))
        plan.sale.refresh_from_db()
        self.assertEqual((plan.sale.commission, plan.contract.fixed_total), (0, 0))
        self.assertEqual(str(plan.rule.fixed_total), '4.25')

    def test_agro_supplier_history(self):
        from decimal import Decimal
        from apps.purchases.models import PurchaseInstallment
        url, data = self.receipt_data()
        order = Purchase.objects.get()
        supplier = order.supplier
        supplier.notes = 'Condição privada'
        supplier.save()
        other = Purchase.objects.create(company_id=1, supplier=supplier, created_by=self.actor,
            document='Documento privado', date=order.date, status='DRAFT',
            location=order.location, total=500, products_total=500)
        PurchaseInstallment.objects.create(purchase=other, number=1, due_date=order.date, amount=500)
        other.status = 'ORDERED'
        other.save(update_fields=['status'])
        detail = reverse('agro_supplier_detail', args=[supplier.pk])
        api = reverse('agro_supplier_summary', args=[supplier.pk])
        listing = reverse('agro_suppliers')
        self.assertContains(self.client.get(listing, {'q':supplier.document}), detail)
        self.assertNotContains(self.client.get(listing, {'q':'inexistente'}), detail)
        response = self.client.get(detail, {'company_id':1})
        self.assertNotContains(response, 'Documento privado')
        self.assertNotContains(response, 'Condição privada')
        self.assertEqual(len(response.context['prices']), 0)
        self.assertEqual(len(response.context['outstanding']), 2)
        self.assertEqual(response.context['summary']['total'], order.total)
        totals = self.client.get(api, {'company_id':1}).json()
        self.assertEqual(totals['count'], '1')
        self.assertEqual(Decimal(totals['outstanding']), 100)
        self.client.post(url, data)
        self.assertEqual(len(self.client.get(detail).context['prices']), order.items.count())
        self.assertEqual(self.client.get(api).json(), totals)
        from uuid import uuid4
        from apps.finance.models import FinancialAccount
        title = FinancialTitle.objects.filter(company_id=2).first()
        account = FinancialAccount.objects.create(company_id=2, name='Conta teste', kind='BANK', opening_date=title.date)
        self.client.post(reverse('agro_payment', args=[title.pk]), dict(key=uuid4(), revision=title.revision,
            account=account.pk, date=title.date, principal='15', actual='15', discount='0', interest='0'))
        self.assertEqual(Decimal(self.client.get(api).json()['outstanding']), 85)
        self.assertEqual(sum(t.remaining for t in self.client.get(detail).context['outstanding']), 85)
        for selection in ('1','group'):
            self.select(selection)
            for path in (listing, detail, api, reverse('agro_supplier_new'),
                         reverse('agro_supplier_edit', args=[supplier.pk])):
                self.assertEqual(self.client.get(path).status_code, 403)

    def test_agro_supplier_permissions(self):
        from django.contrib.auth import get_user_model
        from apps.accounts.models import UserCompanyAccess
        from apps.purchases.models import Supplier
        user = get_user_model().objects.create_user('comprador-agro')
        grant = UserCompanyAccess.objects.create(user=user, company_id=2, rules={'core.operate_purchases': True})
        self.client.force_login(user)
        self.select('2')
        create = reverse('agro_supplier_new')
        data = dict(supplier_company='2', legal_name='Fornecedor local', active='on',
                    document='12.345.678/0001-11', notes='Não importar')
        self.assertEqual(self.client.post(create, data).status_code, 403)
        grant.rules['core.manage_suppliers'] = True
        grant.save()
        self.assertEqual(self.client.post(create, dict(data, supplier_company='1')).status_code, 403)
        result = self.client.post(create, data)
        supplier = Supplier.objects.get(document='12345678000111')
        self.assertEqual(supplier.notes, '')
        detail = reverse('agro_supplier_detail', args=[supplier.pk])
        edit = reverse('agro_supplier_edit', args=[supplier.pk])
        api = reverse('agro_supplier_summary', args=[supplier.pk])
        self.assertRedirects(result, detail)
        self.assertNotContains(self.client.get(detail), 'Ticket médio')
        self.assertEqual(self.client.get(api).status_code, 403)
        self.assertEqual(self.client.post(edit, data).status_code, 403)
        primary = UserCompanyAccess.objects.create(user=user, company_id=1, rules={'core.manage_suppliers': True})
        self.assertEqual(self.client.get(edit).status_code, 403)
        primary.rules = grant.rules
        primary.save()
        self.assertEqual(self.client.post(edit, dict(data, supplier_company=['1', '2'])).status_code, 403)
        supplier.notes = 'Termos privados'
        supplier.save()
        self.assertNotContains(self.client.get(edit), 'Termos privados')
        self.assertRedirects(self.client.post(edit, dict(data, legal_name='Novo nome')), detail)
        supplier.refresh_from_db()
        self.assertEqual((supplier.legal_name, supplier.notes), ('Novo nome','Termos privados'))
        primary.active = False
        primary.save()
        self.assertEqual(self.client.post(edit, data).status_code, 403)
        supplier.refresh_from_db()
        self.assertEqual((supplier.legal_name, supplier.notes), ('Novo nome','Termos privados'))
        grant.rules = {'core.view_purchase_reports': True}
        grant.save()
        self.assertContains(self.client.get(detail), 'Ticket médio')
        self.assertEqual(self.client.get(api).status_code, 200)
        self.assertEqual(self.client.get(edit).status_code, 403)
        grant.active = False
        grant.save()
        self.assertEqual(self.client.get(api).status_code, 403)

    def test_agro_ncm_draft_and_edit(self):
        from decimal import Decimal
        url, data = self.draft_data()
        self.assertContains(self.client.get(url), 'st_by_ncm')
        self.client.post(url,dict(data,ncm_0='01234567',st_by_ncm='00000000=12,00'))
        self.assertFalse(Purchase.objects.exists())
        self.client.post(url,dict(data,ncm_0='01234567',st_by_ncm='01234567=10,20',difal_by_ncm='01234567=2'))
        self.buy.refresh_from_db()
        order = self.buy.purchase
        item = order.items.get()
        self.assertEqual((item.ncm,item.st,item.difal,item.allocated_total),
                         ('01234567',Decimal('10.20'),2,Decimal('112.20')))
        edit = dict(data,action='edit',revision=self.buy.revision,purchase_revision=order.revision,
                    external_freight='0', st_by_ncm='01234567=3,15', **{
            'installments-TOTAL_FORMS':1, 'installments-INITIAL_FORMS':1,
            'installments-0-amount':'100', 'installments-0-due_date':order.installments.get().due_date})
        self.assertEqual(self.client.post(url,edit).status_code,302)
        order.refresh_from_db()
        item = order.items.get()
        self.assertEqual((item.st,item.difal,item.allocated_total),(Decimal('3.15'),2,Decimal('105.15')))
        self.client.post(url,dict(data,action='confirm',revision=self.buy.revision,purchase_revision=order.revision))
        order.refresh_from_db()
        self.assertEqual(order.status,'ORDERED')
        self.assertEqual(FinancialTitle.objects.get().amount,100)

    def bulk_preview(self, kind, action='ignore', **fields):
        queue = reverse('bling_queue' if kind == 'SALE' else 'bling_purchase_queue')
        page = self.client.get(queue, {'status': 'all'})
        url = reverse('bling_bulk', args=[kind])
        choice = self.client.post(url, dict(bling_company='2', scope='all', all_selection=page.context['bulk_all']))
        self.assertContains(choice, 'Revisar alterações')
        data = dict(bling_company='2', selection=choice.context['selection'], action=action,
                    reason='Conferência da Agro', **fields)
        preview = self.client.post(url, dict(data, preview='1'))
        self.assertTrue(preview.context['preview'], preview.context['form'].errors)
        return url, dict(data, confirmation=preview.context['confirmation'], apply='1')

    def test_both_bulk_queues_do_not_post_or_reimport(self):
        from apps.core.models import AuditLog
        moves = StockMovement.objects.count()
        with patch.object(bling, 'read') as remote:
            for kind, obj, field, original, ignored in [
                    ('SALE', self.sale, 'status', 'PENDING', 'IGNORED'),
                    ('PURCHASE', self.buy, 'rejected', False, True)]:
                checked, revision = obj.checked_at, obj.revision
                for action, state in [('ignore', ignored), ('reopen', original)]:
                    url, data = self.bulk_preview(kind, action)
                    obj.refresh_from_db()
                    self.assertEqual(obj.revision, revision)
                    self.assertEqual(self.client.post(url, data).status_code, 302)
                    self.client.post(url, data)
                    obj.refresh_from_db()
                    revision += 1
                    self.assertEqual((getattr(obj, field), obj.revision, obj.checked_at), (state, revision, checked))
            remote.assert_not_called()
        self.other.refresh_from_db()
        self.other_purchase.refresh_from_db()
        self.assertEqual(self.other.status, 'PENDING')
        self.assertFalse(self.other_purchase.rejected)
        self.assertEqual(AuditLog.objects.filter(operation__startswith='bling_bulk_', after__company=2).count(), 4)
        self.assertEqual(StockMovement.objects.count(), moves)
        self.assertFalse(Sale.objects.exists() or Purchase.objects.exists() or FinancialTitle.objects.exists())

    def test_bulk_preview_owner_actor_scope_and_permission(self):
        from apps.accounts.models import UserCompanyAccess
        url, data = self.bulk_preview('SALE')
        from time import time
        with patch('django.core.signing.time.time', return_value=time()+3700):
            self.assertContains(self.client.post(url, data, follow=True), 'Seleção expirada')
        self.assertContains(self.client.post(url, dict(data, reason='Outro motivo')), 'A decisão mudou')
        self.assertContains(self.client.post(url, dict(data, action='reopen')), 'A decisão mudou')
        self.assertEqual(self.client.post(url, dict(data, bling_company=['2','2'])).status_code, 409)
        self.assertEqual(self.client.post(reverse('bling_bulk', args=['PURCHASE']), data).status_code, 302)
        self.select('group')
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.select('1')
        self.assertEqual(self.client.post(url, data).status_code, 409)
        self.assertEqual(self.client.post(url, dict(data, bling_company='1')).status_code, 403)
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2,
            rules={'core.review_bling': True, 'core.approve_bling': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.post(url, data).status_code, 302)
        url, own = self.bulk_preview('SALE')
        grant.rules = {'core.review_bling': True}
        grant.save()
        self.assertNotContains(self.client.get(reverse('bling_queue')), 'data-select-page')
        self.assertEqual(self.client.post(url, own).status_code, 403)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, 'PENDING')

    def test_bulk_stale_row_blocks_entire_selection_and_history_is_scoped(self):
        from .models import ImportRun
        day = self.sale.issued_on
        for obj, kind, message in [(self.sale, 'SALE', 'Falha da Agro'), (self.sale, 'PURCHASE', 'Fila de entrada'),
                                   (self.other, 'SALE', 'Falha da matriz')]:
            ImportRun.objects.create(actor=self.actor, connection=obj.connection, kind=kind,
                                     start=day, end=day, page=1, message=message)
        second = services.stage(actor=self.actor, connection=self.sale.connection,
            payload=dict(self.outgoing, id=1001, numero='124', serie=2,
                         chaveAcesso=self.outgoing['chaveAcesso'].replace('001000000123', '002000000124')))
        page = self.client.get(reverse('bling_queue'), {'series': '2'})
        self.assertContains(page, 'Falha da Agro')
        self.assertNotContains(page, 'Falha da matriz')
        self.assertNotContains(page, 'Fila de entrada')
        self.assertContains(self.client.get(reverse('bling_purchase_queue')), 'Fila de entrada')
        self.assertEqual(page.context['bulk_count'], 1)
        selected = page.context['bulk_all']
        url, data = self.bulk_preview('SALE')
        self.assertContains(self.client.post(url, dict(data, selection=selected)), 'A decisão mudou')
        self.assertEqual(self.client.post(url, {'bling_company': 2, 'selected': [selected, selected]}).status_code, 302)
        second.revision += 1
        second.save(update_fields=['revision'])
        page = self.client.post(url, data, follow=True)
        self.assertContains(page, 'Nenhuma alteração aplicada')
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, 'PENDING')

    def test_bulk_requires_new_sale_preparation_preserving_financial_fields(self):
        from apps.sales.models import SalesChannel
        url, data = self.ready_sale()
        channel = SalesChannel.objects.create(company_id=2, name='Shopee')
        bulk_url, edit = self.bulk_preview('SALE', 'edit', channel=channel.pk)
        self.assertFalse(self.client.post(bulk_url, dict(edit, channel=self.channel.pk)).context['preview'])
        self.assertEqual(self.client.post(bulk_url, edit).status_code, 302)
        page = self.client.get(url)
        self.assertContains(page, 'O lote alterou')
        fields = page.context['preparation'].initial
        self.assertEqual((fields['channel'], fields['fees'], fields['shipping_paid'], fields['discount']),
                         (channel.pk, 1, 7, 10))
        self.sale.refresh_from_db()
        data.update(revision=self.sale.revision, channel=channel.pk)
        self.client.post(url, data)
        self.assertFalse(Sale.objects.exists())
        self.client.post(url, dict(data, action='prepare_sale'))
        self.sale.refresh_from_db()
        self.client.post(url, dict(data, revision=self.sale.revision))
        sale = Sale.objects.get()
        self.assertEqual((sale.company_id, sale.channel_id, sale.fees, sale.shipping_received), (2, channel.pk, 1, 5))
        self.assertEqual(self.client.get(reverse('bling_queue')).context['bulk_count'], 0)
        self.assertEqual(self.client.get(reverse('bling_purchase_queue'), {'status':'all'}).context['bulk_count'], 0)

    def test_bulk_purchase_classification_and_individual_rejection(self):
        from apps.expenses.models import ChartOfAccount
        detail, _ = self.draft_data()
        checked = self.buy.checked_at
        category = ChartOfAccount.objects.create(company_id=2, code='02.06', name='Embalagens', nature='OPERATING')
        other = ChartOfAccount.objects.create(company_id=1, code='02.06', name='Material', nature='OPERATING')
        url, edit = self.bulk_preview('PURCHASE', 'edit', item_mode='NONSTOCK',
                                      category=category.pk, location=self.location.pk)
        self.assertFalse(self.client.post(url, dict(edit, category=other.pk)).context['preview'])
        self.assertEqual(self.client.post(url, edit).status_code, 302)
        page = self.client.get(detail)
        self.assertEqual(page.context['suggested_category'], category)
        self.assertEqual(page.context['draft_form'].initial['location'], self.location.pk)
        self.buy.refresh_from_db()
        decision = dict(bling_company='2', action='reject', revision=self.buy.revision)
        self.client.post(detail, decision)
        self.buy.refresh_from_db()
        self.assertFalse(self.buy.rejected)
        self.client.post(detail, dict(decision, reason='Sem relação com a compra'))
        self.buy.refresh_from_db()
        self.assertTrue(self.buy.rejected)
        self.client.post(detail, dict(decision, action='reopen', reason='Conferir novamente'))
        self.buy.refresh_from_db()
        self.assertTrue(self.buy.rejected)
        self.client.post(detail, dict(decision, action='reopen', revision=self.buy.revision, reason='Revisar'))
        self.buy.refresh_from_db()
        self.assertFalse(self.buy.rejected)
        self.assertEqual(self.buy.checked_at, checked)
        self.assertEqual(self.buy.review_overrides['category'], category.pk)
        self.assertFalse(Purchase.objects.exists() or FinancialTitle.objects.exists())

    def test_company_store_channels_and_depots(self):
        from decimal import Decimal
        from django.db import IntegrityError, transaction
        from apps.inventory.models import StockLocation
        from apps.sales.models import SalesChannel
        from .models import ReviewDefaults
        full = StockLocation.objects.create(name='Full')
        names = ['Mercado Livre', 'Shopee', 'E-commerce próprio', 'Loja física', 'Outros']
        channels = [SalesChannel.objects.create(company_id=2, name=name) for name in names]
        url = reverse('bling_connection')
        primary = dict(bling_company=1, full_store='42', full_location=self.location.pk,
                       full_channel=self.channel.pk, default_channel=self.channel.pk, default_location=self.location.pk)
        self.select('1')
        self.assertEqual(self.client.post(url, primary).status_code, 302)
        self.select('2')
        self.assertEqual(self.client.post(url, primary).status_code, 409)
        self.assertEqual(self.client.post(url, dict(primary, bling_company=2)).status_code, 200)
        self.assertFalse(ReviewDefaults.objects.filter(pk=2).exists())
        routing = dict(primary, bling_company=2, full_location=full.pk, full_channel=channels[0].pk,
                       default_channel=channels[2].pk)
        self.assertEqual(self.client.post(url, routing).status_code, 302)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ReviewDefaults.objects.filter(pk=2).update(default_channel=self.channel)
        self.assertEqual(services.review_routing(self.other)['channel'], self.channel.pk)
        detail = reverse('bling_agro_review', args=['venda', self.sale.pk])
        for store, channel, location in [('42', channels[0], full), ('43', channels[2], self.location),
                                         ('', channels[2], self.location)]:
            services.stage(actor=self.actor, connection=self.sale.connection,
                           payload=dict(self.outgoing, loja={'id': store}, valorFrete='12.34'))
            initial = self.client.get(detail).context['preparation'].initial
            self.assertEqual((initial['channel'], initial['location']), (channel.pk, location.pk))
            self.assertEqual((initial['shipping_received'], initial['shipping_paid'], initial['fees']),
                             (Decimal('12.34'), Decimal('12.34'), 0))
        for channel in channels:
            url, data = self.bulk_preview('SALE', 'edit', channel=channel.pk)
            self.assertEqual(self.client.post(url, data).status_code, 302)
            self.assertEqual(self.client.get(detail).context['preparation'].initial['channel'], channel.pk)
        self.assertFalse(Sale.objects.exists())

    def test_bonus_bulk_rejects_incompatible_mode_and_other_buyer(self):
        from apps.expenses.models import ChartOfAccount
        self.bonus_data()
        category = ChartOfAccount.objects.create(company_id=2, code='02.06', name='Embalagens', nature='OPERATING')
        url, edit = self.bulk_preview('PURCHASE', 'edit', acquisition_kind='BONUS')
        edit.pop('apply')
        self.assertContains(self.client.post(url, dict(edit, preview='1', acquisition_kind='',
                            item_mode='NONSTOCK', category=category.pk)), 'Confira o CFOP')
        PurchaseInvoiceImport.objects.filter(pk=self.buy.pk).update(buyer_check='MISMATCH')
        self.assertContains(self.client.post(url, dict(edit, preview='1')), 'outra compradora')
        self.buy.refresh_from_db()
        self.assertFalse(self.buy.review_overrides or Purchase.objects.exists())

    def test_agro_dre_mixed_purchase_only_consumption_in_sources(self):
        url, data = self.consumption()
        self.client.post(url, data)
        order = Purchase.objects.get()
        self.buy.refresh_from_db()
        self.client.post(url, dict(data, action='confirm', revision=self.buy.revision, purchase_revision=order.revision))
        page = self.client.get(reverse('agro_dre'), dict(start=self.buy.issued_on, end=self.buy.issued_on))
        group, = page.context['report']['groups']
        detail = self.client.get(group['url'])
        row, = detail.context['page']
        self.assertEqual((row['amount'], detail.context['total']), (50, 50))
        self.assertEqual(row['url'], reverse('agro_purchase_detail', args=[order.pk]))
        self.assertEqual(self.client.get(row['url']).status_code, 200)
        self.assertEqual(self.client.get(page.context['lines'][-1]['url']).context['total'], -50)
