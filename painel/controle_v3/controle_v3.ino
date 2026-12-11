/*
  controle_v3.ino
  ---------------
  É o controle_v2.ino com uma novidade: os ajustes agora podem ser trocados
  PELO PAINEL (painel_cfw300.html), sem recompilar e sem regravar o Arduino.

  O formato da saída continua "tempo_ms,rpm", então o aquisicao.py e o
  curvas.py continuam funcionando. As linhas que começam com '#' são avisos
  do Arduino (o aquisicao.py ignora sozinho, porque não têm vírgula).

  AJUSTES QUE O PAINEL CONSEGUE MUDAR
    P = período de envio, em ms (de quanto em quanto tempo mede, envia e
        atualiza o PWM). Padrão 100 ms = 10 amostras por segundo.  [20 a 5000]
    J = janela de cálculo, em ms (o rpm é calculado com os pulsos dos últimos
        J ms). Maior = mais calmo e mais atrasado.                 [50 a 2000]
    M = média móvel, em número de amostras (1 = desligada). Atraso extra de
        mais ou menos (M-1)/2 x P. ATENÇÃO: o valor filtrado também vai para
        o inversor, então mexer aqui muda a dinâmica da malha.        [1 a 32]
    F = filtro de pulso falso, em % (0 = desliga).                    [0 a 90]

  Os ajustes ficam guardados na EEPROM: continuam valendo depois de desligar
  ou de reiniciar (e abrir a porta serial reinicia o Arduino).

  COMANDOS (o painel manda sozinho; dá para digitar no Monitor Serial também,
  com "Nova linha" selecionado):
    P=200 J=500 M=4 F=50   muda um ou vários de uma vez
    ?                      só mostra os valores atuais
    D                      volta para os valores padrão
  Resposta: "# cfg P=200 J=500 M=4 F=50"

  O que NÃO dá para mudar pelo painel (precisa recompilar): pinos, pulsos por
  volta, fundo de escala e o cálculo em si.
*/

#include <EEPROM.h>

const byte  PINO_SENSOR = 2;
const byte  PINO_SAIDA  = 5;
const bool  USAR_PULLUP = false;          // true se o diagnóstico mostrar melhora com o pull-up
const unsigned int PULSOS_POR_VOLTA = 4;
const float RPM_FUNDO_ESCALA = 1800.0;    // 1800 rpm = 5 V no pino (10 V depois do ganho de 2x)

const unsigned long PARADO_MS    = 2000;  // sem pulso por 2 s = parado
const unsigned long TRAVA_MIN_US = 3000;  // nunca aceita pulsos a menos de 3 ms um do outro

// ---- ajustes que o painel muda (valores padrão) ----
const unsigned int PADRAO_PERIODO = 100;
const unsigned int PADRAO_JANELA  = 500;
const byte         PADRAO_MEDIA   = 1;
const byte         PADRAO_FRACAO  = 50;

struct Config {
  byte marca;                 // confere se a EEPROM já foi gravada por este programa
  unsigned int periodo;       // P
  unsigned int janela;        // J
  byte media;                 // M
  byte fracao;                // F
};
const byte MARCA = 0xA7;
Config cfg;

const byte N_MAX   = 128;                 // memória de pulsos (tem que ser potência de 2)
const byte MASCARA = N_MAX - 1;

volatile unsigned long tPulso[N_MAX];     // hora de cada pulso aceito, em microssegundos
volatile byte iEscrita = 0;
volatile byte nValidos = 0;
volatile unsigned long ultimoValido = 0;
volatile byte fracaoTrava = PADRAO_FRACAO; // cópia de cfg.fracao para a interrupção
unsigned long proximo = 0;                // hora do próximo ciclo de medição

const byte MEDIA_MAX = 32;
float historico[MEDIA_MAX];
byte iHist = 0, nHist = 0;

char comando[48];
byte nComando = 0;

// Roda a cada borda de subida do sensor.
void contarPulso() {
  unsigned long agora = micros();
  unsigned long dt = agora - ultimoValido;

  if (nValidos > 0) {
    unsigned long trava = TRAVA_MIN_US;
    if (nValidos > PULSOS_POR_VOLTA) {    // já tem uma volta inteira de histórico
      // quanto tempo esta mesma marca levou na volta anterior
      byte iN = (iEscrita - 1) & MASCARA;
      unsigned long esperado = tPulso[(iN - (PULSOS_POR_VOLTA - 1)) & MASCARA]
                             - tPulso[(iN - PULSOS_POR_VOLTA) & MASCARA];
      trava = (esperado * fracaoTrava) / 100UL;
      if (trava < TRAVA_MIN_US) trava = TRAVA_MIN_US;
    }
    if (dt < trava) return;               // pulso falso: ignora
  }

  ultimoValido = agora;
  tPulso[iEscrita] = agora;
  iEscrita = (iEscrita + 1) & MASCARA;
  if (nValidos < N_MAX) nValidos++;
}

