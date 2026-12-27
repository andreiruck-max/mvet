"""Monthly seller statements using the same authorized historical projection as HTML."""
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.utils.text import slugify
from apps.core.models import Company
from apps.core.services import audit
from apps.reporting.datasets import Dataset
from apps.reporting.files import xlsx
from . import partner_statement, statements

NOTES = ('Valor da venda inclui frete recebido. Eventos antigos sem esse total usam o valor atual da venda. A comissão é liberada conforme o recebimento das parcelas. Base: P = produtos − descontos; L = lucro da venda antes da comissão. '
         'O total aplicado pode incluir ajuste manual; no lucro, o total é dividido igualmente nas parcelas; recebimentos parciais liberam proporcionalmente, com arredondamento. '
         'Ajustes e estornos entram na data efetiva. Pago no mês considera a data do pagamento; pago da apuração considera '
         'as alocações às liberações do mês até o corte. Pendente anterior já considera pagamentos e compensações. '
         'Total a pagar ou compensar = pendente anterior + pendente do mês. Não desconte compensações novamente. '
         'O relatório inclui os registros existentes até a emissão, com corte no encerramento do mês.')


def position_sheet(rows):
    lines = []
    for person in rows:
        for key, label, entries in person.get('blocks', []):
            for part, day, value, other in entries:
                lines.append([str(person['payee']), label, part.plan.sale.reference,
                              part.plan.customer or part.plan.sale.customer_name, part.number,
                              day, part.received, part.released, part.paid, value, part.sale_balance,
                              str(other) if other else ''])
    return Dataset('Posição por parcela', ['Comissionado', 'Situação', 'Venda', 'Cliente', 'Parcela',
                   'Data ou vencimento', 'Recebido do cliente', 'Comissão liberada', 'Pago ao comissionado',
                   'Valor na situação', 'Saldo da venda', 'Compensou'], lines,
                   'Valores por situação não são somáveis. O fechamento já considera as compensações.')


def datasets(rows, events, payments, start, end, report_type=''):
    if report_type:
        sales, installments, *closing = partner_statement.datasets(rows, start, end, report_type)
        selected = installments if report_type.startswith('parts_') else sales
        selected.title = dict(partner_statement.REPORT_TYPES)[report_type]
        selected.sections = closing
        return selected
    notes = f'Apuração: {start:%d/%m/%Y} a {end:%d/%m/%Y}. ' + NOTES
    summary = Dataset('Comissões - resumo',
        ['Comissionado', 'Liberada no mês', 'Pago no mês', 'Pago da apuração',
         'Pendente do mês', 'Pendente anterior', 'Total a pagar / compensar'],
        [[str(r['payee'])] + [r[k] for k in ('released','paid','month_allocated','pending','previous','total')] for r in rows], notes)
    detail = Dataset('Liberações e ajustes',
        ['Comissionado','Venda','Data da venda','Cliente','Parcela','Data da liberação','Valor da venda','Base da comissão',
         'Percentual aplicado (%)','Comissão total aplicada','Comissão prevista da parcela','Valor da parcela',
         'Recebimento / estorno','Liberada / ajuste','Paga até o corte','Pendente','Origem','Tipo de base'],
        [[str(e.installment.plan.payee),e.installment.plan.sale.reference,e.installment.plan.sale.date,
          e.installment.plan.customer,e.installment.number,e.date,e.sale_value,Decimal(e.terms['base']),
          Decimal(e.terms['rate']),Decimal(e.terms['total']),Decimal(e.terms['installment_forecast']),
          Decimal(e.terms['installment_amount']),e.received,e.released,e.paid,e.pending,e.command.reason,'Lucro da venda' if e.terms.get('basis')=='PROFIT' else 'Produtos − descontos'] for e in events], notes)
    paid = Dataset('Pagamentos no mês',['Comissionado','Data','Mês de apuração','Valor','Forma','Tipo','Observação'],
        [[str(p.payee),p.date,p.period,p.amount,p.method,'Estorno' if p.reversal_of_id else 'Pagamento',p.command.reason] for p in payments], notes)
    summary.sections = [detail, paid]
    position = position_sheet(rows)
    if rows and 'settlement' in rows[0]:
        summary.sections.extend([position, Dataset('Fechamento financeiro',
            ['Comissionado', *[label for label, _ in rows[0]['settlement']], 'Pago de liberações anteriores'],
            [[str(row['payee']), *[value for _, value in row['settlement']], row['prior_paid']] for row in rows], notes)])
        standard = [r for r in rows if 'partner_sales' not in r and r['changes']]
        if standard:
            summary.sections.append(Dataset('Ajustes do comissionado',
                ['Comissionado', *standard[0]['change_headers']],
                [[str(r['payee']), *line] for r in standard for line in r['changes']], notes))
    partners = [r for r in rows if 'partner_sales' in r]
    if partners:
        from .partner_statement import datasets as partner_datasets
        partner_sheets = partner_datasets(partners, start, end)
        if len(partners) == len(rows):
            sales, installments, *closing = partner_sheets
            sales.sections = [installments, detail, paid, position, *closing]
            return sales
        summary.sections.extend(partner_sheets)
    return summary


