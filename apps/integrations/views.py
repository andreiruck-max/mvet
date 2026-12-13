import secrets
import time
from urllib.parse import urlencode
from django.conf import settings
from django.urls import reverse
from apps.core.navigation import detail_url, return_url
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_POST
from apps.accounts.access import master
from apps.core.services import require
from apps.sales.services import EDIT_FIELDS
from . import bling, services
from .forms import QueryForm, ReviewForm, AliasForm, DecisionForm, ReviewDefaultsForm, ReviewExtraCosts, ReviewMasterExtraCosts
from . import bulk
from .models import BlingConnection, InvoiceImport, ImportRun, ReviewDefaults


@login_required
@permission_required('core.review_bling', raise_exception=True)
def queue(request):
    company_id = bling.connection_owner(request.user)
    params = request.GET
    if company_id == 2 and 'status' not in params:
        params = params.copy()
        params['status'] = 'all'
    rows=bulk.filtered_rows('SALE',params,company_id=company_id)
    state=request.GET.get('status','PENDING')
    page=Paginator(rows,50).get_page(request.GET.get('page'))
    if company_id == 2:
        return render(request, 'integrations/company_queue.html', {
            'page': page, 'kind': 'venda', 'title': 'Notas de venda', 'query_form': QueryForm(),
            'query_url': 'bling_query', 'queue_url': 'bling_queue'})
    bulk_context=bulk.context(request.user,'SALE',rows,page)
    return render(request, 'integrations/queue.html', {
        'page':page, 'state':state, **bulk_context,
        'series_choices': sorted(set(InvoiceImport.objects.filter(connection__company_id=company_id).exclude(series='').values_list('series',flat=True)) | {'1','2'}, key=lambda s: (not s.isdecimal(), int(s) if s.isdecimal() else s)),
        'states': InvoiceImport._meta.get_field('status').choices, 'query_form': QueryForm(),
        'runs': ImportRun.objects.filter(connection__company_id=company_id, kind='SALE')[:10], 'connection': BlingConnection.objects.filter(company_id=company_id).first(),
    })


@login_required
@permission_required('core.review_bling', raise_exception=True)
def detail(request, pk):
    invoice = get_object_or_404(InvoiceImport.objects.select_related('sale', 'connection'), pk=pk, connection__company_id=bulk.review_company(request.user))
    form = ReviewForm(request.POST if request.method == 'POST' else None, invoice=invoice, actor=request.user)
    extra_class = ReviewMasterExtraCosts if request.user.is_superuser else ReviewExtraCosts
    extras = extra_class(request.POST if request.method == 'POST' else None, prefix='extras')
    if request.method == 'POST':
        require(request.user, 'core.approve_bling')
        require(request.user, 'core.operate_sales'); require(request.user, 'core.confirm_sales')
        valid = form.is_valid(); extras_valid = extras.is_valid()
        if valid and extras_valid:
            try:
                costs = [(f.cleaned_data['name'], f.cleaned_data['amount']) for f in extras if f.cleaned_data and f.cleaned_data.get('name') and not f.cleaned_data.get('DELETE')]
                services.approve(actor=request.user, invoice_id=pk, revision=form.cleaned_data['revision'],
                    data={k: form.cleaned_data[k] for k in EDIT_FIELDS}, extra_costs=costs, reviewed=True)
                messages.success(request, 'Venda confirmada no MVet. Nenhuma alteração foi enviada ao Bling.')
                return redirect(detail_url(request, 'bling_detail', pk))
            except ValidationError as exc: form.add_error(None, exc)
            except IntegrityError: form.add_error(None, 'NF/série ou chave já cadastrada. Confira a venda existente; não crie outra.')
    rows = [{'source': r, 'product': services.resolve(invoice.connection, r)} for r in invoice.source.get('items', [])]
    return render(request, 'integrations/detail.html', {'invoice': invoice, 'rows': rows, 'form': form,
        'queue_return_url': return_url(request, reverse('bling_queue')), 'extra_formset': extras, 'alias_form': AliasForm(invoice=invoice, initial={'revision': invoice.revision}, prefix='alias'),
        'decision_form': DecisionForm(initial={'revision': invoice.revision}, prefix='decision')})


@login_required
@require_POST
def query(request):
    require(request.user, 'core.review_bling'); require(request.user, 'core.fetch_bling')
    wants_json = request.headers.get('Accept') == 'application/json'
    form = QueryForm(request.POST)
    if form.is_valid():
        try:
            run = bling.sync_page(actor=request.user, **form.cleaned_data)
            if wants_json:
                # Invalid documents remain visible; transport/partial failures stop on this page.
                blocked = bool(run.message) or (run.has_more and run.page >= 10000)
                return JsonResponse({'page': run.page, 'processed': run.processed, 'errors': run.errors,
                    'has_more': run.has_more, 'blocked': blocked,
                    'next_page': run.page if blocked else (run.page + 1 if run.has_more else None),
                    'message': run.message or ('Limite de páginas atingido. Reduza o período.' if blocked else '')})
            messages.info(request, f'Página {run.page}: {run.processed} notas consultadas; {run.errors} erros. ' + (run.message or ('Consulte a próxima página.' if run.has_more else 'Fim desta consulta.')))
        except ValidationError as exc:
            if wants_json: return JsonResponse({'message': '; '.join(exc.messages)}, status=400)
            messages.error(request, '; '.join(exc.messages))
    else:
        if wants_json: return JsonResponse({'message': 'Informe um período e situação válidos.', 'errors': form.errors.get_json_data()}, status=400)
        messages.error(request, 'Informe período e página válidos.')
    return redirect('bling_queue')


