"""Cash ledger services; obligations are not bank movements or DRE entries."""
from decimal import Decimal
from uuid import UUID, uuid5
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from apps.core.models import Company
from apps.core.services import require, audit
from apps.inventory.services import domain_lock, number, _fingerprint
from .models import FinancialAccount as Account, FinancialTitle as Title, FinancialOperation as Operation, FinancialEntry as Entry

CENT = Decimal('0.01')
ZERO = Decimal('0')


def validate_date(date, *, future=False, company_id=1):
    if date < Company.objects.get(pk=company_id).cutover_date or (not future and date > timezone.localdate()):
        raise ValidationError('Data deve respeitar o corte; valores realizados não podem ter data futura.')


def account_for(pk, date, *, active=True, company_id=1):
    account = Account.objects.select_for_update().get(company_id=company_id,pk=pk)
    if active and not account.active:
        raise ValidationError('Conta inativa.')
    if date < account.opening_date:
        raise ValidationError('Data anterior ao saldo inicial da conta.')
    return account


def repeat(model, key, payload):
    try:
        key = UUID(str(key))
    except (ValueError, TypeError):
        raise ValidationError('Identificador de envio inválido.')
    fingerprint = _fingerprint(payload)
    existing = model.objects.filter(key=key).first()
    if existing and existing.fingerprint != fingerprint:
        raise ValidationError('Envio já utilizado com dados diferentes.')
    return key, fingerprint, existing


@transaction.atomic
def save_account(*, actor, data, pk=None, company_id=1):
    from django.core.exceptions import PermissionDenied
    scope = getattr(actor, '_mvet_company_scope', None)
    if company_id not in (1, 2) or (company_id == 2 and scope is None) or (
            scope and (scope.group or scope.company_ids != (company_id,))):
        raise PermissionDenied
    require(actor,'core.manage_financial_accounts')
    require(actor, 'core.view_finance')
    require(actor, 'core.operate_finance'); domain_lock()
    account = Account.objects.select_for_update().get(company_id=company_id,pk=pk) if pk else Account(company_id=company_id)
    allowed = {'name','institution','kind','opening_balance','opening_date','active'}
    if set(data)-allowed: raise ValidationError('Campo de conta inválido.')
    before = {k:str(getattr(account,k)) for k in allowed}
    if (company_id == 2 and pk and account.active and data.get('active') is False
            and account.entries.filter(operation__kind='TRANSFER', operation__status='PLANNED').exists()):
        raise ValidationError('Confirme ou cancele as transferências previstas antes de inativar a conta.')
    if pk and (account.entries.exists() or account.financialtitle_set.exists()):
        if any(data.get(k,getattr(account,k)) != getattr(account,k) for k in ['opening_date','opening_balance']):
            raise ValidationError('Conta utilizada: saldo inicial é histórico. Registre um ajuste patrimonial identificado.')
    for field,value in data.items(): setattr(account,field,value)
    number(abs(account.opening_balance),CENT,zero=True)
    validate_date(account.opening_date, company_id=company_id)
    account.full_clean(); account.save()
    audit(actor,account,'save_financial_account',before,{k:str(getattr(account,k)) for k in allowed})
    return account


@transaction.atomic
def delete_account(*, actor, pk, company_id=1):
    from django.db.models.deletion import ProtectedError
    require_payment_context(actor, company_id)
    require(actor,'core.manage_financial_accounts')
    require(actor, 'core.view_finance')
    require(actor,'core.operate_finance'); domain_lock()
    account = Account.objects.select_for_update().get(company_id=company_id,pk=pk)
    if account.entries.exists() or account.financialtitle_set.exists():
        raise ValidationError('Conta possui histórico: somente inativação é permitida.')
    audit(actor,account,'delete_unused_account',{'name':account.name,'opening_balance':str(account.opening_balance)})
    try:
        account.delete()
    except ProtectedError as exc:
        raise ValidationError('Conta vinculada a outros registros. Use a inativação.') from exc


