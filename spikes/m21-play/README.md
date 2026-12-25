# Travessia do Sal

O código passou para [Explore](../../desktop/studio/ui/explore/index.html), no Studio. O antigo index.html encaminha para a mesma versão. O ficheiro abre diretamente no navegador e não necessita de servidor.

Escolhe o rover, o ambiente e uma missão ou exploração livre. Carrega em «Iniciar sessão». Usa as setas ou os botões. Um clique substitui o destino atual. «Acrescentar pontos» permite criar uma fila com até 12 pontos. «Remover último» encurta o percurso. O modo assistido compensa o vento e o autónomo segue a fila. A falha de tração imobiliza o veículo até a desligares.

A gravação começa com a sessão. Seleciona um evento para ver o estado nesse instante. Podes percorrer o registo, alterar a velocidade ou regressar ao último estado com «Retomar controlo». «Guardar sessão» descarrega um ficheiro JSON. «Abrir gravação» permite revê-lo em modo de leitura. Uma nova sessão ou o fecho da página apaga o registo em memória. O limite é de 12 000 instantes lógicos, incluindo comandos.

## Integração

O Studio abre a vista isolada em «Explore» ou «More». A interface não invoca o motor Rust, não lê ficheiros de missões e não usa o perfil instalado. Os dois ambientes são variações da mesma paisagem fictícia com percursos diferentes. O rover de carga tem um passo menor. A posição e a distância são unidades ilustrativas.

`Session.create(config, adapter)` recebe um adaptador de movimento com `step(state, direction)`. Apenas o adaptador ilustrativo está ligado. A reprodução consulta amostras guardadas e nunca chama esse método. `record()` projeta eventos, parâmetros, canais e tempo no formato de leitura de `modelOf` do Studio. Não constitui um pacote científico vv-run.v1. A [vista 3D do M22](../../docs/m22.md) permite investigar os estados de cada evento sem criar conclusões de segurança ou registos na biblioteca. A integração futura com o motor real requer autorização no anfitrião, telemetria aprovada e correspondência explícita entre comandos e instantes.

## Verificação

A partir da raiz do ramo de integração, com Node.js e Chromium do Playwright disponíveis:

```sh
node --test spikes/m21-play/*.cjs
python -B desktop/studio/tests/m21_explore.py --out <pasta-de-capturas>
```

O segundo teste usa o ficheiro local em dois tamanhos e a interface do Studio com serviços fictícios. Verifica a leitura dos eventos e canais pelo modelo do Studio.
