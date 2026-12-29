const id = (nome) => document.getElementById(nome);
const meses = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro'];
const servicos = ['Venda de geradores', 'Manutenção e retrofit', 'QTA, painéis e peças', 'Eletrocentros', 'Locação'];
const cores = ['#d9e6d6', '#b9d2b8', '#8db799', '#5e9c7b', '#347759', '#18533f'];
const series = [
  ['dec_h', 'Média de 2024 e 2025'], ['dec_2024', '2024'], ['dec_2025', '2025'],
  ['dec_2026', '2026 · meses publicados'], ['dec_2027', '2027 · projeção'],
];
const texto = (v) => v == null || v === '' ? '—' : String(v);
const num = (v, casas = 1) => v == null || !Number.isFinite(Number(v)) ? '—' :
  Number(v).toLocaleString('pt-BR', { maximumFractionDigits: casas, minimumFractionDigits: casas });
const inteiro = (v) => num(v, 0);
const pct = (v, casas = 1) => v == null ? '—' : num(v, casas) + '%';
const porcentagem = (v) => pct(v);
const compararTexto = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' });
const normalizar = (s) => String(s).trim().toLocaleLowerCase('pt-BR').normalize('NFD').replace(/\p{M}/gu, '');
const dia = (v) => {
  if (!v) return '—';
  const [ano, mes, data] = String(v).split('-');
  return data?.length === 2 ? [data, mes, ano].join('/') : mes?.length === 2 && !data ? mes + '/' + ano : v;
};

function el(tag, classe, conteudo) {
  const elemento = document.createElement(tag);
  if (classe) elemento.className = classe;
  if (conteudo != null) elemento.textContent = conteudo;
  return elemento;
}

async function ler(caminho, signal) {
  const resposta = await fetch(caminho, { signal, cache: 'no-cache' });
  if (!resposta.ok) throw new Error('HTTP ' + resposta.status);
  return resposta.json();
}