@transaction.atomic
def create_title(*, actor, key, data, company_id=1):
    return _create_title(actor=actor,key=key,data=data,source='manual',company_id=company_id)


def _create_title(*, actor, key, data, source, company_id):
    from apps.inventory.services import _require_owner
    if company_id == 2 and source in ('manual', 'purchase_tax'):
        from apps.sales.tax_access import require_agro_configuration
        require_agro_configuration(actor, 'core.view_finance', 'core.operate_finance', 'core.create_financial_titles')
    else:
        _require_owner(company_id,actor)
    require(actor,'core.create_financial_titles')
    require(actor,'core.operate_finance'); domain_lock()
    if source not in {'manual','purchase_tax'}:raise ValidationError('Origem de título inválida.')
    allowed = {'direction','description','counterparty','date','due_date','amount','account','category','opening','notes'}
    if set(data)-allowed: raise ValidationError('Campo de título inválido.')
    data={**data,'amount':number(data['amount'],CENT)}
    identity = [actor.pk,{k:str(v.pk if hasattr(v,'pk') else v) for k,v in data.items()}]
    # Preserve the fingerprints of historical manual requests.
    if source != 'manual' or company_id != 1: identity += [source,company_id]
    key, fingerprint, existing = repeat(Title,key,identity)
    if existing:
        if existing.company_id != company_id or existing.source != source:
            raise ValidationError('Origem ou empresa do título incompatível.')
        return existing
    if source == 'manual' and (data.get('category') not in dict(Title.CATEGORIES) or data['category']=='OPERATING'):
        raise ValidationError('Selecione a classificação. Registre despesas operacionais no módulo Despesas.')
    if source == 'manual' and (data['category']=='OPENING') != bool(data.get('opening')):
        raise ValidationError('Para uma abertura, selecione Pendência de abertura e marque a opção anterior ao corte.')
    title = Title(company_id=company_id,key=key,fingerprint=fingerprint,actor=actor,source=source,**data)
    number(title.amount,CENT)
    cutoff = Company.objects.get(pk=company_id).cutover_date
    if title.opening:
        if title.date >= cutoff: raise ValidationError('Pendência de abertura exige origem anterior ao corte.')
    else: validate_date(title.date, future=True, company_id=company_id)
    if title.due_date < title.date: raise ValidationError('Vencimento anterior à origem.')
    if title.account_id:
        if title.account.company_id != company_id:
            raise ValidationError('Conta prevista de outra empresa.')
        acc = account_for(title.account_id,max(cutoff,title.due_date),company_id=company_id)
        if acc.company_id != company_id: raise ValidationError('Conta prevista de outra empresa.')
    title.full_clean(); title.save()
    audit(actor,title,'create_financial_title',{}, {'amount':str(title.amount),'direction':title.direction,'opening':title.opening})
    return title


@transaction.atomic
def account_entry(*, actor, account_id, key, direction, date, description, amount, category, notes='', counterparty='', company_id=1):
    """Manual cash entry via the existing obligation and settlement ledger."""
    require_payment_context(actor, company_id)
    require(actor,'core.view_finance'); require(actor,'core.operate_finance')
    require(actor,'core.create_financial_titles')
    if direction not in ('PAY','RECEIVE') or category not in dict(Title.CATEGORIES) or category in ('OPERATING','OPENING'):
        raise ValidationError('Tipo ou classificação inválidos.')
    require(actor,'core.pay_titles' if direction=='PAY' else 'core.receive_titles')
    domain_lock(); validate_date(date, future=True, company_id=company_id)
    account=account_for(account_id,date,company_id=company_id)
    title=create_title(actor=actor,key=key,company_id=company_id,data=dict(direction=direction,description=description,date=date,
        due_date=date,amount=amount,account=account,category=category,opening=False,notes=notes,counterparty=counterparty))
    return settle(actor=actor,key=uuid5(UUID(str(key)),'account-entry-settlement'),title_id=title.pk,
        account_id=account_id,date=date,principal=amount,interest=ZERO,discount=ZERO,actual=amount,notes=notes,revision=0,company_id=company_id)


