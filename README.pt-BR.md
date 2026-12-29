# Hands-on | Troubleshooting no Amazon Bedrock com CloudWatch, AWS X-Ray e Amazon Q Developer

[English](README.md) · **TraceLens AI** · AIP-C01 · Task 2.5 · Skill 2.5.6

Em uma loja virtual, a equipe de atendimento usa um assistente para explicar ao cliente o que acontece depois que ele comunica uma avaria na entrega. A aplicação consulta a política de devolução e prepara uma resposta curta. Quando alguém abre um chamado, cabe ao time de plantão descobrir o que aconteceu entre o envio da pergunta e a chegada da resposta.

Neste exercício, o cliente quer saber como resolver o problema do **pedido 417**. Uma das respostas termina em “Please notify our customer service”. Outra solicitação leva dez segundos e falha. Três incidentes diferentes retornam o mesmo HTTP 502. Se você recebesse apenas o identificador da requisição, por onde começaria?

Vamos enviar o mesmo caso fictício por uma API protegida pelo IAM, acompanhar a execução na Lambda e no Amazon Nova Micro e comparar o motivo de parada com o status da API e a linha do tempo do X-Ray. Ao final, você vai conseguir diferenciar uma decisão de segurança, um erro de inferência e um timeout que aconteceu antes mesmo de o modelo ser chamado.

#### Conhecendo a estrutura do projeto