function tabela(preferencias, titulo, linhas, campos, { descricao, vazio, compacta = false, filtravel = true } = {}) {
  const cartao = el('article', 'cartao');
  cartao.append(el('h3', '', titulo));
  if (descricao) cartao.append(el('p', 'sub', descricao));
  if (!linhas.length) {
    cartao.append(el('p', 'sub nota-tabela', vazio || 'Sem registros para este estado na exportação.'));
    return cartao;
  }
  const scroll = el('div', 'tabela-scroll' + (compacta ? ' compacta' : ''));
  scroll.tabIndex = 0;
  scroll.setAttribute('role', 'region');
  scroll.setAttribute('aria-label', titulo);
  const grade = el('table');
  const cabecalho = grade.createTHead();
  const cabeca = cabecalho.insertRow();
  const faixaFiltros = filtravel ? cabecalho.insertRow() : null;
  const alternar = el('button', 'filtros-botao', 'Filtrar por coluna');
  alternar.type = 'button';
  alternar.setAttribute('aria-label', 'Filtrar por coluna em ' + titulo);
  const contagem = el('span', 'sub');
  contagem.setAttribute('role', 'status');
  const controles = el('div', 'tabela-controles');
  controles.append(alternar, contagem);
  const estado = preferencias.get(titulo) || { coluna: -1, invertida: false, filtros: [], aberta: false };
  preferencias.set(titulo, estado);
  const corpo = grade.createTBody();

  const registros = linhas.map((linha) => {
    const tr = el('tr');
    const valores = campos.map(([, chave, formatar, ordenarPor]) => {
      const td = tr.insertCell();
      const valor = typeof chave === 'function' ? chave(linha) : linha[chave];
      if (valor instanceof Node) {
        td.append(valor);
      } else {
        if (formatar) td.className = 'numerico';
        td.textContent = formatar ? formatar(valor) : texto(valor);
      }
      if (chave === objetoCompra) td.classList.add('objeto');
      const ordenar = ordenarPor ? ordenarPor(linha) : valor;
      const exibido = td.textContent;
      return {
        filtro: normalizar(exibido),
        ordem: exibido === '—' || !exibido.trim() ? null : formatar ? Number(ordenar) : ordenar,
      };
    });
    return { tr, valores };
  });

  const botoes = campos.map(([rotulo, , formatar], coluna) => {
    const th = el('th', formatar ? 'numerico' : '');
    th.scope = 'col';
    const botao = el('button', 'ordenar-coluna');
    botao.type = 'button';
    const indicador = el('span', 'ordem-coluna', '↕');
    indicador.setAttribute('aria-hidden', 'true');
    botao.append(el('span', '', rotulo), indicador);
    th.append(botao);
    cabeca.append(th);
    if (faixaFiltros) {
      const filtro = el('input', 'filtro-coluna');
      filtro.type = 'search';
      if (formatar) filtro.inputMode = 'decimal';
      filtro.setAttribute('aria-label', 'Filtrar ' + rotulo);
      filtro.placeholder = 'Filtrar';
      filtro.value = estado.filtros[coluna] || '';
      faixaFiltros.insertCell().append(filtro);
      filtro.addEventListener('input', () => {
        estado.filtros[coluna] = filtro.value;
        preencher();
      });
    }
    botao.addEventListener('click', () => {
      estado.invertida = estado.coluna === coluna ? !estado.invertida : Boolean(formatar);
      estado.coluna = coluna;
      preencher();
    });
    return { th, indicador };
  });

  function preencher() {
    const filtros = filtravel ? estado.filtros.map(normalizar) : [];
    const selecionados = registros.filter(({ valores }) =>
      filtros.every((filtro, i) => valores[i].filtro.includes(filtro)));
    botoes.forEach(({ th, indicador }, coluna) => {
      const ativa = estado.coluna === coluna;
      if (ativa) th.setAttribute('aria-sort', estado.invertida ? 'descending' : 'ascending');
      else th.removeAttribute('aria-sort');
      indicador.textContent = ativa ? (estado.invertida ? '↓' : '↑') : '↕';
    });
    if (estado.coluna !== -1) {
      selecionados.sort((a, b) => {
        const x = a.valores[estado.coluna].ordem;
        const y = b.valores[estado.coluna].ordem;
        if (x == null) return y == null ? 0 : 1;
        if (y == null) return -1;
        const ordem = typeof x === 'number' && typeof y === 'number' ? x - y : compararTexto.compare(x, y);
        return estado.invertida ? -ordem : ordem;
      });
    }
    corpo.replaceChildren(...selecionados.map(({ tr }) => tr));
    if (!selecionados.length) {
      const mensagem = corpo.insertRow().insertCell();
      mensagem.colSpan = campos.length;
      mensagem.textContent = 'Nenhum registro corresponde aos filtros.';
    }
    contagem.textContent = filtros.some(Boolean) ? selecionados.length + ' de ' + registros.length + ' registros' : '';
  }

  function mostrarFiltros() {
    faixaFiltros.hidden = !estado.aberta;
    alternar.setAttribute('aria-expanded', String(estado.aberta));
    alternar.textContent = estado.aberta ? 'Ocultar filtros' : 'Filtrar por coluna';
  }
  if (faixaFiltros) {
    alternar.addEventListener('click', () => {
      estado.aberta = !estado.aberta;
      mostrarFiltros();
    });
    mostrarFiltros();
    cartao.append(controles);
  }
  preencher();
  scroll.append(grade);
  cartao.append(scroll);
  return cartao;
}

function indicador(titulo, valor, detalhe) {
  const card = el('article', 'indicador');
  card.append(el('span', 'indicador-nome', titulo), el('strong', 'indicador-valor', valor), el('p', 'sub', detalhe));
  return card;
}

function svgEl(nome, atributos) {
  const no = document.createElementNS('http://www.w3.org/2000/svg', nome);
  for (const [atributo, valor] of Object.entries(atributos)) no.setAttribute(atributo, valor);
  return no;
}

function aneis({ type, coordinates }) {
  return type === 'Polygon' ? coordinates : coordinates.flat();
}