@transaction.atomic
def schedule_title(*, actor, pk, due_date, account, notes, revision, company_id=1):
    require_payment_context(actor, company_id)
    require(actor,'core.schedule_financial_titles')
    require(actor,'core.operate_finance'); domain_lock()
    title = Title.objects.select_for_update().get(company_id=company_id,pk=pk)
    if company_id == 2 and (title.source not in ('manual', 'purchase', 'purchase_tax', 'expense')
                            or hasattr(title, 'agro_commission_link')):
        raise ValidationError('Altere a previsão pela operação de origem.')
    if title.status!='OPEN' or not title.remaining: raise ValidationError('Título encerrado.')
    if title.revision != revision: raise ValidationError('Título mudou; reabra para atualizar.')
    if due_date < title.date: raise ValidationError('Vencimento anterior à origem.')
    if account:
        if account.company_id != company_id:
            raise ValidationError('Conta prevista de outra empresa.')
        account = account_for(account.pk, max(due_date, Company.objects.get(pk=company_id).cutover_date),
                              company_id=company_id)
    before={'due_date':str(title.due_date),'account':title.account_id,'notes':title.notes}
    title.due_date=due_date; title.account=account; title.notes=notes; title.revision+=1
    title.full_clean(); title.save(update_fields=['due_date','account','notes','revision'])
    audit(actor,title,'reschedule_title',before,{'due_date':str(due_date),'account':title.account_id,'notes':notes})
    return title


def require_payment_context(actor, company_id):
    from django.core.exceptions import PermissionDenied
    from apps.accounts.company_access import has_company_permission
    scope = getattr(actor, '_mvet_company_scope', None)
    if scope and (scope.group or scope.company_ids != (company_id,)):
        raise PermissionDenied
    if company_id != 1 and (company_id != 2 or not scope or
            not has_company_permission(actor, company_id, 'core.view_finance')):
        raise PermissionDenied


