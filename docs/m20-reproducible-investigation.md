# M20: investigação reproduzível

Alguns commits citados nos documentos e orçamentos do M20 pertencem ao histórico de desenvolvimento e não estão neste repositório público. Os hashes dos ficheiros continuam a poder ser verificados.

Estado: **núcleo e experiência construídos; nenhum simulador foi executado nesta fase**. As cinco execuções do passo de equivalência (`docs/m20-equivalence-preregistration.md`) só acontecem depois de as salvaguardas estarem integradas e de existir a fronteira do orçamento.

## Problema

O pacote `docs/evidence/m13/g3-onset/` diz que 9149 simulações sustentam a recusa do G3, mas só três dos ficheiros estão no repositório e só um deles consta do `manifest.json`. O Studio mostrava o mesmo pacote como um resultado limpo, e qualquer verificação falhada era traduzida para «Withdrawn», o que confunde um pacote incompleto, um pacote adulterado e um simulador que mudou.

## O que existe agora

### `vv-exec investigate-status <pasta> [--reconstruction <pasta>] [--recomputed <relatório>]`

Zero execuções. Calcula o sha256 dos ficheiros presentes e compara-os com `manifest.json`. Escreve um JSON estável (`vv-investigation-status.v1`, chaves ordenadas) com dois eixos que nunca se fundem:

| Eixo | Valores |
| --- | --- |
| Integridade | `complete`, `incomplete` (n de 49 presentes e iguais), `mismatch` (lista por ficheiro) |
| Recomputação | `recomputed_by_this_build`, `attested_by_earlier_build`, `artifacts_reconstructed`, `not_reproducible_under_current_source`, `not_attempted` |

Mais: a identidade da fonte (registada contra a desta compilação), o estado da reconstrução por artefacto, e três listas: o que o pacote **afirma**, o que foi **verificado neste computador** e o que **não foi verificado** (sondagens, registos de pesquisa, replicação 30 de 30, rastos gravados, revisão humana, grau exploratório). Cada frase vem no JSON; o Studio mostra-a sem a reescrever.

Regras fixadas:

- `verification.json` não consta do manifesto: é uma **atestação sem ligação** de uma compilação anterior (vocabulário `verified_earlier_build` da plataforma), nunca uma verificação feita aqui.
- `recomputed_by_this_build` só se um relatório de `investigate-verify` indicar esta fonte nos dois lados da verificação `source`, com todas as verificações aprovadas, sobre um pacote completo.
- **Withdrawn** (`standing.state = "withdrawn"`) só com um ficheiro que contradiz o manifesto, ou uma recomputação que falhou **sobre a mesma fonte**. Uma fonte diferente explica uma diferença; não retira nada.
- Identidade: pacote = `<claim>@sha256:<sha256 do manifest.json>`; artefacto = pacote + nome + sha256 do rasto (`<pacote>/<nome>@<rasto>`).

No pacote versionado dá: integridade `incomplete` (1 de 49), recomputação `not_reproducible_under_current_source`, reconstrução `not_attempted`, standing `stated`, fonte registada `12b276cb...` contra a atual.

### `vv-exec investigate-reconstruct <pasta> --artifact <nome> --out <pasta> (--budget-reservation <id> | --derive-only) [--claim ...] [--base-case ...]`

- **`--derive-only`** (sem simulador): deriva o `case.json` em Rust pelo mesmo caminho do motor (`values_of`, `apply_parameters`, chaves ordenadas), recusa se o hash não for o do manifesto e escreve só `<out>/<nome>/case.json`. Os cinco casos de `inputs/` foram escritos assim, e os cinco coincidem com o manifesto (teste unitário com os hashes registados).
- **Com reserva**: falha fechado. Sem `--budget-reservation` recusa; com reserva válida recusa com «budget boundary not integrated» porque `EXECUTION_ENABLED` é `false`. O caminho de execução (uma aterragem pelo escritor do motor, `signals.json` por `signals::extract`, relatório de comparação) existe no código, atrás desse portão, e não foi corrido.
- Nunca escreve na pasta lida nem numa pasta que a contenha; não sobrescreve.
- Regra de comparação (a do pré-registo): `case`, `trace`, `verification` e `signals` idênticos; `run.json` com o `source_sha256` desta compilação substituído, exatamente uma ocorrência, pelo registado. O relatório (`comparison.json`, `vv-reconstruction-comparison.v1`) diz «reconstruído, não original, não é confirmação independente».
- Canais derivados (`derived.json`): o resíduo do altímetro, calculado pelos termos da verificação de rasto da alegação, rotulado derivado, fora dos ficheiros registados (não altera o `signals.json`, cujo hash tem de ficar igual).

