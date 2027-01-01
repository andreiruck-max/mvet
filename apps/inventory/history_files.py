"""Serializers consume the same materialized projection, outside the stock lock."""
from decimal import Decimal, ROUND_HALF_UP
from django.core.exceptions import ValidationError
from apps.reporting.datasets import Dataset
from apps.reporting.files import xlsx


def document(d, format):
    group = d.get('owner',1) is None
    brand = {None:'#334155',1:'#1B1C4A',2:'#14532D'}[d.get('owner',1)]
    company = d['company']
    stamp = f"Base {d['day']:%d/%m/%Y} · Emissão {d['generated']:%d/%m/%Y %H:%M} · CNPJ {d['cnpj']}"
    note = 'Saldos do livro por data da operação. Cadastro na emissão. NCM das compras recebidas até a data-base.'
    if d['costs']:
        note += ' Custo médio ponderado. Valores patrimoniais registrados, em R$.'
    if d.get('version'):
        stamp += f" · Versão {d['version']} · {d['author']}"
    totals = [['SKUs com estoque',d['skus']],['SKUs com saldo negativo',d['negative']],['SKUs com alertas',d['issues']]]
    if d['costs']:
        totals.extend([['Posições positivas',d['positive']],['Posições negativas',d['losses']],['Valor líquido',d['net']]])
        totals.extend([name,v] for name,v in d['deposits'].items())
    if group and d['costs']:
        totals.extend([['Mercadovet',d['primary']],['MVet Agro',d['agro']],['Soma individual',d['gross']],
                       ['Ajustes',d['adjustment']],['Eliminações',d['elimination']],['Consolidado',d['net']]])
    if format=='pdf':
        return printable(d,stamp,note,totals,brand)
    summary = Dataset('Resumo consolidado' if group else 'Resumo',['Descrição do indicador','Descrição ou valor'],totals,stamp)
    summary.rows.extend([['Empresa',company],['CNPJ',d['cnpj']],['Data-base',d['day']],['Apresentação',d['scope']],
                         ['Critério',note],['Integridade',d.get('digest','Consulta')]])
    pending = [[None,None,w] for w in d['warnings']]
    summary.sections = []
    pages = [('summary','Inventário consolidado'),('detail','Estoque por depósito')]
    if group:
        pages = [('summary','Inventário consolidado por SKU'),('primary','Inventário Mercadovet'),
                 ('agro','Inventário MVet Agro'),('cells','Estoque por depósito e CNPJ')]
    for key,title in pages:
        fields = columns(key,d['costs'])
        rows = []
        items = d[key] if key in ('summary','cells','detail') else [
            row for row in d['owners'] if row['owner']==(1 if key=='primary' else 2)]
        for r in items:
            rows.append([r[k] for k,_,_ in fields])
            if key=='summary':
                pending.extend([r['sku'],r['name'],alert] for alert in r['alerts'])
        summary.sections.append(Dataset(title,[label for _,label,_ in fields],rows,stamp))
    if group and d['costs']:
        summary.sections.append(Dataset('Eliminações interempresas',['SKU','Empresa','Depósito','Eliminação'],
            [[row['sku'],row['holder'],row['location'],-row['spread']] for row in d['eliminations']],stamp))
    summary.sections.append(Dataset('Pendências e inconsistências',['SKU','Produto','Descrição'],pending,stamp))
    for sheet in [summary]+summary.sections:
        if len(sheet.rows)>1048572:
            raise ValidationError('Limite de linhas do Excel excedido. Reduza os filtros.')
    return xlsx(summary,company,brand=brand)


def columns(key,costs):
    fields = [('sku','SKU',65),('name','Descrição do produto',185),('ncm','NCM',63),('unit','Un.',38)]
    if key in ('owners','cells'):
        fields.append(('holder','Empresa',92))
    if key in ('detail','cells'):
        fields.append(('location','Depósito',100))
    fields.extend([('count','Mov.',40),('quantity','Quantidade',78)])
    if costs:
        fields.extend([('cost','Custo médio',87),('value','Valor total',93)])
    return fields


def printable(d,stamp,note,totals,brand):
    from apps.reporting.pdf_layout import Report, p, table, HEADING, SECTION, NUMBER, BODY, HEADER, SMALL, fmt
    report = Report('Inventário',d['company'],brand=brand)
    story = [p(f"Inventário de estoque · {d['day']:%d/%m/%Y}",HEADING),p(stamp),p(d['scope']),p(note,SMALL)]
    if d.get('digest'):
        story.append(p('Integridade · '+d['digest'],SMALL))
    for warning in d['warnings']:
        story.append(p(warning))
    def money(v):
        return fmt(v.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)) if isinstance(v,Decimal) else v

    if d.get('owner',1) is None:
        story.append(p('Relatório gerencial consolidado · valores por empresa antes das eliminações.',SMALL))
    for group in (totals[:3],totals[3:6],*( [totals[-6:-3],totals[-3:]] if d.get('owner',1) is None and d['costs'] else [])):
        if group:
            story.append(table([[p(k,HEADER) for k,_ in group],[p(money(v),NUMBER) for _,v in group]],
                               [report.width/len(group)]*len(group),brand=brand))
    if d.get('deposits'):
        story.append(p('   ·   '.join(f'{k} R$ {money(v)}' for k,v in d['deposits'].items())))
    key = d['filters']['mode']
    fields = columns(key,d['costs'])
    rows = [[p(label,HEADER) for _,label,_ in fields]]
    for r in d[key]:
        cells = []
        for k,_,_ in fields:
            v = r[k]
            if k=='ncm' and not v:
                v = 'Ausente' if 'NCM ausente' in r['alerts'] else 'Conflito'
            if k=='name':
                flags = [a for a in r['alerts'] if not a.startswith('NCM ')]
                if flags:
                    v += '\n'+ ' · '.join(flags)
            if isinstance(v,Decimal):
                v = format(v,'.4f' if k=='quantity' else '.6f').replace('.',',')
            cells.append(p(v,NUMBER if k in ('quantity','cost','value','count') else BODY))
        rows.append(cells)
    story.append(p(f"Posições na data-base · {len(rows)-1}",SECTION))
    total = sum(w for _,_,w in fields)
    story.append(table(rows,[report.width*w/total for _,_,w in fields],brand=brand))
    return report.build(story)