def render_pdf(rows, events, payments, start, end, company, report_type=''):
    from reportlab.platypus import PageBreak, Spacer
    from apps.reporting.pdf_layout import Report, p, fmt, table, HEADING, SECTION, SMALL, HEADER, NUMBER, BOLD
    report = Report('Demonstrativo de comissões', company, wide=True)
    story = []
    for index, row in enumerate(rows):
        if index:
            story.append(PageBreak())
        person = row['payee']
        story += [p('Demonstrativo de comissões', HEADING), p(f'{person} · Apuração: {start:%d/%m/%Y} a {end:%d/%m/%Y}', BOLD), Spacer(1, 6)]
        if 'blocks' in row and not report_type:
            from apps.reporting.pdf_layout import dataset_table
            story += [p('Resumo financeiro', SECTION)]
            for group in (row['settlement'][:5], row['settlement'][5:]):
                story.append(table([[p(label, HEADER) for label, _ in group],
                                    [p(value, NUMBER) for _, value in group]], [report.width/len(group)]*len(group)))
            if row['prior_paid']:
                story.append(p('Pago de liberações anteriores R$ ' + fmt(row['prior_paid']), SMALL))
            position = position_sheet([row])
            story.append(p(position.title, SECTION))
            if position.rows:
                story.append(dataset_table(position, report.width, list(range(1, 12))))
            else:
                story.append(p('Nenhuma parcela nesta situação.', SMALL))
            if 'partner_sales' not in row:
                for change in row['changes']:
                    story.append(p(' · '.join(f'{label} {fmt(value)}' for label, value in
                                               zip(row['change_headers'], change) if value is not None), SMALL))
            elif row['payments']:
                story.append(p('Pagamentos realizados no mês', SECTION))
                for paid in row['payments']:
                    story.append(p(f'{paid.date:%d/%m/%Y} · {paid.method} · R$ {fmt(paid.amount)} · {paid.command.reason}', SMALL))
        if 'partner_sales' in row:
            from .partner_statement import pdf_sections
            story.extend(pdf_sections(row, report.width, report_type))
            continue
        summary = datasets([row], [], [], start, end)
        data = [[p(h, HEADER) for h in summary.headers[1:]],
                [p(v, NUMBER) for v in summary.rows[0][1:]]]
        story += [table(data, [report.width/6]*6), p('Liberações, ajustes e pendências anteriores', SECTION)]
        detail = [[p(h, HEADER) for h in ['Venda / cliente','Parcela / liberação / origem','Valor da venda','Base da comissão / %\nTotal / previsto da parcela','Recebido / estorno','Liberada / ajuste','Paga até o corte','Pendente']]]
        for e in events:
            if e.installment.plan.payee_id != person.pk:
                continue
            plan = e.installment.plan
            basis = 'L' if e.terms.get('basis')=='PROFIT' else 'P'
            terms = (basis + ': ' + f"{fmt(Decimal(e.terms['base']))} / "
                     + format(Decimal(e.terms['rate']), '.4f').replace('.', ',') + '%\n'
                     + f"{fmt(Decimal(e.terms['total']))} / {fmt(Decimal(e.terms['installment_forecast']))}")
            identity = f'{plan.sale.reference} · {plan.sale.date:%d/%m/%Y}'
            if plan.customer:
                identity += '\n' + plan.customer
            detail.append([p(identity),
                           p(f'{e.installment.number} · {e.date:%d/%m/%Y}\n{e.command.reason}'),p(e.sale_value, NUMBER),p(terms),
                           p(e.received, NUMBER),p(e.released, NUMBER),p(e.paid, NUMBER),p(e.pending, NUMBER)])
        if len(detail) == 1:
            detail.append([p('Sem liberações ou pendências.')]+[p('') for _ in range(7)])
        story.append(table(detail, [report.width*w for w in (.24,.14,.08,.19,.09,.09,.09,.08)]))
        data = [[p(h,HEADER) for h in ['Data','Forma','Tipo','Valor','Observação']]]
        for payment in payments:
            if payment.payee_id == person.pk:
                data.append([p(payment.date),p(payment.method),p('Estorno' if payment.reversal_of_id else 'Pagamento'),
                             p(payment.amount,NUMBER),p(payment.command.reason)])
        if len(data) == 1:
            story += [Spacer(1, 6), p('Pagamentos no mês: nenhum pagamento ou estorno registrado.', SMALL)]
        else:
            story += [p('Pagamentos e estornos realizados no mês', SECTION),
                      table(data,[report.width*w for w in (.12,.14,.12,.14,.48)])]
        story += [Spacer(1, 6), p(NOTES, SMALL)]
    if not story:
        story = [p('Demonstrativo de comissões', HEADING),p('Nenhum comissionado encontrado.')]
    return report.build(story)


