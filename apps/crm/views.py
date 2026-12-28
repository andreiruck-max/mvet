import csv
from .scope import current_company, company_view
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import Count, Q
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from apps.core.navigation import detail_url
from django.views.decorators.http import require_http_methods
from apps.accounts.access import master
from . import forms, services, selectors, importing, intake
from .models import Contact, Interaction, RecurrenceRule, InactivationRequest, ImportBatch, FirstContactRelease

def detail_object(request,pk):return get_object_or_404(selectors.contacts(request.user),pk=pk)
def error(form,exc):form.add_error(None,'; '.join(exc.messages) if isinstance(exc,ValidationError) else 'Cadastro duplicado. Confira telefone/e-mail.')

@login_required
@company_view
@require_http_methods(['GET'])
def queue(request,all_contacts=False):
    services.access(request.user)
    session_key = 'crm_contacts_query' if all_contacts else 'crm_queue_query'
    if current_company() == 2:
        session_key += '_agro'
    if 'clear' in request.GET:
        request.session.pop(session_key, None)
        return redirect(request.path + '?filters=1')
    if not request.GET and request.session.get(session_key):
        return redirect(request.path + '?' + request.session[session_key])
    if not all_contacts:intake.release_today(actor=request.user)
    form=forms.FilterForm(request.GET,actor=request.user);rows=selectors.filtered(request.user,form.cleaned_data) if form.is_valid() else selectors.contacts(request.user).none()
    if form.is_valid():
        query = request.GET.copy()
        for key in list(query):
            if key not in form.fields and key not in ('page', 'filters'):
                del query[key]
        request.session[session_key] = query.urlencode()
        request.session['crm_last_list_agro' if current_company() == 2 else 'crm_last_list'] = request.path
    today=timezone.localdate()
    if not all_contacts:
        rows=rows.filter(awaiting_first_release=False,state__in=['ACTIVE','WAITING','PAUSED']).exclude(state='PAUSED',next_date__gt=today).order_by('next_date','name','pk')
    page=Paginator(rows,50).get_page(request.GET.get('page'));selectors.decorate(page.object_list)
    return render(request,'crm/queue.html',{'form':form,'page':page,'all_contacts':all_contacts,'today':today,'intake_config':intake.settings(),'queued_count':selectors.contacts(request.user).filter(awaiting_first_release=True,state__in=['ACTIVE','PAUSED']).count()},status=200 if form.is_valid() else 400)

@login_required
@company_view
@require_http_methods(['GET'])
def detail(request,pk):
    obj=detail_object(request,pk);selectors.decorate([obj])
    return render(request,'crm/detail.html',{'contact':obj,'page':Paginator(obj.interactions.select_related('actor'),30).get_page(request.GET.get('page')),'events':Paginator(obj.events.select_related('actor'),30).get_page(request.GET.get('events_page')),'latest':obj.interactions.first()})

@login_required
@company_view
@require_http_methods(['GET','POST'])
def edit(request,pk=None):
    services.access(request.user);obj=detail_object(request,pk) if pk else None
    form=forms.ContactForm(request.POST if request.method=='POST' else None,actor=request.user,instance=obj,initial={'revision':obj.revision if obj else 0,'owner':request.user.pk})
    if request.method=='POST' and form.is_valid():
        try:obj=services.save_contact(actor=request.user,pk=pk,revision=form.cleaned_data['revision'],data=form.cleaned_data)
        except (ValidationError,IntegrityError) as exc:error(form,exc)
        else:messages.success(request,'Contato salvo e próxima ação preservada.');return redirect(detail_url(request,'crm_detail',obj.pk))
    return render(request,'crm/form.html',{'form':form,'title':'Editar contato' if pk else 'Novo contato','contact':obj})

@login_required
@company_view
@require_http_methods(['GET','POST'])
def interaction(request,pk):
    obj=detail_object(request,pk)
    services.ensure_rules(current_company())
    form=forms.InteractionForm(request.POST if request.method=='POST' else None,initial={'revision':obj.revision,'occurred_at':timezone.localtime().replace(second=0,microsecond=0),'channel':'WHATSAPP','kind':'CONVERSATION','read_state':'UNKNOWN'})
    if request.method=='POST' and form.is_valid():
        try:services.record(actor=request.user,pk=pk,revision=form.cleaned_data['revision'],key=form.cleaned_data['key'],data=form.cleaned_data)
        except (ValidationError,IntegrityError) as exc:error(form,exc)
        else:messages.success(request,'Contato registrado. A próxima ação foi atualizada.');return redirect(detail_url(request,'crm_detail',pk))
    return render(request,'crm/interaction.html',{'form':form,'contact':obj,'latest':obj.interactions.first(),'rules':{r.result:{'days':r.days,'manual':r.allow_manual or request.user.is_superuser} for r in RecurrenceRule.objects.filter(owning_company_id=obj.owning_company_id)},'today':str(timezone.localdate())})