@transaction.atomic
def settle(*, actor, key, title_id, account_id, date, principal, interest, discount, actual, notes='', revision, company_id=1, receipt_number=None):
    require_payment_context(actor, company_id)
    require(actor,'core.operate_finance'); domain_lock()
    title = Title.objects.select_for_update().get(company_id=company_id,pk=title_id)
    require(actor, 'core.pay_titles' if title.direction=='PAY' else 'core.receive_titles')
    if company_id == 2:
        if title.source == 'manual':
            from apps.sales.tax_access import require_agro_configuration
            require_agro_configuration(actor, 'core.operate_finance',
                'core.pay_titles' if title.direction == 'PAY' else 'core.receive_titles')
        elif title.source == 'sale':
            from apps.sales.tax_access import require_agro_configuration
            require_agro_configuration(actor, 'core.operate_finance', 'core.receive_titles')
            if (title.direction != 'RECEIVE' or title.sale.company_id != 2
                    or title.sale.status != 'CONFIRMED'):
                raise ValidationError('Recebimento exige uma venda confirmada da Agro.')
        elif title.source == 'purchase_tax':
            from apps.purchases.models import PurchaseTaxObligation
            from apps.expenses.services import require_owner
            require_owner(actor, 2, 'core.operate_finance', 'core.pay_titles')
            if not PurchaseTaxObligation.objects.filter(
                    company_id=2, title=title, purchase__company_id=2,
                    purchase__status__in=('ORDERED','RECEIVED')).exists():
                raise ValidationError('O tributo exige uma compra ativa da Agro.')
        elif title.source == 'expense':
            from apps.expenses.models import Expense
            from apps.expenses.services import require_owner
            require_owner(actor, 2, 'core.operate_finance', 'core.pay_titles')
            if title.direction != 'PAY' or not Expense.objects.filter(
                    company_id=2, title=title, amount=title.amount, document_date=title.date, status='ACTIVE').exists():
                raise ValidationError('O pagamento exige uma despesa ativa da Agro.')
        elif title.source == 'purchase' and title.purchase_installment_id:
            term = title.purchase_installment
            order = term.purchase
            if (term.status != 'PENDING' or order.status not in ('ORDERED', 'RECEIVED')
                    or order.company_id != 2 or term.company_id != 2 or term.amount != title.amount
                    or not ((order.source == 'bling' and hasattr(order, 'bling_import'))
                            or (order.source == 'manual' and not order.external_id and not hasattr(order, 'bling_import')))):
                raise ValidationError('O pagamento exige uma parcela de compra confirmada da Agro.')
        elif (title.source != 'group_invoice' or not title.group_transfer_id or
              hasattr(title.group_transfer.incoming, 'reversal')):
            raise ValidationError('O pagamento exige uma NF interempresa com transferência ativa.')
    principal=number(principal,CENT)
    interest,discount,actual=[number(v,CENT,zero=True) for v in [interest,discount,actual]]
    payload = [actor.pk,title_id,account_id,date,principal,interest,discount,actual,notes,revision]
    if receipt_number is not None:
        payload.append(receipt_number)
    key, fingerprint, existing = repeat(Operation,key,payload)
    if existing: return existing
    if title.revision != revision: raise ValidationError('Título já foi atualizado. Reabra antes de liquidar.')
    if title.status!='OPEN' or not title.remaining: raise ValidationError('Título encerrado.')
    validate_date(date, future=True, company_id=company_id)
    if not title.opening and date < title.date: raise ValidationError('Liquidação anterior à origem.')
    number(principal,CENT)
    for value in [interest,discount,actual]: number(value,CENT,zero=True)
    if title.receipt_plan or receipt_number is not None:
        from .installments import breakdown
        part = next((p for p in breakdown(title) if p['number'] == receipt_number), None)
        if not part or principal > part['balance']:
            raise ValidationError('Confira a parcela e o saldo em aberto desse vencimento.')
    if principal > title.remaining: raise ValidationError('Principal excede o saldo pendente.')
    if discount > principal+interest or actual != principal+interest-discount:
        raise ValidationError('Valor efetivo deve ser principal + juros − desconto. Informe diferenças explicitamente.')
    if (interest or discount) and not notes.strip(): raise ValidationError('Explique juros, descontos ou retenções na observação.')
    account=account_for(account_id,date,company_id=company_id)
    op=Operation(receipt_number=receipt_number,company_id=company_id,key=key,fingerprint=fingerprint,kind='SETTLEMENT',date=date,description=notes or title.description,title=title,principal=principal,interest=interest,discount=discount,actual=actual,actor=actor)
    op.full_clean(); op.save()
    if actual: Entry.objects.create(company_id=company_id,operation=op,account=account,amount=actual if title.direction=='RECEIVE' else -actual)
    before=title.settled; title.settled+=principal; title.revision+=1
    title.save(update_fields=['settled','revision'])
    if company_id == 2 and (title.source == 'sale' or title.category == 'ACCRUED_COMMISSION'):
        from apps.commissions.agro_obligations import record_settlement
        record_settlement(title, op, actor)
    elif title.category == 'ACCRUED_COMMISSION':
        from apps.commissions.obligations import record_settlement
        record_settlement(title, op, actor)
    audit(actor,op,'settle_title',{'settled':str(before)}, {'title':title.pk,'principal':str(principal),'interest':str(interest),'discount':str(discount),'actual':str(actual),'account':account.pk,'date':str(date)})
    return op


