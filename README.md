# Minha Viagem Ideal ✈️🚌

App local para comparar **voos e ônibus** e ver o **total para a família inteira** — não o preço de uma pessoa.

Roda 100% na sua máquina, sem instalar nada além do Python 3 (que você já tem).

---

## Como abrir

```bash
cd ~/Desktop/minha-viagem-ideal
./iniciar.sh
```

O navegador abre em `http://localhost:8765`. Para encerrar, `Ctrl+C` no terminal.

Se preferir: `python3 run.py` (ou `python3 run.py --no-browser` para não abrir o navegador).

---

## Painel “Sua viagem”

Tudo no painel é escolhido por você — nada vem fixo no código:

- **origem e destino** (com botão para inverter);
- **ida e volta** (o contador mostra quantos dias faltam e a volta acompanha a duração da viagem);
- **adultos, crianças (com as idades) e bebês**;
- **horário preferido** (manhã, tarde, noite ou qualquer).

As escolhas ficam salvas em `data/settings.json`, valem para as outras abas e alimentam os links abaixo.

### Buscar em todos os sites

Cada cartão abre o site já com **origem, destino, datas e passageiros** preenchidos — voos no Google Flights, Kayak, Skyscanner e Decolar; ônibus na ClickBus e na Buser; hospedagem no Trivago, Booking.com e Airbnb. O botão **Abrir os principais ↗** dispara as quatro buscas mais usadas de uma vez (o navegador pode pedir para liberar pop-ups).

Os comparadores (Kayak, Skyscanner, Decolar, Trivago) bloqueiam leitura automática dos preços por robôs, então o app não raspa os valores deles: ele monta a busca certa e deixa você anotar o total encontrado. Anote no painel os **valores da família inteira**, com taxas e extras: se o preço for único para ida e volta, preencha somente o primeiro campo. O app soma os valores em reais, ordena do menor ao maior e guarda a lista no navegador, por rota. As anotações não são atualizadas automaticamente.

## O que mais ele faz

- **Compara simulações e, quando disponíveis, resultados da integração aérea**, com ordenação por preço, duração ou paradas. Horários e itinerários simulados não são opções à venda.
- **Mostra o total da família** com premissas explicitadas para as simulações.
- **Flexibilidade de datas**: mostra a variação de preço de −3 a +3 dias e deixa você trocar a data com um clique.
- **Histórico da rota**: cada busca é salva; o app desenha a tendência de preço daquela rota.
- **Alertas locais**: salve uma busca com preço-alvo e clique em “Verificar agora” quando quiser (não envia e-mail, é um lembrete seu).
- **Link de conferência em cada oferta**, levando para o site da companhia/busca para você fechar no preço final.
- **Filme do app**: um tour curto de 5 segundos abre na primeira visita (dá para pular ou ativar o som) e fica disponível no botão **▶ Tour** da barra do topo. Os vídeos também aparecem, em loop discreto, enquanto as buscas e o roteiro são montados.

---

## Roteiro dia a dia (aba 🗺️)

A aba **Roteiro** monta um guia completo da viagem a partir do destino e das datas:

1. escolha o destino, a chegada, a volta, quantos adultos e crianças vão;
2. diga **onde vocês vão dormir** (endereço, hotel ou bairro). O app localiza o endereço e calcula a distância real até cada lugar; deixando em branco, usa o centro da cidade;
3. marque os interesses (cultura, natureza, gastronomia, família, noite), o ritmo (2, 3 ou 4 lugares por dia) e a distância máxima a pé;
4. opcional: informe o orçamento total para o app comparar com a estimativa.

O roteiro usa dados reais e gratuitos: pontos turísticos e restaurantes do **OpenStreetMap** (Overpass), endereços do **Nominatim**, clima do **Open-Meteo** e tempos de deslocamento do **OSRM**. A IA (OpenAI ou Ollama) escreve só o texto de apoio — nomes, endereços e preços vêm das fontes e são conferidos, nada é inventado.

Cada dia traz horários, tempo de caminhada ou carro entre os pontos, preço médio por pessoa nos restaurantes, previsão do tempo e o custo estimado de ingressos, alimentação e deslocamentos. A previsão cobre os próximos 16 dias: em viagens mais distantes o clima aparece quando a data se aproximar.

Depois de montado, você pode pedir ajustes em linguagem natural (“troque o museu por um parque”, “menos caminhada no dia 2”).

## Exportar o guia

