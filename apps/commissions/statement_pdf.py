"""Compact A4 partner statements. No ledger calculations in the renderer."""
from datetime import date
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (BaseDocTemplate, Frame, LongTable, PageBreak, PageTemplate,
                                Paragraph, Spacer, Table)
from .statements import Section

from contextvars import ContextVar
_brand = ContextVar('statement_brand', default='#182450')
INK = '#243650'
MUTED = '#526783'
RED = '#B42831'
GREEN = '#006747'
RULE = '#CFD9E7'
PAPER = '#F4F7FB'
HEAD = '#E7EDF6'
W, H = landscape(A4)
M = 11*mm
WIDTH = W-2*M


def fmt(v):
    if v is None or v == '':
        return '–'
    if isinstance(v,date):
        return v.strftime('%d/%m/%Y')
    if isinstance(v,Decimal):
        return f'{v:,.2f}'.translate(str.maketrans(',.','.,'))
    return str(v)


def para(v, size=8.5, color=INK, bold=False, right=False, heading=False):
    style = ParagraphStyle('statement',fontName='Helvetica-Bold' if bold else 'Helvetica',
                           fontSize=size,leading=size+1.6,textColor=HexColor(color),
                           alignment=2 if right else 0,keepWithNext=heading,
                           spaceBefore=8 if heading else 0,spaceAfter=5 if heading else 0)
    return Paragraph(escape(fmt(v)),style)


