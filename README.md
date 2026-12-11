# Controle de velocidade de um MIT com Arduino, inversor CFW300 e PID

Trabalho da disciplina de **Máquinas Elétricas II** da Universidade Federal de Ciência e Inovação do Rio de Janeiro (UFCIRJ), *campus* Angra dos Reis, orientado pelo Prof. Gleydson dos Santos Neves.
Autores: Giovanna Ferreira Glatthardt e Heitor Lopes Brasil.

Este repositório reúne os arquivos do sistema e explica como usá-los. A análise dos ensaios está no relatório, em [`docs/relatorio.pdf`](docs/relatorio.pdf).

---

## O problema

A velocidade de um motor de indução trifásico (MIT) depende da frequência da tensão aplicada ao estator. Para uma frequência fixa, porém, ela não é constante: quando se aplica carga no eixo, o motor precisa produzir mais conjugado, o escorregamento aumenta e a velocidade cai. Na curva conjugado × velocidade abaixo, o ponto de operação passa de *n*₁ para *n*₂ quando o freio fica mais forte.

<p align="center"><img src="docs/img/curva_conjugado.png" width="520"></p>

O inversor de frequência permite mudar a frequência aplicada ao motor, mas, sozinho, ele não sabe que a velocidade caiu.

## A solução

Para manter a velocidade constante, é preciso **medir** a velocidade real do eixo e **corrigir** a frequência sempre que ela se afastar do valor desejado. Isso é feito em malha fechada:

- a **medição** é feita por um sensor óptico, um Arduino e dois circuitos de condicionamento, que entregam ao inversor um sinal de 0 a 10 V proporcional à velocidade;
- o **controle** é feito pelo próprio inversor WEG CFW300, que tem um controlador PID interno. Ele compara a velocidade medida com o setpoint e ajusta a frequência pedida ao motor.

<p align="center"><img src="docs/img/diagrama_geral.png" width="720"></p>

### Medição da velocidade

Quatro fitas reflexivas coladas no eixo fazem o sensor óptico gerar quatro pulsos de 24 V por volta. Um divisor de tensão reduz esses pulsos para cerca de 4,2 V, e um filtro RC atenua o ruído de chaveamento do inversor antes de o sinal chegar ao pino 2 do Arduino.

O Arduino registra o instante de cada pulso, descarta os pulsos falsos e, a cada 100 ms, calcula a velocidade usando um número inteiro de voltas. O resultado é enviado ao computador pela porta serial e convertido em um sinal PWM no pino 5. Um filtro RC transforma esse PWM em um nível contínuo de 0 a 5 V, e um amplificador não inversor de ganho 2 (RC4558) leva o sinal à faixa de 0 a 10 V da entrada AI1 do inversor. A escala é de 10 V para 1800 rpm.

<p align="center"><img src="docs/img/circuitos_condicionamento.png" width="760"></p>

Na montagem final, os dois circuitos ficam em uma placa perfurada junto com o Arduino. Os bornes são: **verde**, sinal do sensor; **preto**, neutro; **vermelho**, alimentação; **azul**, saída para a AI1 do inversor.

<p align="center"><img src="docs/img/montagem_final.jpg" width="420"></p>

### Controle no inversor

O PID do CFW300 trabalha em dois modos:

- **manual**: a saída do PID fica fixa em uma frequência escolhida, e o motor gira como em malha aberta;
- **automático**: o PID passa a calcular a frequência a partir do erro entre o setpoint e a velocidade medida.

A passagem de manual para automático é feita sem salto na saída do controlador, e é essa troca que dá início a cada ensaio.

O controlador segue a lei

```
u(t) = Kp · [ e(t) + Ki ∫ e(τ) dτ + Kd · de(t)/dt ],     e(t) = setpoint − velocidade medida
```

- **Kp** (ação proporcional) reage ao erro atual;
- **Ki** (ação integral) acumula o erro e é o que elimina o erro em regime quando se aplica carga;
- **Kd** (ação derivativa) reage à variação do erro, mas amplifica o ruído da medição.

Os ganhos usados nos ensaios finais foram **Kp = 8, Ki = 0,2 e Kd = 0**.

O PID decide qual frequência pedir. Quem transforma essa frequência em tensão aplicada ao motor é o modo de acionamento do inversor, que pode ser de dois tipos:

