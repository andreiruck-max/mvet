"""Serializers consume the same materialized projection, outside the stock lock."""
from decimal import Decimal, ROUND_HALF_UP
from django.core.exceptions import ValidationError
from apps.reporting.datasets import Dataset
from apps.reporting.files import xlsx


def document(d, format):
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
    if format=='pdf':
        return printable(d,stamp,note,totals)
    summary = Dataset('Resumo',['Descrição do indicador','Descrição ou valor'],totals,stamp)
    summary.rows.extend([['Empresa',company],['CNPJ',d['cnpj']],['Data-base',d['day']],['Apresentação',d['scope']],
                         ['Critério',note],['Integridade',d.get('digest','Consulta')]])
    pending = [[None,None,w] for w in d['warnings']]
    summary.sections = []
    for key,title in [('summary','Inventário consolidado'),('detail','Estoque por depósito')]:
        fields = columns(key,d['costs'])
        rows = []
        for r in d[key]:
            rows.append([r[k] for k,_,_ in fields])
            if key=='summary':
                pending.extend([r['sku'],r['name'],alert] for alert in r['alerts'])
        summary.sections.append(Dataset(title,[label for _,label,_ in fields],rows,stamp))
    summary.sections.append(Dataset('Pendências e inconsistências',['SKU','Produto','Descrição'],pending,stamp))
    for sheet in [summary]+summary.sections:
        if len(sheet.rows)>1048572:
            raise ValidationError('Limite de linhas do Excel excedido. Reduza os filtros.')
    return xlsx(summary,company)


def columns(key,costs):
    fields = [('sku','SKU',65),('name','Descrição do produto',185),('ncm','NCM',63),('unit','Un.',38)]
    if key=='detail':
        fields.append(('location','Depósito',100))
    fields.extend([('count','Mov.',40),('quantity','Quantidade',78)])
    if costs:
        fields.extend([('cost','Custo médio',87),('value','Valor total',93)])
    return fields


def printable(d,stamp,note,totals):
    from apps.reporting.pdf_layout import Report, p, table, HEADING, SECTION, NUMBER, BODY, HEADER, SMALL, fmt
    report = Report('Inventário',d['company'])
    story = [p(f"Inventário de estoque · {d['day']:%d/%m/%Y}",HEADING),p(stamp),p(d['scope']),p(note,SMALL)]
    if d.get('digest'):
        story.append(p('Integridade · '+d['digest'],SMALL))
    for warning in d['warnings']:
        story.append(p(warning))
    def money(v):
        return fmt(v.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)) if isinstance(v,Decimal) else v

    for group in (totals[:3],totals[3:6]):
        if group:
            story.append(table([[p(k,HEADER) for k,_ in group],[p(money(v),NUMBER) for _,v in group]],
                               [report.width/len(group)]*len(group)))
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
    story.append(table(rows,[report.width*w/total for _,_,w in fields]))
    return report.build(story)
