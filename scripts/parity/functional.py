"""Inventory the audited checkout without importing or executing its application."""
import argparse
import ast
from collections import Counter, defaultdict
import csv
from hashlib import sha256
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
# Direct access through CompanyContextMiddleware for a master. Tested separately.
BOTH = set("""
inventory_report inventory_saved login logout user_access_list employee_new employee_password user_access home password_change configuration
cash_api dre_sources dre_api purchase_payables sales_sheet expense_report expense_report_api dashboard dashboard_api dashboard_order report_evolution sales sale_detail sale_result sale_recover sale_correct sale_correct_cost
bling_bank_overview bling_bank_statement bling_bank_settings bling_bank_status bling_bank_refresh
bling_connection bling_connect bling_callback bling_disconnect bling_schedules bling_queue
bling_bulk bling_purchase_queue bling_query bling_purchase_query notifications notifications_api notification_read
notification_preferences notification_configuration notification_refresh inventory_reconcile inventory_template stock_pricing product_pricing
bling_stock_comparison bling_product_catalog product_count crm_intake crm_rules crm_contacts crm_queue
crm_new crm_edit crm_detail crm_interaction crm_state crm_approvals crm_decide crm_report crm_import
crm_import_preview
operations operation_new operation_detail transfer_batch product_lookup product_new product_edit
product_detail product_remove product_inactivate components named named_edit
""".split())
# A separate screen is a candidate, not evidence that every action is supported.
AGRO = dict(line.split() for line in """
sale_new agro_manual_new
sale_edit agro_manual_edit
sale_confirm agro_manual_detail
sale_cancel agro_manual_detail
sales_configuration agro_sales_configuration
sales_configuration_edit agro_sales_configuration_edit
tax_change agro_tax_change
sales_sheet agro_sales_report
dre agro_dre
purchase_planning agro_purchase_planning
purchase_payables agro_dashboard_payables
purchases agro_purchases
purchase_detail agro_purchase_detail
purchase_tax_obligation agro_purchase_tax
purchase_edit agro_purchase_edit
purchase_new agro_purchase_new
purchase_confirm agro_purchase_action
purchase_confirm_receive agro_purchase_action
purchase_receive agro_purchase_action
purchase_cancel agro_purchase_action
suppliers agro_suppliers
supplier_new agro_supplier_new
supplier_edit agro_supplier_edit
supplier_detail agro_supplier_detail
supplier_summary agro_supplier_summary
products agro_inventory
commission_settings agro_commission_settings
commission_payee_edit agro_commission_edit
commission_monthly agro_commission_closing
commissions agro_commissions
commission_payments agro_commission_payments
commission_payment_new agro_commission_partner
commission_action agro_commission_adjust
commission_link_title agro_commission_link_title
commission_schedule agro_commission_schedule
commission_check_history agro_commission_check_history
commission_new agro_commission_new
commission_sale agro_commission_sale
commission_detail agro_commission_detail
commission_review agro_commission_review
expense_bulk_payment agro_expense_bulk
expense_new agro_expense_new
expense_rule_new agro_expense_rule_new
expense_rule_edit agro_expense_rule_edit
expense_detail agro_expense_detail
expense_edit agro_expense_update
expense_classify agro_expense_classify
expense_cancel agro_expense_cancel
expense_recurrence agro_expense_recurrence
expense_stop agro_expense_stop
purchase_expense_edit agro_expense_edit
expenses agro_expenses
expense_configuration agro_chart
expense_category_edit agro_chart_edit
expense_category_new agro_chart
financial_withdrawals agro_withdrawals
finance agro_cash_flow
financial_titles agro_titles
financial_title_new agro_title_new
financial_title_edit agro_title_edit
financial_cancel agro_title_cancel
financial_accounts agro_accounts
financial_account_new agro_accounts
financial_account_edit agro_account_edit
financial_account agro_statement
financial_transfer agro_bank_transfers
financial_post agro_bank_action
financial_operation agro_operation
financial_day agro_day
financial_schedule agro_schedule
financial_account_entry agro_account_entry
financial_account_delete agro_account_delete
financial_title agro_payment
financial_due_payment agro_payment
financial_settlement_form agro_payment
financial_title_reclassify agro_reclassify
financial_settle agro_payment
financial_reverse agro_payment_reverse
bling_detail bling_agro_review
bling_purchase_detail bling_agro_review
bling_purchase_refresh bling_agro_review
bling_alias bling_agro_review
bling_decision bling_agro_review
bling_purchase_decision bling_agro_review
""".strip().splitlines())
GROUP = dict(report_evolution='group_dashboard', dashboard_order='group_dashboard', dashboard='group_dashboard', dashboard_api='group_dashboard_api', dre='group_dre', finance='group_cash', commissions='group_commissions',
             products='group_stock', bling_bank_overview='group_bank_status')