- **V/f (escalar)**: a tensão varia proporcionalmente à frequência, mantendo o fluxo constante. É um controle em malha aberta, que não observa o que acontece no motor;
- **VVW (vetorial)**: o inversor mede a corrente e, com um modelo do motor, estima e compensa o escorregamento e a queda de tensão no estator.

Os dois modos podem ser usados com o PID, o que permitiu compará-los nas mesmas condições.

### Parametrização do inversor

A parametrização parte do padrão de fábrica para 60 Hz. Ajuste **P928 primeiro**: ao habilitar o PID, o inversor carrega uma parametrização padrão da aplicação, que sobrescreve parte dos parâmetros abaixo.

| Parâmetro | Valor | Função |
|---|---|---|
| P202 | 0 ou 5 | modo de acionamento: V/f (0) ou VVW (5) |
| P400 a P404, P407 | dados de placa | dados do motor usados pelo modelo do VVW |
| P903 / P901 | 1 / 1 | seleciona e executa o controlador PID |
| P928 | 1 | habilita o PID com ação direta (e = r − y) |
| P220 / P221 | 0 / 12 | referência de frequência fornecida pelo PID |
| P224 / P263 | 1 / 1 | comando gira/para pela entrada digital DI1 |
| P133 / P134 | 0 / 60 Hz | limites da frequência pedida pelo PID |
| P929 | 0 ou 1 | PID em manual (0) ou automático (1) |
| P918 | 10 Hz | frequência aplicada em modo manual |
| P911 | 33,3 | setpoint, em % da escala (600 rpm) |
| P931 / P932 / P933 | ganhos | Kp, Ki e Kd |
| P934 | 0,1 s | período de amostragem do PID |
| P231 / P921 | 17 / 1 | AI1 é a variável de processo (velocidade medida) |
| P233 | 0 | AI1 na faixa de 0 a 10 V |
| P922 / P923 | 0 / 100 | escala da variável de processo, em % |
| P235 | 0,5 s | filtro da AI1 |

---

## Arquivos

```
painel/
├── Abrir painel.bat          inicia a interface com dois cliques
├── ponte.py                  liga o navegador à porta serial e ao compilador do Arduino
├── painel_cfw300.html        a interface
├── biblioteca_ensaios.json   ensaios já realizados e planta ajustada
└── controle_v3/
    └── controle_v3.ino       programa do Arduino
docs/
├── relatorio.pdf             relatório completo
└── img/                      figuras deste README
```

Os arquivos da pasta `painel` precisam ficar juntos, na mesma pasta.

## Como usar

### O que é preciso

- **Windows** com Google Chrome ou Microsoft Edge;
- **Python 3**. Serve o que vem com o Anaconda ou com o Spyder; o `Abrir painel.bat` procura o Python sozinho;
- a biblioteca **pyserial**, para ler a porta serial. Para instalar, rode no terminal (ou no console do Spyder): `pip install pyserial`;
- a **IDE do Arduino versão 2**, apenas para compilar e gravar o programa pelo painel. A ponte usa o compilador que vem dentro dela.

### Passo a passo

1. **Baixe o repositório.** Na página do GitHub, clique em **Code → Download ZIP** e extraia o arquivo.
2. **Monte a bancada.** Ligue o sensor, a alimentação e a saída para a AI1 nos bornes indicados acima, e parametrize o inversor conforme a tabela.
3. **Abra o painel.** Dê dois cliques em `painel/Abrir painel.bat`. A interface abre no navegador, no endereço `localhost:8765`. Quando você fecha a aba, a ponte se desliga sozinha.
4. **Grave o Arduino** (só na primeira vez). Na aba **Arduino**, escolha a porta e clique em **Compilar e gravar no Arduino**.
5. **Conecte.** No topo da tela, escolha a porta do Arduino, mantenha 115200 e clique em **Conectar**. A velocidade passa a aparecer em tempo real.
6. **Faça um ensaio.** Com o inversor em manual (P929 = 0), preencha a velocidade inicial, o setpoint e os ganhos usados no inversor. No mesmo instante em que alterar P929 para 1 na IHM do inversor, clique em **Ativar Automático**. Ao final, clique em **Voltar para Manual** e em **Salvar ensaio**.

Para conhecer o painel sem a bancada, use o botão **Demonstração**, que gera dados simulados.

