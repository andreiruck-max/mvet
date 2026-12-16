from decimal import Decimal as D
from uuid import uuid4
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from apps.integrations.forms import ReviewForm
from apps.integrations.models import BlingConnection
from apps.integrations.services import approve, stage
from apps.integrations.tests import ISSUER, payload
from apps.sales.forms import SaleForm
from apps.sales.services import EDIT_FIELDS
from apps.sales.taxes import change_rate
from apps.sales.tests import Fixture
from . import services
from .models import Payee, Entry
from .test_compensation import next_month


class AutomaticProfitTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        self.person = Payee.objects.create(name='Parceiro teste', kind='PARTNER_PROFIT', default_rate=D('50'))
        self.channel.commission_payee = self.person
        self.channel.save()
        self.day = self.data()['date']

    def fields(self, **changes):
        data = {k: getattr(v, 'pk', v) for k,v in self.data().items() if v is not None}
        data.update(key=str(uuid4()), revision=0, commission_manual_total='', commission_payee='')
        data.update(changes)
        return data

    def test_profit_requires_deliberate_manual_override_and_keeps_zero(self):
        for value in ['0','10']:
            data = self.fields(commission_manual_total=value)
            self.assertIn('commission_manual_total', SaleForm(data, actor=self.actor).errors)
            form = SaleForm(dict(data, fixed_profit='on'), actor=self.actor)
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(form.cleaned_data['commission_manual_total'], D(value))
        data = self.fields()
        data.pop('commission_manual_total')
        form = SaleForm(data, actor=self.actor)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['commission'], 0)
        self.assertEqual(form.commission_options()['channels'][self.channel.pk], self.person.pk)
        self.assertNotIn('50%', SaleForm(actor=self.operator).commission_options()['partners'][self.person.pk])

    def test_bling_channel_calculates_and_adjusts_only_released_share(self):
        connection = BlingConnection.objects.create(pk=1,issuer=ISSUER)
        terms = [{'data':str(self.day),'valor':v} for v in ['60','40']]
        invoice = stage(actor=self.actor,connection=connection,payload=payload(parcelas=terms))
        form = ReviewForm(self.fields(discount='0', shipping_received='0',revision=invoice.revision),
                          actor=self.actor, invoice=invoice)
        self.assertTrue(form.is_valid(), form.errors)
        sale = approve(actor=self.actor, invoice_id=invoice.pk, revision=invoice.revision,
                       data={k: form.cleaned_data[k] for k in EDIT_FIELDS}, extra_costs=[], reviewed=True)
        plan = sale.commission_plan
        self.assertIsNone(plan.override_total)
        self.assertEqual(plan.total, services.rounded((sale.contribution+sale.commission)/2))
        self.assertGreater(plan.total, 0)
        first, second = plan.installments.all()
        self.assertFalse(Entry.objects.exists())
        services.receive(actor=self.actor, installment_id=first.pk, amount=first.amount, date=self.day,
                         key=uuid4(), reason='Recebimento da primeira parcela')
        services.pay(actor=self.actor, payee_id=self.person.pk, amount=first.forecast, date=self.day,
                     period=self.day.replace(day=1), method='PIX', key=uuid4(), reason='Quitação')
        fixed = self.confirmed(invoice_number='999',commission_manual_total=D('9.99'))
        with patch('django.utils.timezone.localdate',return_value=next_month(self.day)):
            change_rate(actor=self.actor, rule_id=self.rule.pk, rate=D('9'), effective_from=self.rule.starts_on,
                        base='REVENUE', reason='Correção fiscal', revision=0)
        sale.refresh_from_db()
        plan.refresh_from_db()
        fixed.refresh_from_db()
        self.assertEqual(plan.total, services.rounded((sale.contribution+sale.commission)/2))
        self.assertEqual(sale.commission, plan.total)
        self.assertEqual(services.balance(self.person), D('-1'))
        self.assertFalse(second.entries.exists())
        self.assertEqual(fixed.commission, D('9.99'))
        self.client.force_login(self.actor)
        self.assertContains(self.client.get(reverse('commission_settings')), self.channel.name)
        result = self.client.post(reverse('commission_check_history'))
        self.assertContains(result,'1 com cálculo automático')
        self.assertContains(result,'1 com total manual preservado')
        self.assertContains(result,'0 com divergência')
