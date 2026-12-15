/* Atualização automática, aba de clima e fontes da página GenBess.
   Depende das funções e dos dados carregados pelo script principal (index.html). */

(function () {
  'use strict';
  var estado = { rodando: false, ultimoSucesso: null, proxima: null, erro: null };
  var carregando = false;

  function pintarSync(texto, classe) {
    var alvo = document.getElementById('sync-texto');
    var caixa = document.getElementById('sync');
    if (alvo) alvo.innerHTML = texto;
    if (caixa) caixa.className = 'sync' + (classe ? ' ' + classe : '');
  }

  function atualizarSync() {
    if (!hasServer) {
      pintarSync('Atualização automática a cada 1 hora. Os números novos aparecem aqui sem recarregar a página.');
      return;
    }
    if (estado.rodando) {
      pintarSync('Atualizando os dados agora. A página continua mostrando a última versão até terminar.', 'busca');
      return;
    }
    var texto = 'Atualização automática a cada 1 hora.';
    if (estado.ultimoSucesso) texto = 'Última atualização dos dados: <b>' + esc(quando(estado.ultimoSucesso)) + '</b>.';
    if (estado.proxima) texto += ' Próxima: <b>' + esc(quando(estado.proxima)) + '</b>.';
    if (estado.erro) texto += ' A última rodada falhou; os dados anteriores continuam no ar.';
    pintarSync(texto, estado.erro ? 'erro' : '');
  }

  function abaDisponivel(a) {
    if (!a || !ABAS[a]) return false;
    if (a === 'robo') return !!D.robo;
    if (a === 'clima') return T('clima_regioes').length > 0 || T('clima_alertas').length > 0;
    return true;
  }

  async function verificarStatus() {
    try {
      var r = await fetch('api/status', { cache: 'no-store' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      var s = await r.json();
      hasServer = true;
      estado.rodando = !!s.rodando;
      estado.ultimoSucesso = s.ultimo_sucesso || null;
      estado.proxima = s.proxima_atualizacao || null;
      estado.erro = s.ultimo_erro || null;
      atualizarSync();
      if (s.gerado_em && D && s.gerado_em !== D.gerado_em) await carregarDados(false);
    } catch (_) {
      hasServer = false;
      estado.rodando = false;
      atualizarSync();
    }
  }

  async function carregarDados(primeira) {
    if (carregando) return;
    carregando = true;
    try {
      var r = await fetch('dados.json?ts=' + Date.now(), { cache: 'no-store' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      var novo = await r.json();
      if (!novo || !novo.tabelas || !novo.ufs || !novo.ufs.length) throw new Error('formato inesperado');
      var semD = !D;
      if (D && novo.gerado_em && D.gerado_em === novo.gerado_em && !primeira) return;
      D = novo;
      if (!uf || D.ufs.indexOf(uf) < 0) uf = D.ufs[0];
      if (semD) {
        var h = (location.hash || '').slice(1);
        aba = abaDisponivel(h) ? h : 'demanda';
      } else if (!abaDisponivel(aba)) {
        aba = 'demanda';
      }
      desenhar();
    } catch (e) {
      if (!D) {
        document.getElementById('main').innerHTML = '<p class="vazio">Não foi possível carregar os dados: ' + esc(e && e.message ? e.message : e) + '</p>';
        pintarSync('Não foi possível carregar os dados agora. A página tenta de novo em instantes.', 'erro');
      } else {
        pintarSync('Não consegui buscar a atualização: ' + esc(e && e.message ? e.message : e) + '. Os dados anteriores continuam no ar.', 'erro');
      }
    } finally {
      carregando = false;
    }
  }

  async function ciclo() {
    await verificarStatus();
    if (!hasServer) await carregarDados(false);
  }

  // Aba de clima: alertas e previsão do INMET cruzados com a falta de luz típica do mês.
  ABAS.clima = function () {
    var reg = TU('clima_regioes').slice().sort(function (a, b) { return (a.ordem - b.ordem) || (b.prioridade - a.prioridade); });
    var alertas = TU('clima_alertas');
    var ativos = alertas.filter(function (a) { return a.agora; });
    var agoraTxt = D.meta.clima_regioes && D.meta.clima_regioes['Atualizado em'];
    if (!reg.length && !alertas.length) {
      return '<div class="card"><h2>Clima e alertas (INMET)</h2><p class="vazio">Ainda sem dados do INMET para ' + esc(NOMES[uf]) + '. A próxima rodada horária busca os alertas e a previsão de 5 dias.</p></div>';
    }
    var reforcar = reg.filter(function (r) { return r.nivel === 'Reforçar já'; });
    var atencao = reg.filter(function (r) { return r.nivel === 'Atenção'; });
    var comAlerta = reg.filter(function (r) { return (r.alertas_agora || 0) > 0; });
    var html = '<p class="lead">Em ' + esc(NOMES[uf]) + ', ' +
      (ativos.length ? '<b>' + ativos.length + ' alerta(s) do INMET ativo(s)</b> podem derrubar a rede nos próximos dias.' : 'o INMET não tem alerta ativo agora, mas a previsão de 5 dias ainda orienta onde reforçar locação e manutenção.') +
      ' O índice cruza alertas, chuva forte, rajadas e a falta de luz típica deste mês.</p>' +
      '<div class="kpis">' +
      kpi('Alertas ativos agora', ativos.length, ativos.length ? alertas.length + ' no total para os próximos dias' : 'monitoramento do INMET') +
      kpi('Regiões em Reforçar já', reforcar.length, 'índice 3,0 ou mais') +
      kpi('Regiões em Atenção', atencao.length, 'índice entre 1,2 e 2,99') +
      kpi('Regiões com alerta agora', comAlerta.length, 'de ' + reg.length + ' regiões do estado') +
      '</div>';
    if (reg.length) {
      html += '<div class="card"><h2>Risco e sugestão por região</h2>' +
        '<p class="sub">' + (agoraTxt ? 'Atualizado em ' + esc(agoraTxt) + '. ' : '') +
        'Reforçar já = 3,0 ou mais; Atenção = 1,2 a 2,99. O robô não altera anúncios: são sugestões.</p>' +
        tabela([
          ['Região', function (r) { return esc(r.regiao) + (r.cidade_ref ? '<div class="sub">ref.: ' + esc(r.cidade_ref) + '</div>' : ''); }],
          ['Nível', function (r) { return '<span class="pill ' + nivelClasse(r.nivel) + '">' + esc(r.nivel) + '</span>'; }],
          ['Índice', function (r) { return nf(r.indice, 2); }, 'n'],
          ['Demanda', function (r) { return nf(r.demanda_pct) + '%'; }, 'n'],
          ['Alertas', function (r) { return (r.alertas_agora || 0) + ' agora<div class="sub">' + (r.alertas || 0) + ' no total</div>'; }],
          ['Quando', function (r) { return esc(r.quando || '—'); }],
          ['Próximos dias', function (r) { return esc(r.proximos_dias || '—'); }],
          ['Sugestão', function (r) { return esc(r.sugestao || '—'); }]
        ], reg) + '</div>';
      var destaque = reg.slice(0, 4).filter(function (r) { return r.palavras; });
      if (destaque.length) {
        html += '<div class="card"><h2>Palavras-chave sugeridas para os anúncios</h2>' +
          '<p class="sub">Para as regiões com maior prioridade agora. O robô não mexe nas campanhas.</p><ul class="lista-clima">' +
          destaque.map(function (r) {
            return '<li><b>' + esc(r.regiao) + ' (' + esc(r.nivel) + '):</b> ' + esc(r.palavras) + '</li>';
          }).join('') + '</ul></div>';
      }
    }
    if (alertas.length) {
      html += '<div class="card"><h2>Alertas do INMET que pegam ' + esc(NOMES[uf]) + '</h2>' +
        tabela([
          ['Tipo', function (a) { return esc(a.tipo || '—'); }],
          ['Severidade', function (a) { return '<span class="pill ' + (a.nivel === 'vermelho' ? 'bad' : a.nivel === 'laranja' ? 'warn' : '') + '">' + esc(a.severidade || '—') + '</span>'; }],
          ['Agora', function (a) { return a.agora ? '<span class="pill warn">Ativo</span>' : 'Próximos dias'; }],
          ['Regiões', function (a) { return esc(a.regioes || '—'); }],
          ['Municípios', function (a) { return nf(a.municipios, 0); }, 'n'],
          ['Demanda atingida', function (a) { return nf(a.demanda_atingida_pct) + '%'; }, 'n'],
          ['Início', function (a) { return dataCurta(a.inicio); }],
          ['Fim', function (a) { return dataCurta(a.fim); }],
          ['Aviso', function (a) { return a.link ? '<a href="' + esc(a.link) + '" target="_blank" rel="noopener">Ver no INMET</a>' : '—'; }]
        ], alertas) + '</div>';
    }
    html += '<p class="sub">Fonte: INMET (alertas ativos e previsão de 5 dias) e ANEEL (falta de luz típica do mês). Esta aba é atualizada a cada rodada horária.</p>';
    return html;
  };

  ABAS.fontes = function () {
    var meta = D.meta.regioes || {};
    var partes = '';
    if (T('clima_regioes').length || T('clima_alertas').length) {
      partes += '<div class="card"><h2>Clima e alertas (INMET)</h2><p>Os alertas ativos e a previsão de 5 dias de cada região estão na aba <b>Clima</b>. Eles entram no momento da nota de prioridade e nas sugestões de palavras-chave.</p><p class="sub">Atualização: a cada rodada horária.</p></div>';
    } else {
      partes += pend('Clima e alertas (INMET)');
    }
    if (T('licitacoes').length) {
      partes += '<div class="card"><h2>Compras públicas (PNCP)</h2><p>' + T('licitacoes').length + ' compras com gerador, QTA ou subestação encontradas no histórico local. As mais recentes aparecem na aba <b>Demanda</b>.</p><p class="sub">Atualização: a cada rodada horária, com um pedaço do histórico antigo por vez.</p></div>';
    } else {
      partes += pend('Produtos e concorrentes (PNCP)');
    }
    partes += pend('Contratações e demissões (Novo CAGED)');
    partes += '<div class="card"><h2>Fontes e método</h2><p>' + esc(meta['Fontes'] || '') + '</p><p class="sub">' + esc(meta['Observação'] || '') + '</p>' +
      '<p class="sub">A demanda estimada é um potencial calculado a partir de empregos por setor (IBGE CEMPRE 2024), energia solar instalada (ANEEL) e quedas de luz, não o volume de buscas. Só entram dados de 2024 em diante. As notas de prioridade e a verba sugerida redistribuem os pesos quando algum sinal ainda não tem dados.</p>' +
      '<p class="sub">' + (hasServer
        ? 'Atualização automática a cada 1 hora no servidor. Para aprovar ou recusar anúncios, use o painel do robô em <a href="/robo">/robo</a>.'
        : 'Os dados são atualizados a cada 1 hora. A aprovação de anúncios fica no painel do robô, quando a aplicação estiver rodando com servidor.') + '</p></div>';
    return partes;
  };

  (async function iniciar() {
    await verificarStatus();
    await carregarDados(true);
    setInterval(ciclo, 60000);
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) ciclo();
    });
  })();
})();
