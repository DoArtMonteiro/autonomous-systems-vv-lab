# M20: pré-registo do passo de equivalência histórica do G3

Estado: **rascunho de trabalho, nada foi executado**. Este texto fixa, antes de qualquer execução, o que se vai reconstruir, como se compara e quando se pára. A execução exige a autorização do responsável depois de as salvaguardas estarem integradas; nenhum comando de simulação foi corrido para o escrever (nem `vv-rocket`, nem `vv-exec run`, `investigate`, `land` ou `replay`, nem campanhas), e nenhuma saída pseudoaleatória foi gerada para sementes protegidas.

## Decisão de 16/12/2026

Execução bloqueada. No ciclo SplitMix64, a fonte 9 de 57515 começa duas posições depois da fonte 7 de 42879. Assim, a terceira posição do altímetro coincide com a primeira dessa fonte de velocidade GNSS. A faixa 50000 a 59999 permanece protegida. A coincidência de posições não prova que os dois resultados tenham sido observados. Não se pode autorizar o pedido por simples comparação de sementes. Exigem-se decisão explícita sobre a sobreposição, validação do conjunto completo de fluxos, isolamento e reserva única para cinco execuções. Uma semente diferente não reproduz o caso histórico. Até lá, apenas a derivação das entradas é admissível.

## Finalidade

Reconstrução histórica, não confirmação. O pacote `docs/evidence/m13/g3-onset/` (`investigation.json`, `manifest.json`, `verification.json`) guarda os sha256 de 49 ficheiros, dos quais só três estão no repositório. A reconstrução pergunta se, com o código atual, os cinco artefactos documentados da semente 42879 se escrevem com os mesmos bytes (onde a construção o permite) que os registados. Um resultado igual mostra que o caminho de simulação v1 não mudou para estas cinco entradas; **não** é confirmação independente do contraexemplo, do mecanismo nem da refutação do G3, porque usa o mesmo código-fonte, o mesmo motor de escrita e a mesma semente. Um resultado diferente é um achado sobre a história do código, não sobre o simulador atual.

## Os cinco artefactos

Fonte: `investigation.json`, campo `artifacts` (esquema `vv-investigation.v1`, motor `vv-exec 0.12.0`). Todos usam a família `claim`, a semente **42879** (dentro de 42000 a 42999, discovery do M13; fora dos intervalos numéricos, mas com sobreposição de fluxos protegidos) e o caso base `exec/cases/m13/g3-registered.json` (sha256 `4f30b680...`). O vetor `q` está na rede inteira de 2^32 passos: `valor = baixo + (alto - baixo) * q / 2^32`, com o início arredondado ao quantum de 0,01 s.

| Artefacto | `q` (início, magnitude) | Valores | Aplicado |
| --- | --- | --- | --- |
| `registered` | 0; 1717986918 | 0,0 s; 14,999999997671694 | nada |
| `counterexample` | 3502883; 810677553 | 0,02 s; 9,71876441151835 | nada |
| `twin` | 0; 810677553 | 0,0 s; 9,71876441151835 | nada |
| `mitigation-threshold-1m` | 3502883; 810677553 | 0,02 s; 9,71876441151835 | `mitigation:threshold-1m` (`/controller/gains/altimeter_residual_threshold_m` = 1,0) |
| `mitigation-threshold-2m` | 3502883; 810677553 | 0,02 s; 9,71876441151835 | `mitigation:threshold-2m` (mesmo ponteiro = 2,0) |

**Sobre o «gémeo» (`twin`).** É o contraexemplo com o parâmetro mais necessário trazido de volta ao valor registado. O código (`exec/src/investigate.rs`, ao construir `artifacts`) escolhe o parâmetro com maior necessidade, com desempate pelo menor índice. As duas necessidades são 30 de 30, logo o escolhido é `onset_s` (índice 0): início 0,0 s e magnitude do contraexemplo. Confirmado pelo `q` guardado (0; 810677553) e pela descrição «Counterfactual twin: the counterexample with onset_s at its registered value». Não é um par de sementes; a semente é a mesma nos cinco.

Hashes registados em `investigation.json` (`artifacts.<nome>.files`):

