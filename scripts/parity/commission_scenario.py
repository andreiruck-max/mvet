"""Synthetic partner ledger with a paid credit, clawback and later compensation."""
from django.db import IntegrityError, transaction
from apps.commissions.models import Allocation, CommissionPlan, Entry, Payment, Payee
from apps.commissions.services import available_credits, balance
from apps.finance.models import FinancialEntry


def seed(src):
    src.execute("""INSERT INTO commissions_commissionsettings VALUES(1,10);
        INSERT INTO commissions_payee VALUES(401,'Parceiro CDC','PARTNER_PROFIT',25,true,NULL);
        UPDATE sales_sale SET commission=2,commission_payee_id=401 WHERE id=1;
        INSERT INTO commissions_commissionplan VALUES
            (402,'Teste',25,'PAYEE',8,2,NULL,false,1,now(),1,401,'PROFIT');
        INSERT INTO commissions_installment VALUES
            (403,1,'2026-01-10',10.5,1,402),(404,2,'2026-01-15',10.5,1,402);
        INSERT INTO commissions_command VALUES
            (405,gen_random_uuid(),'one',now(),'RECEIVE','Recebimento','{}','{}',888),
            (406,gen_random_uuid(),'two',now(),'PAY','Transferência','{}','{}',888);
        INSERT INTO commissions_entry VALUES
            (407,'2026-01-10',10.5,1,405,NULL,403,'{"basis":"PROFIT","rate":"25.0000"}');
        INSERT INTO commissions_payment VALUES
            (408,'2026-01-10','2026-01-01',1,'PIX',406,401,NULL);
        INSERT INTO commissions_allocation VALUES(409,1,407,408)""")


def exercise(case, src, state, run):
    partner = Payee.objects.get(pk=401, company_id=1)
    plan = CommissionPlan.objects.get(pk=402, payee=partner, company_id=1)
    case.assertEqual(plan.sale.contribution, 6)
    case.assertEqual(plan.sale.commission, plan.total)
    case.assertEqual(balance(partner), 0)
    case.assertEqual(Entry.objects.get(pk=407).terms['basis'], 'PROFIT')
    case.assertEqual(Payment.objects.get(pk=408).command.actor.username, 'historical-actor')
    with case.assertRaises(IntegrityError), transaction.atomic():
        CommissionPlan.objects.filter(pk=402).update(total=99)

    src.execute("""INSERT INTO commissions_command VALUES
        (410,gen_random_uuid(),'three',now(),'REVERSE_RECEIPT','Estorno','{}','{}',888);
        INSERT INTO commissions_entry VALUES
        (411,'2026-01-11',-10.5,-1,410,407,403,'{"basis":"PROFIT"}');
        UPDATE commissions_commissionplan SET revision=2 WHERE id=402""")
    case.assertTrue(run())
    case.assertEqual(balance(partner), -1)
    src.execute("""INSERT INTO commissions_command VALUES
        (412,gen_random_uuid(),'four',now(),'RECEIVE','Nova parcela','{}','{}',888);
        INSERT INTO commissions_entry VALUES
        (413,'2026-01-15',10.5,1,412,NULL,404,'{"basis":"PROFIT"}');
        UPDATE commissions_commissionplan SET revision=3 WHERE id=402""")
    case.assertTrue(run())
    case.assertTrue(run())
    case.assertEqual(balance(partner), 0)
    case.assertEqual(sum(available_credits(partner).values()), 0)
    case.assertEqual(Entry.objects.count(), 3)
    case.assertFalse(FinancialEntry.objects.exists())

    src.execute("""INSERT INTO commissions_command VALUES
        (414,gen_random_uuid(),'five',now(),'REVERSE_PAYMENT','Estorno PIX','{}','{}',888);
        INSERT INTO commissions_payment VALUES
        (415,'2026-01-16','2026-01-01',-1,'PIX',414,401,408);
        INSERT INTO commissions_allocation VALUES(416,-1,407,415)""")
    case.assertTrue(run())
    case.assertEqual(balance(partner), 1)
    case.assertEqual(sum(available_credits(partner).values()), 1)
    src.execute("""INSERT INTO finance_financialaccount VALUES
        (420,'Conta CDC','Laboratório','BANK',100,'2026-01-01',true,now());
        INSERT INTO finance_financialtitle VALUES
        (421,gen_random_uuid(),'commission','PAY','Comissão','Parceiro CDC','2026-01-16','2026-01-17',
         1,0,'ACCRUED_COMMISSION',false,'','OPEN',now(),0,'manual','',420,888,NULL,NULL);
        INSERT INTO commissions_titlelink VALUES(422,'Vínculo',now(),888,401,421)""")
    case.assertTrue(run())
    src.execute("""INSERT INTO finance_financialoperation VALUES
        (423,gen_random_uuid(),'settle','SETTLEMENT','POSTED','2026-01-17','Comissão',1,0,0,1,now(),888,NULL,421);
        INSERT INTO finance_financialentry VALUES(424,-1,420,423);
        UPDATE finance_financialtitle SET settled=1,revision=1 WHERE id=421;
        INSERT INTO commissions_command VALUES
        (425,gen_random_uuid(),'six',now(),'PAY','Baixa','{}','{"operation_id":423}',888);
        INSERT INTO commissions_payment VALUES
        (426,'2026-01-17','2026-01-01',1,'Título 421',425,401,NULL);
        INSERT INTO commissions_allocation VALUES(427,1,413,426)""")
    case.assertTrue(run())
    case.assertTrue(run())
    case.assertEqual(balance(partner), 0)
    case.assertEqual(FinancialEntry.objects.get(account_id=420).amount, -1)
    case.assertEqual(Allocation.objects.count(), 3)
    check_statements(case, partner)
    previous = state.checkpoint
    src.execute("""UPDATE commissions_payee SET name='Falha' WHERE id=401;
        INSERT INTO commissions_command VALUES
        (430,gen_random_uuid(),'bad',now(),'PAY','Divergência','{}','{}',888);
        INSERT INTO commissions_payment VALUES
        (431,'2026-01-18','2026-01-01',1,'Teste',430,401,NULL);
        INSERT INTO commissions_allocation VALUES(432,0.99,407,431)""")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    partner.refresh_from_db()
    case.assertEqual(partner.name, 'Parceiro CDC')
    case.assertEqual(balance(partner), 0)
    case.assertFalse(Payment.objects.filter(pk=431).exists())


def check_statements(case, partner):
    from datetime import date
    from decimal import Decimal
    from io import BytesIO
    from zipfile import ZipFile
    from django.contrib.auth import get_user_model
    from apps.commissions import statements, statement_pdf
    from apps.commissions.selectors import monthly

    reader = get_user_model().objects.create(username='report-reader', is_superuser=True)
    rows, events, start, end = monthly(reader, date(2026, 1, 1), partner, 'all', statement_export=True)
    person, = rows
    case.assertEqual((person['released'], person['paid'], person['pending']), (1, 1, 0))
    case.assertEqual(dict(person['closing'])['Recebido no período'], Decimal('10.50'))
    case.assertEqual(dict(person['closing'])['Comissão liberada no período'], 1)
    for mode in statements.MODES:
        reports = [statements.project(person, events, start, end, mode)]
        case.assertTrue(statement_pdf.render(reports, 'Mercadovet CDC').startswith(b'%PDF-'))
        with ZipFile(BytesIO(statements.workbook(reports, 'Mercadovet CDC'))) as workbook:
            case.assertIsNone(workbook.testzip())
            case.assertIn('xl/worksheets/sheet1.xml', workbook.namelist())