### As abas do painel

**Ensaio**: velocidade medida em tempo real, comparada com a resposta que o modelo prevê para os ganhos escolhidos, com sobressinal, tempo de pico e acomodação.

Para que a comparação entre o modelo e a resposta real faça sentido, as duas curvas precisam começar no mesmo instante. Por isso, clique em **Ativar Automático** no mesmo momento em que alterar o parâmetro **P929 de 0 para 1** na IHM do inversor, que é o que passa o PID de manual para automático. O painel usa esse clique como o instante zero da resposta prevista.

![Aba Ensaio](docs/img/aba_ensaio.png)

**Modelo**: a planta estimada, o ajuste da planta a partir dos ensaios salvos, a resposta prevista e o lugar das raízes da malha fechada para os ganhos atuais.

![Aba Modelo](docs/img/aba_modelo.png)

**Galeria de ensaios**: todos os ensaios salvos. Cada um pode ser aberto, anotado e comparado com o modelo, e a galeria pode ser exportada e importada entre computadores.

![Aba Galeria](docs/img/aba_galeria.png)

**Arduino**: o código do Arduino, que pode ser editado, compilado e gravado sem abrir a IDE, e ajustes rápidos do programa sem recompilar.

![Aba Arduino](docs/img/aba_arduino.png)

## Ensaios já realizados

O arquivo `biblioteca_ensaios.json` já traz os 19 ensaios deste trabalho e a planta ajustada a partir deles, então a galeria abre preenchida. Os nomes na galeria seguem a ordem em que os ensaios foram salvos; a tabela abaixo relaciona cada um com a numeração do relatório.

| Relatório | Galeria | O que foi feito |
|---|---|---|
| P1 a P7 | Ensaios 3 a 9 (11/11) | ensaios prévios em V/f, sem carga, com ganhos diferentes |
| E1 | Ensaio 14 (16/11) | V/f, manual, sem carga |
| E2 | Ensaio 17 (16/11) | V/f, manual, com carga |
| E3 | Ensaio 15 (16/11) | V/f, automático, sem carga |
| E4 | Ensaio 16 (16/11) | V/f, automático, com carga |
| E5 | Ensaio 18 (16/11) | V/f, degrau de 10 Hz para 600 rpm, sem carga |
| E6 | Ensaio 19 (16/11) | V/f, degrau, com carga |
| E7 | Ensaio 1 (16/11) | VVW, manual, sem carga |
| E8 | Ensaio 4 (16/11) | VVW, manual, com carga |
| E9 | Ensaio 2 (16/11) | VVW, automático, sem carga |
| E10 | Ensaio 3 (16/11) | VVW, automático, com carga |
| E11 | Ensaio 5 (16/11) | VVW, degrau, sem carga |
| E12 | Ensaio 13 (16/11) | VVW, degrau, com carga |

### Começar do zero

Os ensaios e a planta ajustada ficam no arquivo `painel/biblioteca_ensaios.json`. Para usar o painel sem os nossos dados:

1. feche a aba do painel, se estiver aberta;
2. apague o arquivo `painel/biblioteca_ensaios.json`. Se quiser guardar uma cópia, mova-o para outra pasta em vez de apagar.

Na próxima vez que o painel abrir, a galeria estará vazia e a planta voltará aos valores iniciais do professor. O arquivo é criado de novo assim que o primeiro ensaio for salvo.

O painel também guarda uma cópia dos dados na memória do navegador. Por isso, se você já abriu o painel antes nesse navegador, apague também essa memória com o painel fechado, senão ele recria o arquivo com os dados antigos:

- **Chrome**: acesse `chrome://settings/content/all`, procure por `localhost` e clique no ícone de lixeira;
- **Edge**: acesse `edge://settings/siteData`, procure por `localhost` e exclua os dados.

## Pendência

Todos os ensaios foram feitos com o amplificador RC4558, cuja saída não chega aos trilhos da alimentação e, por isso, compromete a medição em velocidades baixas. Ao final do trabalho, ele foi trocado pelo LM358, que não tem essa limitação, mas introduziu muito ruído no sinal enviado ao inversor. Para usar a montagem, é preciso voltar ao RC4558 ou filtrar a saída do LM358. Os detalhes estão no capítulo de pendências do relatório.
