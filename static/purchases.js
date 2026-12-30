(() => {
 const form=document.getElementById('purchase-form');if(!form)return;
 function scaled(raw,places){
  let s=(raw||'0').trim();s=s.includes(',')?s.replaceAll('.','').replace(',','.'):s;if(!/^\d*(\.\d*)?$/.test(s))throw new Error();
  const [whole='0',fraction='']=s.split('.');if(fraction.length>places)throw new Error();
  return BigInt(whole||'0')*10n**BigInt(places)+BigInt(fraction.padEnd(places,'0')||'0');
 }
 function value(name,places){return scaled(form.elements.namedItem(name)?.value,places);}
 function format(cents){return (cents/100n).toString()+','+(cents%100n).toString().padStart(2,'0');}
 function total(){
  if(form.elements.namedItem('acquisition_kind')?.value==='BONUS')return 0n;
  let sum=0n;const count=Number(form.elements.namedItem('form-TOTAL_FORMS').value);
  for(let i=0;i<count;i++){if(form.elements.namedItem(`form-${i}-DELETE`)?.checked)continue;const gross=(value(`form-${i}-quantity`,4)*value(`form-${i}-unit_cost`,10)+500000000000n)/1000000000000n;const discount=value(`form-${i}-discount`,2);if(discount>gross)throw new Error();sum+=gross-discount+value(`form-${i}-ipi`,2)+value(`form-${i}-invoice_st`,2)+value(`form-${i}-invoice_other_tax`,2);}
  return sum-value('discount',2)+value('freight',2)+value('other_costs',2);
 }
 function update(){try{
  const t=total();let installments=0n;const count=Number(form.elements.namedItem('installments-TOTAL_FORMS')?.value||0);
  for(let i=0;i<count;i++)if(!form.elements.namedItem(`installments-${i}-DELETE`)?.checked)installments+=value(`installments-${i}-amount`,2);
  const diff=installments-t;const carrier=value('external_freight',2);
  let taxes=0n;
  for(let i=0;i<Number(form.elements.namedItem('form-TOTAL_FORMS').value);i++){
    if(form.elements.namedItem(`form-${i}-DELETE`)?.checked)continue;
    const credit=value(`form-${i}-recoverable_tax`,2);
    if(credit && (form.dataset.creditEnabled!=='true' || !form.elements.namedItem(`form-${i}-credit_evidence`)?.value.trim())){
      document.getElementById('purchase-total').textContent='Crédito recuperável exige regra contábil do CNPJ e referência do comprovante do item.';
      return;
    }
    taxes+=value(`form-${i}-st`,2)+value(`form-${i}-difal`,2)-credit;
  }
  const grouped=['st_by_ncm','difal_by_ncm'].some(name=>form.elements.namedItem(name)?.value.trim());
  document.getElementById('purchase-total').textContent=t<0n?'Confira o desconto: total negativo.':`Total previsto: R$ ${format(t)} · Parcelas: R$ ${format(installments)} · `+(diff===0n?'Valores conciliados.':`Divergência: R$ ${format(diff<0n?-diff:diff)} ${diff>0n?'a mais':'a menos'} nas parcelas.`)+(grouped?' Confira o custo com rateio por NCM após salvar o rascunho.':carrier||taxes?` Custo de aquisição com frete e impostos fora da nota: R$ ${format(t+carrier+taxes)}.`:'');
 }catch{document.getElementById('purchase-total').textContent='Confira os valores e casas decimais para calcular o total.';}}

 form.addEventListener('input',update);form.addEventListener('change',update);
 document.getElementById('add-component').addEventListener('click',update);
 document.getElementById('add-installment').addEventListener('click',()=>{
  const totalForms=document.getElementById('id_installments-TOTAL_FORMS'),index=Number(totalForms.value);
  document.getElementById('installment-rows').insertAdjacentHTML('beforeend',document.getElementById('installment-empty').innerHTML.replaceAll('__prefix__',index));totalForms.value=index+1;
  try{let remaining=total();for(let i=0;i<index;i++)if(!form.elements.namedItem(`installments-${i}-DELETE`)?.checked)remaining-=value(`installments-${i}-amount`,2);if(remaining>0n)form.elements.namedItem(`installments-${index}-amount`).value=format(remaining).replace(',','.');}catch{}
  form.elements.namedItem(`installments-${index}-due_date`).value=document.getElementById('id_date').value;update();
 });update();
})();