function desenharMapa(malha, municipios, cliques, uf) {
  const mapa = id('mapa');
  const busca = id('municipio');
  const legenda = id('legenda');
  const info = id('municipio-info');
  const usaCliques = cliques.length > 0;
  id('mapa-titulo').textContent = usaCliques ? 'Mapa dos cliques por município' : 'Mapa da demanda por município';
  id('mapa-descricao').textContent = usaCliques
    ? 'A intensidade da cor acompanha os cliques de 2024 a 2026.'
    : 'A intensidade da cor acompanha o potencial estimado. Toque no mapa ou busque um município.';
  const porIbge = new Map(municipios.map((m) => [String(m.ibge), m]));
  const porClique = new Map(cliques.map((m) => [String(m.ibge), m.cliques_total]));
  const valor = (ibge) => usaCliques ? porClique.get(ibge) || 0 : porIbge.get(ibge)?.demanda_pct;
  const ranking = [...porIbge.keys()].map(valor).filter((v) => v > 0).sort((a, b) => a - b);
  const cortes = cores.slice(1).map((_, i) => ranking[Math.floor(ranking.length * (i + 1) / cores.length)]);
  const cor = (v) => v > 0 ? cores[cortes.filter((c) => v > c).length] : '#e5eae0';
  const caminhos = new Map();
  let selecionado;
  function selecionar(municipio) {
    selecionado?.classList.remove('selecionado');
    selecionado = caminhos.get(String(municipio.ibge));
    selecionado?.classList.add('selecionado');
    info.textContent = [
      municipio.cidade, municipio.regiao, pct(municipio.demanda_pct, 3) + ' da demanda de ' + uf,
      municipio.dec_h == null ? null : num(municipio.dec_h) + ' h sem luz em 2025' + (municipio.dec_estimado ? ' (estimativa)' : ''),
      usaCliques ? inteiro(valor(String(municipio.ibge))) + ' cliques' : null,
    ].filter(Boolean).join(' · ');
  }
  const alfabetico = [...municipios].sort((a, b) => a.cidade.localeCompare(b.cidade, 'pt-BR'));
  id('municipios').replaceChildren(...alfabetico.map((m) => new Option(m.cidade, m.cidade)));
  busca.value = '';
  busca.oninput = () => {
    const alvo = normalizar(busca.value);
    const municipio = alfabetico.find((m) => normalizar(m.cidade) === alvo);
    if (municipio) selecionar(municipio);
    if (!alvo) {
      selecionado?.classList.remove('selecionado');
      info.textContent = 'Selecione ou busque um município.';
    }
  };
  info.textContent = 'Selecione ou busque um município.';
  mapa.replaceChildren();
  legenda.replaceChildren();
  const formas = (malha?.features || []).filter((f) => ['Polygon', 'MultiPolygon'].includes(f.geometry?.type));
  if (!formas.length) {
    mapa.append(el('p', 'sub', 'Contornos municipais indisponíveis nesta exportação.'));
    return;
  }
  let oeste = Infinity, leste = -Infinity, norte = -Infinity, sul = Infinity;
  const mercator = (g) => Math.log(Math.tan(Math.PI / 4 + g * Math.PI / 360)) * 180 / Math.PI;
  for (const forma of formas) for (const anel of aneis(forma.geometry)) for (const [x, y] of anel) {
    oeste = Math.min(oeste, x);
    leste = Math.max(leste, x);
    norte = Math.max(norte, mercator(y));
    sul = Math.min(sul, mercator(y));
  }
  const escala = Math.min(630 / (leste - oeste || 1), 410 / (norte - sul || 1));
  const svg = svgEl('svg', { viewBox: '0 0 650 430', 'aria-hidden': 'true' });
  const grupo = svgEl('g', { 'fill-rule': 'evenodd' });
  const deslocX = (650 - (leste - oeste) * escala) / 2;
  const deslocY = (430 - (norte - sul) * escala) / 2;
  for (const forma of formas) {
    const ibge = String(forma.properties.codarea);
    const municipio = porIbge.get(ibge);
    const d = aneis(forma.geometry).map((anel) => 'M' + anel.map(([x, y]) =>
      ((x - oeste) * escala + deslocX).toFixed(1) + ',' +
      ((norte - mercator(y)) * escala + deslocY).toFixed(1)).join('L') + 'Z').join('');
    const path = svgEl('path', { d, fill: cor(valor(ibge)) });
    if (municipio) {
      const dica = svgEl('title', {});
      dica.textContent = municipio.cidade + ' · ' + (usaCliques ? inteiro(valor(ibge)) + ' cliques' : pct(municipio.demanda_pct, 3));
      path.append(dica);
      path.addEventListener('click', () => {
        busca.value = municipio.cidade;
        selecionar(municipio);
      });
      caminhos.set(ibge, path);
    }
    grupo.append(path);
  }
  svg.append(grupo);
  mapa.append(svg);
  legenda.append(el('span', '', 'Menor'), ...cores.map((c) => {
    const amostra = el('i');
    amostra.style.backgroundColor = c;
    return amostra;
  }), el('span', '', 'Maior'));
}