GLOBAL = set('login logout user_access_list employee_new employee_password user_access'.split())
DASH = {'dashboard', 'dashboard_api', 'dashboard_order', 'report_evolution'}
FIELDS = ('ID','Módulo','Tipo','Operação','Referência 2.0','Mercadovet 3.0','Agro 3.0',
          'Grupo','Divergência','Implementação','PR','Teste','Resultado')
PENDING = 'Implementada, pendente de homologação'
PARTIAL = 'Parcialmente implementada'
MISSING = 'Ausente'
REVIEW = 'Revisão pendente'


def routes(root):
    result = {}
    def visit(path, prefix):
        tree = ast.parse((root / path).read_text(encoding='utf8'))
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name):
                continue
            if call.func.id not in ('path', 're_path'):
                continue
            url = prefix + ast.literal_eval(call.args[0])
            view = call.args[1]
            if isinstance(view, ast.Call) and getattr(view.func, 'id', '') == 'include':
                visit(ast.literal_eval(view.args[0]).replace('.', '/') + '.py', url)
                continue
            name = next((ast.literal_eval(k.value) for k in call.keywords if k.arg == 'name'), None)
            if not name:
                if ast.unparse(view) != 'admin.site.urls':
                    raise ValueError(f'Rota sem nome em {path} linha {call.lineno}')
                name = 'django-admin'
            if name in result:
                raise ValueError('Nome de rota duplicado ' + name)
            result[name] = (path, call.lineno, '/' + url, ast.unparse(view))
    visit('config/urls.py', '')
    return result


def route_rows(source, target, tests):
    for name, (path, line, url, view) in sorted(source.items()):
        module = path.split('/')[1] if path.startswith('apps/') else view.split('.')[0]
        module = {'reports':'reporting','export':'reporting','views':'core','lookup':'inventory',
                  'cash_api':'finance','sale_result':'sales','supplier_summary':'purchases',
                  'expense_report_api':'expenses'}.get(module,module)
        if name in GLOBAL or name == 'password_change':
            module = 'accounts'
        if name not in target:
            merc = MISSING
        elif target[name][2:] != (url, view):
            merc = 'Divergente'
        else:
            merc = PENDING
        candidate = AGRO.get(name)
        agro = PENDING if name in BOTH else PARTIAL if candidate in target else MISSING
        issue = 'Validar perfis e valores por CNPJ' if name in BOTH else 'Rota original bloqueada na Agro'
        action = 'Conferir isolamento e equivalência'
        if candidate in target:
            action = 'Comparar ações com ' + candidate
        elif agro == MISSING:
            action = 'Localizar alternativa ou adaptar com escopo empresarial'
        group = 'Somente gerencial, sem operação individual'
        if name in GROUP:
            group = 'Conferir ' + GROUP[name]
        if name == 'report_export':
            agro = PARTIAL
            issue = 'Caixa e títulos usam rotas próprias na Agro'
            action = 'Validar exportadores específicos junto da rota comum por relatório e empresa'
        if name in DASH:
            issue = 'Grupo em consulta gerencial' if name in GROUP else 'Sem equivalente no Grupo'
            if name not in GROUP:
                group = 'Ausente' if name != 'dashboard_order' else 'Sem ordem de cartões do Grupo'
            action = 'Manter regressão de segregação, totais e permissões'
        if name in GLOBAL or name == 'django-admin':
            group = 'Global, fora da consolidação'
            if name == 'django-admin':
                agro = 'Não aplicável (administração global)'
                issue = 'Verificar controles administrativos separadamente'
                action = 'Revisar acesso administrativo'
        yield ('rota.'+name, module, 'API' if url.startswith('/api/') else 'Rota', name,
               f'{path}:{line} {url}', merc, agro, group, issue, action, '—',
               tests.get(name, 'Sem referência nominal'), 'Inspeção de rota, sem aceite funcional')