@login_required
@company_view
@require_http_methods(['GET','POST'])
def state(request,pk,action):
    obj=detail_object(request,pk)
    titles={'pause':'Pausar até uma data','reschedule':'Reagendar contato','request':'Solicitar inativação','dnc':'Não contatar','reactivate':'Reativar contato'}
    if action not in titles:
        from django.http import Http404
        raise Http404
    if action=='reactivate':master(request.user)
    form=forms.StateForm(request.POST if request.method=='POST' else None,action=action,initial={'revision':obj.revision,'owner':obj.owner_id})
    if request.method=='POST' and form.is_valid():
        try:services.change_state(actor=request.user,pk=pk,action=action,**form.cleaned_data)
        except ValidationError as exc:error(form,exc)
        else:messages.success(request,'Próxima ação / status atualizado.');return redirect(detail_url(request,'crm_detail',pk))
    return render(request,'crm/form.html',{'form':form,'title':titles[action],'contact':obj,'help':'Não contatar bloqueia a rotina imediatamente. Reativar exige nova autorização documentada pelo Master.' if action in ('dnc','reactivate') else ''})

@login_required
@company_view
@require_http_methods(['GET','POST'])
def rules(request):
    company_id = request.company_scope.company_ids[0] if hasattr(request, 'company_scope') else 1
    query = services.settings_rules(request.user, company_id)
    formset=forms.Rules(request.POST if request.method=='POST' else None,queryset=query)
    if request.method=='POST' and formset.is_valid():
        try:services.save_rules(actor=request.user,company_id=company_id,rows=[{'id':f.instance.pk,'days':f.cleaned_data['days'],'allow_manual':f.cleaned_data['allow_manual']} for f in formset])
        except ValidationError as exc:messages.error(request,'; '.join(exc.messages))
        else:messages.success(request,'Regras salvas. Valem para os próximos registros; datas existentes não foram alteradas.');return redirect('crm_rules')
    return render(request,'crm/rules.html',{'formset':formset,'crm_company':company_id})

@login_required
@company_view
@require_http_methods(['GET','POST'])
def approvals(request,pk=None):
    master(request.user)
    req=get_object_or_404(InactivationRequest.objects.filter(owning_company_id=current_company()).select_related('contact','actor'),pk=pk) if pk else None
    form=forms.DecisionForm(request.POST if request.method=='POST' else None)
    if request.method=='POST' and req and form.is_valid():
        try:services.decide(actor=request.user,request_id=pk,approve=form.cleaned_data['decision']=='approve',date=form.cleaned_data['date'],note=form.cleaned_data['note'])
        except ValidationError as exc:error(form,exc)
        else:messages.success(request,'Decisão registrada.');return redirect('crm_approvals')
    from django.db.models import Prefetch
    rows=InactivationRequest.objects.filter(owning_company_id=current_company()).filter(decision='PENDING').select_related('contact__owner','actor').annotate(attempts=Count('contact__interactions',filter=Q(contact__interactions__kind='ATTEMPT'))).order_by('created_at','pk').prefetch_related(Prefetch('contact__interactions',queryset=Interaction.objects.order_by('-occurred_at','-pk')[:3],to_attr='recent_interactions'))
    return render(request,'crm/approvals.html',{'page':Paginator(rows,30).get_page(request.GET.get('page')),'approval':req,'form':form})

