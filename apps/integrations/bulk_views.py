from hashlib import sha256

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.http import HttpResponseBadRequest
from django.shortcuts import render, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import bulk

PREVIEW = 'bling-review-decision-v1'


def selection_from(post, actor, kind):
    if post.get('selection'):
        return post['selection']
    if post.get('scope') == 'all':
        return post.get('all_selection', '')
    pairs = []
    for value in post.getlist('selected'):
        pair, *extra = bulk.decode(actor, kind, value)
        if extra or len(pairs) >= bulk.LIMIT:
            raise ValidationError('Seleção inválida. Confira as notas marcadas.')
        pairs.append(pair)
    return bulk.token(actor, kind, pairs)


@login_required
@never_cache
@require_POST
def review(request, kind):
    if kind not in ('SALE', 'PURCHASE'):
        return HttpResponseBadRequest('Tipo inválido.')
    company_id = bulk.require_bulk(request.user, kind)
    back = 'bling_queue' if kind == 'SALE' else 'bling_purchase_queue'
    post = request.POST
    try:
        selection = selection_from(post, request.user, kind)
        pairs = bulk.decode(request.user, kind, selection)
        rows = bulk.checked_rows(kind, pairs, company_id, editing=post.get('action') == 'edit' and not post.get('apply'))
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
        return redirect(back)
    form = bulk.BulkForm(post if post.get('preview') or post.get('apply') else None,
        kind=kind, company_id=company_id, can_classify=request.user.has_perm('core.operate_expenses'))
    confirmation = ''
    if form.is_bound and form.is_valid():
        decision = dict(action=form.cleaned_data['action'], reason=form.cleaned_data['reason'],
                        changes=form.changes() if form.cleaned_data['action'] == 'edit' else {})
        # The selection already binds user, owner, queue, documents and revisions.
        preview = dict(selection=sha256(selection.encode()).hexdigest(), **decision)
        try:
            if post.get('apply'):
                signed = signing.loads(post.get('confirmation', ''), salt=PREVIEW, max_age=3600)
                if signed != preview:
                    raise ValidationError('A decisão mudou. Revise o lote novamente.')
                count = bulk.apply(actor=request.user, kind=kind, selection=selection, **decision)
                messages.success(request, f'{count} notas atualizadas. Estoque e financeiro não foram movimentados.')
                return redirect(back)
            if decision['action'] == 'edit':
                for obj in rows:
                    bulk.overrides_for(obj, kind, company_id, decision['changes'])
            confirmation = signing.dumps(preview, salt=PREVIEW)
        except signing.BadSignature:
            form.add_error(None, 'Prévia inválida ou expirada. Revise o lote novamente.')
        except ValidationError as exc:
            form.add_error(None, exc)
    changes = [(form.fields[k].label, str(form.cleaned_data[k])) for k in decision['changes']] if confirmation else []
    return render(request, 'integrations/bulk.html', dict(form=form, kind=kind, selection=selection,
        count=len(rows), rows=rows[:100], preview=bool(confirmation), confirmation=confirmation,
        changes=changes, back=back, owner=company_id))