// Calcula o rpm a partir das horas dos pulsos.
float medirRpm() {
  unsigned long agora, tNovo, tPenult = 0, tBase = 0;
  unsigned long janelaUs = (unsigned long)cfg.janela * 1000UL;
  byte total, c = 0, n = 0;

  noInterrupts();
  agora = micros();
  total = nValidos;
  byte iNovo = (iEscrita - 1) & MASCARA;
  tNovo = tPulso[iNovo];

  if (total > 0 && (agora - tNovo) > PARADO_MS * 1000UL) {   // parou de girar
    nValidos = 0;
    total = 0;
  }
  if (total >= 2) tPenult = tPulso[(iNovo - 1) & MASCARA];
  if (total > 0) {
    while (c < total && (agora - tPulso[(iNovo - c) & MASCARA]) <= janelaUs) c++;
    if (c >= 2) {
      n = c - 1;                                              // intervalos dentro da janela
      if (n >= PULSOS_POR_VOLTA) n = (n / PULSOS_POR_VOLTA) * PULSOS_POR_VOLTA;   // só voltas completas
      tBase = tPulso[(iNovo - n) & MASCARA];
    }
  }
  interrupts();

  if (total == 0) return 0;

  if (c >= 2) {
    float dt = (float)(tNovo - tBase);                        // microssegundos
    return 60000000.0f * n / ((float)PULSOS_POR_VOLTA * dt);
  }

  // Menos de 2 pulsos na janela (rotação muito baixa): usa o último intervalo,
  // mas se o próximo pulso está demorando, a velocidade só pode ser menor.
  if (total >= 2) {
    unsigned long ref = tNovo - tPenult;
    unsigned long idade = agora - tNovo;
    if (idade > ref) ref = idade;
    return 60000000.0f / ((float)PULSOS_POR_VOLTA * (float)ref);
  }
  return 0;
}

// Média móvel das últimas cfg.media leituras (1 = sem média).
float mediaMovel(float x) {
  historico[iHist] = x;
  iHist = (iHist + 1) % MEDIA_MAX;
  if (nHist < MEDIA_MAX) nHist++;
  byte k = nHist < cfg.media ? nHist : cfg.media;
  float soma = 0;
  for (byte i = 1; i <= k; i++) soma += historico[(iHist + MEDIA_MAX - i) % MEDIA_MAX];
  return soma / k;
}

// ---------------- ajustes ----------------
long limitar(long v, long lo, long hi) { return v < lo ? lo : (v > hi ? hi : v); }

void conferirLimites() {
  cfg.periodo = limitar(cfg.periodo, 20, 5000);
  cfg.janela  = limitar(cfg.janela, 50, 2000);
  cfg.media   = limitar(cfg.media, 1, MEDIA_MAX);
  cfg.fracao  = limitar(cfg.fracao, 0, 90);
}

void valoresPadrao() {
  cfg.marca = MARCA;
  cfg.periodo = PADRAO_PERIODO;
  cfg.janela = PADRAO_JANELA;
  cfg.media = PADRAO_MEDIA;
  cfg.fracao = PADRAO_FRACAO;
}

void mostrarConfig() {                    // sem vírgula: o aquisicao.py ignora esta linha
  Serial.print(F("# cfg P="));  Serial.print(cfg.periodo);
  Serial.print(F(" J="));       Serial.print(cfg.janela);
  Serial.print(F(" M="));       Serial.print(cfg.media);
  Serial.print(F(" F="));       Serial.println(cfg.fracao);
}

void tratarComando(char* s) {
  bool mudou = false;
  for (char* p = s; *p; p++) {
    char c = toupper(*p);
    if (c == 'D' && (p[1] == 0 || p[1] == ' ')) { valoresPadrao(); nHist = 0; mudou = true; }
    else if ((c == 'P' || c == 'J' || c == 'M' || c == 'F') && p[1] == '=') {
      long v = atol(p + 2);
      if (c == 'P') cfg.periodo = limitar(v, 20, 5000);
      if (c == 'J') cfg.janela  = limitar(v, 50, 2000);
      if (c == 'M') { cfg.media = limitar(v, 1, MEDIA_MAX); nHist = 0; }
      if (c == 'F') cfg.fracao  = limitar(v, 0, 90);
      mudou = true;
      p++;                                // pula o '='
    }
  }
  if (mudou) {
    fracaoTrava = cfg.fracao;
    EEPROM.put(0, cfg);                   // só regrava os bytes que mudaram
    proximo = millis() + cfg.periodo;
  }
  mostrarConfig();                        // responde sempre (também ao "?")
}

void lerComandos() {
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\r') continue;
    if (ch == '\n') {
      comando[nComando] = 0;
      if (nComando > 0) tratarComando(comando);
      nComando = 0;
    } else if (nComando < sizeof(comando) - 1) {
      comando[nComando++] = ch;
    }
  }
}

void setup() {
  Serial.begin(115200);
  EEPROM.get(0, cfg);
  if (cfg.marca != MARCA) { valoresPadrao(); EEPROM.put(0, cfg); }
  conferirLimites();
  fracaoTrava = cfg.fracao;

  pinMode(PINO_SENSOR, USAR_PULLUP ? INPUT_PULLUP : INPUT);
  pinMode(PINO_SAIDA, OUTPUT);
  attachInterrupt(digitalPinToInterrupt(PINO_SENSOR), contarPulso, RISING);

  Serial.println(F("# controle_v3 pronto"));
  mostrarConfig();
  proximo = millis() + cfg.periodo;
}

void loop() {
  lerComandos();

  unsigned long agoraMs = millis();
  if ((long)(agoraMs - proximo) < 0) return;
  proximo += cfg.periodo;

  float rpm = mediaMovel(medirRpm());

  // Saída para o computador: tempo_ms,rpm   (ex.: 15000,885.00)
  Serial.print(agoraMs);
  Serial.print(',');
  Serial.println(rpm, 2);

  // Saída para o inversor: 0..1800 rpm vira 0..255 no PWM (0..5 V)
  float saida = 255.0f * rpm / RPM_FUNDO_ESCALA;
  if (saida > 255.0f) saida = 255.0f;
  if (saida < 0.0f) saida = 0.0f;
  analogWrite(PINO_SAIDA, (int)(saida + 0.5f));
}