def issuer(company):
    return f"{company.name} · CNPJ {company.cnpj or 'não cadastrado'}"


def export_monthly(request, month, payee=None, *, report_type='', status='pending', options=None):
    file_format = request.GET.get('export')
    if file_format not in ('pdf', 'xlsx'):
        raise ValidationError('Formato de exportação inválido.')
    from django.db import transaction
    from apps.inventory.services import domain_lock
    from .selectors import monthly
    company = Company.objects.get(pk=1)
    if report_type in statements.MODES:
        from collections import defaultdict
        from .statement_pdf import render
        status = 'all'
        with transaction.atomic():
            domain_lock()
            rows, events, start, end = monthly(request.user, month, payee, status, statement_export=True)
            if not rows:
                raise ValidationError('Nenhum comissionado disponível.')
            grouped = defaultdict(list)
            for event in events:
                grouped[event.installment.plan.payee_id].append(event)
            reports = [statements.project(r, grouped[r['payee'].pk], start, end, report_type,
                                         **(options or {})) for r in rows]
        content = (statements.workbook if file_format == 'xlsx' else render)(reports, issuer(company))
    else:
        # Bookmarked legacy endpoints retain the original columns and filters.
        with transaction.atomic():
            domain_lock()
            rows, events, start, end = monthly(request.user, month, payee, status)
            if report_type:
                rows = [row for row in rows if 'partner_sales' in row]
                if not rows:
                    raise ValidationError('Selecione um parceiro comercial com comissão sobre lucro para este tipo de relatório.')
                events, payments = [], []
            else:
                payments = [payment for row in rows for payment in row['payments']]
        limit = 2000 if file_format == 'pdf' else 10000
        partner_lines = sum(len(entries) for row in rows if 'partner_sales' in row
                            for _, _, entries in partner_statement.report_sections(row, report_type))
        partner_lines += sum(len(row.get('adjustments', [])) for row in rows)
        if not report_type:
            partner_lines += sum(len(lines) for row in rows for _, _, lines in row['blocks'])
        if len(events)+len(payments)+len(rows)+partner_lines > limit:
            raise ValidationError(f'Limite de {limit} registros. Filtre um comissionado; nenhum registro foi omitido.')
        content = (xlsx(datasets(rows, events, payments, start, end, report_type), company.name) if file_format == 'xlsx'
                   else render_pdf(rows, events, payments, start, end, company.name, report_type))
    audit(request.user, company, 'export_report', after={'report':'commissions_monthly','format':file_format,
        'section': report_type or 'complete', 'options': options or {}, 'status': status, 'month':start.isoformat(),'payees':[r['payee'].pk for r in rows],'events':len(events)})
    response = HttpResponse(content,content_type='application/pdf' if file_format == 'pdf' else
                            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    suffix = '-' + slugify((dict(partner_statement.REPORT_TYPES) | statements.MODES)[report_type]) if report_type else ''
    response['Content-Disposition'] = f'attachment; filename="mvet-comissoes-{start:%Y-%m}{suffix}.{file_format}"'
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response
