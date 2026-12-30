"""Allowlisted fiscal reads and explicit catalog/stock reconciliation calls."""
import base64
import json
import re
import time
from datetime import timedelta
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db import DatabaseError
from django.utils import timezone
from apps.accounts.access import master
from apps.inventory.services import _require_owner
from apps.core.services import audit, require
from .models import BlingConnection, ImportRun, InvoiceImport
from .xml_discounts import enrich

BASE = 'https://api.bling.com.br/Api/v3'
AUTHORIZE = 'https://bling.com.br/Api/v3/oauth/authorize'
PAGE_SIZE = 5


class BlingError(ValidationError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def ensure_network_enabled():
    if not getattr(settings, "BLING_NETWORK_ENABLED", False):
        raise BlingError("Comunicação com o Bling bloqueada neste ambiente de laboratório.")


def cipher():
    try: return Fernet(settings.BLING_TOKEN_KEY.encode())
    except (ValueError, TypeError): raise BlingError('Configure a chave de proteção dos tokens no servidor.')


def connection_owner(actor):
    scope = getattr(actor, '_mvet_company_scope', None)
    if scope is None:
        return 1
    if scope.group or scope.company_ids not in ((1,), (2,)):
        raise PermissionDenied
    return scope.company_ids[0]


def require_connection_owner(actor, connection):
    if connection.company_id != connection_owner(actor):
        raise PermissionDenied('A conexão pertence a outra empresa.')


def app_credentials(company_id):
    if company_id == 1:
        return settings.BLING_CLIENT_ID, settings.BLING_CLIENT_SECRET
    if company_id == 2:
        client, secret = settings.BLING_AGRO_CLIENT_ID, settings.BLING_AGRO_CLIENT_SECRET
        if (client and client == settings.BLING_CLIENT_ID) or (secret and secret == settings.BLING_CLIENT_SECRET):
            raise BlingError('Configure credenciais exclusivas para o aplicativo Bling da Agro.')
        return client, secret
    raise BlingError('Empresa sem aplicativo Bling.')


def configured(company_id=1):
    ensure_network_enabled()
    if not all((*app_credentials(company_id), settings.BLING_REDIRECT_URI)):
        raise BlingError('Configure o aplicativo Bling no ambiente do servidor.')
    issuer = settings.BLING_ISSUER_CNPJ
    if company_id == 2:
        from apps.core.models import Company
        issuer = Company.objects.filter(pk=company_id, active=True).values_list('cnpj', flat=True).first() or ''
    if len(issuer) != 14 or not issuer.isascii() or not issuer.isdecimal():
        raise BlingError('Configure o CNPJ emitente com 14 dígitos.')
    redirect = urlsplit(settings.BLING_REDIRECT_URI)
    if redirect.scheme not in ('http', 'https') or not redirect.netloc or redirect.username or redirect.password or redirect.query or redirect.fragment or redirect.path != '/integracoes/bling/retorno/':
        raise BlingError('Configure o endereço de retorno completo do MVet, terminando em /integracoes/bling/retorno/.')
    cipher()
    return issuer


def request_json(path, *, token=None, form=None, method="GET", payload=None, company_id=1):
    ensure_network_enabled()
    if form is not None:
        if path != '/oauth/token' or payload is not None: raise BlingError('Operação remota não permitida.')
    elif method == 'GET' and payload is None:
        if not re.fullmatch(r'/(?:caixas(?:/[0-9]+)?|contas-contabeis(?:/[0-9]+)?|nfe(?:/[0-9]+)?|produtos(?:/[0-9]+)?|depositos(?:/[0-9]+)?|estoques/saldos/[0-9]+)(?:\?[^#]*)?', path):
            raise BlingError('Consulta remota não permitida.')
    elif method == 'PATCH' and re.fullmatch(r'/produtos/[0-9]+', path):
        if not isinstance(payload, dict) or set(payload) != {'preco'}: raise BlingError('Somente preço pode ser alterado.')
    elif method == 'POST' and path == '/estoques':
        if not isinstance(payload, dict) or set(payload) != {'produto', 'deposito', 'operacao', 'quantidade', 'observacoes'} or payload['operacao'] != 'B':
            raise BlingError('Somente balanço explícito de estoque é permitido.')
    else:
        raise BlingError('Operação remota não permitida.')
    headers = {'Accept': 'application/json', 'enable-jwt': '1'}
    data = None
    if form is not None:
        credentials = ':'.join(app_credentials(company_id))
        headers['Authorization'] = 'Basic ' + base64.b64encode(credentials.encode()).decode()
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
        data = urlencode(form).encode()
    elif token:
        headers['Authorization'] = 'Bearer ' + token
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        data = decimal_json(payload).encode()
    try:
        with build_opener(NoRedirect()).open(Request(BASE + path, data=data, headers=headers, method='POST' if form is not None else method), timeout=8) as response:
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000: raise BlingError('Resposta excede o limite de segurança.')
        result = json.loads(raw, parse_float=Decimal) if raw else {}
        if not isinstance(result, dict): raise ValueError
        return result
    except HTTPError as exc:
        if exc.code == 429:
            error = BlingError('Limite do Bling atingido. Aguarde e reexecute a página; nenhum lançamento será duplicado.', code='http_429')
            retry = (exc.headers or {}).get('Retry-After', '')
            if retry.isascii() and retry.isdigit() and len(retry) <= 7:
                error.retry_seconds = int(retry)
            raise error from None
        if exc.code in (400, 401, 403): raise BlingError('Acesso ao Bling recusado. O master deve conferir autorização e escopos.') from None
        raise BlingError(f'Consulta Bling falhou (HTTP {exc.code}). Reexecute a página.', code=f'http_{exc.code}') from None
    except (URLError, TimeoutError, OSError, ValueError):
        raise BlingError('Falha de comunicação ou resposta inválida do Bling. Reexecute a página.') from None


def store_tokens(obj, result):
    try:
        access, refresh = result['access_token'], result['refresh_token']
        seconds = int(result['expires_in'])
        if not isinstance(access, str) or not isinstance(refresh, str) or not access or not refresh or not 1 <= seconds <= 31536000:
            raise ValueError
    except (KeyError, ValueError, TypeError):
        raise BlingError('Resposta de autorização incompleta. Autorize novamente.')
    obj.tokens = cipher().encrypt(json.dumps({'access': access, 'refresh': refresh}).encode()).decode()
    obj.expires_at = timezone.now() + timedelta(seconds=seconds)
    obj.save(update_fields=['tokens', 'expires_at'])


@transaction.atomic
def authorize(*, actor, code):
    master(actor)
    company_id = connection_owner(actor)
    issuer = configured(company_id)
    obj, _ = BlingConnection.objects.get_or_create(company_id=company_id, defaults={'pk': company_id, 'issuer': issuer})
    obj = BlingConnection.objects.select_for_update().get(pk=obj.pk, company_id=company_id)
    if obj.issuer != issuer: raise BlingError('Não é permitido trocar o emitente desta base.')
    store_tokens(obj, request_json('/oauth/token', company_id=company_id, form={'grant_type': 'authorization_code', 'code': code}))
    audit(actor, obj, 'bling_authorize', after={'connected': True})


@transaction.atomic
def disconnect(*, actor):
    master(actor)
    obj = BlingConnection.objects.select_for_update().filter(company_id=connection_owner(actor)).first()
    if obj:
        obj.tokens = ''; obj.expires_at = None; obj.save(update_fields=['tokens', 'expires_at'])
        audit(actor, obj, 'bling_disconnect', after={'connected': False})


@transaction.atomic
def get(path, *, method="GET", payload=None, company_id=1):
    """Serialize requests/refresh across workers; never hold the inventory lock."""
    ensure_network_enabled()
    obj = BlingConnection.objects.select_for_update(nowait=True).get(company_id=company_id)
    if company_id == 2:
        if not obj.company.active or obj.company.cnpj != obj.issuer:
            raise BlingError('A conexão não corresponde ao CNPJ ativo da Agro.')
        if not all(app_credentials(company_id)):
            raise BlingError('Configure o aplicativo Bling da Agro antes de consultar.')
    if not obj.tokens: raise BlingError('Bling desconectado. Solicite autorização ao master.')
    try: tokens = json.loads(cipher().decrypt(obj.tokens.encode()))
    except (InvalidToken, ValueError): raise BlingError('Não foi possível abrir a credencial. Reautorize a conexão.') from None
    if not obj.expires_at or obj.expires_at <= timezone.now() + timedelta(seconds=60):
        store_tokens(obj, request_json('/oauth/token', company_id=company_id, form={'grant_type': 'refresh_token', 'refresh_token': tokens['refresh']}))
        tokens = json.loads(cipher().decrypt(obj.tokens.encode()))
    if obj.last_request_at:
        time.sleep(max(0, .4 - (timezone.now() - obj.last_request_at).total_seconds()))
    # Capture errors inside the transaction so a rotated refresh token is committed.
    failure = None
    try:
        options = {} if method == 'GET' else {'method': method, 'payload': payload}
        if company_id != 1:
            options['company_id'] = company_id
        result = request_json(path, token=tokens['access'], **options)
    except BlingError as exc: failure = exc; result = None
    obj.last_request_at = timezone.now(); obj.save(update_fields=['last_request_at'])
    return result, failure


def read(path, *, method="GET", payload=None, company_id=1):
    ensure_network_enabled()
    for attempt in range(2):
        try: result, failure = get(path, company_id=company_id, method=method, payload=payload)
        except BlingConnection.DoesNotExist: raise BlingError("Conecte o Bling antes de consultar.") from None
        except DatabaseError: raise BlingError('Outra consulta está usando a conexão. Tente novamente em instantes.') from None
        if not failure: return result
        # Only retry a read, never an ambiguous write or an OAuth authorization.
        if method == 'GET' and attempt == 0 and getattr(failure, 'code', None) in ('http_500', 'http_502', 'http_503', 'http_504'):
            time.sleep(.5)
            continue
        raise failure


def sync_page(*, actor, start, end, page=1, source_status=5, kind="SALE", number=None, series=None, time_budget=40, external_id=None, access_key=None, number_text=None):
    require(actor, 'core.fetch_bling')
    require(actor, 'core.operate_purchases' if kind == 'PURCHASE' else 'core.review_bling')
    if kind not in ('SALE', 'PURCHASE'): raise BlingError('Tipo de consulta inválido.')
    if external_id or access_key:
        if kind != 'PURCHASE' or number is not None or (external_id and access_key):
            raise BlingError('Informe um identificador por consulta de compra.')
        if external_id and not re.fullmatch(r'[0-9]{1,40}', str(external_id)):
            raise BlingError('ID Bling inválido.')
        if access_key:
            if not re.fullmatch(r'[0-9]{44}', access_key):
                raise BlingError('Chave de acesso inválida.')
            number, series = int(access_key[25:34]), int(access_key[22:25])
    requested_id = str(external_id) if external_id else None
    if number is not None and (not isinstance(number,int) or not 1<=number<=999999999):raise BlingError('Número de NF inválido.')
    if series is not None and (not isinstance(series,int) or not 0<=series<=999):raise BlingError('Série inválida.')
    if start > end or (end - start).days > 366 or page < 1 or page > 10000 or source_status not in ((2, 5, 7) if kind == "PURCHASE" else (2, 5, 6, 56)):
        raise BlingError('Período, situação ou página inválidos.')
    connection = BlingConnection.objects.filter(company_id=connection_owner(actor)).first()
    if not connection or not connection.tokens: raise BlingError('Conecte o Bling antes de consultar.')
    run = ImportRun.objects.create(connection=connection, actor=actor, start=start, end=end, page=page, source_status=source_status, kind=kind)
    if kind == "PURCHASE":
        from .purchase_services import stage, BUYER_ERROR
    else:
        from .services import stage
    deadline = time.monotonic() + min(max(time_budget, 40), 300)
    try:
        # 56 is a local combined selection, never an API status. Each status
        # retains its own page; stop only when both lists have ended.
        statuses = (5, 6) if source_status == 56 and number is None else (source_status,)
        rows = [{'id': requested_id}] if requested_id else []
        if requested_id:
            statuses = ()
        run.has_more = False
        for status in statuses:
            params={'pagina':page,'limite':PAGE_SIZE,'tipo':0 if kind=='PURCHASE' else 1}
            if number is not None:params['numero']=number
            else:params.update(situacao=status,dataEmissaoInicial=f'{start} 00:00:00',dataEmissaoFinal=f'{end} 23:59:59')
            if series is not None:params['serie']=series
            variants = [number]
            if kind == 'PURCHASE' and number is not None:
                if number_text and re.fullmatch(r'[0-9]{1,30}', number_text) and int(number_text) == number:
                    variants.insert(0, number_text)
                variants.extend([str(number).zfill(6), str(number).zfill(9)])
            for variant in dict.fromkeys(map(str, variants)):
                if number is not None:
                    params['numero'] = variant
                batch = read('/nfe?' + urlencode(params), company_id=connection.company_id).get('data')
                if batch:
                    break
                if not isinstance(batch, list):
                    raise BlingError('Página inválida recebida do Bling.')
            if not isinstance(batch, list) or len(batch) > PAGE_SIZE: raise BlingError('Página inválida recebida do Bling.')
            run.has_more = run.has_more or len(batch) == PAGE_SIZE
            rows.extend(batch)
        seen = set()
        for row in rows:
            if time.monotonic() >= deadline:
                raise BlingError('Consulta parcial por demora do Bling. Reexecute esta página; notas anteriores estão preservadas.')
            external_id = str(row.get('id', '')) if isinstance(row, dict) else ''
            if len(external_id) > 40 or not external_id.isascii() or not external_id.isdecimal(): raise BlingError('Identificador inválido na listagem.')
            if external_id in seen: continue
            seen.add(external_id)
            payload = {}
            try:
                payload = read('/nfe/' + external_id, company_id=connection.company_id).get('data')
                if not isinstance(payload, dict) or str(payload.get('id')) != external_id:
                    raise BlingError('Detalhe não corresponde à nota solicitada.')
                if requested_id and str(payload.get('tipo')) != '0':
                    raise BlingError('O ID informado não corresponde a uma nota de entrada.')
                if access_key and str(payload.get('chaveAcesso', '')).strip() != access_key:
                    continue
                if number is not None and str(payload.get('numero','')).lstrip('0')!=str(number):raise BlingError('Bling retornou número diferente do solicitado. Consulta interrompida.')
                if series is not None and str(payload.get('serie','')).lstrip('0')!=(str(series).lstrip('0')):raise BlingError('Bling retornou série diferente da solicitada.')
                invoice = stage(actor=actor, connection=connection, payload=enrich(payload))
                run.processed += 1
                if invoice.error:
                    if kind == 'PURCHASE':
                        raise ValidationError(invoice.error)
                    run.errors += 1
                if kind == 'PURCHASE':
                    from .models import PurchaseImportIssue
                    PurchaseImportIssue.objects.filter(connection=connection, external_id=external_id).delete()
            except BlingError:
                raise  # Stop on authentication/network/rate failure; safe page retry.
            except ValidationError as exc:
                run.errors += 1
                run.error_ids.append(external_id)
                if kind == 'PURCHASE':
                    from .models import PurchaseImportIssue
                    contact = payload.get('contato')
                    supplier = contact.get('nome') if isinstance(contact, dict) else None
                    issue = f"NF {str(payload.get('numero', '—'))[:30]} · {str(supplier or 'Fornecedor ausente')[:140]} · {' '.join(exc.messages)}"
                    if exc.messages == [BUYER_ERROR]:
                        issue = BUYER_ERROR
                    PurchaseImportIssue.objects.update_or_create(connection=connection, external_id=external_id,
                                                                defaults={'message': issue[:500]})
                    run.issue = issue[:500]
                else:
                    run.message = 'Uma nota não pôde ser vinculada. Confira as duplicidades e reexecute esta página.'
        if access_key and page == 1 and not run.processed and not run.errors and not run.has_more:
            run.issue = 'Chave de acesso não localizada entre as notas de entrada.'
    except BlingError as exc:
        run.errors += 1; run.message = '; '.join(exc.messages)[:500]
    run.finished_at = timezone.now(); run.save()
    if not run.errors:
        BlingConnection.objects.filter(pk=connection.pk).update(last_sync_at=run.finished_at)
    audit(actor, run, 'bling_sync_page', after={'processed': run.processed, 'errors': run.errors, 'page': page})
    return run


def refresh_invoice(*, actor, invoice_id):
    require(actor, 'core.review_bling'); require(actor, 'core.fetch_bling')
    obj = InvoiceImport.objects.select_related('connection').get(pk=invoice_id, connection__company_id=_require_owner(1, actor))
    payload = read('/nfe/' + obj.external_id).get('data')
    if not isinstance(payload, dict) or str(payload.get('id')) != obj.external_id:
        raise BlingError('Detalhe inválido.')
    from .services import stage
    return stage(actor=actor, connection=obj.connection, payload=enrich(payload))


def decimal_json(value):
    """Keep Decimal as JSON numbers without a binary float round trip."""
    if isinstance(value, Decimal):
        if not value.is_finite(): raise BlingError('Número inválido.')
        return format(value, 'f')
    if isinstance(value, dict):
        return '{' + ','.join(json.dumps(k) + ':' + decimal_json(v) for k, v in value.items()) + '}'
    return json.dumps(value, ensure_ascii=False)