function barrasRegioes(regioes) {
  const maior = Math.max(1, ...regioes.map((r) => r.demanda_pct));
  id('barras-regioes').replaceChildren(...regioes.map((r) => {
    const item = el('div');
    const cabecalho = el('div', 'barra-cabecalho');
    cabecalho.append(el('span', '', r.regiao), el('b', '', pct(r.demanda_pct)));
    const trilho = el('div', 'barra-trilho');
    const barra = el('div', 'barra-preenchimento');
    barra.style.width = (r.demanda_pct / maior * 100) + '%';
    trilho.append(barra);
    item.append(cabecalho, trilho);
    item.title = inteiro(r.municipios) + ' município(s)';
    return item;
  }));
}

function colunasMeses(linhas) {
  const serie = id('serie-dec');
  const anterior = serie.value;
  const disponiveis = series.filter(([chave]) => linhas.some((r) => r[chave] != null));
  serie.replaceChildren(...disponiveis.map(([chave, rotulo]) => new Option(rotulo, chave)));
  serie.disabled = !disponiveis.length;
  if (disponiveis.some(([chave]) => chave === anterior)) serie.value = anterior;
  function desenhar() {
    const coluna = id('barras-meses');
    if (!disponiveis.length) {
      coluna.replaceChildren(el('p', 'sub', 'Série mensal indisponível.'));
      return;
    }
    const dados = [...linhas].sort((a, b) => a.n - b.n);
    const valores = dados.map((r) => r[serie.value]).filter((v) => v != null).sort((a, b) => a - b);
    const mediana = (valores[Math.floor((valores.length - 1) / 2)] + valores[Math.floor(valores.length / 2)]) / 2;
    const maior = Math.max(.01, ...valores);
    coluna.replaceChildren(...dados.map((r) => {
      const v = r[serie.value];
      const bloco = el('div', 'coluna');
      bloco.title = meses[r.n - 1] + ' · ' + (v == null ? 'Sem dado publicado' : num(v, 2) + ' h');
      const area = el('div', 'coluna-area');
      area.append(el('span', 'coluna-valor', num(v, 2)));
      if (v != null) {
        const barra = el('div', 'coluna-barra' + (v < mediana ? ' baixa' : ''));
        barra.style.height = (v / maior * 80) + '%';
        area.append(barra);
      }
      bloco.append(area, el('span', 'coluna-mes', r.mes));
      return bloco;
    }));
  }
  serie.onchange = desenhar;
  desenhar();
}

function dataCompra(linha) {
  const data = el('span', '', dia(linha.data));
  if (linha.nova) data.append(' ', el('span', 'novo', 'Nova'));
  return data;
}

function objetoCompra(linha) {
  if (typeof linha.link === 'string' && /^https?:\/\//i.test(linha.link)) {
    const link = el('a', '', linha.objeto);
    link.href = linha.link;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    return link;
  }
  return linha.objeto;
}

