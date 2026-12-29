from unittest import TestCase

from scripts.parity.coverage_schema import review
from scripts.parity.cdc_lab import transactions


class ContractTests(TestCase):
    def test_pending_and_drift(self):
        source = {'stock':['id','sku'], 'legacy':['id']}
        mapped = {'stock':('sku','id')}
        pending = {'legacy':['id']}
        review(source, mapped, pending)
        for changed in [dict(source, new=['id']), dict(source, stock=['id']),
                        dict(source, legacy=['id','flag']), {'stock':source['stock']}]:
            with self.assertRaises(ValueError):
                review(changed, mapped, pending)
        with self.assertRaises(ValueError):
            review(source, mapped, source)

    def test_replication_column_order(self):
        def relation(columns):
            return (b'R' + bytes(4) + b'public\0stock\0f\0\2' +
                    b''.join(b'\0' + name + bytes(9) for name in columns))

        def image(value):
            return b'\0\2t\0\0\0\1' + value + b't\0\0\0\x011'

        def decode(columns):
            messages = [b'B'+bytes(20), relation(columns),
                        b'U'+bytes(4)+b'O'+image(b'A')+b'N'+image(b'B'), b'C'+bytes(25)]
            return list(transactions(enumerate(messages), {'stock':('id','sku')}))

        self.assertEqual(decode([b'sku',b'id']), [(3,[('stock',['1','A'],['1','B'])])])
        for columns in ([b'id',b'id'], [b'new',b'id']):
            with self.assertRaises(ValueError):
                decode(columns)

    def test_copy_only_is_disjoint_and_tracked(self):
        from scripts.parity.bling_copy import COPY_ONLY
        from scripts.parity.publication import EXCLUDED
        from scripts.parity.coverage_schema import contracts
        self.assertEqual(EXCLUDED, {'integrations_blingconnection', 'integrations_blingbankstaging',
                                    'integrations_blingcomparisoncache'})
        self.assertFalse(EXCLUDED.intersection(contracts()))
        review(COPY_ONLY, {}, {}, copy_only=COPY_ONLY)
        for table, columns in COPY_ONLY.items():
            with self.assertRaises(ValueError):
                review(COPY_ONLY, {table: columns}, {}, copy_only=COPY_ONLY)
            with self.assertRaises(ValueError):
                review(COPY_ONLY, {}, {table: columns}, copy_only=COPY_ONLY)
            with self.assertRaises(ValueError):
                review({**COPY_ONLY, table: columns + ('unexpected',)}, {}, {}, copy_only=COPY_ONLY)

    def test_copy_requires_isolated_database_and_network_block(self):
        import os
        from unittest.mock import patch
        from scripts.parity.bling_copy import prepare_copy
        with patch('scripts.parity.bling_copy.connection') as db:
            db.vendor = 'postgresql'
            for network, host, name in (('1', 'localhost', 'test_mvet_history'),
                                        ('0', 'other', 'test_mvet_history'), ('0', 'localhost', 'other')):
                db.settings_dict = {'HOST': host, 'NAME': name}
                with patch.dict(os.environ, BLING_NETWORK_ENABLED=network), self.assertRaises(RuntimeError):
                    prepare_copy()
            db.cursor.assert_not_called()
