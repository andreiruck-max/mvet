from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.http import HttpResponse
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .models import Transition, TransitionIncident
from .services import audit


def status(state):
    if not state:
        return 'Não configurado'
    if state.closed_at:
        return 'Encerrado'
    if state.failed:
        return 'Falha'
    if not state.heartbeat or state.heartbeat < timezone.now() - timedelta(minutes=2):
        return 'Sem sinal recente'
    return 'Em execução'


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def panel(request):
    if (not request.user.is_superuser or not getattr(settings, 'COMPANY_CONTEXT_ENABLED', False)
            or request.session.get('company_selection', '1') != '1'):
        raise PermissionDenied
    if request.method == 'POST':
        state = Transition.objects.select_for_update().filter(pk=1).first()
        action = request.POST.get('action')
        if (not state or state.closed_at or state.command or str(state.revision) != request.POST.get('revision')
                or action not in ('retry', 'refresh', 'finish')
                or request.POST.get('confirm') != action or (action == 'retry') != state.failed):
            return HttpResponse('Operação inválida ou painel desatualizado.', status=409)
        if action == 'finish' and (state.pending != 0 or not state.integrity or not state.last_success
                                   or status(state) != 'Em execução' or state.lag_seconds != 0
                                   or request.POST.get('phrase') != 'ENCERRAR MERCADOVET'):
            return HttpResponse('Confirme o encerramento após concluir a conferência.', status=409)
        state.command = action
        state.revision += 1
        state.save(update_fields=['command', 'revision'])
        audit(request.user, state, 'sync_request', after={'action': action, 'revision': state.revision})
        return redirect('transition')
    state = Transition.objects.filter(pk=1).first()
    return render(request, 'core/transition.html', {
        'state': state, 'status': status(state), 'destination': connection.settings_dict['NAME'],
        'incidents': TransitionIncident.objects.order_by('-pk')[:50]})


@transaction.atomic
def process_request(consume, *, final_gate=None):
    """Consume one request under the destination transaction. Never acknowledge the source here."""
    state = Transition.objects.select_for_update().get(pk=1)
    if state.closed_at or not state.command:
        return False
    if state.command not in ('refresh', 'retry', 'finish'):
        raise ValueError('Unknown request')
    finishing = state.command == 'finish'
    if finishing and (not final_gate or not final_gate(state.checkpoint)):
        raise ValueError('Missing final cutover authorization or backups')
    try:
        with transaction.atomic():
            result = consume(state.checkpoint)
    except TransitionFailure as exc:
        if exc.reason not in dict(TransitionIncident._meta.get_field('reason').choices):
            raise
        TransitionIncident.objects.create(reason=exc.reason, position=exc.position)
        state.rejected += exc.count
        state.failed = True
        state.pending = state.lag_seconds = None
        state.integrity = None
        state.command = ''
        state.revision += 1
        state.save()
        return False
    if finishing and (result['pending'] != 0 or result['lag_seconds'] != 0 or result['integrity'] is not True
                      or result['checkpoint'] != state.checkpoint or any(result[k] for k in ('inserted','updated','deleted'))):
        raise ValueError('Final checkpoint changed')
    state.inserted += result['inserted']
    state.updated += result['updated']
    state.deleted += result['deleted']
    state.lag_seconds = result['lag_seconds']
    state.pending = result['pending']
    state.integrity = result['integrity']
    state.checkpoint = result['checkpoint']
    state.last_success = state.heartbeat = timezone.now()
    state.command = ''
    state.failed = False
    state.revision += 1
    if finishing:
        state.closed_at = state.last_success
    state.save()
    return True


class TransitionFailure(Exception):
    def __init__(self, reason, position, count=0):
        self.reason, self.position, self.count = reason, position, count
        super().__init__(reason)