function extrasEnergia(linhas, tabela) {
  const cards = [
    tabela('Falta de luz por região e tendência', linhas('dec_regioes'), [
      ['Região', 'regiao'], ['2024 (h)', 'ano_2024', num], ['2025 (h)', 'ano_2025', num],
      ['Janela de 2026', 'janela_2026'], ['2026 parcial (h)', 'parcial_2026', num],
      ['Variação no mesmo período', 'var_26_25', porcentagem], ['2026 estimado (h)', 'estimado_2026', num],
      ['2027 projetado (h)', 'previsto_2027', num],
    ], { descricao: 'A variação usa os meses em comum de 2025 e 2026 com cobertura suficiente. As linhas regionais usam conjuntos identificados por município.' }),
    tabela('Consumo e rede elétrica por região', linhas('energia_regioes'), [
      ['Região', 'regiao'], ['Consumidores', 'consumidores', inteiro],
      ['Consumo estimado · variação anual', 'cresc_energia_pct', porcentagem], ['Rede', 'rede'],
      ['Alimentadores acima de 80%', 'alimentadores_acima_80_pct', porcentagem], ['Sugestão', 'sugestao'],
    ], { vazio: 'Sem exportação de consumo e rede elétrica para este estado.' }),
    tabela('Clima e risco por região', linhas('clima_regioes'), [
      ['Região', 'regiao'], ['Cidade de referência', 'cidade_ref'], ['Nível', 'nivel'],
      ['Índice', 'indice', num], ['Alertas ativos', 'alertas_agora', inteiro], ['Próximos dias', 'proximos_dias'],
      ['Sugestão', 'sugestao'],
    ], { vazio: 'Sem exportação de clima para este estado.' }),
  ];
  const opcionais = [
    ['energia_estado', 'Resumo da rede no estado', [
      ['Consumidores', 'consumidores', inteiro], ['Novos em 12 meses', 'novos_consumidores_12m', inteiro],
      ['Crescimento de consumidores', 'cresc_consumidores_pct', porcentagem], ['Dados até', 'consumidores_ate'],
      ['Carregamento médio', 'carregamento_medio_pct', porcentagem], ['Regiões com rede no limite', 'regioes_rede_limite', inteiro],
    ], { filtravel: false }],
    ['energia_cidades', 'Cidades com mais novos consumidores', [
      ['Cidade', 'cidade'], ['Região', 'regiao'], ['Novos em 12 meses', 'novos_consumidores_12m', inteiro],
      ['Consumidores', 'consumidores', inteiro], ['Consumo estimado · variação anual', 'cresc_energia_pct', porcentagem],
    ]],
    ['energia_mensal', 'Consumo mensal de energia', [
      ['Mês', 'mes'], ['Consumo (GWh)', 'consumo_gwh', num], ['Variação anual', 'var_anual_pct', porcentagem],
    ]],
    ['clima_alertas', 'Alertas do INMET', [
      ['Evento', 'tipo'], ['Severidade', 'severidade'], ['Início', 'inicio'], ['Fim', 'fim'],
      ['Municípios em destaque', 'cidades'], ['Riscos', 'riscos'],
    ]],
    ['clima_previsao', 'Previsão de cinco dias', [
      ['Região', 'regiao'], ['Cidade', 'cidade'], ['Dia', (r) => dia(r.dia), null, (r) => r.dia], ['Previsão', 'resumo'],
      ['Mínima (°C)', 'temp_min', inteiro], ['Máxima (°C)', 'temp_max', inteiro],
    ]],
    ['clima_historico', 'Histórico mensal de clima', [
      ['Região', 'regiao'], ['Mês', 'mes'], ['Dias observados', 'dias_observados', inteiro],
      ['Dias com alerta', 'dias_com_alerta', inteiro], ['Índice médio', 'indice_medio', num],
    ]],
  ];
  for (const [chave, titulo, campos, opcoes] of opcionais) {
    const registros = linhas(chave);
    if (registros.length) cards.push(tabela(titulo, registros, campos, opcoes));
  }
  return cards;
}

