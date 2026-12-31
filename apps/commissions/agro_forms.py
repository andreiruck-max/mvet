from django import forms
from django.db.models import Q
from django.contrib.auth import get_user_model

from .agro_registry import available, employees
from .forms import AdjustForm, ScheduleActionForm
from .models import Payee


def add_choice_fields(form):
    form.fields['agro_partner'] = forms.ModelChoiceField(
        queryset=available().filter(profile__isnull=False), required=False, label='Comissionado da Agro',
        empty_label='Usar padrão do canal', help_text='A escolha nesta venda tem prioridade sobre o canal.')
    form.fields['agro_fix'] = forms.BooleanField(required=False, label='Fixar a comissão desta venda em reais')
    form.fields['agro_fixed'] = forms.DecimalField(required=False, min_value=0, max_digits=18, decimal_places=2,
        label='Comissão fixa (R$)', help_text='Em branco calcula automaticamente. Zero fixa R$ 0,00. Sem comissionado, o valor é somente custo na venda.')


def check_choice(form, data):
    if 'agro_fixed' not in form.errors and bool(data.get('agro_fix')) != (data.get('agro_fixed') is not None):
        form.add_error('agro_fixed', 'Marque a opção e informe o valor fixo, ou deixe ambos vazios.')


class ProfileForm(forms.Form):
    revision = forms.IntegerField(widget=forms.HiddenInput, initial=0)
    name = forms.CharField(label='Nome', max_length=180)
    kind = forms.ChoiceField(label='Tipo', choices=Payee._meta.get_field('kind').choices)
    user = forms.ModelChoiceField(label='Funcionário com acesso à Agro', required=False,
                                  queryset=get_user_model().objects.none())
    percent = forms.DecimalField(label='Percentual individual (%)', required=False, min_value=0, max_value=100,
        max_digits=7, decimal_places=4, help_text='Em branco usa o padrão da Agro. Zero é um percentual individual.')
    active = forms.BooleanField(label='Ativo para novas vendas', initial=True, required=False)
    reason = forms.CharField(label='Motivo do cadastro ou da alteração', max_length=500)

    def __init__(self, data, person):
        super().__init__(data)
        profile = getattr(person, 'profile', None)
        eligible = employees()
        if person:
            self.fields['name'].disabled = True
            self.initial['name'] = person.name
        if profile:
            self.initial.update(kind=profile.kind, user=profile.user_id, active=profile.active,
                                percent=profile.percent, revision=profile.revision)
            if profile.user_id:
                eligible = get_user_model().objects.filter(Q(pk__in=eligible) | Q(pk=profile.user_id))
        self.fields['user'].queryset = eligible


class DefaultForm(forms.Form):
    previous = forms.IntegerField(widget=forms.HiddenInput)
    percent = forms.DecimalField(label='Percentual geral da Agro (%)', min_value=0, max_value=100,
                                 max_digits=7, decimal_places=4)
    reason = forms.CharField(label='Motivo da alteração', max_length=500)


class LedgerFilter(forms.Form):
    q = forms.CharField(label='Venda ou NF', max_length=100, required=False)
    start = forms.DateField(label='Venda de', required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    end = forms.DateField(label='Até', required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    order = forms.ChoiceField(label='Ordem', required=False, choices=[
        ('', 'Mais recentes'), ('date', 'Mais antigas'), ('credit', 'Maior liberação'), ('pending', 'Maior previsão')])

    def clean(self):
        data = super().clean()
        if data.get('start') and data.get('end') and data['start'] > data['end']:
            raise forms.ValidationError('Confira as datas da venda.')
        return data

    def apply(self, rows):
        if not self.is_valid():
            return []
        data = self.cleaned_data
        rows = [row for row in rows if (data['q'].casefold() in row['sale'].reference.casefold()
                or data['q'] == str(row['sale'].pk))
                and (not data['start'] or data['start'] <= row['sale'].date)
                and (not data['end'] or data['end'] >= row['sale'].date)]
        order = data['order']
        if order == 'date':
            rows.reverse()
        elif order == 'credit':
            rows.sort(key=lambda r: r['credit'], reverse=True)
        elif order == 'pending':
            rows.sort(key=lambda r: r['current'] - r['credit'], reverse=True)
        return rows


class AgroAdjustForm(AdjustForm):
    sale_revision = forms.IntegerField(widget=forms.HiddenInput)


class AgroScheduleForm(ScheduleActionForm):
    sale_revision = forms.IntegerField(widget=forms.HiddenInput)


class AgroLinkForm(forms.Form):
    title = forms.ChoiceField(label='Título de comissões já apropriadas')
    confirmed = forms.BooleanField(label='Conferi o favorecido e as baixas anteriores no livro da Agro.')
    reason = forms.CharField(label='Motivo do vínculo', max_length=500)

    def __init__(self, *args, **kwargs):
        from .agro_obligations import candidates
        super().__init__(*args, **kwargs)
        self.fields['title'].choices = [('', 'Selecione o título consolidado')] + [
            (f'{t.pk}:{t.revision}', f'#{t.pk} · {t.counterparty} · {t.description} · {t.due_date:%d/%m/%Y} · R$ {t.remaining:.2f}')
            for t in candidates()]
