# 0173 — Configurações históricas e publicação de laboratório

29/12/2026. Escopo restrito ao ensaio PostgreSQL com dados sintéticos.

O arquivo da Mercadovet conserva a configuração da empresa, políticas de acesso,
ordem dos cartões do painel, execuções bancárias e agenda Bling. O vínculo com
usuários inativos permite identificar a autoria sem conceder permissões.
Os valores históricos não alteram a empresa operacional, o painel ou a agenda local.
Uma referência inválida interrompe o lote sem avançar o ponto de retomada.

Antes da carga de vendas, do consumo e da conferência final, conferir o catálogo
da publicação lab_pub. Exigir o conjunto de tabelas e colunas esperado no esquema
public, identidade completa, ausência de filtros e publicação de inclusões,
alterações e exclusões. A verificação reflete o catálogo no instante da consulta.
Mudanças concorrentes de DDL devem permanecer bloqueadas durante o ensaio.

Manter fora da publicação as credenciais de integrations_blingconnection,
a área temporária integrations_blingbankstaging e o cache integrations_blingcomparisoncache.
As três tabelas permanecem inventariadas como pendências. Antes da transição,
definir provisionamento separado por CNPJ, término das consultas em andamento
e descarte ou reconstrução controlada dos dados transitórios.
Não há autorização para alterar o PostgreSQL operacional.