function renderizar(pacote, { uf, nome }, preferencias) {
  const montarTabela = (...args) => tabela(preferencias, ...args);
  const linhas = (chave) => pacote[chave]?.rows || [];
  const regioes = linhas('regioes');
  const cidades = linhas('cidades');
  const cliques = linhas('cliques');
  const compras = linhas('licitacoes');
  const serieMensal = linhas('meses');
  const status = linhas('status')[0] || {};
  const contagemPNCP = status.lic_meses_completos;
  const mesesPNCP = status.lic_meses_previstos;
  id('cobertura-pncp').textContent = mesesPNCP
    ? 'Desde jan/2024, ' + contagemPNCP + ' de ' + mesesPNCP +
      ' meses encerrados foram consultados integralmente nas duas modalidades. A tabela mostra os editais encontrados.'
    : '';
  id('fonte-solar').textContent = status.solar_ate
    ? 'Cadastro de potência fotovoltaica acumulada de ' + dia(status.solar_ate) + '.'
    : 'Sem base fotovoltaica validada para este estado.';
  const lider = regioes[0];
  const cidade = cidades[0];
  const maior = serieMensal.filter((r) => r.dec_h != null).sort((a, b) => b.dec_h - a.dec_h)[0];
  const atualizado = new Date(status.atualizado_em);
  id('atualizacao').textContent = Number.isNaN(atualizado.valueOf())
    ? 'Data da exportação indisponível.'
    : 'Exportado em ' + atualizado.toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });
  id('resumo').textContent = lider
    ? lider.regiao + ' concentra ' + pct(lider.demanda_pct) + ' da demanda estimada em ' + nome + '.'
    : 'Indicadores para ' + nome + '.';
  id('indicadores').replaceChildren(
    indicador('Maior demanda estimada', texto(cidade?.cidade), cidade ? pct(cidade.demanda_pct, 2) + ' do potencial estadual' : 'Sem dados'),
    indicador('Pico de falta de luz', maior ? meses[maior.n - 1] : '—', maior ? num(maior.dec_h, 2) + ' h por consumidor · média 2024–25' : 'Sem dados'),
    indicador('Cliques no Google Ads', cliques.length ? inteiro(status.cliques_total ?? cliques.reduce((n, r) => n + (Number(r.cliques_total) || 0), 0)) : '—',
      cliques.length ? inteiro(cliques.length) + ' cidades no relatório' : 'Aguardando relatório de locais'),
    indicador('Editais encontrados no PNCP', compras.length || contagemPNCP ? inteiro(status.lic_total ?? compras.length) : '—',
      mesesPNCP ? contagemPNCP + ' de ' + mesesPNCP + ' meses encerrados consultados por inteiro' : 'Histórico do PNCP indisponível'),
  );
  desenharMapa(pacote.malha, linhas('municipios'), cliques, uf);
  barrasRegioes(regioes);
  colunasMeses(serieMensal);
  id('recomendacoes').hidden = uf !== 'MG';
  id('tabelas-demanda').replaceChildren(
    montarTabela('Cada região, serviço por serviço', regioes, [
      ['Região', 'regiao'], ...servicos.map((s) => [s, s, porcentagem]), ['Horas sem luz/ano', 'dec_mediana_h', num],
    ], { descricao: 'Participação de cada região no estado por tipo de serviço.' }),
    montarTabela('Municípios com maior demanda estimada', cidades, [
      ['Posição', 'posicao', inteiro], ['Cidade', 'cidade'], ['Região', 'regiao'],
      ['Participação', 'demanda_pct', (v) => pct(v, 2)],
      ['Horas sem luz/ano', (r) => num(r.dec_h) + (r.dec_estimado && r.dec_h != null ? '*' : ''), texto, (r) => r.dec_h],
      ['Compras públicas', 'licitacoes', (v) => status.lic_desde || compras.length ? inteiro(v) : '—'],
    ], { descricao: 'Até 30 municípios por estado. Horas sem luz em 2025. * Estimativa pela região imediata ou pelo estado.' }),
  );
  id('servicos').replaceChildren(...servicos.map((servico) => montarTabela(
    servico === 'Locação' ? 'Locação a partir de 40 kVA' : servico,
    linhas('servicos').filter((r) => r.servico === servico),
    [['Cidade', (r) => r.posicao + '. ' + r.cidade, null, (r) => r.cidade], ['Participação', 'parte_pct', porcentagem]], { compacta: true, filtravel: false },
  )));
  id('tabelas-energia').replaceChildren(...extrasEnergia(linhas, montarTabela));
  id('tabelas-cliques').replaceChildren(montarTabela('Cliques por cidade', cliques, [
    ['Posição', 'posicao', inteiro], ['Cidade', 'cidade'], ['Região', 'regiao'],
    ['2024', 'cliques_2024', inteiro], ['2025', 'cliques_2025', inteiro], ['2026', 'cliques_2026', inteiro],
    ['Projeção 2027', 'projecao_2027', inteiro], ['Demanda estimada', 'demanda_estimada_pct', (v) => pct(v, 2)],
  ], { vazio: 'Adicione à exportação o relatório de locais do Google Ads para visualizar os cliques reais por cidade.' }));
  const buscas = linhas('buscas');
  if (buscas.length) id('tabelas-cliques').append(montarTabela('Pesquisas no Google por cidade', buscas, [
    ['Cidade', 'cidade'], ['Total', 'buscas_total', inteiro], ['2024', 'buscas_2024', inteiro],
    ['2025', 'buscas_2025', inteiro], ['2026', 'buscas_2026', inteiro], ['Projeção 2027', 'projecao_2027', inteiro],
  ]));
  id('tabelas-compras').replaceChildren(montarTabela('Compras públicas com gerador', compras, [
    ['Publicação', dataCompra, null, (r) => r.data], ['Cidade', 'cidade'], ['Tipo', 'tipo'], ['Objeto', objetoCompra],
    ['Valor estimado', 'valor', (v) => v == null ? '—' : 'R$ ' + inteiro(v)],
  ], { vazio: 'Nenhum edital foi encontrado nos registros consultados deste estado.' }));
}