def inventory(root):
    """Index individual definitions and controls, including identical repeated controls."""
    result, counts = {}, Counter()

    def add(kind, label, line, body):
        label = ' '.join(label.split())[:120]
        key = path, kind, label
        counts[key] += 1
        identity = (*key, counts[key])
        result[identity] = line, sha256(body.encode()).hexdigest()

    for file in sorted(root.glob('*compose*.yml')):
        path = file.name
        for index,line in enumerate(file.read_text(encoding='utf8').splitlines(),1):
            if 'manage.py' in line:
                add('Agendamento ou processo',line,index,line)
    for folder in ('apps', 'config', 'templates', 'static'):
        for file in sorted((root / folder).rglob('*')):
            path = file.relative_to(root).as_posix()
            if file.suffix not in ('.py','.html','.js','.css') or file.name.startswith('test'):
                continue
            if '/migrations/' in path and file.stem != '__init__':
                text = file.read_text(encoding='utf8')
                add('Migration',file.stem,1,text)
                for node in ast.walk(ast.parse(text)):
                    if isinstance(node,ast.Constant) and isinstance(node.value,str):
                        for match in re.finditer(r'(?i)\b(?:ADD CONSTRAINT|CREATE (?:CONSTRAINT )?TRIGGER|CREATE UNIQUE INDEX)\s+(\w+)',node.value):
                            add('Integridade SQL',match[0],node.lineno,node.value)
                continue
            if '/tests/' in path:
                continue
            text = file.read_text(encoding='utf8')
            if file.suffix == '.html':
                add('Tela ou fragmento', file.stem, 1, text)
                for match in re.finditer(r'<(form|button|input|select|textarea|dialog|a)\b[^>]*>', text, re.I):
                    tag, html = match[1].lower(), match[0]
                    if re.search(r'type=["\']hidden', html):
                        continue
                    attrs = re.findall(r'''(?:name|id|value|action|href|data-action|aria-label)=["'](.*?)["'](?=\s|/?>)''', html)
                    caption = text[match.end():].split('<',1)[0].strip() if tag in ('a','button') else ''
                    add('Controle '+tag, ' '.join(attrs+[caption]).strip() or tag,
                        text.count('\n',0,match.start())+1, html+caption)
                continue
            if file.suffix in ('.js','.css'):
                add('Interface',file.name,1,text)
                for match in re.finditer(r'function\s+(\w+)|addEventListener\([\x27"](\w+)', text):
                    add('Interação',match[1] or match[2],text.count('\n',0,match.start())+1,match[0])
                continue
            tree = ast.parse(text)
            for node in tree.body:
                if isinstance(node, (ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)):
                    kind = 'Classe' if isinstance(node,ast.ClassDef) else 'Função'
                    if 'management/commands/' in path:
                        kind = 'Comando'
                    elif 'form' in file.stem:
                        kind = 'Formulário'
                    elif 'view' in file.stem:
                        kind = 'Atendimento da rota'
                    elif 'service' in file.stem:
                        kind = 'Serviço'
                    elif 'export' in file.stem or 'pdf' in file.stem:
                        kind = 'Exportação'
                    add(kind,node.name,node.lineno,ast.dump(node))
                    if isinstance(node, ast.ClassDef):
                        for item in node.body:
                            if isinstance(item, ast.FunctionDef):
                                add('Método',node.name+'.'+item.name,item.lineno,ast.dump(item))
                            if isinstance(item,ast.Assign) and isinstance(item.value,ast.Call):
                                add('Campo',node.name+'.'+ast.unparse(item.targets[0]),item.lineno,ast.dump(item))
                elif isinstance(node,ast.Assign) and file.name != 'urls.py':
                    add('Configuração',ast.unparse(node.targets[0]),node.lineno,ast.dump(node))
            for node in ast.walk(tree):
                if isinstance(node,ast.Call):
                    name = ast.unparse(node.func).split('.')[-1]
                    if name in ('CheckConstraint','UniqueConstraint','ForeignKey','OneToOneField',
                                'permission_required','has_perm','has_company_permission','audit','RunSQL'):
                        add('Regra ou vínculo',ast.unparse(node),node.lineno,ast.dump(node))
            for index, line in enumerate(text.splitlines(),1):
                if re.search(r'\b(?:owning_)?company_id\s*={1,2}\s*1\b',line):
                    add('Titular fixo',line,index,line)
    return result


