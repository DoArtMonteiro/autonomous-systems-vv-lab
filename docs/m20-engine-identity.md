# M20: identidade do `vv-exec` antes e depois da fronteira do orçamento

Registo das identidades do executável `vv-exec` nas duas alterações autorizadas pelo responsável em 2026-11-25: a proteção dos intervalos 81000 a 81999 e 80904 a 80983 ([m20-seed-protection.md](m20-seed-protection.md)) e as políticas e a verificação de reservas ([m20-budget-boundary.md](m20-budget-boundary.md)). Nada foi regenerado: a evidência histórica fica como estava.

## Identidades

Construção: `cargo build --release --manifest-path exec/Cargo.toml`, `rustc 1.99.0 (b940084d7 2026-09-28)`, Windows, sha256 de `exec/target/release/vv-exec.exe`.

| Estado | Worktree de construção | sha256 |
| --- | --- | --- |
| Antes: `main` em `bec7b3f` | `D:\vvwt\seeds` | `a61692165f5368a6b897ba0f531fa94b160522fd488528164aae93d4e8a33ee6` |
| Proteção do G3: `02f27f0` | `D:\vvwt\seeds` | `bc3f2e54f9467d27fdcc0f17a163b4d7017ec25d9d36c24b1373aa3b7e3d7eac` |
| Fronteira do orçamento: fontes de `exec/` do commit `3c2e6c3` | `D:\vvwt\boundary` | `6d3b30ff35a1a7c5dad59940ecb7f94b5ddb7465a85075e677003af0eb641dfc` |

As três construções são de worktrees diferentes. Não se testou se o caminho de construção entra no hash (as linhas de depuração fazem-no plausível), por isso só se comparam as duas primeiras entre si; a terceira difere de qualquer modo, porque as fontes mudaram.

## O que não mudou

- `vv_rocket::source_sha256()`, que o `vv-exec` escreve em todos os planos, pacotes e `run.json`, é `295a45b26370e0390294b5a1cdbe975e7b8d0b77cbb7e07d4c2fae76a8612976` no executável antigo e no novo. Medido com `vv-exec plan exec/examples/m12-dev-throughput.json` em ambos: o `source_sha256` coincide, e o `plan_sha256` também. Nenhum ficheiro de `crates/vv-rocket` nem de `crates/vv-ascent` foi tocado, e o comando `land` chama a mesma função que `vv-rocket land`.
- O `vv-rocket` construído nesta worktree tem sha256 `70dd1785b08f2ce85b5758726b36d9252bf8f21ad84d569ff3184643b63961f9`.

## Onde um hash do `vv-exec` poderia estar fixado

Procurou-se em `exec/benchmarks`, `scripts`, `exec/tests`, `docs`, `docs/evidence`, `.github/workflows` e `desktop/studio/src/discovery.rs` (`check_engine` só verifica que o ficheiro existe).

- Nenhum teste, script, documento ou fluxo do CI fixa o hash do executável, por isso não há nada a atualizar.
- `docs/evidence/m14/*/results.json` guardam `exec_sha`, e `scripts/m14_benchmark.py` escreve `vv_exec_sha256` quando corre: são registos do executável que produziu cada resultado, não afirmações sobre o atual. Ficam como estão; o executável de então já não é este.
- Os pacotes de investigação guardam a versão do motor (`vv-exec 0.12.0`) e o `source_sha256` do simulador, não o hash do executável.
