# M20: a fronteira do orçamento no `vv-exec`

A semente histórica 42879 está bloqueada nos adaptadores Python e no motor. O modo de produto está suspenso até existir verificação da identidade dos dados distribuídos com a aplicação.

O Python reserva, o `vv-exec` verifica. `scripts/run_budget.py` continua a ser o único escritor do registo; o executável lê-o só em leitura, confere o que o comando vai fazer com o que foi reservado e marca a reserva como gasta. Assim, um erro de um agente ou da orquestração que chame o motor diretamente já não gasta sementes de investigação sem uma reserva, e as sementes protegidas continuam recusadas em todas as políticas.

## Políticas de execução

Todo o comando do `vv-exec` que simula (`run`, `equiv`, `verify`, `search`, `search-verify`, `investigate`, `investigate-verify` e o novo `land`) exige **exatamente uma** destas opções e falha fechado, com saída 3 e sem escrever nada, sem ela. Nenhuma variável de ambiente nem marca de CI escolhe uma política.

| Opção | Para quê | Limites |
| --- | --- | --- |
| `--budget-reservation <campanha>:<seq>` | Campanhas científicas, execuções exploratórias de investigação e reprodução histórica | A reserva existe no registo, cobre este comando, este plano, estas sementes e este número de execuções, e o manifesto não mudou nem está fechado. Gasta-se uma vez. |
| `--policy testing` | Testes que chamam o executável | Tabela explícita de sementes em `exec/src/policy.rs` (`TESTING_SEEDS`: 42, 1337 e 2026 do AGENTS.md, e 7400 a 16399 do teste de interrupção), no máximo 10 000 execuções por invocação. |
| `--policy product` | Discovery Lab do Studio | Suspensa. O comando devolve o código 3 antes de ler os dados da investigação. |

A política de teste escreve ao lado da saída o ficheiro `<saída>.vvpolicy.json`, com `scientific_evidence: false`. Fica **fora** da pasta da saída, porque `investigate-verify` falha com um ficheiro a mais no pacote e os hashes dos artefactos não podem mudar. `vv-exec report` recusa uma saída marcada, e `run_budget.guard_report` recusa artefactos com o ficheiro lateral ao lado ou dentro. As marcas mantêm-se após falha ou interrupção e abrangem as subpastas. A investigação também marca a pasta de trabalho parcial.

### Sementes protegidas

As listas ficam onde cada comando já as aplicava: o planificador, o analisador de afirmações (que junta `INVESTIGATION_PROTECTED`) e o `land` (`ROCKET_PROTECTED`). Por cima, todas as políticas recusam a união de `ROCKET_PROTECTED`, `GROUND_PROTECTED` e `INVESTIGATION_PROTECTED`, antes de ler o registo. Em consequência, a reprodução do M14 com as sementes 50000 a 59999 (`search-verify`) já não tem via de execução pelo `vv-exec`: nenhum manifesto pode reservá-las e as políticas recusam-nas.

A tabela de testes é disjunta de todas as listas protegidas e de todos os `budgets/*.json` (testes em Rust), e `run_budget.py` recusa em qualquer manifesto sementes da tabela de testes (lida de `exec/src/policy.rs` em HEAD) e 80904 a 80983.

## Como a reserva é verificada

O Python escreve, por reserva, uma linha do registo com `intent`: o comando, o hash do plano e os intervalos de sementes. O identificador é `<campanha>:<seq>` (`Reservation.id`). O `vv-exec`:

1. encontra o registo a partir do diretório de trabalho, subindo até ao `.git` mais próximo (num `.git` que é ficheiro, segue `gitdir` e `commondir`), sem correr o git e sem variáveis de ambiente: `<git-common-dir>/vvlab-budget/`, partilhado por todas as worktrees. Os adaptadores fixam o diretório de trabalho de quem lança;
2. valida o registo como o Python: cadeia de hashes, totais acumulados e registo de ponta. Qualquer anomalia recusa;
3. confere comando, hash do plano, número de execuções (exato para `land`, no mínimo para os outros comandos, cujo número é um limite superior) e que as sementes do comando estão dentro das reservadas;
4. confere que `budgets/<campanha>.json` na worktree tem o hash guardado na reserva e não está fechado;
5. cria `<campanha>.consumed.<seq>` com `create_new`. Uma segunda tentativa, mesmo para o mesmo plano e a mesma saída, precisa de outra reserva. Uma interrupção após a criação do marcador consome a reserva inteira.

Hash do plano por comando: `run`, `verify` e `equiv` usam o `plan_sha256` do motor (`vv-exec plan`); `land` usa o sha256 de `vv-land.v1`, do sha256 do caso e da semente; `search` e `search-verify` usam o sha256 do sha256 da especificação e do sha256 do caso base; `investigate` e `investigate-verify` usam o sha256 da afirmação.

Uma reserva que ninguém gastou, por exemplo de um processo interrompido, **continua a contar** no orçamento: o registo nunca devolve execuções.

## `vv-exec land`: a porta de entrada de uma só execução

`vv-exec land <caso.json> --seed <n> --output <pasta>` chama `landing_run::write_landing` no próprio processo, a função de `vv-rocket land`. Os quatro artefactos e o `source_sha256` são os do simulador congelado (um teste compara bytes com a chamada direta); nenhum código do simulador mudou. A saída e os códigos de saída seguem os do `vv-rocket land` (2 quando um requisito ou invariante falha).

## Adaptadores

`scripts/rocket_adapter.py`, `scripts/landing_adapter.py` e `scripts/sim_adapter.py` são a única entrada em Python para simulações; um lint em `tests/test_run_budget.py` recusa em ficheiros novos de `scripts/` cadeias de texto com `vv-rocket`, `vv-ascent` ou o nome de um anfitrião de domínio (lista de exceções com razões para os ficheiros existentes, que são testes, referências ou campanhas anteriores).

- `LandingAdapter(research=<campanha>)` reserva uma execução e chama `vv-exec land --budget-reservation`. Sem `research` corre como antes, por `vv-rocket land`, e continua a recusar sementes protegidas.
- `GroundVehicleAdapter(research=<campanha>)` reserva antes do `vv-lab`. O simulador terrestre não verifica a reserva: é só o lado do Python.
- Os identificadores de execução e os artefactos não mudam: os identificadores usam o sha256 do `vv-rocket`, como antes.
- `RocketAdapter` (corpo rígido) não tem sementes e não foi alterado.

## Resíduos e decisões

- **Comandos escritos à mão para o simulador** (`vv-rocket land`, `vv-ascent`, anfitriões) continuam a existir, e o `vv-rocket land` não tem proteção de sementes própria, até uma re-fixação do simulador autorizada à parte. O lint só vê ficheiros de `scripts/`.
- A reprodução histórica de `docs/evidence/m14` com sementes protegidas deixa de ser possível pelo `vv-exec`.
- Os manifestos dos anfitriões de domínio (`desktop/domain-*/domain.json`) não foram alterados (anfitriões congelados) e não incluem os intervalos 81000 a 81999 e 80904 a 80983: o Studio recusa só as listas antigas. Ver [m20-seed-protection.md](m20-seed-protection.md).
- `converge` não usa sementes e não foi submetido a política.
- `m14_benchmark.py` e `m14_fragility.py` chamam o `vv-exec` sem política: falham fechados até serem migrados.
- Identidades dos executáveis: [m20-engine-identity.md](m20-engine-identity.md).
