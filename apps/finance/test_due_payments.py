from datetime import timedelta
from decimal import Decimal as D
from unittest.mock import patch
from django.test import TestCase, Client
from django.urls import reverse
from django.core.exceptions import PermissionDenied, ValidationError
from .tests import Fixture
from .models import DuePayment, FinancialOperation
from .due_payments import confirm, tick
from . import selectors


class DuePaymentTests(Fixture,TestCase):
    def schedule(self,title):
        return DuePayment.objects.create(title=title, account=self.a, actor=self.admin, enabled=True)

    def test_runs_at_due_date_once_after_partial_payment(self):
        due=self.today+timedelta(days=2);t=self.title(due_date=due)
        self.schedule(t);tick();self.assertFalse(FinancialOperation.objects.exists())
        self.settle(t,principal=D(40),actual=D(40))
        with patch('django.utils.timezone.localdate',return_value=due):tick();tick()
        t.refresh_from_db();self.assertEqual(t.settled,100)
        self.assertEqual(list(t.operations.order_by('date').values_list('principal',flat=True)),[D(40),D(60)])
        obj=DuePayment.objects.get(title=t);self.assertFalse(obj.enabled);self.assertEqual(obj.operation.date,due)
        self.assertEqual(selectors.cash_summary(self.today,due)['actual'],900)

    def test_cancel_schedule_and_permission_revocation(self):
        t=self.title();obj=self.schedule(t);t.refresh_from_db()
        confirm(actor=self.admin,title_id=t.pk,account_id=None,cancel_schedule=True,revision=t.revision)
        tick();self.assertFalse(t.operations.exists())
        obj.enabled=True;obj.save();self.admin.is_active=False;self.admin.save()
        tick();obj.refresh_from_db();self.assertFalse(obj.enabled);self.assertIn('Permissão',obj.message)
        self.assertFalse(t.operations.exists())

    def test_late_worker_preserves_due_date_and_stale_submission_rejected(self):
        t=self.title();self.schedule(t)
        with self.assertRaises(ValidationError):confirm(actor=self.admin,title_id=t.pk,account_id=self.a.pk,revision=9)
        with patch('django.utils.timezone.localdate',return_value=self.today+timedelta(days=3)):tick()
        self.assertEqual(t.operations.get().date,self.today)
        with self.assertRaises(PermissionDenied):confirm(actor=self.seller,title_id=t.pk,account_id=self.a.pk,revision=0)

    def test_get_never_pays_and_post_requires_csrf(self):
        t=self.title();self.client.force_login(self.admin)
        endpoint=reverse('financial_due_payment',args=[t.pk])
        response=self.client.get(endpoint+'?_modal=1');self.assertEqual(response.status_code,200)
        self.assertFalse(DuePayment.objects.exists())
        csrf=Client(enforce_csrf_checks=True);csrf.force_login(self.admin)
        self.assertEqual(csrf.post(endpoint,{'enabled':'on','account':self.a.pk,'revision':0}).status_code,403)

    def test_account_and_title_cancellation_do_not_trigger_duplicate_payment(self):
        from . import services
        t=self.title();obj=self.schedule(t)
        services.cancel_title(actor=self.admin,pk=t.pk,reason='Cancelado')
        tick();obj.refresh_from_db();self.assertFalse(obj.enabled);self.assertFalse(t.operations.exists())

    def test_confirm_future_in_realized_only_on_due_date_without_duplicate(self):
        due = self.today + timedelta(days=5)
        title = self.title(due_date=due)
        self.settle(title, principal=D(40), actual=D(40))
        title.refresh_from_db()
        self.client.force_login(self.admin)
        endpoint = reverse('financial_due_payment', args=[title.pk])
        data = dict(action='pay', account=self.b.pk, revision=title.revision)
        response = self.client.post(endpoint, data)
        self.assertEqual(response.status_code, 302, response.context and response.context['form'].errors)
        self.client.post(endpoint, data)
        with patch('django.utils.timezone.localdate', return_value=due):
            tick()
        title.refresh_from_db()
        self.assertEqual(title.remaining, 0)
        self.assertEqual(title.operations.count(), 2)
        op = title.due_payment.operation
        self.assertEqual((op.date, op.status, op.entries.get().amount), (due, 'POSTED', -60))
        rows, _ = selectors.daily_cash(self.today, due, self.b.pk)
        self.assertEqual(rows[0]['final'], 0)
        self.assertEqual((rows[-1]['debits'], rows[-1]['projected_debits']), (60, 60))
        from .services import reverse as reverse_payment
        reverse_payment(actor=self.admin, pk=op.pk, date=self.today, reason='Banco cancelou')
        title.refresh_from_db()
        self.assertEqual(title.remaining, 60)
        self.assertEqual(selectors.cash_summary(self.today, due)['actual'], 960)
        self.assertEqual(selectors.cash_summary(self.today, due)['projected'], 900)

    def test_unassigned_forecast_enters_company_on_each_due_date(self):
        first = self.today + timedelta(days=2)
        second = first + timedelta(days=1)
        self.title(due_date=first, account=None, amount=D(75))
        self.title(direction='RECEIVE', due_date=second, account=None, amount=D(25))
        self.client.force_login(self.admin)
        params = dict(start=self.today, end=second, mode='projected', period='')
        response = self.client.get(reverse('finance'), params)
        totals = response.context['day_totals']
        self.assertEqual([row['balance'] for row in totals], [1000, 1000, 925, 950])
        self.assertEqual((totals[-2]['debits'], totals[-1]['credits']), (75, 25))
        self.assertEqual(response.context['summary']['projected'], 950)
        self.assertContains(response, 'Sem conta definida')
        for mode, bank in [('actual', ''), ('projected', self.a.pk)]:
            response = self.client.get(reverse('finance'), dict(params, mode=mode, account=bank))
            self.assertEqual(response.context['day_totals'][-1]['balance'], 1000)

    def test_payment_forecast_detail_and_exports(self):
        from apps.reporting.datasets import build
        from apps.reporting.files import xlsx, pdf
        due = self.today + timedelta(days=3)
        title = self.title(due_date=due)
        self.title(due_date=due, account=None, amount=D(20))
        self.client.force_login(self.admin)
        endpoint = reverse('financial_day', args=[self.a.pk, due.isoformat()])
        self.assertContains(self.client.get(endpoint, {'mode':'projected'}), title.description)
        self.assertNotContains(self.client.get(endpoint, {'mode':'actual'}), title.description)
        dataset = build('cash', self.admin, dict(start=due, end=due, mode='projected'))
        self.assertEqual(sum(r['projected_debits'] for r in dataset.cash), 120)
        self.assertIn('Sem conta definida', [r[1] for r in dataset.rows])
        self.assertTrue(xlsx(dataset, 'Teste').startswith(b'PK'))
        self.assertTrue(pdf(dataset, 'Teste').startswith(b'%PDF'))
