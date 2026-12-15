/*
 * Rastreio de cliques de anúncio – GenBess
 *
 * Coloque este script em todas as páginas do site (antes de </body>), trocando
 * ENDERECO_DO_ROBO pelo endereço público do painel do robô.
 *
 * No Google Ads, configure o "Sufixo do URL final" da conta como:
 *   gb_termo={keyword}&gb_loc={loc_physical_ms}&gb_camp={campaignid}
 *
 * O script só envia algo quando a visita veio de um anúncio (tem gclid ou gb_termo).
 * Ele manda o aviso quando a pessoa sai da página, junto com o tempo de visita
 * e se ela rolou a página (usado pela varredura antifraude).
 */
(function () {
  var ENDERECO_DO_ROBO = "https://SEU-ROBO.exemplo.com.br/api/clique";
  var p = new URLSearchParams(location.search);
  var termo = p.get("gb_termo") || p.get("utm_term");
  if (!termo && !p.get("gclid")) return;

  var inicio = Date.now();
  var rolou = false;
  addEventListener("scroll", function () { if (scrollY > 200) rolou = true; }, { passive: true });

  var enviado = false;
  function enviar() {
    if (enviado) return;
    enviado = true;
    var dados = {
      termo: termo || "",
      loc_id: p.get("gb_loc") || "",
      campanha: p.get("gb_camp") || "",
      gclid: p.get("gclid") || "",
      user_agent: navigator.userAgent,
      automatizado: navigator.webdriver === true,
      duracao_s: (Date.now() - inicio) / 1000,
      rolou_pagina: rolou
    };
    var corpo = new Blob([JSON.stringify(dados)], { type: "text/plain" });
    if (!(navigator.sendBeacon && navigator.sendBeacon(ENDERECO_DO_ROBO, corpo))) {
      fetch(ENDERECO_DO_ROBO, { method: "POST", body: corpo, keepalive: true, mode: "cors" });
    }
  }
  addEventListener("pagehide", enviar);
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "hidden") enviar();
  });
})();