No fim do roteiro há dois botões:

- **Baixar PDF** — guia paginado, com capa, mapa do roteiro, dia a dia, dicas e orçamento;
- **Baixar HTML** — a mesma página em um arquivo único, que abre em qualquer navegador e pode ser enviado por e-mail.

O mapa do PDF/HTML usa as imagens do OpenStreetMap; é preciso internet no momento da geração.

## Chat por texto e voz

O chat aceita texto digitado, áudio gravado no microfone ou arquivo de áudio. A transcrição pode ser feita pelo **Whisper da OpenAI** (precisa da chave) ou pelo **Whisper local** (`whisper` instalado na máquina). Em ⚙ você escolhe o provedor de IA — OpenAI na nuvem ou **Ollama** rodando localmente — e pode iniciar o Ollama e listar os modelos instalados pelo próprio app.

Sem nenhuma IA configurada, o formulário e o roteiro continuam funcionando; só o chat e o texto narrativo ficam limitados.


## Preços reais de voo (recomendado)

Por padrão o app **estima** os preços de voo. Para ver **valores reais da Amadeus**:

1. Crie uma conta gratuita em <https://developers.amadeus.com/register>.
2. Em **My Workspace → Create New App**, copie o `API Key` e o `API Secret`.
3. Copie o arquivo de exemplo e preencha:

```bash
cp .env.example .env
```

```env
AMADEUS_CLIENT_ID=sua_chave
AMADEUS_CLIENT_SECRET=seu_segredo
```

4. Reinicie o app. O selo no topo muda para **“Amadeus configurada”**. O selo não confirma que há passagens disponíveis nem que o catálogo cobre todas as companhias.

> O plano gratuito da Amadeus tem cota mensal e um catálogo reduzido de rotas no ambiente de testes. Se a consulta não retornar ofertas, o app avisa e volta para a estimativa — nunca quebra.

---

## Por que ônibus é estimativa

O app não tem integração de preços rodoviários. Em vez de extrair preços automaticamente dos sites, ele:

1. estima o valor por distância, antecedência e classe (convencional / executivo / leito);
2. leva você direto para a **ClickBus** e o **Rome2Rio** com a rota já montada, para conferir o preço real.

---

## Premissas das simulações

O orçamento rodoviário considera uma poltrona por passageiro, sem meia tarifa infantil presumida. A simulação aérea considera assento para a criança e estima 10% da tarifa para bebê de colo. São premissas de orçamento, não regras das empresas. Confirme a tarifa infantil e a poltrona diretamente com a operadora.

---

## Estrutura

```
minha-viagem-ideal/
├── iniciar.sh           # atalho para rodar
├── run.py               # entrada do app
├── server.py            # servidor local + rotas da API
├── core/
│   ├── data.py          # cidades, aeroportos e coordenadas
│   ├── pricing.py       # regras de família, distância e tempo
│   ├── providers.py     # motor de estimativa + cliente Amadeus
│   ├── storage.py       # SQLite: histórico, alertas e cache
│   ├── service.py       # orquestra busca, validação e flexibilidade
│   ├── places.py        # pontos turísticos e restaurantes (OSM/Overpass)
│   ├── weather.py       # clima (Open-Meteo) e links de conferência
│   ├── routing.py       # distâncias e tempos (OSRM, com estimativa)
│   ├── llm.py           # OpenAI e Ollama, com fallback automático
│   ├── itinerary.py     # monta o roteiro dia a dia
│   ├── export.py        # gera o guia em HTML e PDF
│   └── settings.py      # preferências: IA, idioma, chaves
├── web/                 # interface (HTML, CSS e JS puros)
└── data/minha-viagem-ideal.db    # criado no primeiro uso
```

---

## Limites (para não te surpreender)

- **Estimativa não é cotação.** Os valores de ônibus e os de voo sem chave são referências por distância/antecedência — servem para planejar, não para fechar compra.
- Preço real muda a cada minuto; o app guarda o que cada busca retornou, não faz monitoramento em segundo plano.
- O app escuta só em `127.0.0.1` — não fica exposto na rede. Para acessar de outro computador, defina uma senha: `APP_PASSWORD=suasenha ./iniciar.sh` (o servidor passa a exigir login).
- Nenhuma fonte usada no roteiro tem cobertura total: em cidades pequenas podem faltar pontos turísticos ou restaurantes.
- Sem cadastro, sem nuvem, sem rastreamento: tudo fica no seu computador.
