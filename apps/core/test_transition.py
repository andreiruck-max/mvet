from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Company, Transition, TransitionIncident
from .transition import process_request


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class TransitionTests(TestCase):
    def setUp(self):
        Company.objects.get_or_create(pk=1)
        self.admin = get_user_model().objects.create_superuser('transition-admin', password='test-only')
        self.client.force_login(self.admin)
        self.url = reverse('transition')
        self.result = dict(inserted=2, updated=1, deleted=1, lag_seconds=0, pending=0, integrity=True, checkpoint='0/12')

    def test_access(self):
        self.assertContains(self.client.get(self.url), 'Não configurado')
        self.assertFalse(Transition.objects.exists())
        self.client.force_login(get_user_model().objects.create_user('employee', is_staff=True))
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_retry(self):
        state = Transition.objects.create(source_database='lab', failed=True, checkpoint='0/10')
        TransitionIncident.objects.create(reason='conflict', position='0/11')
        self.assertContains(self.client.get(self.url), 'Conflito de registros')
        request = dict(action='retry', revision=0)
        self.assertEqual(self.client.post(self.url, request).status_code, 409)
        request['confirm'] = 'retry'
        self.assertEqual(self.client.post(self.url, request).status_code, 302)
        self.assertEqual(self.client.post(self.url, request).status_code, 409)
        def consume(position):
            self.assertEqual(position, '0/10')
            return self.result
        self.assertTrue(process_request(consume))
        self.assertFalse(process_request(consume))
        state.refresh_from_db()
        self.assertEqual((state.inserted, state.updated, state.deleted), (2,1,1))
        self.assertFalse(state.failed)

    def test_finish(self):
        state = Transition.objects.create(source_database='lab', heartbeat=timezone.now(), last_success=timezone.now(),
                                          integrity=True, lag_seconds=0, pending=0, checkpoint='0/12')
        request = dict(action='finish', confirm='finish', revision=0)
        self.assertEqual(self.client.post(self.url, request).status_code, 409)
        request['phrase'] = 'ENCERRAR MERCADOVET'
        self.assertEqual(self.client.post(self.url, request).status_code, 302)
        with self.assertRaises(ValueError):
            process_request(lambda pos: self.result)
        with self.assertRaises(ValueError):
            process_request(lambda pos: self.result, final_gate=lambda pos: True)
        self.result.update(inserted=0, updated=0, deleted=0)
        self.assertTrue(process_request(lambda pos: self.result, final_gate=lambda pos: True))
        state.refresh_from_db()
        self.assertIsNotNone(state.closed_at)
        self.assertEqual(self.client.post(self.url, dict(action='refresh', confirm='refresh', revision=2)).status_code, 409)

    def test_failure_rolls_back_batch_only(self):
        from .transition import TransitionFailure
        state = Transition.objects.create(source_database='lab', checkpoint='0/10', pending=0, lag_seconds=0)
        self.assertEqual(self.client.post(self.url, dict(action='refresh', confirm='refresh', revision=0)).status_code, 302)

        def conflict(position):
            TransitionIncident.objects.create(position=position, reason='schema')
            raise TransitionFailure('conflict', '0/11', 2)

        self.assertFalse(process_request(conflict))
        state.refresh_from_db()
        self.assertEqual((state.rejected, state.checkpoint, state.command), (2, '0/10', ''))
        self.assertEqual(TransitionIncident.objects.get().reason, 'conflict')
        self.assertIsNone(state.pending)
        self.assertIsNone(state.lag_seconds)

    def test_queue_measurement(self):
        Transition.objects.create(source_database='lab', pending=3, lag_seconds=27)
        panel = self.client.get(self.url)
        self.assertContains(panel, 'Evento pendente mais antigo')
        self.assertContains(panel, '27 s')
        self.assertContains(panel, '<td>3</td>')
        self.assertContains(panel, 'Não verificada')
