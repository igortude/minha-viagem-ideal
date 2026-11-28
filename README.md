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

### Buscar em todas as empresas

Um clique em **🔎 Buscar em todas as empresas** faz o próprio app consultar as fontes e escrever o resultado na tabela: empresa, horário, duração, preço por pessoa e total da família. Nada de abrir site por site para comparar.

- **Ônibus:** preços, horários e viações reais da **ClickBus** (ida e volta consultadas separadamente, como o site vende).
- **Voos:** itinerários reais do **Google Voos**, com companhia, horários, paradas e tarifa.
- O botão **Abrir ↗** de cada linha leva ao site da empresa já com **rota, datas e passageiros** preenchidos. O site só abre na hora de comprar.

O painel **Anotar um preço de outro site** continua disponível para valores que você viu por telefone ou em sites fora da busca automática. Anote os **valores da família inteira**, com taxas e extras: se o preço for único para ida e volta, preencha somente o primeiro campo. O app soma, ordena do menor ao maior e guarda a lista no navegador, por rota. As anotações não são atualizadas automaticamente.

## O que mais ele faz

- **Compara empresas reais numa tabela só**, com ordenação por preço, duração, paradas e filtros por transporte, fonte e horário.
- **Mostra o total da família** com premissas explicitadas para as simulações.
- **Flexibilidade de datas**: mostra a variação de preço de −3 a +3 dias e deixa você trocar a data com um clique.
- **Histórico da rota**: cada busca é salva; o app desenha a tendência de preço daquela rota.
- **Alertas locais**: salve uma busca com preço-alvo e clique em “Verificar agora” quando quiser (não envia e-mail, é um lembrete seu).
- **Link de compra em cada linha**, levando para o site da companhia com rota, datas e passageiros já escolhidos.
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


## De onde vêm os preços

| Transporte | Fonte | O que vem dela |
| --- | --- | --- |
| Ônibus | ClickBus (API pública do site) | viação, horário, duração, poltrona, preço por pessoa |
| Voos | Google Voos (página pública de resultados) | companhia, horários, paradas, tarifa por pessoa |

As duas fontes são consultadas em paralelo e o resultado é normalizado para a mesma tabela. Ônibus é vendido por trecho, então o app lista ida e volta separadas e mostra no topo o **menor total família** combinando a ida mais barata com a volta mais barata.

O Google Voos pode não devolver itinerários em datas muito distantes ou quando muda o layout da página; nesse caso o app avisa, mantém os ônibus e completa os voos com uma **estimativa por distância**, sempre marcada como *simulação*. O cache é de 5 minutos — clicar de novo em Buscar traz preços novos.

### Amadeus (opcional)

Se você tiver uma conta gratuita na Amadeus, dá para somar as tarifas oficiais dela à busca:

1. Crie uma conta em <https://developers.amadeus.com/register>.
2. Em **My Workspace → Create New App**, copie o `API Key` e o `API Secret`.
3. Cole as duas chaves em **⚙ Configurações** e salve (ou use `AMADEUS_CLIENT_ID` / `AMADEUS_CLIENT_SECRET` no `.env`).
4. Reinicie o app.

> O plano gratuito tem cota mensal e catálogo reduzido no ambiente de testes. Se a Amadeus não responder, a busca continua com Google Voos e ClickBus.

---

## Por que às vezes aparece “simulação”

Quando nenhuma fonte real responde para aquela rota/data, o app ainda mostra uma referência por distância, antecedência e classe (convencional / executivo / leito). A linha vem marcada como **simulação** e não deve ser usada para fechar compra — serve para você saber se o preço real está caro ou barato.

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
│   ├── clickbus.py      # preços reais de ônibus (ClickBus)
│   ├── airfares.py      # preços reais de voos (Google Voos)
│   ├── aggregator.py    # junta as fontes numa tabela só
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

- **Preço real muda a cada minuto.** As linhas marcadas como *simulação* são referência por distância/antecedência — servem para planejar, não para fechar compra.
- Preço real muda a cada minuto; o app guarda o que cada busca retornou, não faz monitoramento em segundo plano.
- O app escuta só em `127.0.0.1` — não fica exposto na rede. Para acessar de outro computador, defina uma senha: `APP_PASSWORD=suasenha ./iniciar.sh` (o servidor passa a exigir login).
- Nenhuma fonte usada no roteiro tem cobertura total: em cidades pequenas podem faltar pontos turísticos ou restaurantes.
- Sem cadastro, sem nuvem, sem rastreamento: tudo fica no seu computador.
