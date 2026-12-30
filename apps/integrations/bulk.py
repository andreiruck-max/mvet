"""Signed, revision-bound bulk review. Never confirms sales or purchases."""
from django import forms
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Case, When, DecimalField, F
from django.db.models.functions import Cast
from apps.core.services import require, audit
from apps.inventory.services import domain_lock
from apps.inventory.models import StockLocation
from apps.sales.models import SalesChannel
from apps.expenses.models import ChartOfAccount
from .models import InvoiceImport, PurchaseInvoiceImport

SALT='bling-bulk-review-v1'
LIMIT=5000


def review_company(actor):
    scope = getattr(actor, '_mvet_company_scope', None)
    return scope.require_operation() if scope is not None else 1


def bulk_owner(actor):
    # Legacy detail views still use review_company and remain primary-only.
    from .bling import connection_owner
    company_id = connection_owner(actor)
    if company_id == 2:
        from apps.sales.tax_access import require_agro_configuration
        require_agro_configuration(actor)
    return company_id


def require_bulk(actor, kind):
    if kind not in ('SALE', 'PURCHASE'):
        raise ValidationError('Tipo de fila inválido.')
    require(actor, 'core.review_bling' if kind == 'SALE' else 'core.operate_purchases')
    if kind == 'SALE':
        require(actor, 'core.approve_bling')
    return bulk_owner(actor)


def filtered_rows(kind, params, *, company_id=1):
    if kind=='SALE':
        rows=InvoiceImport.objects.select_related('sale')
        state=params.get('status','PENDING')
        if state in dict(InvoiceImport._meta.get_field('status').choices):rows=rows.filter(status=state)
        if params.get('divergence')=='1':rows=rows.filter(discrepancy=True)
        if params.get('series'):rows=rows.filter(series=params['series'][:10])
        numeric = lambda field: Case(When(**{field+'__regex': r'^[0-9]+$'}, then=Cast(field, DecimalField(max_digits=30, decimal_places=0))))
        rows=rows.annotate(series_order=numeric('series'),number_order=numeric('number')).order_by(
            F('series_order').asc(nulls_last=True),'series',F('number_order').asc(nulls_last=True),'pk')
    else:
        rows=PurchaseInvoiceImport.objects.select_related('purchase')
        state=params.get('status','pending')
        if state=='pending':rows=rows.filter(purchase__isnull=True,rejected=False)
        elif state=='rejected':rows=rows.filter(rejected=True)
        elif state=='imported':rows=rows.filter(purchase__isnull=False)
    if params.get('q'):
        term = params['q'].strip()[:44]
        if kind == 'PURCHASE' and term.isascii() and term.isdecimal():
            from django.db.models import Q
            rows = rows.filter(Q(number__icontains=term.lstrip('0') or '0') | Q(external_id=term) | Q(access_key=term))
        else:
            rows = rows.filter(number__icontains=term[:30])
    return rows.filter(connection__company_id=company_id)


def editable(rows,kind):return rows.filter(**{('sale__isnull' if kind=='SALE' else 'purchase__isnull'):True})


def token(actor,kind,pairs):return signing.dumps({'actor':actor.pk,'company':bulk_owner(actor),'kind':kind,'rows':pairs},salt=SALT,compress=True)


def decode(actor,kind,value):
    try:data=signing.loads(value,salt=SALT,max_age=3600)
    except signing.BadSignature:raise ValidationError('Seleção expirada ou inválida. Atualize a lista.')
    if data.get('company') != bulk_owner(actor):
        raise PermissionDenied
    if data.get('actor')!=actor.pk or data.get('kind')!=kind or not 1<=len(data.get('rows',[]))<=LIMIT:
        raise ValidationError('Seleção inválida ou acima de 5.000 notas; reduza o filtro.')
    if len(dict(data['rows'])) != len(data['rows']):
        raise ValidationError('Seleção duplicada.')
    return data['rows']


def context(actor,kind,rows,page):
    company_id = require_bulk(actor, kind)
    pending=editable(rows.filter(connection__company_id=company_id),kind)
    pairs=list(pending.values_list('pk','revision')[:LIMIT+1])
    for obj in page:
        obj.selection_token=token(actor,kind,[(obj.pk,obj.revision)]) if not getattr(obj,'sale_id' if kind=='SALE' else 'purchase_id') else ''
    return dict(bulk_count=len(pairs),bulk_all=token(actor,kind,pairs) if 0<len(pairs)<=LIMIT else '',bulk_kind=kind)


