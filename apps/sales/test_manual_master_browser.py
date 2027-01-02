import os
from unittest import skipUnless
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client, override_settings
from .tests import Fixture
from .models import Sale


@skipUnless(os.environ.get('MVET_BROWSER_TESTS') == '1', 'Browser acceptance enabled in CI')
@override_settings(STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'}, 'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class ManualMasterBrowser(Fixture, StaticLiveServerTestCase):
    def test_no_invoice_zero_tax_and_net_adjustment(self):
        from playwright.sync_api import sync_playwright
        client=Client();client.force_login(self.actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context()
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();page.goto(self.live_server_url+'/vendas/nova/')
            page.locator('#id_location').select_option(str(self.location.pk))
            page.locator('#id_channel').select_option(str(self.channel.pk))
            page.locator('#id_products_amount').fill('100')
            page.locator('#id_revenue_target').fill('80')
            page.get_by_role('searchbox',name='Produto',exact=True).fill('TEST-1')
            page.get_by_role('button',name='TEST-1 · Produto teste',exact=True).click()
            page.get_by_text('Desconto, fretes, taxas e outras informações',exact=True).click()
            page.locator('#id_tax_override').fill('0')
            page.get_by_role('button',name='Salvar e revisar',exact=True).click()
            page.get_by_text('Rascunho salvo. Revise e confirme para baixar o estoque.',exact=True).wait_for()
            page.get_by_role('button',name='Confirmar venda',exact=True).click()
            page.get_by_text('Venda confirmada. Estoque atualizado.',exact=True).wait_for()
            browser.close()
        sale=Sale.objects.get();self.assertEqual(sale.invoice_number,'')
        self.assertEqual(sale.revenue,80);self.assertEqual(sale.tax_amount,0);self.assertEqual(sale.cmv,5)

    def test_cost_correction_preview_and_confirmation(self):
        from decimal import Decimal
        from playwright.sync_api import sync_playwright
        from django.urls import reverse
        sale = self.confirmed()
        item = sale.items.get()
        client = Client(); client.force_login(self.actor)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(); context = browser.new_context()
            context.add_cookies([{'name': 'sessionid', 'value': client.cookies['sessionid'].value, 'url': self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse('sale_detail', args=[sale.pk]))
            page.get_by_role('link', name='Corrigir CMV', exact=True).click()
            page.locator('#id_cost_' + str(item.pk)).fill('1,50')
            page.locator('#id_reason').fill('Correção do custo unitário conferido')
            page.get_by_role('button', name='Conferir correção', exact=True).click()
            page.get_by_role('heading', name='Confira antes de salvar').wait_for()
            page.get_by_role('button', name='Confirmar correção do CMV', exact=True).click()
            page.get_by_text('CMV corrigido nos resultados. Histórico preservado; estoque atual não foi alterado.', exact=True).wait_for()
            browser.close()
        sale.refresh_from_db()
        self.assertEqual(sale.effective_cmv, Decimal(3))
        self.assertEqual(sale.cmv, Decimal(10))

    def test_customer_and_manual_commission_at_entry(self):
        from decimal import Decimal
        from pathlib import Path
        from apps.commissions.models import Payee,CommissionPlan
        from playwright.sync_api import sync_playwright
        payee=Payee.objects.create(name='Vendedor de demonstração',default_rate=Decimal('5'))
        self.channel.commission_payee=payee;self.channel.save()
        client=Client();client.force_login(self.actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();page.goto(self.live_server_url+'/vendas/nova/')
            page.locator('#id_customer_name').fill('Cliente manual demonstrativo')
            page.locator('#id_channel').select_option(str(self.channel.pk))
            page.locator('#id_location').select_option(str(self.location.pk))
            page.locator('#id_products_amount').fill('100')
            page.locator('#id_commission_manual_total').fill('7.50')
            page.get_by_role('searchbox',name='Produto',exact=True).fill('TEST-1')
            page.get_by_role('button',name='TEST-1 · Produto teste',exact=True).click()
            Path('artifacts').mkdir(exist_ok=True)
            page.screenshot(path='artifacts/sale-commission-entry.png',full_page=True)
            page.get_by_role('button',name='Salvar e revisar',exact=True).click()
            page.get_by_role('button',name='Confirmar venda',exact=True).click()
            page.get_by_text('Cliente manual demonstrativo',exact=False).wait_for()
            page.get_by_role('link',name='Controle de comissão',exact=True).click()
            self.assertIn('Cliente manual demonstrativo',page.locator('main').inner_text())
            page.screenshot(path='artifacts/sale-automatic-commission.png',full_page=True)
            browser.close()
        plan=CommissionPlan.objects.get()
        self.assertEqual(plan.payee,payee);self.assertEqual(plan.total,Decimal('7.50'))
        self.assertEqual(plan.customer,'Cliente manual demonstrativo')

    def test_sale_installment_editor_preserves_terms_and_creates_commission_only(self):
        from datetime import timedelta
        from decimal import Decimal
        from pathlib import Path
        from django.utils import timezone
        from playwright.sync_api import sync_playwright,expect
        from apps.commissions.models import Payee,Entry
        from apps.finance.models import FinancialTitle
        self.channel.commission_payee=Payee.objects.create(name='Vendedor parcelas',default_rate=Decimal(5));self.channel.save()
        day=timezone.localdate();dates=[str(day+timedelta(days=n)) for n in (30,60)]
        client=Client();client.force_login(self.actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(self.live_server_url+'/vendas/nova/')
            page.locator('#id_location').select_option(str(self.location.pk))
            page.locator('#id_channel').select_option(str(self.channel.pk))
            page.locator('#id_products_amount').fill('100')
            page.locator('#id_customer_name').fill('Cliente parcelas')
            page.get_by_role('searchbox',name='Produto',exact=True).fill('TEST-1')
            page.get_by_role('button',name='TEST-1 · Produto teste',exact=True).click()
            page.get_by_text('Definir parcelas para comissão',exact=True).click()
            for n,amount in enumerate(['30,00','70,00']):
                page.get_by_role('button',name='Adicionar parcela',exact=True).click()
                page.locator(f'#id_terms-{n}-due_date').fill(dates[n])
                page.locator(f'#id_terms-{n}-amount').fill(amount)
            # Deleted rows do not contribute to the schedule.
            page.get_by_role('button',name='Adicionar parcela',exact=True).click()
            page.locator('#id_terms-2-DELETE').check()
            Path('artifacts').mkdir(exist_ok=True)
            page.screenshot(path='artifacts/sale-installments-desktop.png',full_page=True)
            page.get_by_role('button',name='Salvar e revisar',exact=True).click()
            expect(page.get_by_text('Rascunho salvo. Revise e confirme para baixar o estoque.',exact=True)).to_be_visible()
            page.get_by_role('link',name='Editar rascunho',exact=True).click()
            expect(page.locator('#id_terms-0-due_date')).to_have_value(dates[0])
            expect(page.locator('#id_terms-1-due_date')).to_have_value(dates[1])
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path='artifacts/sale-installments-mobile.png',full_page=True)
            page.get_by_role('button',name='Salvar e revisar',exact=True).click()
            page.get_by_role('button',name='Confirmar venda',exact=True).click()
            expect(page.get_by_text('Venda confirmada. Estoque atualizado.',exact=True)).to_be_visible()
            self.assertFalse(errors);browser.close()
        sale=Sale.objects.get();plan=sale.commission_plan
        self.assertEqual([str(r.due_date) for r in plan.installments.all()],dates)
        self.assertEqual(plan.total,5);self.assertEqual(plan.customer,'Cliente parcelas')
        self.assertFalse(FinancialTitle.objects.exists());self.assertFalse(Entry.objects.exists())

    def test_profit_mode_defaults_to_automatic(self):
        from apps.commissions.models import Payee
        from playwright.sync_api import sync_playwright, expect
        self.channel.commission_payee = Payee.objects.create(name='Parceiro automático', kind='PARTNER_PROFIT', default_rate=50)
        self.channel.save()
        client = Client()
        client.force_login(self.actor)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context()
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url+'/vendas/nova/')
            page.locator('#id_channel').select_option(str(self.channel.pk))
            expect(page.locator('[data-profit-mode]')).to_contain_text('50%')
            amount = page.locator('#id_commission_manual_total')
            expect(amount).to_be_hidden()
            page.locator('#id_fixed_profit').check()
            amount.fill('10')
            page.locator('#id_fixed_profit').uncheck()
            expect(amount).to_have_value('')
            expect(amount).to_be_hidden()
            browser.close()


@skipUnless(os.environ.get('MVET_BROWSER_TESTS') == '1', 'Browser acceptance enabled in CI')
@override_settings(COMPANY_CONTEXT_ENABLED=True, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class AgroManualBrowser(Fixture, StaticLiveServerTestCase):
    def test_product_search_and_confirmation(self):
        self.exercise_sale(split=False)

    def test_installments_and_agenda(self):
        self.exercise_sale(split=True)

    def exercise_sale(self, split):
        from django.urls import reverse
        from playwright.sync_api import sync_playwright
        from apps.core.models import Company
        from apps.inventory.models import StockBalance
        from .models import SalesChannel
        Company.objects.update_or_create(pk=2, defaults={'active': True, 'cnpj': '12345678000299'})
        from apps.finance.models import FinancialAccount
        from django.utils import timezone
        account = FinancialAccount.objects.create(company_id=2, name='Banco Agro', kind='BANK',
                                                   opening_date=timezone.localdate())
        channel = SalesChannel.objects.create(company_id=2, name='Loja Agro')
        StockBalance.objects.create(company_id=2, location=self.location, product=self.product,
                                    quantity=3, value=30, average_cost=10)
        self.client.force_login(self.actor)
        session = self.client.session
        session['company_selection'] = '2'
        session.save()
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context()
            context.add_cookies([{'name': 'sessionid', 'value': self.client.cookies['sessionid'].value,
                                  'url': self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse('agro_commissions'))
            page.get_by_role('link', name='Configurar Loja Agro').click()
            page.locator('#id_name').fill('Parceiro de teste')
            page.locator('#id_basis').select_option('PROFIT')
            page.locator('#id_percent').fill('10')
            page.get_by_role('button', name='Salvar regra').click()
            page.get_by_role('link', name='Parceiro de teste').wait_for()
            page.goto(self.live_server_url + reverse('agro_manual'))
            page.get_by_role('link', name='Nova venda', exact=True).click()
            page.locator('#id_location').select_option(str(self.location.pk))
            page.locator('#id_channel').select_option(str(channel.pk))
            page.locator('#id_products_amount').fill('100')
            page.get_by_role('searchbox', name='Produto', exact=True).fill('TEST-1')
            page.get_by_role('button', name='TEST-1 · Produto teste', exact=True).click()
            page.get_by_role('button', name='Salvar e revisar').click()
            page.get_by_role('button', name='Confirmar venda', exact=True).click()
            page.get_by_text('CMV original', exact=False).wait_for()
            sale_url = page.url
            page.locator('a.button', has_text='Contas a receber').click()
            page.locator('#id_due_date').fill(timezone.localdate().isoformat())
            if split:
                from datetime import timedelta
                from playwright.sync_api import expect
                page.get_by_role('button', name='Adicionar parcela').click()
                page.locator('#id_terms-0-due').fill((timezone.localdate()+timedelta(days=10)).isoformat())
                page.locator('#id_terms-0-amount').fill('65.00')
                page.locator('#id_terms-0-amount').blur()
                expect(page.locator('#first-value')).to_contain_text('35,00')
            page.get_by_role('button', name='Registrar título').click()
            if split:
                page.get_by_role('link', name='Renegociar vencimentos').click()
                page.locator('#id_due_2').fill((timezone.localdate()+timedelta(days=20)).isoformat())
                page.locator('#id_reason').fill('Novo prazo')
                page.get_by_role('button', name='Conferir acordo').click()
                page.get_by_role('button', name='Confirmar acordo').click()
                expect(page.get_by_text('Vencimentos renegociados.', exact=True)).to_be_visible()
                expect(page.locator('#id_receipt_number')).to_have_value('1')
                page.goto(self.live_server_url + reverse('agro_receivables') + '?mode=due')
                page.get_by_role('link', name='parcela 2/2').click()
                expect(page.locator('#id_receipt_number')).to_have_value('2')
                page.locator('#id_account').select_option(str(account.pk))
                page.get_by_role('button', name='Registrar recebimento').click()
                expect(page.get_by_text('Recebimento registrado.', exact=True)).to_be_visible()
                page.goto(self.live_server_url + reverse('agro_receivables') + '?mode=due')
                expect(page.locator('tbody tr')).to_have_count(1)
                expect(page.locator('tbody')).to_contain_text('35,00')
                expect(page.get_by_role('button', name='Conferir lote')).to_be_disabled()
                page.locator('input[name=item]').check()
                expect(page.locator('#receipt-batch output')).to_contain_text('35,00')
                page.locator('#id_account').select_option(str(account.pk))
                page.get_by_role('button', name='Conferir lote').click()
                expect(page.get_by_role('heading', name='Total R$ 35,00', exact=True)).to_be_visible()
                page.get_by_role('button', name='Confirmar recebimentos').click()
                expect(page.get_by_text('Baixas registradas no lote: 1.', exact=True)).to_be_visible()
                expect(page.locator('input[name=item]')).to_have_count(0)
                browser.close()
                return
            page.locator('#id_account').select_option(str(account.pk))
            page.get_by_role('button', name='Registrar recebimento').click()
            page.get_by_text('Recebimento registrado.', exact=True).wait_for()
            receipt_url = page.url
            page.goto(self.live_server_url + reverse('agro_commissions'))
            page.get_by_role('link', name='Conferência de comissões', exact=True).click()
            page.locator('#id_receipt').select_option('FULL')
            page.get_by_role('button', name='Filtrar vendas', exact=True).click()
            page.locator('tbody tr td:nth-child(2) a').click()
            page.get_by_role('heading', name='Condições da comissão').wait_for()
            page.get_by_role('link', name='Voltar à conferência').click()
            self.assertEqual(page.locator('#id_receipt').input_value(), 'FULL')
            page.get_by_role('link', name='Parceiro de teste').click()
            page.get_by_text('Disponível para pagamento · R$ 9,00', exact=True).wait_for()
            page.get_by_text('Registrar pagamento', exact=True).click()
            page.locator('#id_amount').fill('9.00')
            page.locator('#id_reason').fill('PIX teste')
            page.locator('select[name=bank_account]').select_option(str(account.pk))
            page.get_by_role('button', name='Confirmar registro').click()
            page.get_by_text('Pagamento registrado.', exact=True).wait_for()
            page.goto(sale_url)
            page.get_by_role('link', name='Devolução parcial').click()
            page.locator('#id_quantity').fill('0.5')
            page.locator('#id_amount').fill('50.00')
            page.locator('#id_manual_tax').fill('0')
            page.locator('#id_reason').fill('Retorno de metade do volume')
            page.get_by_role('button', name='Conferir devolução').click()
            page.get_by_role('button', name='Confirmar devolução').click()
            page.get_by_text('Devolução registrada.', exact=False).wait_for()
            page.goto(self.live_server_url + reverse('agro_commissions'))
            page.get_by_role('link', name='Parceiro de teste').click()
            page.get_by_text('Saldo a compensar · R$ -4,50', exact=True).wait_for()
            page.get_by_role('link', name='Fechamento mensal').click()
            page.get_by_text('Saldo final R$ -4,50', exact=True).wait_for()
            page.goto(receipt_url)
            page.get_by_text('Registrar reembolso', exact=True).click()
            page.get_by_label('Valor (R$)', exact=True).fill('50.00')
            page.get_by_label('Comprovante ou motivo').fill('PIX devolvido')
            page.get_by_role('button', name='Registrar saída no extrato').click()
            page.get_by_text('Reembolso registrado no extrato.', exact=True).wait_for()
            page.get_by_text('Estornar reembolso', exact=True).click()
            panel = page.locator('details', has_text='Estornar reembolso')
            panel.locator('input[name=reason]').fill('Correção de lançamento')
            panel.get_by_role('button', name='Confirmar estorno').click()
            page.get_by_text('Estorno registrado.', exact=True).wait_for()
            page.get_by_text('Estornar recebimento', exact=True).click()
            page.locator('#id_reason').fill('Estorno de teste')
            page.locator('details', has_text='Estornar recebimento').get_by_role('button', name='Confirmar estorno').click()
            page.get_by_text('Recebimento estornado.', exact=True).wait_for()
            page.goto(self.live_server_url + reverse('agro_commissions'))
            page.get_by_role('link', name='Parceiro de teste').click()
            page.get_by_text('Saldo a compensar · R$ -9,00', exact=True).wait_for()
            page.goto(sale_url)
            page.get_by_role('link', name='Devolução parcial').click()
            page.get_by_text('Estornar última devolução', exact=True).click()
            page.locator('details input[name=reason]').fill('Correção de retorno')
            page.get_by_role('button', name='Confirmar estorno da devolução').click()
            page.get_by_text('Devolução estornada.', exact=True).wait_for()
            browser.close()
        self.assertEqual(Sale.objects.get(company_id=2).cmv, 10)

    def test_agro_explicit_zero(self):
        self.exercise_individual_plan(late=False)

    def test_agro_late_assignment(self):
        self.exercise_individual_plan(late=True)
        sale = Sale.objects.get(company_id=2)
        self.assertEqual((sale.commission, sale.agro_plan.rule.fixed_total), (6, 6))
        self.assertIsNotNone(sale.agro_plan.assigned_at)

    def exercise_individual_plan(self, late):
        from django.urls import reverse
        from playwright.sync_api import sync_playwright
        from apps.core.models import Company
        from apps.inventory.models import StockBalance
        from .models import SalesChannel
        Company.objects.update_or_create(pk=2, defaults={'active': True, 'cnpj': '12345678000299'})
        channel = SalesChannel.objects.create(company_id=2, name='Loja Agro')
        StockBalance.objects.create(company_id=2, location=self.location, product=self.product,
                                    quantity=3, value=30, average_cost=10)
        self.client.force_login(self.actor)
        session = self.client.session
        session['company_selection'] = '2'
        session.save()
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context()
            context.add_cookies([{'name': 'sessionid', 'value': self.client.cookies['sessionid'].value,
                                  'url': self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse('agro_commissions'))
            page.get_by_role('link', name='Novo comissionado e percentual geral').click()
            page.locator('#id_name').fill('Parceiro direto')
            page.locator('#id_kind').select_option('PARTNER_PROFIT')
            page.locator('#id_percent').fill('10')
            page.locator('#id_reason').fill('Vínculo inicial')
            page.get_by_role('button', name='Salvar cadastro').click()
            page.get_by_role('link', name='Parceiro direto', exact=True).wait_for()
            page.goto(self.live_server_url + reverse('agro_manual_new'))
            page.locator('#id_channel').select_option(str(channel.pk))
            page.locator('#id_location').select_option(str(self.location.pk))
            page.locator('#id_products_amount').fill('100')
            if not late:
                page.locator('#id_agro_partner').select_option(label='Parceiro direto')
                page.locator('#id_agro_fix').check()
                page.locator('#id_agro_fixed').fill('0')
            page.get_by_role('searchbox', name='Produto', exact=True).fill('TEST-1')
            page.get_by_role('button', name='TEST-1 · Produto teste', exact=True).click()
            page.get_by_role('button', name='Salvar e revisar').click()
            if not late:
                page.get_by_text('Comissão fixa de R$', exact=False).wait_for()
            page.get_by_role('button', name='Confirmar venda', exact=True).click()
            page.get_by_text('CMV original', exact=False).wait_for()
            page.goto(self.live_server_url + reverse('agro_commissions'))
            if late:
                page.get_by_role('link', name='Definir comissão de venda', exact=True).click()
                page.get_by_role('link', name='Definir comissão', exact=True).click()
                page.locator('#id_payee').select_option(label='Parceiro direto')
                page.locator('#id_override_total').fill('6,00')
                page.locator('#id_reason').fill('Acordo posterior')
                page.get_by_role('button', name='Vincular plano à venda').click()
                page.get_by_text('Plano vinculado à venda da Agro.', exact=True).wait_for()
                page.get_by_text('Plano vinculado após a confirmação', exact=False).wait_for()
                page.goto(self.live_server_url + reverse('agro_commissions'))
                page.get_by_role('link', name='Apuração mensal', exact=True).click()
                page.get_by_role('heading', name='Apuração mensal', exact=True).wait_for()
                page.locator('#id_payee').select_option(label='Parceiro direto')
                page.get_by_role('button', name='Consultar', exact=True).click()
                page.get_by_role('link', name='Fechamento e demonstrativos', exact=True).wait_for()
                with page.expect_download() as exported:
                    page.get_by_role('button', name='Exportar Excel', exact=True).click()
                self.assertTrue(exported.value.suggested_filename.endswith('.xlsx'))
                page.get_by_role('link', name='Fechamento e demonstrativos', exact=True).click()
                page.get_by_role('heading', name='Parceiro direto', exact=False).first.wait_for()
                browser.close()
                return
            page.get_by_role('link', name='Parceiro direto', exact=True).click()
            page.get_by_role('link', name='Ajustar comissão').click()
            page.locator('#id_override_total').fill('6,00')
            page.locator('#id_reason').fill('Acordo por venda')
            page.get_by_role('button', name='Salvar revisão').click()
            page.get_by_role('link', name='Reprogramar parcelas').click()
            from datetime import timedelta
            from django.utils import timezone
            page.locator('#id_terms-0-due_date').fill(str(timezone.localdate() + timedelta(days=15)))
            page.get_by_role('button', name='Salvar revisão').click()
            page.get_by_role('link', name='Ajustar comissão').click()
            page.get_by_text('Cronograma de comissão atualizado.', exact=False).wait_for()
            page.goto(self.live_server_url + reverse('agro_commissions'))
            page.get_by_role('button', name='Conferir histórico').click()
            page.get_by_text('Nenhuma divergência encontrada.').wait_for()
            browser.close()
        sale = Sale.objects.get(company_id=2)
        self.assertEqual((sale.commission, sale.agro_plan.contract.revision), (6, 2))
        self.assertEqual((sale.agro_plan.rule.partner.name, sale.agro_plan.rule.fixed_total), ('Parceiro direto', 0))