### Studio: a jornada de investigação

A vista Investigate usa `investigate-status` (via `discovery.rs`, que passa o JSON sem o alterar). Primeiro ecrã: o enunciado, os eixos (integridade, recomputação, reconstrução; «Withdrawn» só se o motor o disser) e três linhas: **Afirmado pelo pacote**, **Verificado neste computador**, **Não verificado**. Depois: alegação, contraexemplo (valores encontrado, minimizado e registado; a legenda diz o que se moveu a partir dos números, nunca «tardio»), comportamento registado, causa, mitigações, limites (riscos e envelope) e **Reproduzir** (comandos exatos e estado esperado).

- Sem rasto: moldura vazia com «No recorded trace available in this package.», factos afirmados e hashes esperados; nenhuma curva.
- Com rasto reconstruído: canais das verificações de rasto (resíduo derivado contra o limiar de 3 m, bandeira `altimeter_rejected`, velocidade vertical R1) contra o registado, com o selo «reconstructed by build <fonte>» e o estado por ficheiro.
- O contraexemplo tem uma referência única (`#artifact=<ref>`) que abre a vista nesse artefacto. Não cria execuções na biblioteca nem usa o comando de execução do anfitrião.
- Correção: já não se traduz «uma verificação falhou» por «Withdrawn» (`discover.js`, antes `failedCheck`).
- O pacote versionado é embalado (só leitura, cópia) por `desktop/build.ps1` em `discovery/evidence/g3-onset/package`, com `reconstruction/` se existir.

## Verificação feita

- `cargo test --lib` do `exec` sobre os módulos novos (17 testes, sem simulador): estado por eixo, adulteração, regra de retirada, derivação dos cinco hashes, comparação, falha fechada.
- `tests/test_m20_investigation.py` (12 testes): pacote versionado incompleto com zero execuções e nunca retirado; um byte alterado dá `mismatch` e «Withdrawn»; texto do Studio igual ao JSON do CLI em 4 fixtures (completo sintético, incompleto, `mismatch`, reconstruído sintético); estado sem rasto sem séries; selo e estado por ficheiro; reconstrução recusada sem reserva e sem fronteira; verificação estática sem lógica de veredicto ou de hash em JavaScript; `source_sha256` do `vv-rocket` (`295a45b2...`) e crates anfitriãs inalterados.

### Referência histórica e simulador com guarda (M29)

O bloqueio dos fluxos sem prova de separação alterou ficheiros do simulador depois desta fase. A impressão digital do M20 continua registada tal como foi publicada e identifica o código que produziu os resultados do M20. O código atual tem uma verificação própria: a diferença em relação à referência tem de ser exatamente a guarda revista em `tests/fixtures/guard-since-m20-reference.diff`. Qualquer outra alteração faz falhar o teste. A suite passou de 12 para 14 testes.

## Não executado

- A suite completa do `AGENTS.md` inclui `cargo test` (simulações) e `run_campaign.py` (sementes 42, 1337, 2026): ambas correm o simulador, o que esta fase proíbe. Correram-se `cargo fmt --check` e `cargo clippy` do `exec` e os testes acima.
- Capturas de ecrã e arranque do Studio: não foram feitos (o auxiliar de isolamento está noutro ramo e esta fase não admite arrancar a aplicação). O JavaScript foi verificado com `node --check` e através do módulo puro, não numa janela.
- As cinco execuções do passo de equivalência.

## Pontos de integração com `feat/m20-budget-boundary`

- `exec/src/main.rs`: dois braços novos (`investigate-status`, `investigate-reconstruct`), uma linha de uso e um `use`.
- `exec/src/lib.rs`: dois `pub mod`.
- `exec/src/reconstruct.rs`: `EXECUTION_ENABLED` e `REFUSED_WITHOUT_BOUNDARY` passam a depender da política/reserva quando `policy.rs` existir; a verificação da reserva substitui a verificação de formato do identificador. A função `execute` é o único sítio que chama o escritor.
- `desktop/studio/src/discovery.rs` e `main.rs`: campo `evidence` em `DiscoveryPaths`, comandos `list_evidence` e `evidence_package`, campo `status` em `investigation`.