def grid(s, width=WIDTH):
    columns = [width*w/sum(s.widths) for w in s.widths]
    numeric = {j for row in s.rows for j,v in enumerate(row) if isinstance(v,Decimal)}
    data = [[para(h,8,_brand.get(),True,j in numeric) for j,h in enumerate(s.headers)]]
    for row in s.rows:
        strong = row[0] in ('Total','Saldo líquido a pagar')
        data.append([para(v,8.5,RED if isinstance(v,Decimal) and v<0 else INK,
                          strong or (s.title=='Recebimentos do período' and j==len(row)-1),
                          j in numeric) for j,v in enumerate(row)])
    padding = 1.25 if s.title in ('Previsão mensal','Parcelas em aberto') else 2.4
    style = [('BACKGROUND',(0,0),(-1,0),HEAD),('ROWBACKGROUNDS',(0,1),(-1,-1),['white',PAPER]),
             ('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),4),
             ('RIGHTPADDING',(0,0),(-1,-1),4),('TOPPADDING',(0,0),(-1,-1),padding),
             ('BOTTOMPADDING',(0,0),(-1,-1),padding),('LINEBELOW',(0,-1),(-1,-1),0.5,RULE)]
    if s.rows and s.rows[-1][0]=='Total':
        style.append(('BACKGROUND',(0,-1),(-1,-1),HEAD))
    return LongTable(data,colWidths=columns,repeatRows=1,style=style,splitByRow=1)


def heading(title):
    return para(title,12,_brand.get(),True,heading=True)


def cards(finance, indicators):
    amounts = [v for _,v in finance.rows]
    debt = amounts[-1]
    values = [('SALDO DEVEDOR A COMPENSAR' if debt else 'VALOR LÍQUIDO A PAGAR',debt or amounts[-2]),
              ('PRINCIPAL RECEBIDO' if indicators.title == 'Movimento Agro' else 'RECEBIDO DOS CLIENTES',indicators.rows[1][1]),
              ('LIBERAÇÕES' if indicators.title == 'Movimento Agro' else 'VENDAS DO PERÍODO',indicators.rows[0][1])]
    cells = []
    style = [('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),11),
             ('TOPPADDING',(0,0),(-1,-1),9),('BOTTOMPADDING',(0,0),(-1,-1),9)]
    for i,(label,value) in enumerate(values):
        color = (RED if debt else GREEN) if not i else _brand.get()
        cells.append([para(label,9,MUTED,True),Spacer(1,4),para('R$ '+fmt(value),19,color,True)])
        style += [('BOX',(i,0),(i,0),.6,RULE),('LINEBEFORE',(i,0),(i,0),2,color)]
    return Table([cells],colWidths=[WIDTH/3]*3,style=style)


def section(s, width=WIDTH):
    flow = [heading(s.title),grid(s,width) if s.rows else para('Sem movimentação no período.')]
    if s.note:
        flow.extend([Spacer(1,4),para(s.note,8,MUTED)])
    return flow


def printable(s):
    # Wide audit records become two related tables, joined by the sequence.
    if s.title != 'Revisões individuais':
        yield s
        return
    for title, indices in [('Revisões individuais',[0,1,2,3,4,5]),
                           ('Efeitos das revisões',[2,*range(6,len(s.headers))])]:
        rows = [[n]+[row[i] for i in indices]
                for n,row in enumerate(s.rows,1)]
        yield Section(title,['Ref.']+[s.headers[i] for i in indices],rows,[.6]+[s.widths[i] for i in indices])


def render(reports, company, *, brand='#182450'):
    token = _brand.set(brand)
    try:
        return _render(reports, company)
    finally:
        _brand.reset(token)


def _render(reports, company):
    out = BytesIO()
    doc = BaseDocTemplate(out,pagesize=(W,H),title='Demonstrativos de comissões',author=company)
    frame = Frame(M,M+6,WIDTH,H-2*M-30,leftPadding=0,rightPadding=0,topPadding=0,bottomPadding=0)
    story = []
    for i,(title,identity,sections) in enumerate(reports):
        def page(canvas, doc, who=identity):
            canvas.setFillColor(HexColor(_brand.get()))
            canvas.setFont('Helvetica-Bold',10)
            canvas.setFont('Helvetica-Bold', min(10, (WIDTH-180)*10/max(1,canvas.stringWidth(company,'Helvetica-Bold',10))))
            canvas.drawString(M,H-M,company)
            canvas.setFont('Helvetica',9)
            canvas.drawRightString(W-M,H-M,'MVet   /   Demonstrativo do parceiro')
            canvas.setStrokeColor(HexColor(_brand.get()))
            canvas.line(M,H-M-7,W-M,H-M-7)
            canvas.setStrokeColor(HexColor(RULE))
            canvas.line(M,M,W-M,M)
            canvas.setFont('Helvetica',8)
            canvas.drawRightString(W-M,M-11,f'Página {doc.page}')
            footer = para(who,8,MUTED)
            _,height = footer.wrap(WIDTH-62,30)
            footer.drawOn(canvas,M,M-height-3)
        doc.addPageTemplates(PageTemplate(id=str(i),frames=[frame],onPage=page))
        if i:
            from reportlab.platypus import NextPageTemplate
            story.extend([NextPageTemplate(str(i)),PageBreak()])
        finance, changes, commercial, *rest = sections
        story.extend([para(title,20,_brand.get(),True),Spacer(1,4),para(identity,10,MUTED),Spacer(1,13),
                      cards(finance,commercial),Spacer(1,5)])
        half = WIDTH/2-10
        left = section(finance,half)
        right = section(changes,half)+section(commercial,half)
        pair = Table([[left,'',right]],colWidths=[half,20,half],style=[
            ('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),
            ('RIGHTPADDING',(0,0),(-1,-1),0)])
        if pair.wrap(WIDTH,H)[1] <= 265:
            story.append(pair)
        else:
            for s in [finance,commercial,changes]:
                story.extend(section(s))
        for s in rest:
            if s.title in ('Previsão mensal','Recebimentos do período'):
                from reportlab.platypus import CondPageBreak
                story.append(CondPageBreak(min(frame._aH, 56+grid(s).wrap(WIDTH,H)[1])))
            for block in printable(s):
                story.extend(section(block))
    doc.build(story)
    return out.getvalue()