@transaction.atomic
def transfer(*, actor, key, source_id, destination_id, date, amount, notes='', planned=False, company_id=1):
    require_payment_context(actor, company_id)
    require(actor,'core.transfer_finance')
    require(actor,'core.operate_finance'); domain_lock()
    amount=number(amount,CENT)
    payload = [actor.pk,source_id,destination_id,date,amount,notes,planned]
    if company_id != 1:
        payload.append(company_id)
    key,fingerprint,existing=repeat(Operation,key,payload)
    if existing and (existing.company_id != company_id or existing.kind != 'TRANSFER'):
        raise ValidationError('Envio de outra origem.')
    if existing: return existing
    if source_id==destination_id: raise ValidationError('Escolha duas contas diferentes.')
    number(amount,CENT); validate_date(date,future=planned,company_id=company_id)
    accounts={pk:account_for(pk,date,company_id=company_id) for pk in sorted([source_id,destination_id])}
    op=Operation(company_id=company_id,key=key,fingerprint=fingerprint,kind='TRANSFER',status='PLANNED' if planned else 'POSTED',date=date,actual=amount,description=notes or 'Transferência entre contas',actor=actor)
    op.full_clean(); op.save()
    Entry.objects.create(company_id=company_id,operation=op,account=accounts[source_id],amount=-amount)
    Entry.objects.create(company_id=company_id,operation=op,account=accounts[destination_id],amount=amount)
    audit(actor,op,'transfer_accounts',{}, {'source':source_id,'destination':destination_id,'amount':str(amount),'date':str(date),'status':op.status})
    return op


@transaction.atomic
def post_transfer(*, actor, pk, date, company_id=1):
    require_payment_context(actor, company_id)
    require(actor,'core.transfer_finance')
    require(actor,'core.operate_finance'); domain_lock()
    op=Operation.objects.select_for_update().get(company_id=company_id,pk=pk,kind='TRANSFER')
    if op.status=='POSTED': return op
    if op.kind!='TRANSFER' or op.status!='PLANNED': raise ValidationError('Transferência não está prevista.')
    validate_date(date,company_id=company_id)
    for entry in op.entries.order_by('account_id'): account_for(entry.account_id,date,company_id=company_id)
    before={'date':str(op.date),'status':op.status}
    op.date=date; op.status='POSTED'; op.save(update_fields=['date','status'])
    audit(actor,op,'post_transfer',before,{'date':str(date),'status':op.status})
    return op