| Artefacto | `case.json` | `run.json` | `signals.json` | `trace.json` | `verification.json` |
| --- | --- | --- | --- | --- | --- |
| `registered` | `9d8b68ad3ff51f22355a859717fbf45dba32118e5e03ca4defff24dd021a7117` | `f2632c149617c42e78fbbc9fa00ada4c1a77a07b422edffc19778d5eea3315f7` | `f30b458e4f0d236144c739a61a9b553dbba3380cfe94f7fccc8d669b28d8a22d` | `4fbebac14bddbc08ac6e7681befee40eb415f9a332828ca0aff552ee35f85cc5` | `56a148715df99a81d312dacdd20d2356a862f4a5a73f8b3ed8926ed1a6db3af7` |
| `counterexample` | `59c126608f526a726dd20877683c8e7f07b62b31300ab30ba60941038949ed24` | `9066983fe9476d48df3b73cb15cfbc42a2db3b8c386ad065883e559d0b40b381` | `fd043c3ff081693d9bbf890ebc4f20a34cfba99f08c7da3b2fc22185c1fee568` | `0f30dcd293fae0858cf9a442c5e00a9ab19fcde0d59e9599e64d138c126586a7` | `6330bb729874e840fb50f22d3b0e11fdbddad1211868e4b71dcdf386f4ec6ab5` |
| `twin` | `e2fefc5f0ad6508936c83f3e1ba4eb0f83c34a78646d9e248971ebc37107230b` | `240ef1b8ab0e797e85132e9d57157913f396f104774e0e2d8c28c972324a6693` | `4604b579f7388a791606ee76cdde6134957c21b036011896dbf9686afc94baa7` | `34293f55bd5974bced1c21f51c79d8f4c349511f140b55ca340aaebf10f06d5a` | `44a74366e0bcf3a17232a20cda140751e6f21eb62b692bb13863bdc45d4a32a0` |
| `mitigation-threshold-1m` | `d8d43ed580e84907ce37f501bba0a548d28818f2fbbf4a6b9c55a60da5620aec` | `a85a052cdf5fd04b0aea9f4927e7b67867f2acc7b04aa943111624232ddd2b5b` | `8265ce4a81509a7f99fbd078b9f2fdb8ecbda2e124ffe60c9ccc6d1d44ad5bdc` | `d4e86bc06f62f86632a16a9c582cad5e7636f156484f8e6fc246b56ef17e6936` | `342312a023db33b55b9040863989af45dcfe573990630cf9bbe5350301e0cf01` |
| `mitigation-threshold-2m` | `3bd4fb60a06dee92ce8c086d785108b6368031e3a8c1e83fbdee09c64a7e0d6c` | `d290b7adcba1072acda136f0c2cffb949646dfbd793909abe6764818f20acaf5` | `cd58775cf5b511e2237d9997f5374ffbbaad77e4db670572f409c5c58be13fa9` | `062afc0b5ad787092484451bc4c64d7b3e82fa43dab72f8c8281bab9d3ee1360` | `2ba5303e923055ab8f010d49b1a2dda906eb43ed4c8194835a3bb551e848a760` |

## Resultados da reconstrução sem execução

### Entradas do pacote contra o repositório (`bec7b3f`)

Hash do blob com fins de linha LF (`.gitattributes` fixa `eol=lf` para `*.json`; a variante com CRLF não coincide e não é a usada).

| Entrada | Caminho no repositório | Resultado |
| --- | --- | --- |
| `claim.json` | `exec/claims/m13/g3-onset.json` | igual |
| `base-case.json`, `challenge/base-case.json` | `exec/cases/m13/g3-registered.json` | igual (ambas as entradas) |
| `families/*.json` (8 ficheiros) | `exec/cases/m13/family-*.json` | os 8 iguais |
| `investigation.json` | `docs/evidence/m13/g3-onset/investigation.json` | igual |

### `case.json` dos cinco artefactos

O `case.json` escrito é a cópia byte a byte do caso de entrada (`landing_run::write_landing` copia `case_bytes`), logo o seu sha256 depende só da derivação, não do simulador. Derivada sem simulador e comparada com o hash registado: **os cinco coincidem**, por isso os cinco são reconstruíveis exatamente.