@login_required
@require_POST
def alias(request, pk):
    require(request.user, 'core.review_bling'); require(request.user, 'core.map_bling_products')
    invoice = get_object_or_404(InvoiceImport, pk=pk, connection__company_id=bulk.review_company(request.user))
    form = AliasForm(request.POST, invoice=invoice, prefix='alias')
    if form.is_valid():
        try:
            services.map_product(actor=request.user, invoice_id=pk, **form.cleaned_data)
            messages.success(request, 'Código vinculado. Confira os produtos antes de confirmar a venda.')
        except ValidationError as exc: messages.error(request, '; '.join(exc.messages))
    else: messages.error(request, 'Selecione um item da nota e um produto válido.')
    return redirect(detail_url(request, 'bling_detail', pk))


@login_required
@require_POST
def decision(request, pk, action):
    require(request.user, 'core.review_bling'); get_object_or_404(InvoiceImport, pk=pk, connection__company_id=bulk.review_company(request.user))
    try:
        if action == 'refresh': bling.refresh_invoice(actor=request.user, invoice_id=pk)
        elif action in ('ignore', 'reopen'):
            form = DecisionForm(request.POST, prefix='decision')
            if not form.is_valid(): raise ValidationError('Informe motivo e revisão válidos.')
            services.set_ignored(actor=request.user, invoice_id=pk, ignored=action == 'ignore', **form.cleaned_data)
        else: raise ValidationError('Ação inválida.')
    except ValidationError as exc: messages.error(request, '; '.join(exc.messages))
    return redirect(detail_url(request, 'bling_detail', pk))


@login_required
@never_cache
def connection(request):
    master(request.user)
    problem = ''
    company_id = bling.connection_owner(request.user)
    try: bling.configured(company_id)
    except ValidationError as exc: problem = '; '.join(exc.messages)
    if company_id == 2:
        if request.method != 'GET':
            from django.http import HttpResponseNotAllowed
            return HttpResponseNotAllowed(['GET'])
        return render(request, 'integrations/connection.html', {
            'connection': BlingConnection.objects.filter(company_id=company_id).first(),
            'problem': problem, 'secondary': True})
    defaults = ReviewDefaults.objects.filter(pk=1).first() or ReviewDefaults(pk=1)
    defaults_form = ReviewDefaultsForm(request.POST if request.method == 'POST' else None, instance=defaults)
    if request.method == 'POST' and defaults_form.is_valid():
        services.save_review_defaults(actor=request.user, data=defaults_form.cleaned_data)
        messages.success(request, 'Sugestões de canal e estoque salvas.')
        return redirect('bling_connection')
    return render(request, 'integrations/connection.html', {'connection': BlingConnection.objects.filter(pk=1).first(), 'problem': problem, 'defaults_form': defaults_form})


@login_required
@require_POST
@never_cache
def connect(request):
    master(request.user)
    company_id = bling.connection_owner(request.user)
    try: bling.configured(company_id)
    except ValidationError as exc:
        messages.error(request, '; '.join(exc.messages)); return redirect('bling_connection')
    state = secrets.token_urlsafe(32)
    request.session['bling_oauth'] = {'state': state, 'created': time.time(), 'company_id': company_id}
    return HttpResponseRedirect(bling.AUTHORIZE + '?' + urlencode({'response_type': 'code', 'client_id': bling.app_credentials(company_id)[0], 'state': state}))


@login_required
@never_cache
@sensitive_variables('code')
def callback(request):
    master(request.user)
    pending = request.session.pop('bling_oauth', None)
    state = request.GET.get('state', '')
    if not pending or pending.get('company_id') != bling.connection_owner(request.user) or time.time() - pending['created'] > 600 or not secrets.compare_digest(pending['state'], state):
        messages.error(request, 'Autorização expirada ou inválida. Inicie novamente no MVet.')
    elif request.build_absolute_uri(request.path) != settings.BLING_REDIRECT_URI:
        messages.error(request, 'O endereço de retorno difere da configuração do servidor. Inicie a conexão no endereço configurado.')
    elif request.GET.get('error') or not request.GET.get('code'):
        messages.error(request, 'Autorização não concedida.')
    else:
        try: bling.authorize(actor=request.user, code=request.GET['code'])
        except ValidationError as exc: messages.error(request, '; '.join(exc.messages))
        else: messages.success(request, 'Conexão autorizada. Consulte notas para conferir o emitente e os dados.')
    response = redirect('bling_connection'); response['Referrer-Policy'] = 'no-referrer'
    return response


@login_required
@require_POST
def disconnect(request):
    bling.disconnect(actor=request.user)
    messages.success(request, 'Conexão local removida. Notas e vendas preservadas. Para revogar o aplicativo, use o Bling.')
    return redirect('bling_connection')


@login_required
@never_cache
def schedules(request):
    master(request.user)
    from .models import BlingSchedule
    from .scheduling import ScheduleForm, STATUSES, configure
    configs = []
    for kind in STATUSES:
        obj, _ = BlingSchedule.objects.get_or_create(company_id=bling.connection_owner(request.user), kind=kind)
        submitted = request.method == 'POST' and request.POST.get('kind') == kind
        form = ScheduleForm(request.POST if submitted else None, instance=obj, auto_id=kind.lower()+'_%s')
        if submitted and form.is_valid():
            try:
                configure(actor=request.user, kind=kind, data=form.cleaned_data)
                messages.success(request, 'Periodicidade salva. A consulta é executada pelo serviço em segundo plano.')
                return redirect('bling_schedules')
            except ValidationError as exc:
                form.add_error(None, exc)
        configs.append((obj, form))
    if request.method == 'POST' and request.POST.get('kind') not in STATUSES:
        messages.error(request, 'Tipo de consulta inválido.')
    return render(request, 'integrations/schedules.html', {'configs': configs})