@transaction.atomic
def reverse(*, actor, pk, date, reason, company_id=1, expected_status=None):
    require_payment_context(actor, company_id)
    require(actor,'core.reverse_finance')
    require(actor,'core.operate_finance'); domain_lock()
    if not reason.strip() or len(reason)>500: raise ValidationError('Informe motivo de até 500 caracteres.')
    op=Operation.objects.select_for_update().get(company_id=company_id,pk=pk)
    if expected_status is not None and op.status != expected_status:
        raise ValidationError('A situação mudou. Confira a transferência antes de continuar.')
    if company_id == 2 and op.title_id and op.title.source == 'sale':
        from apps.sales.tax_access import require_agro_configuration
        require_agro_configuration(actor, 'core.operate_finance', 'core.reverse_finance')
    if company_id == 2 and op.title_id and op.title.source == 'expense':
        from apps.expenses.services import require_owner
        require_owner(actor, 2, 'core.operate_finance', 'core.reverse_finance')
    if op.kind in ('REFUND', 'COMMISSION', 'CASH_UNDO'):
        raise ValidationError('Estorne a saída pela operação de origem.')
    if company_id == 2 and op.title_id and op.title.refunded:
        raise ValidationError('Estorne o reembolso vinculado antes de alterar o recebimento.')
    if op.kind=='REVERSAL': raise ValidationError('Não estorne um estorno; registre nova operação.')
    if hasattr(op,'reversal'): return op.reversal
    if op.status=='CANCELLED': return op
    if op.status=='PLANNED':
        op.status='CANCELLED'; op.save(update_fields=['status'])
        audit(actor,op,'cancel_planned_transfer',{}, {'reason':reason}); return op
    # A future settlement is cancelled on its original date: no cash today.
    if op.kind == 'SETTLEMENT' and op.date > timezone.localdate():
        date = op.date
    validate_date(date, future=op.kind == 'SETTLEMENT' and date == op.date, company_id=company_id)
    if date < op.date: raise ValidationError('Estorno não pode preceder a operação original.')
    reversal=Operation.objects.create(company_id=company_id,kind='REVERSAL',date=date,description=reason,actor=actor,reversal_of=op,fingerprint=_fingerprint(['reverse',op.pk]),actual=op.actual)
    for entry in op.entries.order_by('account_id'):
        account_for(entry.account_id,date,active=False,company_id=company_id)
        Entry.objects.create(company_id=company_id,operation=reversal,account_id=entry.account_id,amount=-entry.amount)
    if op.title_id:
        title=Title.objects.select_for_update().get(company_id=company_id,pk=op.title_id)
        title.settled-=op.principal; title.revision+=1; title.save(update_fields=['settled','revision'])
        if company_id == 2 and (title.source == 'sale' or title.category == 'ACCRUED_COMMISSION'):
            from apps.commissions.agro_obligations import undo_settlement
            undo_settlement(title, op, reversal, actor, reason)
        elif title.category == 'ACCRUED_COMMISSION':
            from apps.commissions.obligations import undo_settlement
            undo_settlement(title, op, reversal, actor, reason)
        # A direct account entry has no independent obligation to reopen.
        # The UUID identifies the shortcut without guessing from descriptions.
        if (op.key == uuid5(title.key, 'account-entry-settlement')
                and title.source == 'manual' and not title.opening
                and not title.purchase_installment_id and not title.sale_id
                and not hasattr(title, 'expense') and title.settled == ZERO):
            _cancel_titles(actor, Title.objects.filter(pk=title.pk),
                           'Estorno de lançamento direto: ' + reason[:465])
    audit(actor,reversal,'reverse_financial_operation',{'operation':op.pk},{'reason':reason,'date':str(date)})
    return reversal


@transaction.atomic
def cancel_title(*, actor, pk, reason, company_id=1, revision=None):
    require_payment_context(actor, company_id)
    require(actor,'core.cancel_financial_titles')
    require(actor,'core.operate_finance'); domain_lock()
    title=Title.objects.select_for_update().get(company_id=company_id,pk=pk)
    if company_id == 2 and (title.source not in ('manual', 'purchase_tax', 'purchase') or title.revision != revision):
        raise ValidationError('Confira a origem e a versão do título.')
    if company_id == 2 and title.source == 'purchase':
        term = title.purchase_installment
        if (not term or term.company_id != 2 or term.purchase.company_id != 2 or
                term.purchase.status not in ('ORDERED', 'RECEIVED') or term.status != 'PENDING'
                or term.amount != title.amount):
            raise ValidationError('Confira a parcela da compra ativa da Agro.')
    if company_id == 2 and hasattr(title, 'agro_commission_link'):
        raise ValidationError('O saldo pertence à apuração de comissões da Agro.')
    if title.sale_id or hasattr(title,'expense'): raise ValidationError('Cancele pela compra, venda ou despesa de origem, após estornar liquidações.')
    _cancel_titles(actor,Title.objects.filter(pk=pk),reason)
    if title.purchase_installment_id:
        installment=title.purchase_installment
        if installment.status!='CANCELLED':
            installment.status='CANCELLED';installment.save(update_fields=['status'])
            audit(actor,installment,'cancel_purchase_installment',{'status':'PENDING'},{'status':'CANCELLED','reason':reason,'title':pk})


def _cancel_titles(actor, rows, reason):
    """Internal hook: caller holds shared domain lock and its own permission."""
    if not reason.strip() or len(reason)>500: raise ValidationError('Informe motivo de até 500 caracteres.')
    titles=list(rows.select_for_update())
    if any(t.settled for t in titles): raise ValidationError('Há liquidações: estorne pagamentos/recebimentos antes de cancelar a origem.')
    for title in titles:
        if title.status=='CANCELLED': continue
        title.status='CANCELLED'; title.revision+=1; title.save(update_fields=['status','revision'])
        audit(actor,title,'cancel_title',{}, {'reason':reason})