| Artefacto | Hash derivado = registado |
| --- | --- |
| `registered` | sim |
| `counterexample` | sim |
| `twin` | sim |
| `mitigation-threshold-1m` | sim |
| `mitigation-threshold-2m` | sim |

Receita (o script não está no repositório; o que importa fica aqui):

1. Ler o caso base (`g3-registered.json`) e analisá-lo como valor JSON.
2. Para as mitigações, substituir o valor do ponteiro de cada `override` da alegação (`exec/claims/m13/g3-onset.json`).
3. Calcular os valores dos dois parâmetros a partir de `q` (fórmula acima, `f64`, o início arredondado a 0,01 com `round` que afasta do zero nos meios) e escrevê-los nos ponteiros `/faults/0/start_s` e `/faults/0/magnitude`, como números de vírgula flutuante.
4. Serializar com as **chaves ordenadas alfabeticamente** (o `serde_json` do `vv-exec` não tem `preserve_order`, por isso a ordem do ficheiro base não se mantém: o `registered` não é igual byte a byte ao ficheiro base, porque a magnitude é 14,999999997671694 e não 15,0, e as chaves vêm ordenadas), indentação de 2 espaços, `": "` como separador, sem escape de caracteres não ASCII e um LF final.
5. sha256 dos bytes.

Os valores têm de ser os de `findings.counterexample.minimised` e `registered`, guardados em `investigation.json` (início 0,02 e magnitude 9,71876441151835; 0,0 e 14,999999997671694).

### O que o código-fonte muda entre o pacote e hoje

- `source_sha256` do `vv-rocket`: o pacote tem `12b276cb182b62ee3ecda602fe5f82edec2f40163afddaa12513fdc54edcbc05`. Recalculado em Python sobre os blobs (a função de `crates/vv-rocket/src/lib.rs`: nome, byte 0, conteúdo com `\r\n` trocado por `\n`, byte 0, para cada um dos 20 ficheiros listados): `12b276cb...` em `3962482` e `295a45b26370e0390294b5a1cdbe975e7b8d0b77cbb7e07d4c2fae76a8612976` em `bec7b3f` e em `04de572`.
- Entre `3962482` e `bec7b3f` só mudou `crates/vv-rocket/src/landing_model.rs` (commits `3baa1c1` e `04de572`), além de testes. O diff acrescenta o esquema `vv-rocket-landing.v2` e `check_exploratory`; `prepare_landing` passa a ramificar por esquema, e `prepare_unpinned` aceita também v2. Um caso v1 (os cinco são `vv-rocket-landing.v1`) continua a seguir `check_registered`, que não mudou; `sensors`, `controller`, `sim`, `verify` e as demais fontes têm blobs idênticos.
- Entre `10e6ed7` (commit que acrescentou o pacote) e `bec7b3f`, em `exec/src`, só mudaram `investigate.rs` (função nova `compare_packages`), `main.rs` (comando `investigate-compare`) e `seeds.rs`. `signals.rs` e `domain.rs` não mudaram; `exec/Cargo.lock`, `exec/Cargo.toml` e `rust-toolchain.toml` também não. O commit exato do `vv-exec` que gerou o pacote não está registado; `10e6ed7` é a referência mais próxima.
- Os ramos de salvaguarda inspecionados (`feat/m19-run-budget`, `feat/m19-studio-isolation` e os ramos M19 e M19.1 locais) não alteram `crates/vv-rocket`, `exec/src`, `exec/Cargo.*`, `exec/cases`, `exec/claims` nem `rust-toolchain.toml` em relação a `bec7b3f`.

Isto assenta em leitura de diffs. **Não está demonstrado por execução** que as saídas coincidam; é o que o passo vem testar.

## Dependências por construção