async function iniciar() {
  const seletor = id('estado');
  const estados = await ler('dados/estados.json');
  seletor.replaceChildren(...estados.map(({ uf, nome }) => new Option(nome, uf)));
  seletor.disabled = false;
  const inicial = new URL(location.href).searchParams.get('uf');
  if (estados.some(({ uf }) => uf === inicial)) seletor.value = inicial;
  const preferenciasPorEstado = new Map();
  let pedido;
  async function trocar(silencioso = false) {
    pedido?.abort();
    pedido = new AbortController();
    const { signal } = pedido;
    const estado = estados.find(({ uf }) => uf === seletor.value);
    const aviso = id('carregamento');
    const municipio = silencioso ? id('municipio').value : '';
    if (!silencioso) {
      aviso.hidden = false;
      aviso.textContent = 'Carregando dados de ' + estado.nome + '…';
      id('painel').hidden = true;
      id('atualizacao').textContent = 'Abrindo exportação…';
    }
    try {
      const pacote = await ler('dados/' + estado.uf + '.json', signal);
      if (signal.aborted) return;
      id('painel').hidden = false;
      if (!preferenciasPorEstado.has(estado.uf)) preferenciasPorEstado.set(estado.uf, new Map());
      renderizar(pacote, estado, preferenciasPorEstado.get(estado.uf));
      if (municipio) {
        id('municipio').value = municipio;
        id('municipio').dispatchEvent(new Event('input'));
      }
      const url = new URL(location.href);
      url.searchParams.set('uf', estado.uf);
      history.replaceState(null, '', url);
      aviso.hidden = true;
      return true;
    } catch (erro) {
      if (signal.aborted) return;
      console.error(erro);
      if (silencioso) return;
      id('painel').hidden = true;
      id('atualizacao').textContent = 'Exportação indisponível.';
      aviso.textContent = 'Não foi possível carregar os dados de ' + estado.nome + '.';
    }
  }
  seletor.onchange = () => trocar();
  await trocar();
  const nomes = {
    pncp: 'PNCP · publicações recentes',
    historico_pncp: 'PNCP · preenchimento do histórico',
    aneel_dec: 'ANEEL · falta de luz',
    demanda: 'Demanda estimada',
    inmet: 'INMET · alertas e previsão',
    energia: 'ANEEL e ONS · consumo, rede e carga',
    solar: 'ANEEL · potência fotovoltaica acumulada',
  };
  const horario = (valor) => valor
    ? new Date(valor).toLocaleString('pt-BR', {
      dateStyle: 'short', timeStyle: 'short', timeZone: 'America/Sao_Paulo',
    }) + ' (Brasília)'
    : 'Ainda sem coleta válida';
  let versao;
  let versaoConsultada = false;
  let verificando = false;
  async function verificar() {
    if (document.hidden || verificando) return;
    verificando = true;
    try {
      const nova = await ler('dados/coletas.json');
      if (versaoConsultada && nova.versao !== versao) {
        if (id('painel').hidden || !await trocar(true)) return;
      }
      versao = nova.versao;
      versaoConsultada = true;
      const fontes = Object.entries(nova.fontes);
      id('coletas').hidden = !fontes.length;
      id('coletas-lista').replaceChildren(...fontes.map(([nome, fonte]) => {
        const detalhe = fonte.estado === 'erro'
          ? ' · tentativa com falha em ' + horario(fonte.tentativa)
          : fonte.detalhe ? ' · ' + fonte.detalhe : '';
        return el('li', '', (nomes[nome] || nome) + ' — ' + horario(fonte.sucesso) + detalhe);
      }));
    } catch {
      // A próxima verificação pode recuperar a conexão.
    } finally {
      verificando = false;
    }
  }
  await verificar();
  setInterval(verificar, 60_000);
  document.addEventListener('visibilitychange', verificar);
}

iniciar().catch((erro) => {
  console.error(erro);
  id('atualizacao').textContent = 'Exportação indisponível.';
  id('carregamento').textContent = 'Não foi possível abrir a lista de estados. Gere a versão publicável e abra o painel pelo servidor HTTP.';
});