@transaction.atomic
def create_purchase_titles(purchase, actor):
    from apps.inventory.services import _require_owner
    from apps.purchases.models import Purchase
    company_id = _require_owner(purchase.company_id, actor)
    require(actor, 'core.operate_purchases')
    require(actor, 'core.confirm_purchases')
    purchase = Purchase.objects.select_for_update().get(pk=purchase.pk, company_id=company_id)
    if purchase.status not in {'ORDERED', 'RECEIVED'}:
        raise ValidationError('Confirme a compra antes de gerar os títulos das parcelas.')
    _book_purchase_installments(purchase, actor)


def _book_purchase_installments(purchase, actor):
    company_id = purchase.company_id
    created_titles = []
    supplier_name=(purchase.supplier.trade_name.strip() or purchase.supplier.legal_name.strip())
    if not supplier_name: raise ValidationError('Informe o nome do fornecedor antes de gerar os títulos da compra.')
    classifications=set()
    for item in purchase.items.all():
        nature=item.category_snapshot.get('nature') if not item.moves_stock else 'ASSET'
        classifications.add(nature if nature in {'OPERATING','FINANCIAL'} else 'PRINCIPAL' if nature in {'ASSET','LIABILITY','EQUITY'} else 'OTHER')
    category=next(iter(classifications)) if len(classifications)==1 else 'OTHER'
    for installment in purchase.installments.all():
        title, created = Title.objects.get_or_create(company_id=company_id,purchase_installment=installment,defaults=dict(direction='PAY',description=f'Compra {purchase.document} · parcela {installment.number}',counterparty=supplier_name,date=purchase.date,due_date=installment.due_date,amount=installment.amount,actor=actor,source='purchase',category=category,account=purchase.account))
        if created:
            created_titles.append(title.pk)
    return created_titles


def cancel_origin(actor, reason, **filters):
    _cancel_titles(actor,Title.objects.filter(company_id=1, **filters),reason)


@transaction.atomic
def register_agro_receivable(*, actor, sale_id, revision, due_date, extras=()):
    from apps.sales.models import Sale
    from apps.sales.tax_access import require_agro_configuration
    require_agro_configuration(actor, 'core.view_sales', 'core.view_finance',
                               'core.operate_finance', 'core.receive_titles')
    domain_lock()
    sale = Sale.objects.select_for_update().filter(pk=sale_id, company_id=2, status='CONFIRMED').first()
    if not sale or sale.revision != revision:
        raise ValidationError('Venda alterada ou indisponível. Confira novamente.')
    amount = sale.products_amount - sale.discount + sale.shipping_received
    if amount <= 0 or due_date < sale.date:
        raise ValidationError('Confira o valor positivo e o vencimento a partir da venda.')
    from .installments import plan_for
    plan = plan_for(due_date, amount, extras)
    previous = Title.objects.filter(company_id=2, sale=sale).first()
    if previous:
        if previous.receipt_plan != plan or previous.due_date != due_date or previous.amount - previous.returned_amount != amount or previous.status != 'OPEN':
            raise ValidationError('Já existe um título diferente para esta venda.')
        return previous
    title = Title(receipt_plan=plan, company_id=2, sale=sale, source='sale', category='PRINCIPAL', actor=actor,
                  direction='RECEIVE', date=sale.date, due_date=due_date, amount=amount,
                  description=f'{sale.reference} · venda {sale.pk}', counterparty=sale.customer_name)
    title.full_clean()
    title.save()
    audit(actor, title, 'register_agro_receivable', {}, {
        'company_id': 2, 'sale': sale.pk, 'plan':plan, 'due_date': str(due_date), 'amount': str(amount)})
    return title
