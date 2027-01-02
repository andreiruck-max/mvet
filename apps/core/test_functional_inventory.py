import csv
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, SimpleTestCase, override_settings

from apps.accounts.company_context import CompanyContextMiddleware, CompanyScope
from scripts.parity.functional import AGRO, BOTH, GLOBAL, GROUP, ROOT, apply_reviews, routes


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class ContextMatrixTests(SimpleTestCase):
    def allowed(self, name, scope):
        request = RequestFactory().get('/')
        request.session = {}
        request.resolver_match = SimpleNamespace(url_name=name)
        request.user = SimpleNamespace(is_authenticated=True, is_active=True, is_superuser=True)
        with patch('apps.accounts.company_context.resolve_scope', return_value=scope), \
                patch('apps.crm.access.can_operate', return_value=True):
            try:
                response = CompanyContextMiddleware(None).process_view(request, None, (), {})
            except PermissionDenied:
                return False
            self.assertIsNone(response)
            return True

    def test_contexts(self):
        with (ROOT/'docs/MVET_3_0_ROTAS.csv').open(encoding='utf8') as file:
            names = {row['Operação'] for row in csv.DictReader(file)} - {'django-admin'}
        target = routes(ROOT)
        self.assertTrue(names)
        self.assertFalse((BOTH | AGRO.keys() | GROUP.keys()) - names)
        primary, agro, group = CompanyScope((1,)), CompanyScope((2,)), CompanyScope((1,2), True)
        for name in sorted(names):
            with self.subTest(route=name):
                self.assertIn(name, target)
                self.assertTrue(self.allowed(name,primary))
                self.assertEqual(self.allowed(name,agro),name in BOTH)
                self.assertEqual(self.allowed(name,group),name in GLOBAL or name in {'inventory_report','inventory_saved'})
        for mapping, scope in ((AGRO,agro),(GROUP,group)):
            for name in sorted(set(mapping.values())):
                self.assertIn(name,target)
                self.assertTrue(self.allowed(name,scope),name)

    def test_agro_commission_routes_have_explicit_evidence(self):
        # A mapped URL alone cannot establish parity for a financial action.
        with (ROOT / 'docs/MVET_3_0_ROTAS.csv').open(encoding='utf8') as matrix:
            source = {row['ID'] for row in csv.DictReader(matrix) if row['Módulo'] == 'commissions'}
        with (ROOT / 'docs/parity_evidence.csv').open(encoding='utf8') as evidence:
            covered = {row['ID'] for row in csv.DictReader(evidence)
                       if row['Contexto'] == 'Agro 3.0' and row['ID'] in source
                       and row['PR'].startswith('#') and '.test_' in row['Teste'] and row['Resultado'].strip()}
        self.assertIn('rota.commission_new', source)
        self.assertEqual(source, covered)

    def test_reject_untraceable_reviews(self):
        row = ('item',) * 13
        entry = dict(ID='item',Contexto='Grupo',Situação='Ausente',PR='#1',Teste='teste',Resultado='bloqueio')
        for invalid in ([dict(entry,Teste='')], [entry,entry], [dict(entry,ID='obsoleto')]):
            with self.assertRaises(ValueError):
                apply_reviews([row], invalid)
