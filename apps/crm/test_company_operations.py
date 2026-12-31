from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from .models import Contact, ContactEvent, FirstContactRelease, ImportBatch, InactivationRequest
from .tests import Fixture


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class CompanyOperations(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        Company.objects.update_or_create(pk=2, defaults={'active': True, 'cnpj': '11222333000181'})
        for company in (1, 2):
            UserCompanyAccess.objects.update_or_create(user=self.worker, company_id=company,
                defaults={'active': True, 'rules': {'core.operate_crm': True}})
        self.primary = self.contact(email='same@example.com', name='Original')
        self.client.force_login(self.worker)
        self.select('2')
        self.data_new = dict(crm_company='2', name='Agro exclusivo', email=self.primary.email,
                             phone=self.primary.phone, kind='LEAD', origin='OTHER', revision=0)
        self.assertEqual(self.client.post(reverse('crm_new'), self.data_new).status_code, 302)
        self.agro = Contact.objects.get(owning_company_id=2)

    def select(self, company):
        session = self.client.session
        session['company_selection'] = company
        session.save()

    def test_identity_duplicate_and_context(self):
        self.assertContains(self.client.get(reverse('crm_contacts')), self.agro.name)
        self.assertEqual(self.client.get(reverse('crm_detail', args=[self.primary.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('crm_new'), self.data_new).status_code, 200)
        self.select('1')
        self.assertEqual(self.client.post(reverse('crm_new'), self.data_new).status_code, 409)
        self.assertNotContains(self.client.get(reverse('crm_contacts')), self.agro.name)
        self.assertEqual(Contact.objects.count(), 2)
        self.client.force_login(self.master)
        self.select('group')
        self.assertEqual(self.client.get(reverse('crm_contacts')).status_code, 403)

    def test_edit_history_and_contact_link_stay_in_wallet(self):
        url = reverse('crm_edit', args=[self.agro.pk])
        detail = reverse('crm_detail', args=[self.agro.pk])
        payload = dict(self.data_new, revision=self.agro.revision, name='Carteira exclusiva',
                       phone='(45) 98888-0001')
        self.assertEqual(self.client.post(url, payload).status_code, 302)
        self.agro.refresh_from_db()
        self.assertEqual(self.agro.name, payload['name'])
        self.assertEqual(self.agro.phone, '5545988880001')
        self.assertContains(self.client.get(detail), 'https://wa.me/5545988880001')
        self.assertFalse(self.agro.events.exclude(owning_company_id=2).exists())
        self.assertGreaterEqual(self.agro.events.count(), 2)
        self.assertEqual(self.client.post(url, dict(payload, name='Edição vencida')).status_code, 200)
        self.select('1')
        self.assertEqual(self.client.post(url, payload).status_code, 409)
        self.assertEqual(self.client.post(url, dict(payload, crm_company=1)).status_code, 404)
        self.assertNotContains(self.client.get(reverse('crm_contacts')), payload['name'])
        self.primary.refresh_from_db()
        self.agro.refresh_from_db()
        self.assertEqual(self.primary.name, 'Original')
        self.assertEqual(self.agro.name, payload['name'])
        self.assertNotEqual(self.primary.phone, self.agro.phone)

    def test_release_interaction_report_and_request(self):
        self.client.force_login(self.master)
        self.select('2')
        self.assertEqual(self.client.post(reverse('crm_intake'), dict(crm_company=2,
            starts_on=self.today, daily_limit=1, revision=0)).status_code, 302)
        self.assertEqual(self.client.get(reverse('crm_queue')).status_code, 200)
        self.assertEqual(FirstContactRelease.objects.get().contact_id, self.agro.pk)
        self.agro.refresh_from_db()
        data = self.data(occurred_at=timezone.localtime(self.now).strftime('%Y-%m-%dT%H:%M'))
        data.update(crm_company=2, key=uuid4(), revision=self.agro.revision)
        response = self.client.post(reverse('crm_interaction', args=[self.agro.pk]), data)
        if response.status_code == 200:
            self.fail(response.context['form'].errors)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.post(reverse('crm_interaction', args=[self.agro.pk]), data).status_code, 302)
        self.assertEqual(self.agro.interactions.get().owning_company_id, 2)
        report = self.client.get(reverse('crm_report'), {'start': self.today, 'end': self.today})
        self.assertEqual(report.context['metrics']['period'], 1)
        self.assertEqual(report.context['page'][0].contact_id, self.agro.pk)
        self.agro.refresh_from_db()
        self.assertTrue(self.agro.next_date)
        self.assertEqual(self.client.post(reverse('crm_state', args=[self.agro.pk, 'request']),
            dict(crm_company=2, revision=self.agro.revision, reason='NO_REPLY', justification='Tentativas')).status_code, 302)
        req = InactivationRequest.objects.get(owning_company_id=2)
        url = reverse('crm_decide', args=[req.pk])
        approvals = reverse('crm_approvals')
        self.assertEqual(self.client.get(approvals).context['page'][0].pk, req.pk)
        self.select('1')
        self.assertEqual(self.client.get(approvals).context['page'].paginator.count, 0)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertNotContains(self.client.get(reverse('crm_report')), self.agro.name)
        self.select('2')
        self.assertEqual(self.client.post(url, dict(crm_company=2, decision='approve')).status_code, 302)
        self.agro.refresh_from_db()
        self.primary.refresh_from_db()
        self.assertEqual(self.agro.state, 'INACTIVE')
        self.assertNotContains(self.client.get(reverse('crm_detail', args=[self.agro.pk])), 'https://wa.me/')
        self.assertTrue(self.primary.awaiting_first_release)
        self.assertFalse(self.agro.events.exclude(owning_company_id=2).exists())

    def test_import_replay_and_foreign_batch(self):
        self.client.force_login(self.master)
        self.select('2')
        upload = SimpleUploadedFile('list.csv', b'nome,email\nImported,agro@example.com')
        self.assertEqual(self.client.post(reverse('crm_import'), dict(crm_company=2, file=upload,
            owner=self.worker.pk, first_date=self.today)).status_code, 302)
        url = reverse('crm_import_preview', args=[ImportBatch.objects.get(owning_company_id=2).pk])
        self.select('1')
        self.assertEqual(self.client.post(url, dict(crm_company=1, confirm='yes')).status_code, 404)
        self.select('2')
        for _ in range(2):
            self.assertEqual(self.client.post(url, dict(crm_company=2, confirm='yes')).status_code, 302)
        self.assertEqual(Contact.objects.get(email='agro@example.com').owning_company_id, 2)

    def test_database_rejects_cross_company_history(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ContactEvent.objects.create(owning_company_id=1, contact=self.agro, actor=self.worker, action='test')
            connection.check_constraints()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Contact.objects.filter(pk=self.agro.pk).update(owning_company_id=1)

    def test_other_seller_and_contact_block(self):
        url = reverse('crm_state', args=[self.agro.pk, 'dnc'])
        data = dict(crm_company=2, revision=self.agro.revision, justification='Pedido de não contato')
        UserCompanyAccess.objects.update_or_create(user=self.other, company_id=2,
            defaults={'active': True, 'rules': {'core.operate_crm': True}})
        self.client.force_login(self.other)
        self.select('2')
        self.assertEqual(self.client.post(url, data).status_code, 404)
        self.assertEqual(self.client.get(reverse('crm_report')).status_code, 403)
        self.client.force_login(self.worker)
        self.select('2')
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.agro.refresh_from_db()
        self.assertEqual(self.agro.state, 'DNC')
        self.assertIsNone(self.agro.next_date)
        self.assertNotContains(self.client.get(reverse('crm_queue')), self.agro.name)
