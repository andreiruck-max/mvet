# Notificações internas

A central em `/notificacoes/` pagina 30 registros. Os filtros abrangem situação, leitura, tipo e severidade. Preferências são pessoais e por empresa. A alteração das regras e o processamento manual exigem `core.manage_alerts` da empresa ativa. As alterações são auditadas.

## Condições implementadas
- Estoque: produto simples ativo, mínimo maior que zero e quantidade da empresa menor ou igual ao mínimo. Quantidade soma os locais do mesmo proprietário; transferência Mercadovet/Full não altera esse total. Mínimo zero desabilita o alerta do produto. Kits virtuais não têm estoque próprio e ficam fora desta regra.
- Margem: venda confirmada abaixo do limite salvo na venda ou contribuição negativa. Negativa é crítica, baixa é atenção. Inclui imposto retroativo e taxas extras pelos valores efetivos da venda; nunca recalcula CMV. Cancelamento resolve no próximo processamento.
- Vencimentos: títulos abertos a pagar e receber com principal restante, até a antecedência configurada (padrão 3 dias). Futuro é informação, hoje atenção, vencido crítico. Liquidação integral/cancelamento resolve; parcial atualiza saldo. Inclui parcelas de compras, despesas e recebíveis.
- Backup: habilitado explicitamente pelo administrador. Falha registrada é crítica; ausência de sucesso após o prazo configurado também. Antes da primeira execução, conta-se desde a ativação. Sem evidência, o sistema não afirma sucesso. Prazo padrão 36 horas.

## Leitura e segurança
O estoque exige `view_stock`. A margem exige `view_margins` e, na Agro, também `view_sales_report`. Para abrir uma venda individual é preciso `view_sales`. A Agro exige `view_finance` para os títulos. Na Mercadovet valem `operate_finance` ou `view_finance`. As permissões e preferências são verificadas em cada acesso à central, à API e à leitura.

A combinação de empresa, tipo e origem evita duplicação. Cada usuário tem sua leitura. Mudança de conteúdo/severidade ou reativação incrementa revisão e exige nova leitura. Reprocessamento idêntico conserva leitura/data. Resolução conserva histórico. Marcar revisão antiga recebe 404 para não consumir atualização invisível ao usuário. Não há envio externo.

## Processamento
```sh
docker compose exec -T web python manage.py refresh_notifications
```
Agendar a cada 15 minutos no servidor (cron ou Agendador do Windows/WSL), com diretório do projeto e log de saída/erro. Administrador também pode usar **Atualizar alertas**. Central informa horário do último processamento; não é tempo real. Agendamento na máquina da empresa não é instalado automaticamente pelo código.

Comando roda em transação própria e usa lock PostgreSQL exclusivo das notificações para serializar reprocessamentos, preferências e leitura. Não usa lock de estoque/financeiro nem é chamado dentro de confirmação de venda ou pagamento. Falha reverte somente processamento e preserva avisos anteriores; não impede operações normais. Condições que mudarem durante a leitura serão refletidas na execução seguinte. Consulta iterada no servidor; navegador não carrega todo histórico.

## Backup
`scripts/backup.sh` registra sucesso após dump não vazio e catálogo validado por `pg_restore --list`, com bytes e SHA-256. Falha tenta registrar evidência e preserva código de saída. Se banco/app estiver indisponível, não há como gravar evidência naquele momento: log do agendador é necessário; ao voltar, ausência de sucesso recente gera alerta. `record_backup` é comando administrativo, não endpoint público, e confia no script/operador do servidor. Não aceita sucesso sem tamanho positivo e hash válido. Não demonstra cópia externa ou restauração: consultar `BACKUP_RESTORE.md`.

Importações externas e detector de inconsistências integrados à central ficam para integrações; `check_inventory` permanece separado. Não há dados fictícios nem avisos de integrações inexistentes.

## Transição MVet 3.0

Em cada empresa, abra a central e use **Configurar alertas** para ajustar
estoque mínimo, margem, títulos e antecedência de zero a 90 dias.
**Atualizar alertas** atua apenas sobre o CNPJ selecionado. O processamento
interno periódico usa a configuração de cada titular. A API informa
company_id. Depois de trocar de empresa, reabra a central antes de usar um
link antigo. O Grupo não executa ações na central.

O mínimo e a quantidade usam a política e o saldo do próprio CNPJ.
A Agro sem política começa com mínimo zero. As preferências e leituras
anteriores permanecem separadas. O monitoramento de backup e as evidências
continuam exclusivos da administração da Mercadovet. Ver ADRs 0168 e 0195.
Não habilitar o agendamento em laboratório.
