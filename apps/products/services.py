from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models.deletion import ProtectedError
from apps.core.services import require, audit
from apps.inventory.services import domain_lock, number, QTY, stock_scope, manual_owner
from .models import Product, ProductComposition, CompanyProductPolicy
from .policies import sync_primary_policy


def has_product_history(product):
    from apps.core.models import AuditLog
    return (product.movements.exists() or product.saleitem_set.exists() or product.purchaseitem_set.exists()
            or product.groupinvoiceproduct_set.exists() or product.used_in.exists()
            or AuditLog.objects.filter(entity=product._meta.label, entity_id=str(product.pk),
                                       operation='kit_issue').exists())


def can_share(actor, permission):
    """A scoped user must have structural access in each active company."""
    from apps.accounts.company_access import has_company_permission
    from apps.core.models import Company
    owner = stock_scope(actor)
    if not (actor.has_perm('core.operate_stock') and actor.has_perm(permission)):
        return False
    if actor.is_superuser or not getattr(actor, '_mvet_company_scope', None):
        return True
    # Resolve inherited Mercadovet permissions outside the current Agro scope.
    from django.contrib.auth import get_user_model
    user = get_user_model().objects.get(pk=actor.pk)
    return all(has_company_permission(user, other, code)
               for other in Company.objects.filter(active=True).exclude(pk=owner).values_list('pk', flat=True)
               for code in ('core.operate_stock', permission))


def require_shared(actor, permission):
    if not can_share(actor, permission):
        raise PermissionDenied('O cadastro compartilhado exige autorização nas duas empresas.')


@transaction.atomic
def set_minimum(*, actor, company_id, pk, minimum):
    manual_owner(actor, company_id)
    require(actor, 'core.manage_products')
    minimum = CompanyProductPolicy._meta.get_field('minimum').clean(minimum, None)
    if minimum < 0:
        raise ValidationError('Mínimo negativo.')
    domain_lock()
    product = Product.objects.select_for_update().get(pk=pk)
    if company_id == 1:
        before = product.minimum
        product.minimum = minimum
        product.save(update_fields=['minimum'])
        policy = sync_primary_policy(product)
    else:
        policy, _ = CompanyProductPolicy.objects.select_for_update().get_or_create(company_id=2, product=product)
        before = policy.minimum
        policy.minimum = minimum
        policy.save(update_fields=['minimum'])
    audit(actor, policy, 'stock_minimum', {'minimum': str(before)},
          {'company': company_id, 'minimum': str(minimum)})


@transaction.atomic
def save_product(*,actor,data,pk=None,company_id=1):
    manual_owner(actor, company_id)
    if pk:
        require_shared(actor, 'core.manage_products')
    data = dict(data)
    minimum = data.pop('minimum', None) if company_id == 2 else None
    require(actor,'core.manage_products')
    require(actor,'core.operate_stock')
    domain_lock()
    obj=Product.objects.select_for_update().get(pk=pk) if pk else Product()
    before={k:str(getattr(obj,k)) for k in data}
    if pk and obj.active and not data.get('active', True):
        require_shared(actor, 'core.remove_products')
    if pk and has_product_history(obj):
        if data.get('kind',obj.kind)!=obj.kind or data.get('unit',obj.unit)!=obj.unit:
            raise ValidationError('Tipo e unidade não podem mudar após movimentação, vínculo documental ou uso em kit.')
    if pk and obj.components.exists() and data.get('kind',obj.kind)!='KIT':
        raise ValidationError('Remova os componentes antes de alterar o tipo.')
    for k,v in data.items():
        if k not in {'sku','name','unit','kind','brand','category','minimum','active'}: raise ValidationError('Campo não editável.')
        setattr(obj,k,v)
    obj.full_clean();obj.save()
    if company_id == 1:
        sync_primary_policy(obj)
    elif minimum is not None:
        set_minimum(actor=actor, company_id=2, pk=obj.pk, minimum=minimum)
    audit(actor,obj,'update_product' if pk else 'create_product',before,{k:str(getattr(obj,k)) for k in data})
    return obj

@transaction.atomic
def remove_product(*,actor,pk):
    require_shared(actor, 'core.remove_products')
    require(actor,'core.remove_products')
    require(actor,'core.operate_stock');domain_lock()
    obj=Product.objects.select_for_update().get(pk=pk)
    if has_product_history(obj) or obj.components.exists() or obj.balances.exists():
        obj.active=False;obj.save(update_fields=['active']);audit(actor,obj,'inactivate_product');return 'Produto inativado; histórico preservado.'
    try:
        with transaction.atomic():
            audit(actor, obj, 'delete_product', {'sku':obj.sku, 'name':obj.name})
            obj.delete()
    except ProtectedError:
        return inactivate_product(actor=actor, pk=pk)
    return 'Produto excluído.'

@transaction.atomic
def set_components(*,actor,kit_id,items):
    require_shared(actor, 'core.manage_products')
    require(actor,'core.manage_products')
    require(actor,'core.operate_stock');domain_lock()
    ids={kit_id}|{int(i[0]) for i in items}
    products={p.pk:p for p in Product.objects.select_for_update().filter(pk__in=ids).order_by('pk')}
    kit=products[kit_id]
    if kit.kind!='KIT': raise ValidationError('Produto não é kit.')
    if len({i[0] for i in items})!=len(items): raise ValidationError('Componente repetido.')
    for pk,qty in items:
        number(qty,QTY)
        if pk==kit_id or pk not in products or products[pk].kind!='SIMPLE' or not products[pk].active: raise ValidationError('Componente inválido ou inativo.')
    before=list(kit.components.values('component_id','quantity'))
    kit.components.all().delete()
    for pk,qty in items: ProductComposition.objects.create(kit=kit,component_id=pk,quantity=qty)
    audit(actor,kit,'set_components',{'items':[(x['component_id'],str(x['quantity'])) for x in before]}, {'items':[(pk,str(qty)) for pk,qty in items]})


@transaction.atomic
def inactivate_product(*, actor, pk):
    require_shared(actor, 'core.remove_products')
    require(actor, 'core.remove_products')
    require(actor, 'core.operate_stock')
    domain_lock()
    obj = Product.objects.select_for_update().get(pk=pk)
    before = {'active': obj.active}
    obj.active = False
    obj.save(update_fields=['active'])
    audit(actor, obj, 'inactivate_product', before, {'active': False})
    return 'Produto inativado; saldos e histórico preservados.'