📂 **bedrock-troubleshooting-lab/**<br>
├─ 📄 [`code/stack.py`](code/stack.py) — define os cenários de incidentes<br>
├─ 📄 [`code/worker.py`](code/worker.py) — processa chamadas da API<br>
└─ 📄 [`code/notify.py`](code/notify.py) — acrescenta instruções de diagnóstico

☁️ **O que será criado** · `lab.py deploy` — O API Gateway expõe rotas Lambda. Alarmes do CloudWatch sinalizam falhas, o EventBridge encaminha mudanças de estado e o SNS recebe alertas em um tópico sem assinantes.

**Reserve de 35 a 50 minutos em us-east-1.** O laboratório é independente. A política está no próprio prompt fictício. Você não precisa de banco de pedidos, dados de clientes ou outro laboratório. Para explorar as [requisições gravadas](sample.json) sem uma conta AWS, baixe o repositório, execute `python3 dashboard.py --sample` com Python 3.10 ou superior e abra `tracelens.html`. O painel funciona offline.

![Três das nove requisições retornaram 502. Localize as duas respostas HTTP 200 que pararam por motivos diferentes.](images/panel-0-healthy.png)

*Três das nove requisições retornaram 502. Localize as duas respostas HTTP 200 que pararam por motivos diferentes.*

## Arquitetura · Rastreamento de requisições REST e roteamento de alarmes da Lambda

![Caminhos da requisição e do alarme na AWS](architecture/flow-pt.png)

*Acompanhe a requisição na parte superior. Na parte inferior, observe a coleta de traces e o caminho separado da notificação.*

1. **Assinatura.** O cliente no CloudShell assina o POST para /support ou /denied com SigV4 e credenciais temporárias. Cada chamada usa um cenário predefinido.
2. **Autorização.** A API REST do API Gateway verifica se o cliente tem execute-api:Invoke. Cada rota invoca uma Lambda com uma função do IAM diferente. Mesmo uma chamada autorizada na entrada pode falhar na etapa seguinte.
3. **Inferência.** A função Support chama a API Converse do Bedrock com o Nova Micro. Só o cenário blocked aplica o filtro de palavras. O papel da Denied não recebe bedrock:InvokeModel. As duas funções usam o [mesmo código](code/worker.py).
4. **Rastreamento.** O rastreamento ativo está habilitado no API Gateway e na Lambda. Nas requisições amostradas, a função envia os subsegmentos Preparation e Bedrock.Converse ao daemon do X-Ray. Eles medem o preparo local e a ida e volta da chamada pelo SDK.
5. **Observação.** O CloudWatch recebe os eventos estruturados e as métricas da Lambda. O alarme soma os Errors da Support em um minuto. Uma falha não tratada já o aciona. A ausência de dados é tratada como normal.
6. **Roteamento.** Uma regra do EventBridge identifica a mudança desse alarme para ALARM. Se ele já estiver nesse estado, outra falha pode não gerar uma nova transição.
7. **Diagnóstico.** A [função Notify](code/notify.py) recebe a mudança de estado e inclui uma orientação de investigação. Ela não altera permissões nem repete o pedido.
8. **Publicação.** O Amazon SNS aceita a mensagem e devolve um MessageId. O tópico não tem assinantes. Assim, comprovamos a publicação sem disparar e-mails ou SMS.

<details><summary>Mermaid</summary>

```mermaid
flowchart LR
  C[CloudShell] -->|SigV4| A[API Gateway REST]
  A --> L[Support / Denied]
  L --> B[Bedrock Converse]
  A -.-> X[X-Ray]
  L -.-> X
  L --> W[CloudWatch]
  W -->|ALARM| E[EventBridge]
  E --> N[Notify]
  N --> S[SNS]
```
</details>

## Pré-requisitos

- [ ] Entre em uma conta AWS de laboratório e selecione **US East (N. Virginia)**. Confira no catálogo do Bedrock se você pode invocar o Amazon Nova Micro. Usaremos o ID regional `amazon.nova-micro-v1:0`.
- [ ] Revise o [stack.py](code/stack.py) com o administrador. Sua identidade precisa criar e excluir os recursos listados via CloudFormation, criar e passar os três papéis do IAM, invocar a API do lab e consultar logs, traces, alarmes e dashboards. Não modifique um papel existente para provocar o erro.
- [ ] Abra o **CloudShell** na barra superior do console. Use o ambiente padrão com acesso à internet e espaço no diretório pessoal. Git, AWS CLI, Python e Boto3 já estão disponíveis. Mantenha a pasta até concluir a limpeza.
- [ ] Opcional, apenas na etapa 8. Use o VS Code com [Amazon Q Developer](https://docs.aws.amazon.com/amazonq/latest/qdeveloper-ug/q-in-IDE-setup.html) e faça login com uma identidade compatível. Você também pode analisar as evidências manualmente.

**Estimativa de custo · dezembro de 2026, us-east-1.** Reserve de US$ 0 a US$ 1 para uma execução curta com estes exemplos e limpeza imediata. É uma estimativa, sem bloqueio automático de gastos. Alarme, dashboard, armazenamento e consultas de logs, X-Ray, API, Lambda, EventBridge, SNS e Bedrock podem gerar cobranças. Evite deixar a stack ativa. Consulte os preços do [Bedrock](https://aws.amazon.com/bedrock/pricing/), do [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/) e do [X-Ray](https://aws.amazon.com/xray/pricing/).

### 1. Crie uma API isolada para atendimento

Execute os comandos no CloudShell. Os sete testes locais usam simulações e um servidor local, sem chamar a AWS. O último comando cria uma stack com nome exclusivo e salva o ID em `.run/id`.

```bash
git clone https://github.com/higorbarbosa/bedrock-troubleshooting-lab.git trace56
cd trace56
ls -1
```

Confira se a listagem inclui `code`. Se faltar, confira a pasta com `pwd` antes de continuar.

```bash
python3 -m unittest discover tests
python3 lab.py deploy
```

Aguarde CREATE_COMPLETE. Abra **CloudFormation → Stacks → sua stack tracelens → Resources**. Compare os recursos com `python3 lab.py status`. Se ocorrer rollback, consulte o primeiro evento com falha antes de prosseguir.

![A implantação inclui os dois métodos da API, três papéis e os recursos de logs.](images/stack.png)

*A implantação inclui os dois métodos da API, três papéis e os recursos de logs.*

Copie os valores de Api e Support da saída de status para estas variáveis. Os IDs nas imagens eram de uma stack temporária.

```bash
read -p "Api: " API
read -p "Support: " SUPPORT
aws apigateway get-resources --rest-api-id "$API" --query 'items[].{Path:path,Methods:resourceMethods}'
aws lambda get-function-configuration --function-name "$SUPPORT" --query '{Function:FunctionName,Tracing:TracingConfig,Timeout:Timeout,Runtime:Runtime,Memory:MemorySize,State:State}'
```

![As duas rotas oferecem POST. Abra Method request no API Gateway para conferir AWS_IAM.](images/routes.png)

*As duas rotas oferecem POST. Abra Method request no API Gateway para conferir AWS_IAM.*

![O tracing ativo e o timeout de dez segundos da Lambda vão ajudar a interpretar dois resultados.](images/config.png)

*O tracing ativo e o timeout de dez segundos da Lambda vão ajudar a interpretar dois resultados.*

### 2. Reproduza os incidentes

Execute baseline uma vez. O [cliente](lab.py) assina nove requisições em sequência e salva um arquivo por cenário. Espere três respostas HTTP 502 e uma pausa intencional de dez segundos. Aguarde alguns minutos para a chegada dos eventos ao CloudWatch. Repetir um modo substitui o arquivo local e gera outro registro nos logs.

```bash
python3 lab.py baseline
python3 lab.py show healthy short
```

![As duas chamadas retornaram HTTP 200. Apenas short parou em max_tokens.](images/short.png)

*As duas chamadas retornaram HTTP 200. Apenas short parou em max_tokens.*

Para acompanhar as imagens com os seus dados, gere agora o [painel offline](dashboard.py). No CloudShell, escolha **Actions → Download file**, cole o caminho exibido e abra o HTML baixado. Selecione uma linha para abrir Scenario replay. Gere o painel novamente após a rodada de controle. O arquivo contém perguntas e respostas fictícias. Nunca envie dados reais de clientes.

```bash
python3 dashboard.py
```

![Leia a política antes de aceitar a resposta de referência. Os cinco dias se aplicam ao reembolso após a inspeção.](images/panel-1-healthy.png)

*Leia a política antes de aceitar a resposta de referência. Os cinco dias se aplicam ao reembolso após a inspeção.*

![“Please notify our customer service” consumiu todo o limite de cinco tokens.](images/panel-1-short.png)

*“Please notify our customer service” consumiu todo o limite de cinco tokens.*

![O Request inspector mostra o ID da Lambda, o ID do trace e o motivo de parada.](images/panel-2-short.png)

*O Request inspector mostra o ID da Lambda, o ID do trace e o motivo de parada.*

**Um detalhe importante.** A resposta de referência transferiu o prazo do reembolso para a inspeção. O texto terminou normalmente, mas alterou a política. Restaurar maxTokens para 125 resolve o corte. Verifique também se o texto preserva o evento que inicia a contagem do prazo.

### 3. Investigue três respostas 502 com causas diferentes

Comece pelo ID da requisição da Lambda. O cliente também registra o ID do API Gateway. Para acompanhar a chamada entre serviços, use o ID do trace. Cada identificador responde a uma pergunta diferente.

```bash
python3 lab.py show invalid denied timeout
```

![A função transforma duas exceções diferentes do Bedrock no mesmo status da aplicação.](images/errors.png)

*A função transforma duas exceções diferentes do Bedrock no mesmo status da aplicação.*

![O 400 de origem indica erro de validação. O teste enviou 999999 em maxTokens.](images/panel-2-invalid.png)

*O 400 de origem indica erro de validação. O teste enviou 999999 em maxTokens.*

![O 403 veio do Bedrock depois que o cliente passou pela autorização da API.](images/panel-2-denied.png)

*O 403 veio do Bedrock depois que o cliente passou pela autorização da API.*

Compare **Lambda → Functions → Denied → Configuration → Permissions** com a função Support. Abra a política de cada papel de execução. Apenas Support pode invocar esse modelo. Para invalid, ajuste o parâmetro. Para denied, confira a identidade, a ação e o ARN do modelo. Use a rota Support autorizada no controle. Preserve o papel restrito do exercício.

![O terceiro 502 chegou após 10.029 ms. O cliente correlacionou o marcador anterior à falha com a linha REPORT da Lambda.](images/timeout.png)

*O terceiro 502 chegou após 10.029 ms. O cliente correlacionou o marcador anterior à falha com a linha REPORT da Lambda.*

![A Lambda parou antes do Converse. Sem resposta, não há uma contagem de tokens do modelo para interpretar.](images/panel-2-timeout.png)

*A Lambda parou antes do Converse. Sem resposta, não há uma contagem de tokens do modelo para interpretar.*

Se aparecer Unconfirmed, consulte o fluxo de logs da Support após a ingestão. Filtre por before_timeout e procure o mesmo ID em REPORT com status timeout. O 502 isolado não comprova essa causa. Evite outras chamadas simultâneas durante essa correlação.

### 4. Encontre intervenções de segurança e excesso de contexto com o Logs Insights

Abra **CloudWatch → Logs Insights**. Selecione os dois grupos iniciados por /aws/lambda/ seguidos dos nomes de Support e Denied. Escolha as últimas duas horas, selecione Logs Insights QL e execute a consulta abaixo. Expanda o resultado e compare requestId com o Request inspector.

```sql
fields @timestamp, mode, requestId, traceId, stopReason, inputTokens, outputTokens
| filter phase = "complete" and stopReason in ["max_tokens", "guardrail_intervened"]
| sort @timestamp desc
```

Aprofunde a investigação pelo CloudShell com quatro agregações prontas. Os comandos consultam os grupos reais. A consulta errors conta eventos, inclusive o marcador da repetição simulada. O timeout não chegou a emitir o registro de conclusão.

```bash
python3 lab.py query errors stops
python3 lab.py query tokens latency
python3 lab.py show blocked context
```

![Compare as exceções com as respostas HTTP bem-sucedidas que terminaram antes do esperado.](images/stops.png)

*Compare as exceções com as respostas HTTP bem-sucedidas que terminaram antes do esperado.*

![Compare o máximo de tokens de entrada por cenário. O volume pode aumentar sem gerar erro HTTP.](images/tokens.png)

*Compare o máximo de tokens de entrada por cenário. O volume pode aumentar sem gerar erro HTTP.*

![A chamada bloqueada recebeu uma mensagem de política. Context terminou com 753 tokens de entrada.](images/guard.png)

*A chamada bloqueada recebeu uma mensagem de política. Context terminou com 753 tokens de entrada.*

![COBALTTEST corresponde de propósito ao filtro de palavras do laboratório.](images/panel-1-blocked.png)

*COBALTTEST corresponde de propósito ao filtro de palavras do laboratório.*

![A aplicação pode encaminhar guardrail_intervened para revisão sem reenviar o mesmo texto.](images/panel-2-blocked.png)

*A aplicação pode encaminhar guardrail_intervened para revisão sem reenviar o mesmo texto.*

Abra **Amazon Bedrock → Guardrails** e procure o nome da stack. Confira o filtro de palavras. Apenas o exemplo blocked associa esse guardrail. Como o termo foi bloqueado de propósito, esse caso não mede falsos positivos. Avalie exemplos rotulados com o responsável pela política antes de mudar uma regra de produção. [Guardrails com Converse](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-use-converse-api.html)

![O prompt repete a mesma atualização de entrega 90 vezes. Compare os 753 tokens de entrada com os 33 originais.](images/panel-1-context.png)

*O prompt repete a mesma atualização de entrega 90 vezes. Compare os 753 tokens de entrada com os 33 originais.*

Elimine duplicatas antes de montar o prompt. Preserve os fatos que mudam a resposta. Aqui medimos contexto desperdiçado, sem estourar a janela do modelo. A aplicação registra metadados nos logs. O arquivo para download inclui o texto fictício para análise.

### 5. Localize a latência no AWS X-Ray

Abra **CloudWatch → Traces**, escolha 15 minutos ou um intervalo maior que inclua o teste e clique em **Run query**. Abra o trace de slow. Se sampled estiver como false ou o trace ainda não aparecer, aguarde a ingestão ou execute `python3 lab.py slow` mais uma vez. A amostragem varia. [Rastreamento do API Gateway](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-xray.html)

```bash
python3 lab.py show slow retry
python3 lab.py trace
```

![A aplicação introduziu 1.400 ms em slow e 500 ms em retry.](images/delay.png)

*A aplicação introduziu 1.400 ms em slow e 500 ms em retry.*

![Siga a requisição assinada desde o estágio da API REST até a função.](images/map.png)

*Siga a requisição assinada desde o estágio da API REST até a função.*

![Preparation ocupa 1,40 segundo. Bedrock.Converse ocupa 495 ms neste trace.](images/timeline.png)

*Preparation ocupa 1,40 segundo. Bedrock.Converse ocupa 495 ms neste trace.*

![O comando consulta os segmentos amostrados via BatchGetTraces. Confira o ID antes de comparar as durações.](images/span.png)

*O comando consulta os segmentos amostrados via BatchGetTraces. Confira o ID antes de comparar as durações.*

![A primeira solicitação inclui trabalho fora do Converse. A diferença isolada não comprova cold start.](images/panel-3-healthy.png)

*A primeira solicitação inclui trabalho fora do Converse. A diferença isolada não comprova cold start.*

![A função mediu 496 ms na chamada ao SDK. O arredondamento explica a diferença de um milissegundo para o X-Ray.](images/panel-3-slow.png)

*A função mediu 496 ms na chamada ao SDK. O arredondamento explica a diferença de um milissegundo para o X-Ray.*

Evite somar segmentos aninhados. A duração da Lambda já inclui as operações internas. O cliente mede também outros custos de tempo. O cronômetro do SDK inclui a rede e a resposta completa. Usamos Converse sem streaming, portanto não medimos o tempo até o primeiro token.

![Abra o trace de timeout. O estágio da API indica falha depois de aproximadamente dez segundos.](images/fault.png)

*Abra o trace de timeout. O estágio da API indica falha depois de aproximadamente dez segundos.*

![O SDK não registrou duração. A função tentou aguardar 12 segundos com prazo de 10.](images/panel-3-timeout.png)

*O SDK não registrou duração. A função tentou aguardar 12 segundos com prazo de 10.*

### 6. Diferencie throttling simulado de erros do serviço

Leia o trecho retry em [worker.py](code/worker.py). Ele registra SimulatedThrottling e aguarda 500 ms. Há uma única chamada real ao Converse. O campo attempts também conta a tentativa fictícia. Não saturamos a cota do Bedrock.

![A solicitação terminou com sucesso. Consulte o log de eventos para encontrar a falha simulada anterior.](images/panel-2-retry.png)

*A solicitação terminou com sucesso. Consulte o log de eventos para encontrar a falha simulada anterior.*

![O atraso adicional ocorre antes dos 390 ms da chamada ao SDK.](images/panel-3-retry.png)

*O atraso adicional ocorre antes dos 390 ms da chamada ao SDK.*

Em uma [ThrottlingException](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html) real, confira o HTTP 429 e a métrica InvocationThrottles do modelo. Limite as tentativas, use backoff com jitter e verifique quanto tempo resta na Lambda. Repetir um parâmetro inválido ou uma chamada sem permissão não resolve a causa.

### 7. Acompanhe o alarme pelo EventBridge até o SNS

Em **CloudWatch → Dashboards**, selecione a stack e escolha 1h. Os quatro gráficos descrevem a Lambda Support. Throttles da Lambda e InvocationThrottles do Bedrock representam limites diferentes. Uma resposta 502 tratada pelo código pode contar como execução bem-sucedida da Lambda. Já o timeout incrementa Errors.

![Compare invocações, erros, duração e throttling de Support no mesmo intervalo.](images/dashboard.png)

*Compare invocações, erros, duração e throttling de Support no mesmo intervalo.*

```bash
aws cloudwatch describe-alarm-history --alarm-name "${SUPPORT%-Support}" --history-item-type StateUpdate --query 'AlarmHistoryItems[].[Timestamp,HistorySummary]' --output table
python3 lab.py alert
```

![O histórico preserva a transição mesmo depois de terminar a janela de um minuto.](images/history.png)

*O histórico preserva a transição mesmo depois de terminar a janela de um minuto.*

![O alarme voltou para OK. O log da notificação ainda mostra o ALARM anterior e o MessageId do SNS.](images/notify.png)

*O alarme voltou para OK. O log da notificação ainda mostra o ALARM anterior e o MessageId do SNS.*

Se o log estiver vazio, aguarde alguns minutos. Verifique o histórico do alarme, os eventos que corresponderam à regra e o grupo de logs de Notify. Confira o nome exato do alarme. O evento descreve uma mudança de estado, sem identificar o pedido do cliente. Cruze o intervalo de tempo com os logs da aplicação antes de atribuir uma causa.

### 8. Confira um diagnóstico do Amazon Q Developer

Abra uma janela vazia do VS Code e escolha **Amazon Q → Chat**. Confira se apenas o exemplo fictício está no contexto. Nunca cole credenciais, dados da conta ou conversas reais de atendimento. Experimente este prompt.

```text
Compare these synthetic cases. Give one likely cause and one verification
per case. No tools or edits.
POST /support   HTTP 200  stopReason=max_tokens  outputTokens=5
POST /support   HTTP 502  ValidationException    upstreamStatus=400
POST /denied    HTTP 502  AccessDeniedException  upstreamStatus=403
POST /support   HTTP 502  Lambda REPORT timeout  10000 ms
Nova Micro via Converse. Invalid sets maxTokens=999999.
Denied lacks bedrock:InvokeModel. Timeout precedes the SDK call.
```

![O editor mostra evidências sanitizadas. A primeira pergunta omite de propósito a instrução de espera.](images/q2.png)

*O editor mostra evidências sanitizadas. A primeira pergunta omite de propósito a instrução de espera.*

A primeira resposta sugeriu investigar a inicialização ou um gargalo antes da inferência. Eram hipóteses. Acrescente a linha que faltava e pergunte se os dados comprovam um cold start.

```text
Additional evidence: worker.py deliberately calls time.sleep(12) before
Converse. Lambda timeout is 10 s. Does this prove a cold start?
Give the root cause and one regression test in 45 words. No tools or edits.
```

![O diagnóstico melhorou. O teste sugerido chamou worker.handle, uma função que não existe.](images/q3.png)

*O diagnóstico melhorou. O teste sugerido chamou worker.handle, uma função que não existe.*

A função real é worker.handler. Um teste que aceita qualquer exceção poderia passar por causa de um AttributeError. Leia [test_deadline](tests/test_worker.py). Ele consulta o timeout do template, gera uma exceção específica no prazo simulado e confirma que o cliente do SDK não foi criado. Compare com o REPORT real da etapa 3.

### 9. Execute controles saudáveis e compare os resultados

Mantenha os arquivos dos incidentes. O comando fixed envia nove novas solicitações com o prompt normal, a rota autorizada e o limite de 125 tokens. Os arquivos fixed-* ficam ao lado da primeira rodada. Esse controle altera várias variáveis. Ele não implanta uma correção, não mede uma política real de retries e não comprova que as respostas estão corretas.

```bash
python3 lab.py fixed
python3 lab.py show fixed-short fixed-invalid fixed-timeout
python3 dashboard.py
```

![Leia a redação de cada resposta. Mesmo com a geração concluída, confira a política.](images/controls.png)

*Leia a redação de cada resposta. Mesmo com a geração concluída, confira a política.*

![Baixe o HTML novamente e abra Control comparison. Com nove observações, o p95 pelo método da ordem mais próxima é o máximo.](images/panel-4-healthy.png)

*Baixe o HTML novamente e abra Control comparison. Com nove observações, o p95 pelo método da ordem mais próxima é o máximo.*

| Métrica | Rodada com incidentes | Controles saudáveis |
| --- | ---: | ---: |
| Solicitações | 9 | 9 |
| Erros HTTP | 3 | 0 |
| max_tokens / guardrail_intervened | 1 / 1 | 0 / 0 |
| p50 do cliente | 929 ms | 500 ms |
| p95 do cliente | 10.029 ms | 1.299 ms |
| Tokens informados de entrada / saída | 885 / 201 | 297 / 470 |
| Custo ilustrativo de inferência | US$ 0,000059 | US$ 0,000076 |

Considerando tarifas ilustrativas do Nova Micro de US$ 0,035 por milhão de tokens de entrada e US$ 0,14 por milhão de tokens de saída, multiplique cada total pela tarifa e divida por um milhão. As chamadas saudáveis geraram mais texto. O painel exibe zero quando não há dados de consumo. A conta exclui infraestrutura, guardrails e consumo não informado. Confira as [tarifas vigentes](https://aws.amazon.com/bedrock/pricing/) e a fatura separadamente.

#### Opcional · Execute um cenário no seu computador

Para usar o simulador ao vivo pelo navegador, comece por um **clone local em vez do CloudShell**. Use [AWS CLI v2](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html), Python 3.10 ou superior, Git e um [perfil do IAM Identity Center](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sso.html) configurado. Siga os mesmos requisitos de acesso. Evite duplicar uma implantação ativa. As chamadas adicionais geram custos.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install boto3
export AWS_PROFILE=your-lab-profile
aws sso login
python3 lab.py deploy
python3 simulate.py
```

Abra http://127.0.0.1:8773 no navegador local. Selecione um cenário e escolha **Run one request**. Volte ao endereço inicial para outro caso. A assinatura ocorre no processo Python local. Encerre o servidor com Ctrl+C antes da limpeza. Testamos a execução real na AWS pelo CloudShell e o [adaptador do navegador](simulate.py) localmente com subprocesso simulado.

### 10. Exclua os recursos

Salve o relatório primeiro. Use a mesma conta, pasta e credenciais. O comando de limpeza verifica o ID salvo, o prefixo do nome e a tag Lab antes de excluir a stack. Se a sessão expirou, faça login novamente e volte à mesma pasta.

```bash
python3 lab.py cleanup
```

![Confira DELETE_COMPLETE em cada recurso, inclusive nos grupos de logs e papéis de execução.](images/deleted.png)

*Confira DELETE_COMPLETE em cada recurso, inclusive nos grupos de logs e papéis de execução.*

```bash
STACK=$(python3 -c 'import json; print(json.load(open(".run/id")))')
aws cloudformation describe-stacks --stack-name "$STACK" --query 'Stacks[0].[StackName,StackStatus]' --output table
aws cloudformation list-stack-resources --stack-name "$STACK" --query 'length(StackResourceSummaries[?ResourceStatus==`DELETE_COMPLETE`])'
NAME=$(echo "$STACK" | cut -d/ -f2)
aws logs describe-log-groups --log-group-name-prefix "/aws/lambda/$NAME" --query 'length(logGroups)'
```

![Nossa execução terminou com DELETE_COMPLETE, 24 recursos excluídos e zero grupos de logs correspondentes.](images/verified.png)

*Nossa execução terminou com DELETE_COMPLETE, 24 recursos excluídos e zero grupos de logs correspondentes.*

Se perder .run/id, abra o CloudFormation, confira o nome exato, a região e a tag Lab e exclua apenas a stack correspondente. Em DELETE_FAILED, consulte Events e resolva a dependência indicada antes de repetir. As métricas do CloudWatch e os traces do X-Ray expiram conforme a retenção dos serviços. Remova o clone descartável depois da verificação.

## Dicas para o exame

- **HTTP 200 com resposta incompleta.** Confira stopReason antes de mudar o timeout.
- **Requisição lenta.** Correlacione os IDs e compare a duração dos segmentos internos. O tempo do SDK pode incluir mais do que a execução do modelo.
- **Falhas diferentes com o mesmo status.** Compare a resposta da API com a exceção de origem, o REPORT da Lambda e o papel de execução.
- **Bloqueio inesperado.** Confira o guardrail aplicado e sua versão antes de atribuir a recusa ao modelo.
- **Correção sugerida.** Compare a sugestão com a função real e escreva um teste que falhe pelo motivo certo.

## Resumo

No pedido 417, o limite de cinco tokens explicou a frase interrompida. A falha de dez segundos ocorreu antes da inferência. O problema mais sutil foi uma resposta fluente que mudou o início da contagem do prazo de reembolso. Mantenha a política original ao lado do trace. Você precisa de ambos para saber se o cliente recebeu uma resposta útil.
