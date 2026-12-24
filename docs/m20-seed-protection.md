# M20: proteção das sementes do candidato G3

## Porquê

Por decisão do responsável de 2026-11-25, dois intervalos de sementes passam a ser recusados por todas as proteções do `vv-exec`, do mesmo modo que a reserva M13 (44000 a 44999):

| Intervalo | Razão |
| --- | --- |
| 81000 a 81999 (inclusive) | Bloco que chegou a ser candidato confirmatório do G3 (81000 a 81919), retirado por causa de fluxos já expostos, mais 81920 a 81999, inadequadas. Protegido, **mas não é** uma atribuição confirmatória nem de substituição aprovada, e não é uma reserva de recurso. |
| 80904 a 80983 (inclusive) | Reserva que chegou a ser candidata do G3, também retirada. Protegida, sem atribuição aprovada. |

A proteção só impede execuções. Não aprova, não atribui e não reserva estas sementes para nenhum protocolo.

## O que mudou

- `exec/src/seeds.rs`: os dois intervalos entram em `ROCKET_PROTECTED` e em `GROUND_PROTECTED` (a reserva M13 já estava nas duas; o mesmo precedente aplica-se). Todos os intervalos anteriores ficam como estavam. O formato literal `Protected { start, end, reason }` mantém-se, porque `scripts/run_budget.py` o analisa.
- `exec/src/investigate.rs`: os dois intervalos entram em `INVESTIGATION_PROTECTED`, ao lado da reserva M13 e da divisão M14 gasta.
- Testes novos ou ajustados: `exec/src/seeds.rs` (todas as listas recusam os dois intervalos, nos extremos e no interior, e aceitam os vizinhos; intervalos, listas e espaços derivados que os toquem são recusados; as razões dizem que não é atribuição), `exec/tests/engine.rs` (o planificador do foguetão), `exec/tests/ground.rs` (o terrestre) e `exec/tests/investigate.rs` (`Claim::parse` recusa os dois intervalos em cada uma das três reservas de sementes de uma investigação).

O âmbito permitido da alteração é só este. `crates/vv-rocket`, `crates/vv-ascent`, os anfitriões de domínio e `desktop/**` não foram tocados por ela. Mais tarde, a suspensão das execuções científicas alterou ficheiros do simulador e dos anfitriões; as secções abaixo descrevem só a alteração das sementes, não a versão atual.

## Identidades do `vv-exec`

Construção: `cargo build --release --manifest-path exec/Cargo.toml`, `rustc 1.99.0 (b940084d7 2026-09-28)`, Windows, na mesma worktree (`D:\vvwt\seeds`) antes e depois. O hash depende do caminho de construção (linhas de depuração).

| Estado | sha256 de `exec/target/release/vv-exec.exe` |
| --- | --- |
| Antes (`bec7b3f`) | `a61692165f5368a6b897ba0f531fa94b160522fd488528164aae93d4e8a33ee6` |
| Depois | `bc3f2e54f9467d27fdcc0f17a163b4d7017ec25d9d36c24b1373aa3b7e3d7eac` |

O `source_sha256` dos domínios (`vv_rocket::source_sha256`, `vv_ascent::source_sha256`) era então calculado só sobre ficheiros de `crates/vv-rocket` e `crates/vv-ascent`, que esta alteração não mudou; ficou idêntico nessa altura. A versão atual inclui também `src/stream_guard.rs` e tem outro valor, por causa da suspensão posterior. Nenhum artefacto de evidência guarda o hash do binário `vv-exec`, por isso nenhuma linha de base de evidência muda e nada foi regenerado.

## O que não muda nem se redefine

- A comparação de 542 valores do M19.1 **não** é redefinida por esta alteração. O seu impacto, se existir, é objeto de um registo à parte.
- A exposição histórica de números aleatórios dos fluxos das sementes 44000, 44128 e 44804 continua documentada no candidato G3; proteger estes intervalos não a apaga nem a altera.
- Os manifestos `desktop/domain-*/domain.json` embebem as listas de sementes protegidas nos anfitriões de domínio, que estão congelados, e os testes dos anfitriões fixam essas listas. **Não foram alterados**: o Studio, que usa os anfitriões, continua a recusar só as listas antigas. O `vv-exec` (planificador, `run`, `investigate`) recusa os intervalos novos. Fechar esta diferença exige uma decisão e uma reconstrução dos anfitriões, fora do âmbito desta alteração. O teste de coerência da reserva M13 em `exec/src/seeds.rs` continua a exigir que os manifestos dos anfitriões concordem com ela.

## Verificação

`cargo fmt --check`, `cargo clippy --all-targets -- -D warnings` (raiz e `exec`), `cargo test` (raiz e `exec`), `python -m unittest discover`, `cargo build --release` e `python scripts/run_campaign.py --seeds 42,1337,2026 --output-root runs/campaign`. Nenhum simulador correu com sementes protegidas.
