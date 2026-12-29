from decimal import Decimal as D
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from apps.sales.tests import Fixture
from apps.products.pricing import sale_price, configure_fixed_price
from apps.inventory.models import StockMovement, StockBalance
from . import bling, stock_comparison as service
from .models import BlingStockCorrection


class StockComparisonTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        self.company.default_stock_location = self.location
        self.company.save()
        self.remote_price = D('9.10')
        self.remote_quantity = D('7')
        self.remote_calls = []
        self.mock = patch('apps.integrations.bling.read', side_effect=self.remote)
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def remote(self, path, *, method='GET', payload=None):
        if method != 'GET':
            self.remote_calls.append((path, method, payload))
            if method == 'PATCH': self.remote_price = payload['preco']
            else: self.remote_quantity = payload['quantidade']
            return {'data': {'id': 900}}
        if path.startswith('/depositos'):
            return {'data': [{'id': 42, 'descricao': 'Loja externa', 'situacao': 1}]}
        product = {'nome': 'Produto externo', 'id': 99, 'codigo': self.product.sku, 'preco': self.remote_price,
                   'tipo': 'P', 'formato': 'S', 'situacao': 'A'}
        if path.startswith('/produtos?'):
            return {'data': [product]}  # Real list schema does not include unidade.
        if path == '/produtos/99': return {'data': dict(product, unidade='UN')}
        if path.startswith('/estoques/saldos/42?'):
            self.assertEqual(parse_qs(urlsplit(path).query)['idsProdutos[]'], ['99'])
            return {'data': [{'produto': {'id': 99}, 'saldoFisicoTotal': self.remote_quantity}]}
        raise AssertionError(path)

    def row(self):
        return service.comparison(actor=self.actor, products=[self.product], location=self.location, deposit='42')[0]

    def apply(self, row, field='price', direction='mvet'):
        return service.apply(actor=self.actor, token=row['token'], field=field, direction=direction, reason='Conferência sintética')

    def test_prices_both_directions_and_fixed_zero(self):
        result = self.apply(self.row())
        self.assertEqual(result.status, 'DONE')
        self.product.refresh_from_db()
        self.assertEqual(sale_price(self.product, D(50), D(35)), D('9.10'))
        configure_fixed_price(actor=self.actor, product_id=self.product.pk, price=D('0'))
        result = self.apply(self.row(), direction='bling')
        self.assertEqual(result.status, 'DONE')
        self.assertEqual(self.remote_price, 0)
        self.assertEqual(self.remote_calls[0], ('/produtos/99', 'PATCH', {'preco': D(0)}))
        configure_fixed_price(actor=self.actor, product_id=self.product.pk, price=None)
        self.product.refresh_from_db()
        self.assertEqual(sale_price(self.product, D(5), D(35)), D('6.75'))

    def test_stock_both_directions_no_historic_cmv_change_and_replay(self):
        sale = self.confirmed()
        cmv = sale.cmv
        row = self.row()
        result = self.apply(row, field='quantity')
        self.assertEqual(result.status, 'DONE')
        count = StockMovement.objects.count()
        self.assertEqual(self.apply(row, field='quantity').pk, result.pk)
        self.assertEqual(StockMovement.objects.count(), count)
        self.assertEqual(StockBalance.objects.get(product=self.product, location=self.location).quantity, 7)
        sale.refresh_from_db()
        self.assertEqual(sale.cmv, cmv)
        self.remote_quantity = D(2)
        result = self.apply(self.row(), field='quantity', direction='bling')
        self.assertEqual(result.status, 'DONE')
        self.assertEqual(self.remote_quantity, 7)
        self.assertEqual(self.remote_calls[0][2]['deposito'], {'id': 42})
        self.assertEqual(self.remote_calls[0][2]['operacao'], 'B')
        self.assertNotIn('custo', self.remote_calls[0][2])

    def test_stale_local_and_remote_refused(self):
        row = self.row()
        self.receive(self.product, D(1), D(5))
        with self.assertRaises(ValidationError): self.apply(row)
        row = self.row()
        self.remote_price = D(10)
        result = self.apply(row)
        self.assertEqual(result.status, 'FAILED')
        self.product.refresh_from_db()
        self.assertIsNone(self.product.fixed_sale_price)
        self.assertFalse(self.remote_calls)

    def test_ambiguous_remote_failure_never_automatically_retried(self):
        row = self.row()
        original = self.remote
        def failed(path, **kwargs):
            if kwargs.get('method') == 'PATCH':
                original(path, **kwargs)
                raise bling.BlingError('Resposta perdida')
            return original(path, **kwargs)
        with patch('apps.integrations.bling.read', side_effect=failed):
            result = self.apply(row, direction='bling')
            self.assertEqual(result.status, 'UNKNOWN')
            self.assertEqual(self.apply(row, direction='bling').pk, result.pk)
            with self.assertRaises(ValidationError): self.apply(self.row(), direction='bling')
        self.assertEqual(len(self.remote_calls), 1)
        BlingStockCorrection.objects.filter(pk=result.pk).update(created_at=timezone.now()-timezone.timedelta(minutes=6))
        service.acknowledge(actor=self.actor, correction_id=result.pk, reason='Valor conferido no cadastro externo')
        result.refresh_from_db()
        self.assertEqual(result.status, 'REVIEWED')

    def test_missing_and_duplicate_are_not_zero(self):
        original = self.remote
        for mode in ('missing', 'duplicate'):
            def bad(path, **kwargs):
                result = original(path, **kwargs)
                if mode == 'missing' and path.startswith('/estoques'): result['data'] = []
                if mode == 'duplicate' and path.startswith('/produtos?'): result['data'] *= 2
                if mode == 'unit' and path == '/produtos/99': result['data']['unidade'] = 'KG'
                return result
            with patch('apps.integrations.bling.read', side_effect=bad):
                row = self.row()
                self.assertIn('error', row)
                self.assertNotIn('token', row)

    def test_preview_post_only_permissions_and_tamper(self):
        url = reverse('bling_stock_comparison')
        self.client.force_login(self.operator)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.actor)
        page = self.client.get(url, {'location': self.location.pk, 'deposit': 42})
        self.assertContains(page, 'Corrigir MVet usando Bling')
        token = page.context['rows'][0]['token']
        preview = self.client.post(url, {'token': token, 'field': 'price', 'direction': 'mvet', 'reason': 'Conferência'})
        self.assertContains(preview, 'Confirmar correção no MVET')
        self.assertFalse(BlingStockCorrection.objects.exists())
        response = self.client.post(url, {'action': 'confirm', 'approval': preview.context['preview']['approval']})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(BlingStockCorrection.objects.get().status, 'DONE')
        response = self.client.post(url, {'action': 'confirm', 'approval': 'tampered'})
        self.assertContains(response, 'Confirmação expirada')
        self.assertEqual(BlingStockCorrection.objects.count(), 1)

    def test_no_cost_reference_and_negative_stock_blocked(self):
        other = StockBalance.objects.get(product=self.product, location=self.location)
        other.average_cost = 0
        other.save()
        self.remote_quantity = D(15)
        result = self.apply(self.row(), field='quantity')
        self.assertEqual(result.status, 'FAILED')
        self.assertIn('sem custo', result.message)
        self.remote_quantity = D(-1)
        self.assertEqual(self.apply(self.row(), field='quantity').status, 'FAILED')

    def test_adapter_allowlist_and_exact_decimal_json(self):
        for method, path, payload in [('DELETE', '/produtos/99', {}), ('PATCH', '/produtos/99', {'custo': 10}),
                                      ('POST', '/nfe', {}), ('POST', '/estoques', {'operacao': 'E'})]:
            with self.assertRaises(bling.BlingError): bling.request_json(path, method=method, payload=payload)
        self.assertEqual(bling.decimal_json({'preco': D('999999999999.99')}), '{"preco":999999999999.99}')

    def test_create_product_from_bling_with_optional_stock_and_replay(self):
        from apps.products.models import Product
        remote_id = self.product.pk
        self.product.sku = 'NEW-BLING'
        token = service.new_product_preview(actor=self.actor, remote_id='99', location=self.location, deposit='42')
        arguments = dict(actor=self.actor, token=token, name='Produto novo', price=D('9.10'), include_stock=True, cost=D('4.50'), reason='Contagem inicial conferida')
        product = service.create_product(**arguments)
        product.refresh_from_db()
        self.assertEqual((product.quantity, product.average_cost, product.fixed_sale_price), (D(7), D('4.5'), D('9.10')))
        self.assertEqual(service.create_product(**arguments).pk, product.pk)
        self.assertEqual(Product.objects.filter(sku='NEW-BLING').count(), 1)
        self.assertNotEqual(product.pk, remote_id)
        self.assertFalse(self.remote_calls)

    def test_create_without_stock_and_missing_cost_rejected(self):
        from apps.products.models import Product
        self.product.sku = 'NO-STOCK'
        token = service.new_product_preview(actor=self.actor, remote_id='99', location=self.location, deposit='42')
        args = dict(actor=self.actor, token=token, name='Novo', price=D(9), include_stock=True, cost=None, reason='Cadastro')
        with self.assertRaises(ValidationError): service.create_product(**args)
        self.assertFalse(Product.objects.filter(sku='NO-STOCK').exists())
        args['include_stock'] = False
        result = service.create_product(**args)
        self.assertEqual(result.quantity, 0)
        self.assertFalse(result.movements.exists())

    def test_catalog_creation_web_and_permissions(self):
        from apps.products.models import Product
        self.product.sku = 'CATALOG-NEW'
        url = reverse('bling_product_catalog')
        self.client.force_login(self.operator)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.actor)
        params = dict(location=self.location.pk, deposit=42, search='sku', q='CATALOG-NEW')
        page = self.client.get(url, params)
        self.assertContains(page, 'Cadastrar no MVet')
        params['product'] = '99'
        page = self.client.get(url, params)
        self.assertContains(page, 'Confirmar cadastro no MVet')
        token = page.context['form'].initial['token']
        response = self.client.post(url, dict(token=token, name='Novo pelo formulário', price='8.50', reason='Conferido'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Product.objects.get(sku='CATALOG-NEW').fixed_sale_price, D('8.5'))
        self.assertEqual(self.client.post(url, dict(token='invalid', name='X', price='2', reason='X')).status_code, 200)


    def test_extra_decimals_are_normalized_but_invalid_values_rejected(self):
        self.remote_price = D('9.105')
        self.remote_quantity = D('7.123456')
        row = self.row()
        self.assertEqual(row['remote']['price'], '9.11')
        self.assertEqual(row['remote']['quantity'], '7.1235')
        self.assertEqual(self.apply(row).status, 'DONE')
        for invalid in (None, '', 'NaN', 'Infinity', '1e50'):
            with self.assertRaises(ValidationError): service.decimal(invalid, '.01')
        self.remote_quantity = None
        self.assertIn('error', self.row())

    def test_saved_query_filter_return_logout_and_explicit_refresh(self):
        url = reverse('bling_stock_comparison')
        self.client.force_login(self.actor)
        params = {'location': self.location.pk, 'deposit': '42', 'q': self.product.sku}
        first = self.client.get(url, params)
        self.assertEqual(len(first.context['rows']), 1)
        with patch('apps.integrations.bling.read', side_effect=AssertionError('Unexpected API call')):
            for filters in ({}, {'differences': 'on'}, {'differences': ''}):
                response = self.client.get(url, filters)
                self.assertEqual(len(response.context['rows']), 1)
                self.assertEqual(response.context['form']['q'].value(), self.product.sku)
            self.client.logout()
            self.client.force_login(self.actor)
            self.assertEqual(len(self.client.get(url).context['rows']), 1)
        self.remote_price = D('12.00')
        response = self.client.get(url, dict(params, refresh='1'), follow=True)
        self.assertEqual(response.context['rows'][0]['remote']['price'], '12.00')
        self.assertNotIn('refresh=', response.redirect_chain[-1][0])

    def test_search_sku_exact_and_only_matching_remote_products(self):
        self.client.force_login(self.actor)
        url = reverse('bling_stock_comparison')
        response = self.client.get(url, {'location': self.location.pk, 'deposit': '42', 'q': self.product.name})
        self.assertEqual(response.context['page'].paginator.count, 0)
        original = self.remote
        def unrelated(path, **kwargs):
            result = original(path, **kwargs)
            if path.startswith('/produtos?'):
                result['data'].append(dict(result['data'][0], codigo='UNRELATED', id=101))
            return result
        with patch('apps.integrations.bling.read', side_effect=unrelated):
            self.assertNotIn('error', self.row())

    def test_saved_result_after_correction_and_stale_values_still_blocked(self):
        self.client.force_login(self.actor)
        url = reverse('bling_stock_comparison')
        response = self.client.get(url, {'location': self.location.pk, 'deposit': '42'})
        token = response.context['rows'][0]['token']
        preview = self.client.post(url, {'token': token, 'field': 'price', 'direction': 'mvet', 'reason': 'Conferido'})
        self.client.post(url, {'action': 'confirm', 'approval': preview.context['preview']['approval']})
        with patch('apps.integrations.bling.read', side_effect=AssertionError('Unexpected API call')):
            response = self.client.get(url)
        row = response.context['rows'][0]
        self.assertFalse(row['price_diff'])
        self.assertEqual(row['local']['price'], '9.10')
        self.remote_quantity = D('100')
        self.assertEqual(self.apply(row, field='quantity').status, 'FAILED')

    def test_saved_snapshot_remains_valid_after_thirty_minutes(self):
        from django.core import signing
        with patch('django.core.signing.time.time', return_value=1000):
            token = self.row()['token']
        self.assertEqual(service.decode(self.actor, token)['product'], self.product.pk)
        with self.assertRaises(ValidationError): service.decode(self.actor, token + 'tampered')


    def test_difference_filter_hides_and_restores_matching_row_without_api(self):
        self.remote_price = D(service.local(self.product, self.location)['price'])
        self.remote_quantity = D(service.local(self.product, self.location)['quantity'])
        self.client.force_login(self.actor)
        url = reverse('bling_stock_comparison')
        self.client.get(url, {'location': self.location.pk, 'deposit': '42'})
        with patch('apps.integrations.bling.read', side_effect=AssertionError('Unexpected API call')):
            self.assertEqual(self.client.get(url, {'differences': 'on'}).context['rows'], [])
            self.assertEqual(len(self.client.get(url, {'differences': ''}).context['rows']), 1)


    def test_numeric_sku_order_before_pagination_and_saved_page(self):
        from apps.products.models import Product
        from .models import BlingComparisonCache
        Product.objects.filter(pk=self.product.pk).update(active=False)
        skus = [str(n) for n in range(55, 0, -1)] + ['A1']
        for sku in skus:
            Product.objects.create(sku=sku, name='Ordenação sintética', kind='SIMPLE', unit='UN')
        def compare(**kwargs):
            return [{'product': p, 'error': 'Sem vínculo externo'} for p in kwargs['products']]
        self.client.force_login(self.actor)
        url = reverse('bling_stock_comparison')
        params = {'location': self.location.pk, 'deposit': '42'}
        with patch('apps.integrations.stock_comparison.comparison', side_effect=compare):
            loading = self.client.get(url, params)
            query_id = loading.context['query_progress']['id']
            while not self.client.post(url, {'action': 'query_chunk', 'query_id': query_id}).json()['done']:
                pass
            first = self.client.get(url)
            self.assertEqual([r['product']['sku'] for r in first.context['rows']],
                             [str(n) for n in range(1, 51)])
            second = self.client.get(url, dict(params, page='2'))
            self.assertEqual([r['product']['sku'] for r in second.context['rows']], ['51', '52', '53', '54', '55', 'A1'])
        cache = BlingComparisonCache.objects.get(actor=self.actor)
        cache.payload['rows'].reverse()
        cache.save()
        with patch('apps.integrations.bling.read', side_effect=AssertionError('Unexpected API call')):
            restored = self.client.get(url)
            self.assertEqual([r['product']['sku'] for r in restored.context['rows']], ['51', '52', '53', '54', '55', 'A1'])


    def test_deposit_failure_does_not_report_invalid_selection(self):
        self.client.force_login(self.actor)
        params = {'location': self.location.pk, 'deposit': '12345678901', 'refresh': '1'}
        with patch('apps.integrations.stock_comparison.deposits', side_effect=bling.BlingError('Consulta Bling falhou (HTTP 500).')):
            response = self.client.get(reverse('bling_stock_comparison'), params)
        self.assertContains(response, 'HTTP 500')
        self.assertNotContains(response, 'Faça uma escolha válida')
        self.assertFalse(response.context['form'].is_bound)

    def test_deposit_refresh_failure_preserves_saved_query(self):
        self.client.force_login(self.actor)
        url = reverse('bling_stock_comparison')
        params = {'location': self.location.pk, 'deposit': '42'}
        first = self.client.get(url, params)
        with patch('apps.integrations.stock_comparison.deposits', side_effect=bling.BlingError('Consulta Bling falhou (HTTP 500).')):
            response = self.client.get(url, dict(params, refresh='1'))
        self.assertContains(response, 'última consulta salva')
        self.assertNotContains(response, 'Faça uma escolha válida')
        self.assertEqual(response.context['rows'], first.context['rows'])
        self.assertEqual(response.context['form']['deposit'].value(), '42')
        self.assertEqual(response.context['consulted_at'], first.context['consulted_at'])

    def test_first_load_saves_deposit_options_before_query(self):
        from .models import BlingComparisonCache
        self.client.force_login(self.actor)
        url = reverse('bling_stock_comparison')
        self.client.get(url)
        self.assertEqual(BlingComparisonCache.objects.get(actor=self.actor).payload['deposits'], [['42', 'Loja externa']])
        with patch('apps.integrations.stock_comparison.deposits', side_effect=bling.BlingError('Consulta Bling falhou (HTTP 500).')):
            response = self.client.get(url, {'location': self.location.pk, 'deposit': '42', 'refresh': '1'})
        self.assertNotContains(response, 'Faça uma escolha válida')
        self.assertContains(response, 'Loja externa')

    @patch('apps.integrations.bling.ensure_network_enabled')
    def test_read_retries_only_transient_get_once(self, _network_guard):
        # Transport is replaced by a mock below. Real blocking is tested in test_lab_isolation.
        failure = bling.BlingError('HTTP 500', code='http_500')
        with patch('apps.integrations.bling.get', side_effect=[(None, failure), ({'data': []}, None)]) as get, patch('apps.integrations.bling.time.sleep'):
            # Call the actual adapter; the fixture patches bling.read for other tests.
            original_read = self.mock.temp_original
            self.assertEqual(original_read('/depositos'), {'data': []})
            self.assertEqual(get.call_count, 2)
        for method, error, expected in [('GET', failure, 2), ('PATCH', failure, 1), ('POST', failure, 1),
                                         ('GET', bling.BlingError('HTTP 403', code='http_403'), 1)]:
            with patch('apps.integrations.bling.get', return_value=(None, error)) as get, patch('apps.integrations.bling.time.sleep'):
                with self.assertRaises(ValidationError): original_read('/produtos/99', method=method, payload={'preco': D(1)} if method != 'GET' else None)
                self.assertEqual(get.call_count, expected)

    def test_unit_labels_do_not_block_sku_comparison_or_correction(self):
        original = self.remote
        def different_unit(path, **kwargs):
            result = original(path, **kwargs)
            if path == '/produtos/99': result['data']['unidade'] = 'CX'
            return result
        row = self.row()
        self.product.unit = 'KG'
        self.product.save(update_fields=['unit'])
        with patch('apps.integrations.bling.read', side_effect=different_unit):
            self.assertNotIn('error', self.row())
            self.assertEqual(self.apply(row).status, 'DONE')
            self.assertEqual(self.apply(self.row(), field='quantity').status, 'DONE')
        self.product.refresh_from_db()
        self.assertEqual(self.product.unit, 'KG')
        self.assertEqual(StockBalance.objects.get(product=self.product, location=self.location).quantity, 7)

    def test_scope_filters_saved_differences_without_remote_calls(self):
        self.client.force_login(self.actor)
        url = reverse('bling_stock_comparison')
        self.remote_quantity = StockBalance.objects.get(product=self.product, location=self.location).quantity
        self.client.get(url, {'location': self.location.pk, 'deposit': 42})
        with patch('apps.integrations.bling.read', side_effect=AssertionError('Unexpected API call')):
            response = self.client.get(url, {'scope': 'quantity', 'differences': 'on'})
            self.assertEqual(response.context['rows'], [])
            self.assertNotContains(response, '<th>Preço MVet</th>')
            response = self.client.get(url, {'scope': 'price', 'differences': 'on'})
            self.assertEqual(len(response.context['rows']), 1)
            self.assertNotContains(response, '<th>Saldo MVet</th>')
            self.assertEqual(self.client.get(url).context['scope'], 'price')
            response = self.client.get(url, {'scope': 'quantity', 'differences': ''})
            self.assertEqual(len(response.context['rows']), 1)
            self.assertFalse(response.context['rows'][0]['can_correct'])

    def test_bulk_web_preview_confirm_item_replay_and_tamper(self):
        self.client.force_login(self.actor)
        url = reverse('bling_stock_comparison')
        page = self.client.get(url, {'location': self.location.pk, 'deposit': 42})
        token = page.context['rows'][0]['token']
        preview = self.client.post(url, {'action': 'bulk_preview', 'tokens': [token], 'field': 'price', 'direction': 'bling', 'reason': 'Lote sintético'})
        self.assertContains(preview, 'Conferir correção em massa')
        self.assertFalse(BlingStockCorrection.objects.exists())
        approval = preview.context['bulk_preview']['approval']
        progress = self.client.post(url, {'action': 'bulk_confirm', 'approval': approval})
        self.assertContains(progress, 'bling-bulk-run')
        self.assertFalse(BlingStockCorrection.objects.exists())
        for _ in range(2):
            response = self.client.post(url, {'action': 'bulk_item', 'approval': approval, 'index': 0})
            self.assertEqual(response.json()['status'], 'DONE')
        self.assertEqual(len(self.remote_calls), 1)
        self.assertEqual(BlingStockCorrection.objects.count(), 1)
        self.assertEqual(self.client.post(url, {'action': 'bulk_item', 'approval': 'tampered', 'index': 0}).status_code, 400)
        self.assertEqual(self.client.post(url, {'action': 'bulk_item', 'approval': approval, 'index': -1}).status_code, 400)
        self.client.force_login(self.operator)
        self.assertEqual(self.client.post(url, {'action': 'bulk_item', 'approval': approval, 'index': 0}).status_code, 403)

    def test_bulk_validates_entire_selection_before_writes_and_reports_failures(self):
        token = self.row()['token']
        args = {'actor': self.actor, 'field': 'price', 'direction': 'bling', 'reason': 'Conferência'}
        for tokens in ([], [token, token], [token, 'tampered'], [token] * 51):
            with self.assertRaises(ValidationError): service.apply_bulk(tokens=tokens, **args)
        self.assertFalse(self.remote_calls)
        self.remote_price = D('123')
        results = service.apply_bulk(tokens=[token], **args)
        self.assertEqual(results[0]['status'], 'FAILED')
        self.assertFalse(self.remote_calls)


    def test_match_filter_before_pagination_and_saved_navigation(self):
        from .models import BlingComparisonCache
        self.client.force_login(self.actor)
        url = reverse('bling_stock_comparison')
        self.client.get(url, {'location': self.location.pk, 'deposit': 42})
        cache = BlingComparisonCache.objects.get(actor=self.actor)
        rows = []
        for n in range(1, 122):
            found = n % 2 == 1
            rows.append({'product': {'pk': n, 'sku': str(n), 'name': 'Produto sintético', 'unit': 'UN'},
                         'found': found, 'error': 'Saldo indisponível' if found else 'SKU não encontrado no Bling.'})
        cache.payload.update(rows=list(reversed(rows)), count=121, complete=True)
        cache.save()
        with patch('apps.integrations.bling.read', side_effect=AssertionError('Unexpected API call')):
            first = self.client.get(url, {'match': 'found', 'differences': 'on'})
            self.assertEqual(len(first.context['rows']), 50)
            self.assertEqual(first.context['page'].paginator.count, 61)
            self.assertEqual([r['product']['sku'] for r in first.context['rows']], [str(n) for n in range(1, 100, 2)])
            second = self.client.get(url, {'page': 2})
            self.assertEqual(len(second.context['rows']), 11)
            self.assertEqual(self.client.get(url).context['page'].number, 2)
            missing = self.client.get(url, {'match': 'missing', 'page': 2})
            self.assertEqual(missing.context['page'].number, 1)
            self.assertEqual(len(missing.context['rows']), 50)
            self.assertTrue(all(not row['found'] for row in missing.context['rows']))
            all_rows = self.client.get(url, {'match': 'all'})
            self.assertEqual(all_rows.context['page'].paginator.count, 121)

    def test_chunked_query_failure_preserves_previous_and_complete_retry(self):
        from apps.products.models import Product
        from .models import BlingComparisonCache
        self.client.force_login(self.actor)
        url = reverse('bling_stock_comparison')
        self.client.get(url, {'location': self.location.pk, 'deposit': 42})
        before = BlingComparisonCache.objects.get(actor=self.actor).payload
        for n in range(6): Product.objects.create(sku=f'CHUNK-{n}', name='Produto sintético', kind='SIMPLE', unit='UN')
        loading = self.client.get(url, {'refresh': '1', 'location': self.location.pk, 'deposit': 42})
        query_id = loading.context['query_progress']['id']
        with patch('apps.integrations.stock_comparison.comparison', side_effect=ValidationError('Falha sintética')):
            self.assertEqual(self.client.post(url, {'action': 'query_chunk', 'query_id': query_id}).status_code, 400)
        saved = BlingComparisonCache.objects.get(actor=self.actor).payload
        self.assertEqual(saved['rows'], before['rows'])
        self.assertEqual(saved['consulted_at'], before['consulted_at'])
        def compare(**kwargs):
            return [{'product': p, 'found': False, 'error': 'SKU não encontrado no Bling.'} for p in kwargs['products']]
        with patch('apps.integrations.stock_comparison.comparison', side_effect=compare):
            part = self.client.post(url, {'action': 'query_chunk', 'query_id': query_id}).json()
            self.assertFalse(part['done'])
            self.assertEqual(part['processed'], 5)
            done = self.client.post(url, {'action': 'query_chunk', 'query_id': query_id}).json()
            self.assertTrue(done['done'])
            self.assertTrue(self.client.post(url, {'action': 'query_chunk', 'query_id': query_id}).json()['done'])
        saved = BlingComparisonCache.objects.get(actor=self.actor).payload
        self.assertEqual(len(saved['rows']), 7)
        self.assertTrue(saved['complete'])
        self.assertNotIn('building', saved)
        self.client.force_login(self.operator)
        self.assertEqual(self.client.post(url, {'action': 'query_chunk', 'query_id': query_id}).status_code, 403)

    def test_found_status_is_independent_of_balance_and_duplicate_errors(self):
        original = self.remote
        for mode in ('missing', 'duplicate', 'balance'):
            def remote(path, **kwargs):
                result = original(path, **kwargs)
                if path.startswith('/produtos?'):
                    if mode == 'missing': result['data'] = []
                    if mode == 'duplicate': result['data'] *= 2
                if mode == 'balance' and path.startswith('/estoques'): result['data'] = []
                return result
            with patch('apps.integrations.bling.read', side_effect=remote):
                row = self.row()
                self.assertEqual(row['found'], mode != 'missing')
                self.assertIn('error', row)