| Ficheiro | Depende de `source_sha256`? | Esperado |
| --- | --- | --- |
| `case.json` | não (cópia do caso de entrada) | idêntico; o hash é verificado **antes** de correr (porta, ver abaixo) |
| `trace.json` | não o embute | idêntico se o caminho v1 não mudou |
| `verification.json` | não o embute | idêntico se o caminho v1 não mudou |
| `signals.json` | não; é derivado só de `trace.json` e `verification.json` por `signals::extract` (`exec/src/signals.rs`), sem simulação | idêntico se os dois anteriores o forem e `signals.rs` não mudou |
| `run.json` | **sim**: `manifest_for` (`landing_run.rs`) grava `source_sha256` | difere por construção num só campo; os outros campos (esquema, nome, semente, política, hashes de `case`, `trace` e `verification`, resumo, resultado, vereditos) devem ser iguais |

O `run.json` original não existe; só o seu hash. A comparação operacional é, portanto: no `run.json` novo, o valor de `source_sha256` aparece exatamente uma vez; substituí-lo (mesmo comprimento, 64 hexadecimais) pelo valor registado `12b276cb...` e calcular o sha256; tem de ser igual ao `run.json` registado. Como o `run.json` embute os sha256 de `case`, `trace` e `verification`, esta regra verifica também o resumo e o resto do manifesto.

## Plano de execução

**Orçamento e autorização.** Exatamente **5** execuções do simulador, **uma por artefacto**, semente **42879**, depois de as salvaguardas estarem integradas e com autorização expressa do responsável. Nenhuma repetição, nenhuma amostra extra, nenhuma outra semente.

**Comando.** A forma exata fica por fixar quando a fronteira do orçamento estiver integrada; tem de passar por ela. Requisitos já decididos:

1. Cada execução recebe diretamente o `case.json` pré-derivado e verificado (cinco ficheiros), com a semente 42879. Não se passa por `Session::new` nem por `investigate`: `check_cases` valida casos com as sementes de avaliação e de regressão da alegação (43000 e 43500), o que excede «uma semente». O escritor canónico é `landing_run::write_landing`, o mesmo que `vv-rocket land` e que `write_artifacts` do `vv-exec` usam.
2. `signals.json` não vem do simulador: `write_landing` escreve quatro ficheiros. Tem de ser derivado do diretório escrito com `signals::extract`, sem segunda simulação. Hoje o `vv-exec` não tem comando para isso (ver decisões em aberto); até haver, `signals.json` fica «não tentado».
3. Diretório de saída **novo**, nunca em `docs/evidence/m13/`, sem um componente chamado `runs` (`guard_output` recusa-o) e que não exista (o escritor nunca sobrescreve). Proposta: `docs/evidence/m20/g3-onset-reconstruction/artifacts/<nome>/`.
4. Proibidos como verificação posterior, porque voltam a simular: `vv-rocket replay`, `vv-exec investigate-verify`, `equiv`. A comparação é só por sha256 dos ficheiros escritos.
5. Pré-condições, todas verificadas e registadas antes da primeira execução: (a) o commit de execução é anotado e os ficheiros do `vv-rocket`, `exec/src/signals.rs` e `exec/src/domain.rs` têm os mesmos blobs que em `bec7b3f` (senão, ler primeiro o diff novo); (b) o `source_sha256` recalculado em Python sobre os blobs desse commit coincide com o que o binário grava; **`295a45b2...` não é um valor fixo**, é o de hoje; (c) o sha256 do binário, a versão do `rustc` e o comando de compilação ficam registados; (d) o hash de cada `case.json` pré-derivado é igual ao registado (porta de entrada).

**Ordem fixa** (decide quais ficam «não tentados» se se parar): 1. `registered`, 2. `counterexample`, 3. `twin`, 4. `mitigation-threshold-1m`, 5. `mitigation-threshold-2m`.

## Regra de comparação (fixada antes de correr)

Por artefacto, depois da respetiva execução:

- `case.json`: sha256 igual ao registado (já garantido pela porta).
- `trace.json`, `verification.json`, `signals.json`: sha256 igual ao registado.
- `run.json`: regra da substituição de `source_sha256` acima.
- Resultado do artefacto: **igual** só se os cinco ficheiros cumprirem a regra; qualquer diferença é **diferente**.

## Regra de paragem