class BulkForm(forms.Form):
    action=forms.ChoiceField(label='Ação',choices=[('ignore','Ignorar / rejeitar'),('reopen','Reabrir'),('edit','Modificar preenchimento')])
    reason=forms.CharField(label='Motivo',max_length=500,initial='Organização das notas a conferir')
    location=forms.ModelChoiceField(label='Estoque',required=False,queryset=StockLocation.objects.filter(active=True))
    channel=forms.ModelChoiceField(label='Canal',required=False,queryset=SalesChannel.objects.filter(company_id=1,active=True))
    acquisition_kind=forms.ChoiceField(label='Tipo de entrada',required=False,choices=[('','Manter'),('NORMAL','Compra com financeiro'),('BONUS','Bonificação sem financeiro')])
    item_mode=forms.ChoiceField(label='Destino de todos os itens',required=False,choices=[('','Manter'),('STOCK','Movimentar estoque'),('NONSTOCK','Somente financeiro — sem estoque')])
    category=forms.ModelChoiceField(label='Categoria sem estoque',required=False,queryset=ChartOfAccount.objects.filter(company_id=1,active=True,postable=True).exclude(nature__in=['REVENUE','DEPRECIATION','GROUP']))

    def __init__(self, *args, kind, company_id=1, can_classify=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.kind = kind
        self.company_id = company_id
        self.fields['channel'].queryset = SalesChannel.objects.filter(company_id=company_id, active=True)
        if company_id == 2:
            self.fields['category'].queryset = ChartOfAccount.objects.filter(
                company_id=2, active=True, postable=True, nature__in=['OPERATING', 'FINANCIAL', 'UNCLASSIFIED'])
            if not can_classify:
                self.fields['category'].queryset = ChartOfAccount.objects.none()
                self.fields['item_mode'].choices = [('', 'Manter'), ('STOCK', 'Movimentar estoque')]
        for field in (('acquisition_kind','item_mode','category') if kind=='SALE' else ('channel',)):self.fields.pop(field)

    def clean(self):
        data=super().clean()
        if data.get('action')=='edit':
            if not any(data.get(k) for k in self.fields if k not in ('action','reason')):raise forms.ValidationError('Escolha pelo menos um campo para modificar.')
            if data.get('category') and data.get('item_mode')!='NONSTOCK':raise forms.ValidationError('Para aplicar categoria, escolha Somente financeiro.')
            if self.company_id == 2 and data.get('item_mode') == 'NONSTOCK' and not data.get('category'):
                raise forms.ValidationError('Selecione uma categoria de uso e consumo da Agro.')
            if data.get('acquisition_kind')=='BONUS' and data.get('item_mode')=='NONSTOCK':raise forms.ValidationError('Bonificação é destinada ao estoque.')
        return data

    def changes(self):
        return {k:(v.pk if hasattr(v,'pk') else v) for k,v in self.cleaned_data.items() if k not in ('action','reason') and v}


def checked_rows(kind, pairs, company_id, *, lock=False, editing=False):
    model = InvoiceImport if kind == 'SALE' else PurchaseInvoiceImport
    expected = dict(pairs)
    query = model.objects.filter(pk__in=expected, connection__company_id=company_id).defer('approved_source')
    if kind == 'SALE' or company_id == 1 or not editing:
        query = query.defer('source')
    if company_id == 2:
        query = query.filter(connection__company__active=True, connection__issuer=F('connection__company__cnpj'))
    if lock:
        query = query.select_for_update(of=('self',))
    rows = list(query.order_by('pk'))
    if len(rows) != len(expected) or any(
            obj.revision != expected[obj.pk] or (obj.sale_id if kind == 'SALE' else obj.purchase_id)
            for obj in rows):
        raise ValidationError('Uma nota mudou ou já foi importada. Nenhuma alteração aplicada. Atualize a seleção.')
    return rows


def overrides_for(obj, kind, company_id, changes):
    overrides = {**obj.review_overrides, **changes}
    if company_id != 2:
        return overrides
    if kind == 'SALE':
        prepared = overrides.get('agro_sale')
        if prepared:
            # Preserve financial inputs but require a fresh individual preparation.
            pending = {**prepared.get('review_required', {}), **changes}
            overrides['agro_sale'] = {**prepared, 'review_required': pending}
    else:
        from .purchase_services import bonus_lines
        if obj.buyer_check == 'MISMATCH':
            raise ValidationError('Retire do lote de edição a nota de outra compradora.')
        bonus = bonus_lines(obj.source)
        if ('acquisition_kind' in changes and (changes['acquisition_kind'] == 'BONUS') != bonus
                or bonus and changes.get('item_mode') == 'NONSTOCK'):
            raise ValidationError('Confira o CFOP. Separe as bonificações e mantenha seus itens em estoque.')
        if changes.get('item_mode') == 'STOCK' or changes.get('acquisition_kind') == 'BONUS':
            overrides.pop('category', None)
            overrides['item_mode'] = 'STOCK'
    return overrides


@transaction.atomic
def apply(*, actor, kind, selection, action, reason, changes):
    company_id = require_bulk(actor, kind)
    domain_lock()
    checked = BulkForm(dict(changes, action=action, reason=reason), kind=kind, company_id=company_id)
    if set(changes) - set(checked.fields) or {'action', 'reason'} & set(changes):
        raise ValidationError('Campo não permitido na edição em massa.')
    if not checked.is_valid():
        raise ValidationError('Campos da edição inválidos. Reabra a prévia.')
    changes = checked.changes() if action == 'edit' else {}
    if changes.get('item_mode') == 'NONSTOCK' or changes.get('category'):
        require(actor, 'core.operate_expenses')
    pairs = decode(actor, kind, selection)
    rows = checked_rows(kind, pairs, company_id, lock=True, editing=action == 'edit')
    for obj in rows:
        before = {'overrides': obj.review_overrides, 'state': obj.status if kind == 'SALE' else obj.rejected}
        if action == 'edit':
            obj.review_overrides = overrides_for(obj, kind, company_id, changes)
            field = 'review_overrides'
        elif kind == 'SALE':
            obj.status = 'IGNORED' if action == 'ignore' else ('ERROR' if obj.error else 'PENDING')
            field = 'status'
        else:
            obj.rejected = action == 'ignore'
            field = 'rejected'
        obj.revision += 1
        # A local decision is not a new successful consultation of the source.
        obj.save(update_fields=[field, 'revision'])
        audit(actor, obj, 'bling_bulk_' + action, before, {
            'reason': checked.cleaned_data['reason'], 'overrides': obj.review_overrides,
            'state': obj.status if kind == 'SALE' else obj.rejected, 'company': company_id})
    return len(rows)