@login_required
@company_view
@require_http_methods(['GET'])
def report(request):
    master(request.user);form=forms.ActivityReportForm(request.GET,actor=request.user)
    d=form.cleaned_data if form.is_valid() else {};rows=selectors.filtered(request.user,{k:v for k,v in d.items() if k not in ('start','end','result')}) if form.is_valid() else Contact.objects.none()
    today=timezone.localdate();start=d.get('start') or today.replace(day=1);end=d.get('end') or today
    activities=Interaction.objects.filter(contact__in=rows)
    if d.get('performed_by'): activities=activities.filter(actor=d['performed_by'])
    if d.get('result'): activities=activities.filter(result=d['result'])
    period_activities=activities.filter(occurred_at__date__range=(start,end))
    if form.is_valid():
        display=form.data.copy();display.update(start=start.isoformat(),end=end.isoformat());form.data=display
    page=Paginator(period_activities.select_related('actor','contact').order_by('-occurred_at','-pk'),30).get_page(request.GET.get('page'))
    metrics={'today':activities.filter(occurred_at__date=today).count(),'period':period_activities.count(),'overdue':rows.filter(awaiting_first_release=False,state__in=['ACTIVE','WAITING','PAUSED'],next_date__lt=today).count(),'due':rows.filter(awaiting_first_release=False,state__in=['ACTIVE','WAITING','PAUSED'],next_date=today).count(),'waiting':rows.filter(state='WAITING').count(),'new':rows.filter(created_at__date__range=(start,end)).count(),'requests':rows.filter(state='APPROVAL').count(),'queued':rows.filter(awaiting_first_release=True,state__in=['ACTIVE','PAUSED']).count()}
    missing=rows.filter(awaiting_first_release=False,state__in=['ACTIVE','WAITING','PAUSED'],next_date__isnull=True)
    return render(request,'crm/report.html',{'form':form,'metrics':metrics,'start':start,'end':end,'owners':rows.values('owner__username').annotate(count=Count('pk')).order_by('-count'),'missing':missing,'inactive_owners':rows.exclude(owner__in=services.owners()).exclude(state__in=['INACTIVE','DNC']),'activity_owners':period_activities.order_by().values('actor__username').annotate(count=Count('pk')).order_by('-count','actor__username'),'page':page},status=200 if form.is_valid() else 400)

@login_required
@company_view
@require_http_methods(['GET','POST'])
def import_contacts(request,batch_id=None):
    master(request.user);batch=get_object_or_404(ImportBatch,owning_company_id=current_company(),pk=batch_id) if batch_id else None
    form=forms.ImportForm(request.POST if request.method=='POST' else None,request.FILES or None)
    if request.method=='POST':
        try:
            if batch:
                if request.POST.get('confirm')!='yes':raise ValidationError('Confirme explicitamente a importação das linhas válidas.')
                batch=importing.commit(actor=request.user,batch_id=batch.pk)
                messages.success(request,'Importação concluída. Confira o resultado por linha.');return redirect('crm_import_preview',batch_id=batch.pk)
            elif form.is_valid():
                batch=importing.preview(actor=request.user,upload=form.cleaned_data['file'],owner=form.cleaned_data['owner'],first_date=form.cleaned_data['first_date'])
                return redirect('crm_import_preview',batch_id=batch.pk)
        except (ValidationError,IntegrityError,ValueError,csv.Error) as exc:
            messages.error(request,'; '.join(exc.messages) if isinstance(exc,ValidationError) else 'Arquivo inválido. Confira o formato e os valores.')
    return render(request,'crm/import.html',{'form':form,'batch':batch,'valid_count':sum(not r['error'] for r in batch.rows) if batch else 0})


@login_required
@company_view
@require_http_methods(['GET','POST'])
def intake_settings(request):
    master(request.user)
    company_id = request.company_scope.company_ids[0] if hasattr(request, 'company_scope') else 1
    config=intake.settings(company_id)
    form=forms.IntakeForm(request.POST if request.method=='POST' else None,initial={k:getattr(config,k) for k in ('revision','daily_limit','starts_on','paused')})
    if request.method=='POST' and form.is_valid():
        try:intake.configure(actor=request.user,company_id=company_id,**form.cleaned_data)
        except ValidationError as exc:error(form,exc)
        else:
            messages.success(request,'Distribuição salva. A regra vale para novas liberações; retornos e contatos já liberados foram preservados.')
            return redirect('crm_intake')
    today=timezone.localdate()
    queue=Contact.objects.filter(owning_company_id=company_id,awaiting_first_release=True,state__in=['ACTIVE','PAUSED'])
    return render(request,'crm/intake.html',{'form':form,'config':config,'crm_company':company_id,'waiting':queue.count(),
        'eligible':queue.filter(next_date__lte=today,owner__in=services.owners(company_id)).count(),
        'released':FirstContactRelease.objects.filter(owning_company_id=company_id,day=today).count(),
        'owners':queue.values('owner__username').annotate(count=Count('pk')).order_by('-count','owner__username')})