- Se alguma entrada não for reconstruível exatamente (hash do `case.json` derivado diferente do registado), esse caso **não se corre**. Hoje os cinco são reconstruíveis.
- Se um ficheiro relevante de um artefacto diferir, **para-se**: não se corre nenhum artefacto seguinte, preserva-se tudo o que foi escrito (incluindo o diretório do artefacto que difere), e reporta-se.
- Distinguir sempre **não tentado** (a execução nunca começou por paragem ou porta) de **falhado** (começou e o resultado não cumpriu a regra) e de **erro** (a execução não terminou). Um erro não se repete sem nova autorização.
- Causas a considerar antes de qualquer reexecução, e que exigem autorização nova: diferença de código-fonte (`landing_model.rs`), linha de comandos contra processo (o pacote veio do `vv-exec 0.12.0` em processo; a equivalência entre ambos só foi verificada numa amostra pequena, ver `docs/m14-evidence-robustness.md`), cadeia de ferramentas ou biblioteca C (a plataforma de geração do pacote não está registada), código de `signals.rs`. Desambiguar, por exemplo compilando `3962482`, não está autorizado por este pré-registo.

## Etiquetagem

Tudo o que a execução escrever é **reconstruído, não original**. Cada diretório e relatório indica a identidade de código alterada de forma explícita (`source_sha256` do pacote contra o de execução), o commit, o binário e a data. Nada se escreve em `docs/evidence/m13/`, e nada se apresenta como confirmação independente ou como nova evidência sobre o G3.

## O que continua por verificar

- **`probes.jsonl`** (9149 sondagens, sha256 `0d226ec1...`): não existe em nenhum lugar pesquisado. Os 9149 resultados só se refazem a partir de uma nova investigação completa, que este passo não inclui nem autoriza.
- **Registos de pesquisa e re-desafios**: `challenge/evaluations.jsonl`, `challenge/search.json`, `challenge/spec.json` e os quatro ficheiros de cada um de `rechallenge/threshold-1m` e `rechallenge/threshold-2m`. Os `base-case.json` dos re-desafios não foram reconstruídos nesta fase.
- **A replicação 30 de 30** do contraexemplo (`findings.counterexample.replication`) e as análises de atribuição, mecanismo, envelope e mitigações: dependem de sementes e execuções que este passo não repete.
- **Ficheiros originais dos cinco artefactos** (`run.json`, `signals.json`, `trace.json`, `verification.json`): não existem; só os hashes. A reconstrução compara-se com hashes, nunca com o conteúdo.
- Pesquisa no disco (só leitura, por nome, pelos hashes do manifesto): `docs/evidence/m13/g3-onset/` e a pesquisa de blobs no repositório encontraram 12 das 49 entradas, todas entradas do pacote (alegação, caso base, oito famílias, `investigation.json`) e nenhuma saída; 5 são deriváveis (`case.json`); **32 não foram encontradas** (20 ficheiros de `run`, `signals`, `trace`, `verification` dos cinco artefactos; `probes.jsonl`; 3 de `challenge/`; 8 de `rechallenge/`). Pesquisados: o repositório principal e todos os worktrees de apoio, a pasta de descargas, a biblioteca do laboratório, cópias de recuperação, áreas temporárias de sessões e os restantes diretórios de projetos; todos os objetos de blob do repositório com 200 bytes ou mais foram refeitos em sha256. **Não pesquisados**: os dados de aplicações em `AppData` do utilizador (por exemplo, dados do Studio) e arquivos comprimidos (`.zip`, `.gz`) por dentro.

## Decisões em aberto para o responsável

1. **Escrever `signals.json`.** Opções: um comando novo e mínimo no `vv-exec` que aplica a mesma sequência de `write_artifacts` (caso derivado, escritor canónico, `signals::extract`) a um caso e semente dados; ou usar `vv-rocket land` cinco vezes e extrair os sinais por outro caminho. Recomendação: a primeira, com a porta do hash do `case.json` incorporada, porque mantém o caminho do código que gerou o pacote.
2. **Guardar a derivação** (script Python e os cinco `case.json`) no repositório, com os testes, ou só a receita deste texto.
3. **Diretório de saída** e quem faz o commit do que a execução escrever.
