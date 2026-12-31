from copy import deepcopy
from datetime import timedelta
from decimal import Decimal as D
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.contrib.auth.models import Permission, User
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone
from apps.sales.tests import Fixture
from apps.sales.models import Sale
from apps.sales.services import cancel
from apps.inventory.models import StockMovement
from apps.products.models import Product
from apps.finance.models import FinancialTitle
from apps.core.models import AuditLog
from .models import BlingConnection, InvoiceImport
from .services import stage, approve, set_ignored, map_product
from . import bling

ISSUER = '12345678000199'  # Synthetic fixture, no company data.


def payload(**changes):
    result = {'id': 1000, 'numero': '123', 'serie': 1, 'chaveAcesso': '412609'+ISSUER+'550010000001231000000019',
        'dataEmissao': str(timezone.localdate())+' 10:00:00', 'tipo': 1, 'situacao': 5, 'finalidade': 1,
        'valorNota': '100.00', 'valorFrete': '0', 'loja': {'id': 12}, 'numeroPedidoLoja': 'EXT-1',
        'custoMedio': '999999', 'itens': [{'codigo': 'TEST-1', 'descricao': 'Produto sintético',
        'unidade': 'UN', 'quantidade': '2', 'valor': '50', 'tipo': 'P', 'cfop': '5102', 'custo': '999999'}]}
    result.update(changes); return result


class ImportTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        self.connection = BlingConnection.objects.create(pk=1, issuer=ISSUER)

    def staged(self, **changes):
        return stage(actor=self.actor, connection=self.connection, payload=payload(**changes))

    def approve(self, row, **changes):
        return approve(actor=self.actor, invoice_id=row.pk, revision=row.revision, data=self.data(**changes), extra_costs=[('MDR', D('2'))], reviewed=True)

    def test_issued_danfe_approval_and_printing_do_not_duplicate_sale(self):
        row = self.staged(situacao=6, loja=None)
        self.assertEqual(row.status, 'PENDING')
        sale = self.approve(row)
        moves = StockMovement.objects.count()
        fingerprint = row.fingerprint
        for status in (5, 6):
            row = self.staged(situacao=status, loja=None)
            self.assertFalse(row.discrepancy)
            self.assertEqual(row.fingerprint, fingerprint)
            self.assertEqual(row.source_status, str(status))
            self.assertEqual(self.approve(row).pk, sale.pk)
        self.assertEqual(StockMovement.objects.count(), moves)
        self.assertEqual(Sale.objects.count(), 1)
        self.assertEqual(row.approved_source['status'], '6')
        row = self.staged(situacao=2, loja=None)
        self.assertTrue(row.discrepancy)

    def test_issued_danfe_does_not_relax_other_validation(self):
        for changes in ({'tipo': 0}, {'finalidade': 4}, {'chaveAcesso': ''}):
            with self.subTest(changes=changes):
                row = self.staged(situacao=6, **changes)
                self.assertEqual(row.status, 'ERROR')
                with self.assertRaises(ValidationError): self.approve(row)
        self.assertFalse(Sale.objects.exists())

    def test_preview_has_no_effect_and_costs_are_not_retained(self):
        moves = StockMovement.objects.count(); row = self.staged()
        self.assertEqual(row.status, 'PENDING'); self.assertEqual(StockMovement.objects.count(), moves)
        self.assertFalse(Sale.objects.exists()); self.assertFalse(FinancialTitle.objects.exists())
        self.assertNotIn('999999', str(row.source)); self.assertEqual(row.source['number'], '123')

    def test_approve_uses_local_cost_at_confirmation_and_chosen_stock(self):
        row = self.staged(); self.receive(self.product, D('10'), D('15'))
        sale = self.approve(row)
        self.assertEqual(sale.cmv, D('20')); self.assertEqual(sale.invoice_number, '123')
        self.assertEqual(sale.source, 'bling'); self.assertEqual(sale.external_id, '1000')
        self.assertEqual(sale.extra_costs_total, D('2')); self.assertEqual(sale.location, self.location)
        self.product.refresh_from_db(); self.assertEqual(self.product.quantity, 18)
        self.assertEqual(FinancialTitle.objects.count(), 0)

    def test_double_approval_and_cancel_repoll_never_reactivate(self):
        row = self.staged(); sale = self.approve(row)
        self.assertEqual(self.approve(row).pk, sale.pk)
        with patch('apps.integrations.bling.request_json') as remote:
            cancel(actor=self.actor, sale_id=sale.pk, reason='Cancelamento local')
            remote.assert_not_called()
        self.staged(); row.refresh_from_db(); self.assertEqual(row.sale.status, 'CANCELLED')
        self.approve(row); self.assertEqual(Sale.objects.count(), 1)
        self.product.refresh_from_db(); self.assertEqual(self.product.quantity, 10)

    def test_external_cancel_only_flags_divergence(self):
        row = self.staged(); sale = self.approve(row)
        self.staged(situacao=2); row.refresh_from_db(); sale.refresh_from_db()
        self.assertTrue(row.discrepancy); self.assertEqual(sale.status, 'CONFIRMED')
        self.assertEqual(sale.fees, D('3')); self.assertEqual(sale.extra_costs_total, D('2'))
        self.assertEqual(row.approved_source['status'], '5')
        self.assertEqual(row.source['status'], '2')

    def test_ignored_stays_ignored_until_explicit_reopen(self):
        row = self.staged()
        set_ignored(actor=self.actor, invoice_id=row.pk, revision=row.revision, ignored=True, reason='Não incluir')
        self.staged(); row.refresh_from_db(); self.assertEqual(row.status, 'IGNORED')
        with self.assertRaises(ValidationError): self.approve(row)
        set_ignored(actor=self.actor, invoice_id=row.pk, revision=row.revision, ignored=False, reason='Conferir novamente')
        row.refresh_from_db(); self.assertEqual(row.status, 'PENDING')

    def test_stale_revision_and_incomplete_confirmation_block(self):
        row = self.staged(); self.staged(valorNota='90')
        with self.assertRaises(ValidationError): self.approve(row)
        row.refresh_from_db()
        with self.assertRaises(ValidationError):
            approve(actor=self.actor, invoice_id=row.pk, revision=row.revision, data=self.data(), extra_costs=[], reviewed=False)

    def test_shortage_uses_known_local_cost_and_preserves_import_idempotency(self):
        data = payload(); data['itens'][0]['quantidade'] = '100'
        row = stage(actor=self.actor, connection=self.connection, payload=data)
        sale=self.approve(row)
        row.refresh_from_db(); self.assertEqual(row.status, 'IMPORTED'); self.assertEqual(row.sale_id,sale.pk)
        self.product.refresh_from_db();self.assertEqual(self.product.quantity,-90);self.assertEqual(sale.cmv,500)
        self.assertEqual(self.approve(row).pk,sale.pk);self.assertFalse(FinancialTitle.objects.exists())

    def test_manual_duplicate_rejected_without_stock_effect(self):
        self.draft(invoice_number='123', invoice_series='1')
        row = self.staged()
        with self.assertRaises(ValidationError): self.approve(row)
        self.product.refresh_from_db(); self.assertEqual(self.product.quantity, 10)

    def test_external_alias_requires_permission_and_matching_unit(self):
        data = payload(); data['itens'][0]['codigo'] = 'EXTERNAL-LISTING'
        row = stage(actor=self.actor, connection=self.connection, payload=data)
        with self.assertRaises(ValidationError): self.approve(row)
        with self.assertRaises(PermissionDenied):
            map_product(actor=self.operator, invoice_id=row.pk, revision=row.revision, code='EXTERNAL-LISTING', unit='UN', product=self.product)
        map_product(actor=self.actor, invoice_id=row.pk, revision=row.revision, code='EXTERNAL-LISTING', unit='UN', product=self.product)
        row.refresh_from_db(); self.assertEqual(self.approve(row).cmv, D('10'))

    def test_unit_abbreviation_exact_sku_preserves_source_and_quantity(self):
        data = payload(); data['itens'][0]['unidade'] = 'UNID'
        row = stage(actor=self.actor, connection=self.connection, payload=data)
        original = deepcopy(row.source)
        sale = self.approve(row)
        self.assertEqual(sale.cmv, D('10'))
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 8)
        self.assertEqual(self.product.unit, 'UN')
        row.refresh_from_db()
        self.assertEqual(row.source, original)
        self.assertEqual(row.approved_source, original)

    def test_unit_abbreviation_manual_alias_and_next_invoice(self):
        from .services import resolve
        from .models import ProductAlias
        data = payload(); data['itens'][0].update(codigo='EXT-UNIT', unidade='UNID')
        row = stage(actor=self.actor, connection=self.connection, payload=data)
        self.assertIsNone(resolve(self.connection, row.source['items'][0]))
        map_product(actor=self.actor, invoice_id=row.pk, revision=row.revision,
                    code='EXT-UNIT', unit='UNID', product=self.product)
        self.assertEqual(ProductAlias.objects.get(code='EXT-UNIT').unit, '')
        self.assertEqual(resolve(self.connection, row.source['items'][0]), self.product)
        row.refresh_from_db()
        self.assertEqual(self.approve(row).cmv, D('10'))
        self.assertEqual(resolve(self.connection, {'code': 'EXT-UNIT', 'unit': 'UNID'}), self.product)

    def test_unit_equivalence_is_symmetric_and_rejects_other_measures(self):
        from .services import compatible_units, resolve
        self.assertTrue(compatible_units(' unid ', 'un'))
        self.assertTrue(compatible_units('KG', 'KG'))
        for unit in ['KG', 'G', 'L', 'CX', 'PCT', '', 'UNIDADE']:
            self.assertFalse(compatible_units('UN', unit))
            self.assertEqual(resolve(self.connection, {'code': self.product.sku, 'unit': unit}), self.product)
        self.product.active = False; self.product.save()
        self.assertIsNone(resolve(self.connection, {'code': self.product.sku, 'unit': 'UNID'}))

    def test_external_unit_does_not_block_exact_sku(self):
        data = payload(); data['itens'][0]['unidade'] = 'KG'
        row = stage(actor=self.actor, connection=self.connection, payload=data)
        map_product(actor=self.actor, invoice_id=row.pk, revision=row.revision, code='TEST-1', product=self.product)
        row.refresh_from_db()
        self.assertEqual(self.approve(row).cmv, D('10'))
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 8)
        self.assertEqual(self.product.unit, 'UN')

    def test_legacy_aliases_and_empty_unit_follow_code_without_rewriting_history(self):
        from .models import ProductAlias
        from .services import resolve
        ProductAlias.objects.create(connection=self.connection, code='LEGACY', unit='PCT', product=self.product)
        self.assertEqual(resolve(self.connection, {'code':'LEGACY','unit':'KG'}), self.product)
        other = Product.objects.create(sku='OTHER-LEGACY', name='Outro')
        ProductAlias.objects.create(connection=self.connection, code='LEGACY', unit='UN', product=other)
        self.assertIsNone(resolve(self.connection, {'code':'LEGACY','unit':''}))
        data = payload(); data['itens'][0].update(codigo='LEGACY', unidade='')
        row = stage(actor=self.actor, connection=self.connection, payload=data)
        self.assertEqual(row.status, 'PENDING')
        self.client.force_login(self.actor)
        response = self.client.post(reverse('bling_alias', args=[row.pk]), {'alias-code':'LEGACY', 'alias-product':self.product.pk, 'alias-revision':row.revision})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(resolve(self.connection, {'code':'LEGACY','unit':'CX'}), self.product)
        self.assertEqual(ProductAlias.objects.filter(code='LEGACY').count(), 3)
        row.refresh_from_db(); self.assertEqual(self.approve(row).cmv, 10)

    def test_non_sales_and_foreign_issuer_stay_blocked(self):
        for changes in [{'tipo': 0}, {'finalidade': 4}, {'situacao': 2}, {'chaveAcesso': '0'*44}]:
            row = self.staged(**changes)
            self.assertEqual(row.status, 'ERROR')
            with self.assertRaises(ValidationError): self.approve(row)
        data = payload(); data['itens'][0]['cfop'] = '5905'
        row = stage(actor=self.actor, connection=self.connection, payload=data)
        self.assertEqual(row.status, 'ERROR')

    def test_permissions_in_services_and_urls_and_no_cost_leak(self):
        row = self.staged()
        with self.assertRaises(PermissionDenied):
            approve(actor=self.operator, invoice_id=row.pk, revision=row.revision, data=self.data(), extra_costs=[], reviewed=True)
        self.client.force_login(self.operator)
        self.assertEqual(self.client.get(reverse('bling_queue')).status_code, 403)
        self.assertEqual(self.client.get(reverse('bling_detail', args=[row.pk])).status_code, 403)
        self.operator.user_permissions.add(Permission.objects.get(codename='review_bling'))
        response = self.client.get(reverse('bling_detail', args=[row.pk])); self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '999999'); self.assertNotContains(response, 'Conferir e confirmar venda')
        self.assertEqual(self.client.post(reverse('bling_detail', args=[row.pk]), {}).status_code, 403)
        self.assertEqual(self.client.get(reverse('bling_connection')).status_code, 403)

    def test_csrf_and_post_only_on_mutations(self):
        self.client.force_login(self.actor)
        self.assertEqual(self.client.get(reverse('bling_connect')).status_code, 405)
        client = Client(enforce_csrf_checks=True); client.force_login(self.actor)
        self.assertEqual(client.post(reverse('bling_query'), {}).status_code, 403)

    def test_missing_deductions_use_authorized_zero_default(self):
        from .forms import ReviewForm
        row = self.staged()
        form = ReviewForm({}, invoice=row)
        self.assertFalse(form.is_valid())
        for field in ['discount', 'fees', 'difal', 'commission', 'shipping_paid', 'other_costs']:
            self.assertNotIn(field, form.errors)