def technical_rows(source, target):
    for key, (line,digest) in source.items():
        path, kind, name, occurrence = key
        other = target.get(key)
        delta = ('Símbolo não localizado' if not other else 'Definição alterada'
                 if other[1] != digest else 'Definição mantida')
        code = sha256(repr(key).encode()).hexdigest()[:16]
        module = path.split('/')[1] if '/' in path else 'infra'
        yield ('item.'+code, module, kind, name, f'{path}:{line}',
               PENDING if other else REVIEW, REVIEW, 'Avaliar aplicabilidade', delta,
               'Conferir comportamento e titularidade', '—', 'Sem prova individual', 'Inspeção estática')
    for key in target.keys()-source.keys():
        path, kind, name, occurrence = key
        if kind == 'Titular fixo':
            code = sha256(repr(key).encode()).hexdigest()[:16]
            yield ('fixo.'+code,path.split('/')[1],kind,name,'Exclusivo 3.0',REVIEW,REVIEW,REVIEW,
                   f'{path}:{target[key][0]}','Justificar a restrição ou adaptar','—','Sem prova individual',REVIEW)


def references(root):
    found = defaultdict(list)
    for path in sorted((root/'apps').rglob('test*.py')):
        for name in set(re.findall(r"""['"]([a-z_]+)['"]""",path.read_text(encoding='utf8'))):
            found[name].append(path.relative_to(root).as_posix())
    return {name: paths[0] for name,paths in found.items()}


def render(rows):
    import io
    output = io.StringIO()
    writer = csv.writer(output,lineterminator='\n')
    writer.writerow(FIELDS)
    for row in rows:
        writer.writerow(["'"+s if s.startswith(('=', '+', '-', '@')) else s for s in row])
    return output.getvalue()


def apply_reviews(rows, evidence):
    indexed = {row[0]:dict(zip(FIELDS,row,strict=True)) for row in rows}
    if len(indexed) != len(rows):
        raise ValueError('Identificador duplicado')
    seen = set()
    for entry in evidence:
        code = entry['ID']
        context = entry['Contexto']
        if (code not in indexed or context not in FIELDS[5:8] or (code,context) in seen
                or not all(entry.get(key,'').strip() for key in ('Situação','PR','Teste','Resultado'))):
            raise ValueError('Evidência inválida ou repetida ' + code)
        seen.add((code,context))
        row = indexed[code]
        row[context] = entry['Situação']
        for key in ('PR','Teste','Resultado'):
            row[key] += ' | ' + context + ' ' + entry[key]
    return [tuple(row.values()) for row in indexed.values()]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--check',action='store_true')
    args = parser.parse_args()
    old, new = routes(args.source), routes(ROOT)
    rows = list(route_rows(old,new,references(ROOT)))
    matrix = ROOT/'docs/MVET_3_0_ROTAS.csv'
    content = render(rows)
    if args.check:
        if matrix.read_text(encoding='utf8') != content:
            raise SystemExit('Matriz de rotas desatualizada. Regenerar e revisar o diff.')
    else:
        matrix.write_text(content,encoding='utf8')
    details = sorted(technical_rows(inventory(args.source),inventory(ROOT)))
    with (ROOT/'docs/parity_evidence.csv').open(encoding='utf8') as evidence:
        reviewed = apply_reviews(rows+details, csv.DictReader(evidence))
    args.output.write_text(render(reviewed),encoding='utf-8-sig')
    print('Rotas 2.0 e 3.0',len(old),len(new),'Itens técnicos',len(details))
    print('Agro por rota de origem',dict(Counter(row[6] for row in rows)))
    print('Itens por tipo',dict(Counter(row[2] for row in details)))


if __name__ == '__main__':
    main()
