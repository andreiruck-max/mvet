from unittest import TestCase
from scripts.audit_parity import ROOT, audited_main


class ParityMatrixTests(TestCase):
    def test_published_and_historical_formats(self):
        sha = 'a' * 40
        old = f'Main auditada: `{sha}`'
        new = f'Main auditada em 27/12/2026 — `{sha}`'
        for line in old, new:
            self.assertEqual(audited_main(line), sha)
        self.assertIsNone(audited_main(old + '\n' + new))
        self.assertIsNone(audited_main(new.replace(sha, sha[:7])))
        doc = (ROOT/'docs/MVET_3_0_PARIDADE_FUNCIONAL.md').read_text(encoding='utf-8')
        self.assertIsNotNone(audited_main(doc))