@override_settings(BLING_TOKEN_KEY=Fernet.generate_key().decode(), BLING_CLIENT_ID='synthetic-id', BLING_CLIENT_SECRET='synthetic-secret',
                   BLING_REDIRECT_URI='http://testserver/integracoes/bling/retorno/', BLING_ISSUER_CNPJ=ISSUER)
class AdapterTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        self.connection = BlingConnection.objects.create(pk=1, issuer=ISSUER)
        bling.store_tokens(self.connection, {'access_token': 'synthetic-access', 'refresh_token': 'synthetic-refresh', 'expires_in': 3600})

    @override_settings(COMPANY_CONTEXT_ENABLED=True, BLING_AGRO_CLIENT_ID='agro-id',
                       BLING_AGRO_CLIENT_SECRET='agro-secret')
    def test_secondary_authorization_state_tokens_and_disconnect(self):
        from apps.core.models import Company
        Company.objects.update_or_create(pk=2, defaults={'active': True, 'cnpj': '12345678000299'})
        self.client.force_login(self.actor)
        def select(value):
            session = self.client.session
            session['company_selection'] = value
            session.save()

        select('2')
        self.assertContains(self.client.get(reverse('bling_connection')), 'Autorizar no Bling')
        response = self.client.post(reverse('bling_connect'), {'bling_company': '2'})
        self.assertIn('client_id=agro-id', response['Location'])
        state = self.client.session['bling_oauth']['state']
        select('1')
        with patch.object(bling, 'request_json') as remote:
            self.client.get(reverse('bling_callback'), {'state': state, 'code': 'synthetic'})
            remote.assert_not_called()

        select('2')
        self.client.post(reverse('bling_connect'), {'bling_company': '2'})
        state = self.client.session['bling_oauth']['state']
        tokens = {'access_token': 'agro-only', 'refresh_token': 'refresh-agro', 'expires_in': 3600}
        with patch.object(bling, 'request_json', return_value=tokens) as remote:
            self.client.get(reverse('bling_callback'), {'state': state, 'code': 'synthetic'})
            self.assertEqual(remote.call_args.kwargs['company_id'], 2)
        agro = BlingConnection.objects.get(company_id=2)
        self.assertEqual(agro.issuer, '12345678000299')
        with patch.object(bling, 'request_json', return_value={'data': []}) as remote:
            bling.read('/nfe', company_id=2)
            self.assertEqual(remote.call_args.kwargs['token'], 'agro-only')
            bling.read('/nfe')
            self.assertEqual(remote.call_args.kwargs['token'], 'synthetic-access')
        with self.settings(BLING_AGRO_CLIENT_ID='synthetic-id'), patch.object(bling, 'request_json') as remote:
            with self.assertRaises(bling.BlingError):
                bling.read('/nfe', company_id=2)
            remote.assert_not_called()
        original = self.connection.tokens
        BlingConnection.objects.filter(pk=agro.pk).update(expires_at=timezone.now()-timedelta(minutes=1))
        rotated = dict(tokens, access_token='new-agro', refresh_token='rotated-agro')
        with patch.object(bling, 'request_json', side_effect=[rotated, {'data': []}]) as remote:
            bling.read('/nfe', company_id=2)
            refresh, fetch = remote.call_args_list
            self.assertEqual(refresh.kwargs, {'company_id': 2, 'form': {
                'grant_type': 'refresh_token', 'refresh_token': 'refresh-agro'}})
            self.assertEqual(fetch.kwargs, {'company_id': 2, 'token': 'new-agro'})
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.tokens, original)
        Company.objects.filter(pk=2).update(cnpj='12345678000399')
        with patch.object(bling, 'request_json') as remote:
            with self.assertRaises(bling.BlingError):
                bling.read('/nfe', company_id=2)
            remote.assert_not_called()
        Company.objects.filter(pk=2).update(cnpj=agro.issuer)
        self.client.post(reverse('bling_disconnect'), {'bling_company': '2'})
        agro.refresh_from_db()
        self.connection.refresh_from_db()
        self.assertFalse(agro.tokens)
        self.assertTrue(self.connection.tokens)

    @override_settings(COMPANY_CONTEXT_ENABLED=True)
    def test_stale_bling_forms_do_not_follow_company_switch(self):
        from apps.core.models import Company
        from .models import BlingSchedule, ImportRun
        Company.objects.update_or_create(pk=2, defaults={'active': True, 'cnpj': '12345678000299'})
        self.client.force_login(self.actor)
        for old, current in [('1', '2'), ('2', '1')]:
            session = self.client.session
            session['company_selection'] = old
            session.save()
            for url in ('bling_connection', 'bling_schedules', 'bling_queue', 'bling_purchase_queue'):
                self.assertContains(self.client.get(reverse(url)), f'name="bling_company" value="{old}"')
            session = self.client.session
            session['company_selection'] = current
            session.save()
            before = list(BlingSchedule.objects.values_list('pk', 'revision').order_by('pk'))
            with patch.object(bling, 'sync_page') as sync:
                for url in ('bling_disconnect', 'bling_connect', 'bling_connection', 'bling_schedules',
                            'bling_query', 'bling_purchase_query'):
                    response = self.client.post(reverse(url), {'bling_company': old, 'kind': 'SALE'},
                                                HTTP_ACCEPT='application/json')
                    self.assertEqual(response.status_code, 409, url)
                    self.assertIn('recarregue', response.json()['message'])
                sync.assert_not_called()
            for data in ({}, {'bling_company': [old, current]}):
                self.assertEqual(self.client.post(reverse('bling_disconnect'), data).status_code, 409)
            self.assertEqual(before, list(BlingSchedule.objects.values_list('pk', 'revision').order_by('pk')))
            self.assertNotIn('bling_oauth', self.client.session)
            self.connection.refresh_from_db()
            self.assertTrue(self.connection.tokens)
            self.assertFalse(ImportRun.objects.exists())

        today = str(timezone.localdate())
        with patch.object(bling, 'read', return_value={'data': []}) as remote:
            for url in ('bling_query', 'bling_purchase_query'):
                response = self.client.post(reverse(url), {
                    'bling_company': '1', 'start': today, 'end': today, 'page': 1, 'source_status': 5,
                }, HTTP_ACCEPT='application/json')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(remote.call_args.kwargs['company_id'], 1)
        self.assertEqual(ImportRun.objects.filter(connection=self.connection).count(), 2)

    @override_settings(COMPANY_CONTEXT_ENABLED=True)
    def test_agro_queues_keep_repeated_external_ids_apart(self):
        from apps.accounts.company_context import CompanyScope
        from apps.core.models import Company
        from .models import PurchaseInvoiceImport
        from .test_purchase_import import incoming
        from . import purchase_services
        agro_issuer = '12345678000299'
        Company.objects.update_or_create(pk=2, defaults={'cnpj': agro_issuer, 'active': True})
        connection = BlingConnection.objects.create(pk=2, company_id=2, issuer=agro_issuer, tokens='synthetic')
        def numbered(factory, number):
            document = factory(numero=number)
            key = document['chaveAcesso']
            document['chaveAcesso'] = key[:25] + number.zfill(9) + key[34:]
            return document

        stage(actor=self.actor, connection=self.connection, payload=numbered(payload, '77777'))
        purchase_services.stage(actor=self.actor, connection=self.connection, payload=numbered(incoming, '77777'))
        self.actor._mvet_company_scope = CompanyScope((2,))
        sale = numbered(payload, '88888')
        sale['chaveAcesso'] = sale['chaveAcesso'].replace(ISSUER, agro_issuer)
        self.client.force_login(self.actor)
        session = self.client.session
        session['company_selection'] = '2'
        session.save()
        for kind, model, url, document in [
            ('SALE', InvoiceImport, 'bling_queue', sale),
            ('PURCHASE', PurchaseInvoiceImport, 'bling_purchase_queue', numbered(incoming, '88888')),
        ]:
            for _ in range(2):
                with patch.object(bling, 'read', side_effect=[{'data': [{'id': 1000}]}, {'data': document}]) as remote:
                    run = bling.sync_page(actor=self.actor, kind=kind, start=timezone.localdate(), end=timezone.localdate())
                    self.assertEqual([call.kwargs['company_id'] for call in remote.call_args_list], [2, 2])
                self.assertEqual((run.connection_id, run.processed, run.errors), (connection.pk, 1, 0))
            self.assertEqual(model.objects.filter(external_id='1000').count(), 2)
            page = self.client.get(reverse(url))
            self.assertContains(page, '88888')
            self.assertNotContains(page, '77777')
        self.assertFalse(Sale.objects.exists())
        from apps.purchases.models import Purchase
        self.assertFalse(Purchase.objects.exists())

    def test_encryption_and_refresh_failure_does_not_log_secret(self):
        self.assertNotIn('synthetic-access', self.connection.tokens)
        self.connection.expires_at = timezone.now() - timedelta(seconds=1); self.connection.save()
        with patch.object(bling, 'request_json', side_effect=[{'access_token': 'rotated', 'refresh_token': 'rotated-refresh', 'expires_in': 3600}, bling.BlingError('Falha sintética')]):
            with self.assertRaises(bling.BlingError): bling.read('/nfe/1000')
        self.connection.refresh_from_db()
        self.assertIn('rotated-refresh', bling.cipher().decrypt(self.connection.tokens.encode()).decode())
        self.assertNotIn('synthetic-secret', str(list(AuditLog.objects.values())))

    def test_page_reads_details_and_safe_repeat(self):
        for _ in range(2):
            with patch.object(bling, 'read', side_effect=[{'data': [{'id': 1000}]}, {'data': payload()}]):
                run = bling.sync_page(actor=self.actor, start=timezone.localdate(), end=timezone.localdate())
            self.assertEqual(run.processed, 1); self.assertEqual(run.errors, 0); self.assertFalse(run.has_more)
        self.assertEqual(InvoiceImport.objects.count(), 1); self.assertFalse(Sale.objects.exists())

    def test_page_failure_is_recorded_and_does_not_create_sales(self):
        with patch.object(bling, 'read', side_effect=bling.BlingError('Limite atingido')):
            run = bling.sync_page(actor=self.actor, start=timezone.localdate(), end=timezone.localdate())
        self.assertEqual(run.errors, 1); self.assertIn('Limite', run.message); self.assertFalse(Sale.objects.exists())

    def test_oauth_rejects_missing_wrong_expired_and_replayed_state(self):
        self.client.force_login(self.actor)
        with patch.object(bling, 'authorize') as auth:
            self.client.get(reverse('bling_callback'), {'code': 'hidden', 'state': 'wrong'})
            auth.assert_not_called()
            response = self.client.post(reverse('bling_connect'))
            self.assertEqual(response.status_code, 302)
            state = self.client.session['bling_oauth']['state']
            self.client.get(reverse('bling_callback'), {'code': 'hidden', 'state': state})
            auth.assert_called_once()
            self.client.get(reverse('bling_callback'), {'code': 'hidden', 'state': state})
            auth.assert_called_once()

    def test_adapter_rejects_remote_writes_and_arbitrary_paths(self):
        for path in ['/nfe/1000/cancelar', 'https://example.com/', '/produtos/1/excluir']:
            with self.assertRaises(bling.BlingError): bling.request_json(path, form={'operation': 'write'})
            with self.assertRaises(bling.BlingError): bling.request_json(path)

    def test_disconnect_keeps_pending_notes(self):
        stage(actor=self.actor, connection=self.connection, payload=payload())
        bling.disconnect(actor=self.actor); self.connection.refresh_from_db()
        self.assertEqual(self.connection.tokens, ''); self.assertEqual(InvoiceImport.objects.count(), 1)

from concurrent.futures import ThreadPoolExecutor
from unittest import skipUnless
from django.db import connection as db_connection, connections, transaction, DatabaseError, close_old_connections
from django.test import TransactionTestCase


@skipUnless(db_connection.vendor == 'postgresql', 'PostgreSQL locking/history gate')
class ImportPostgresTests(Fixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.connection = BlingConnection.objects.create(pk=1, issuer=ISSUER)
        self.row = stage(actor=self.actor, connection=self.connection, payload=payload())

    def test_concurrent_approval_creates_one_sale_and_one_debit(self):
        data = self.data(); actor_id = self.actor.pk; pk = self.row.pk; revision = self.row.revision
        def worker():
            close_old_connections()
            try:
                actor = User.objects.get(pk=actor_id)
                return approve(actor=actor, invoice_id=pk, revision=revision, data=data, extra_costs=[], reviewed=True).pk
            finally: connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: worker(), range(2)))
        self.assertEqual(results[0], results[1]); self.assertEqual(Sale.objects.count(), 1)
        self.product.refresh_from_db(); self.assertEqual(self.product.quantity, 8)
        self.assertEqual(FinancialTitle.objects.count(), 0)

    def test_import_identity_and_approved_snapshot_are_protected_in_database(self):
        approve(actor=self.actor, invoice_id=self.row.pk, revision=self.row.revision, data=self.data(), extra_costs=[], reviewed=True)
        for values in [{'external_id': 'changed'}, {'approved_source': {}}, {'sale_id': None, 'status': 'PENDING'}]:
            with self.assertRaises(DatabaseError), transaction.atomic():
                InvoiceImport.objects.filter(pk=self.row.pk).update(**values)
        with self.assertRaises(DatabaseError), transaction.atomic():
            InvoiceImport.objects.filter(pk=self.row.pk).delete()
