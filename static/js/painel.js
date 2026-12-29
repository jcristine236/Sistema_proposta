// Comportamentos do painel que no Next eram componentes React (sem build, sem eval).
// Tudo por atributos data-*, para funcionar com a CSP com nonce.
(function () {
  "use strict";

  // Logo com "tamanho visual" igual para todas as empresas (src/components/Logo.tsx)
  var PROPORCAO_REF = 3;
  function ajustarLogo(img) {
    if (!img.naturalWidth || !img.naturalHeight) return;
    var altura = Number(img.dataset.altura) || 56;
    var larguraMax = Number(img.dataset.larguraMax) || 0;
    var r = img.naturalWidth / img.naturalHeight;
    var h = altura * Math.sqrt(PROPORCAO_REF / r);
    h = Math.max(altura * 0.55, Math.min(altura * 1.5, h));
    if (larguraMax && h * r > larguraMax) h = larguraMax / r;
    img.style.height = Math.round(h) + "px";
    img.style.opacity = "1";
  }
  window.ajustarLogos = function (raiz) {
    (raiz || document).querySelectorAll("img[data-logo]").forEach(function (img) {
      if (img.complete) ajustarLogo(img);
      else img.addEventListener("load", function () { ajustarLogo(img); }, { once: true });
    });
  };

  document.addEventListener("DOMContentLoaded", function () {
    window.ajustarLogos();

    // Troca de empresa na lateral: envia e trava o select até recarregar
    document.querySelectorAll("form[data-empresa-ativa] select").forEach(function (sel) {
      sel.addEventListener("change", function () {
        sel.form.submit();
        sel.disabled = true;
      });
    });
  });

  // Botão "Salvando..." / "Entrando..." enquanto o formulário envia
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (e.defaultPrevented || !form.dataset || !form.dataset.enviando) return;
    var btn = form.querySelector("button:not([type=button])");
    if (btn) {
      btn.textContent = form.dataset.enviando;
      setTimeout(function () { btn.disabled = true; }, 0);
    }
  });

  // Confirmação antes de ações destrutivas: <button data-confirmar="Excluir X?">
  document.addEventListener("click", function (e) {
    var el = e.target.closest("[data-confirmar]");
    if (el && !window.confirm(el.dataset.confirmar)) e.preventDefault();
  });

  // Segmento salvo: escolher na lista já aplica
  document.addEventListener("change", function (e) {
    var el = e.target.closest("[data-ir-segmento]");
    if (!el) return;
    var u = new URL(window.location.href);
    var aba = u.searchParams.get("aba");
    var q = new URLSearchParams();
    if (aba) q.set("aba", aba);
    if (el.value) q.set("segmento", el.value);
    window.location.href = u.pathname + "?" + q.toString();
  });

  // "Copiar link": <button data-copiar="https://...">
  document.addEventListener("click", function (e) {
    var el = e.target.closest("[data-copiar]");
    if (!el) return;
    e.preventDefault();
    var texto = el.textContent;
    Promise.resolve(navigator.clipboard && navigator.clipboard.writeText(el.dataset.copiar)).catch(function () {});
    el.textContent = "Copiado!";
    setTimeout(function () { el.textContent = texto; }, 2000);
  });

  // Contrato no D4Sign: <button data-contrato="/admin/propostas/<id>/contrato"> (BotaoContrato.tsx)
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-contrato]");
    if (!btn) return;
    e.preventDefault();
    var antigo = btn.parentNode.querySelector(".alerta");
    if (antigo) antigo.remove();
    if (!window.confirm("Gerar o contrato no D4Sign e enviar para assinatura (cliente + empresa)?")) return;
    var texto = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Gerando contrato…";
    var m = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
    fetch(btn.dataset.contrato, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": m ? decodeURIComponent(m[1]) : "" } })
      .then(function (r) { return r.json().catch(function () { return { erro: "Falha ao gerar o contrato no D4Sign." }; }); },
            function () { return { erro: "Falha ao gerar o contrato no D4Sign." }; })
      .then(function (r) {
        btn.disabled = false;
        btn.textContent = texto;
        var msg = document.createElement("div");
        msg.className = "alerta " + (r.erro ? "erro" : "ok");
        msg.style.marginTop = "10px";
        msg.textContent = r.erro || "Contrato criado no D4Sign e enviado para assinatura.";
        btn.parentNode.appendChild(msg);
      });
  });

  // ------------------------------------------------------------------ menu por departamentos
  // Trilho: cada botão abre ao lado o painel do departamento; Esc, clique fora ou o mesmo botão fecham.
  var CHAVE_SECOES = "menu-secoes";
  function lerSecoes() {
    try { return JSON.parse(localStorage.getItem(CHAVE_SECOES) || "{}") || {}; } catch (e) { return {}; }
  }
  function fecharPaineis() {
    document.querySelectorAll("[data-painel]").forEach(function (p) { p.hidden = true; });
    document.querySelectorAll("[data-depto]").forEach(function (b) { b.setAttribute("aria-expanded", "false"); });
  }
  function abrirPainel(chave) {
    var painel = document.querySelector('[data-painel="' + chave + '"]');
    var aberto = painel && !painel.hidden;
    fecharPaineis();
    if (!painel || aberto) return;
    painel.hidden = false;
    var btn = document.querySelector('[data-depto="' + chave + '"]');
    if (btn) btn.setAttribute("aria-expanded", "true");
    var foco = painel.querySelector("a.item, summary, select");
    if (foco) foco.focus({ preventScroll: true });
  }
  document.addEventListener("DOMContentLoaded", function () {
    // Seções: abrem como o usuário deixou (a da página atual sempre aberta)
    var salvas = lerSecoes();
    document.querySelectorAll("details[data-secao]").forEach(function (d) {
      var k = d.dataset.secao;
      if (!d.hasAttribute("data-ativa") && k in salvas) d.open = !!salvas[k];
      d.addEventListener("toggle", function () {
        var atual = lerSecoes();
        atual[k] = d.open;
        try { localStorage.setItem(CHAVE_SECOES, JSON.stringify(atual)); } catch (e) { /* sem espaço */ }
      });
    });
  });
  // Departamento com painel: o clique abre o painel resumido; o menu abre ao passar o mouse
  // (ou pelo teclado: seta para a direita) e pelo item "Painel resumido" dentro dele.
  var timerMenu = null;
  function agendar(fn, ms) { clearTimeout(timerMenu); timerMenu = setTimeout(fn, ms); }
  var mouseFino = window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches;
  document.addEventListener("mouseover", function (e) {
    if (!mouseFino) return;
    var btn = e.target.closest("[data-depto-painel]");
    if (btn) {
      agendar(function () {
        var p = document.querySelector('[data-painel="' + btn.dataset.depto + '"]');
        if (p && p.hidden) abrirPainel(btn.dataset.depto);
      }, 250);
      return;
    }
    if (e.target.closest("[data-painel]") || e.target.closest("[data-depto]")) { clearTimeout(timerMenu); return; }
    var aberto = document.querySelector("[data-painel]:not([hidden])");
    var dono = aberto && document.querySelector('[data-depto="' + aberto.dataset.painel + '"]');
    if (dono && dono.hasAttribute("data-depto-painel")) agendar(fecharPaineis, 400);
  });
  document.addEventListener("keydown", function (e) {
    var btn = e.target.closest && e.target.closest("[data-depto-painel]");
    if (btn && e.key === "ArrowRight") { e.preventDefault(); abrirPainel(btn.dataset.depto); }
  });
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-depto]");
    if (btn && btn.hasAttribute("data-depto-painel")) return; // segue o link do painel
    if (btn) { abrirPainel(btn.dataset.depto); return; }
    if (!e.target.closest("[data-painel]")) fecharPaineis();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") fecharPaineis();
  });

  // Estrela: fixa/tira o item dos Favoritos sem recarregar
  document.addEventListener("click", function (e) {
    var est = e.target.closest("[data-favoritar]");
    if (!est) return;
    e.preventDefault();
    var href = est.dataset.favoritar;
    var m = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
    var corpo = new URLSearchParams({ href: href });
    fetch("/admin/favoritos", {
      method: "POST", credentials: "same-origin", body: corpo,
      headers: { "X-CSRFToken": m ? decodeURIComponent(m[1]) : "" },
    }).then(function (r) { return r.json(); }).then(function (j) {
      if (!j || !j.ok) return;
      document.querySelectorAll('[data-favoritar="' + CSS.escape(href) + '"]').forEach(function (b) {
        b.classList.toggle("on", j.marcado);
        b.textContent = j.marcado ? "★" : "☆";
        b.setAttribute("aria-pressed", j.marcado ? "true" : "false");
        b.title = j.marcado ? "Tirar dos favoritos" : "Fixar nos favoritos";
      });
      var lista = document.querySelector("[data-lista-fav]");
      if (!lista) return;
      var existente = lista.querySelector('[data-fav="' + CSS.escape(href) + '"]');
      if (!j.marcado) { if (existente) existente.remove(); return; }
      if (existente) return;
      var a = document.createElement("a");
      a.href = href; a.className = "item"; a.dataset.fav = href;
      var icone = est.parentNode.querySelector("a svg");
      if (icone) a.appendChild(icone.cloneNode(true));
      a.appendChild(document.createTextNode(est.dataset.rotulo || ""));
      lista.appendChild(a);
    }).catch(function () {});
  });

  // Oportunidade: busca no catálogo de produtos/serviços; se não achar, oferece cadastrar um novo
  document.addEventListener("input", function (e) {
    var campo = e.target.closest && e.target.closest("[data-busca-produto]");
    if (!campo) return;
    var form = campo.form, valor = campo.value.trim().toLowerCase();
    var op = null;
    var lista = document.getElementById(campo.getAttribute("list"));
    if (lista) Array.prototype.forEach.call(lista.options, function (o) { if (o.value.toLowerCase() === valor) op = o; });
    var aviso = form.querySelector("[data-novo-produto]");
    if (aviso) aviso.hidden = !valor || !!op;
    var preco = form.querySelector('[name="preco"]');
    if (preco) preco.placeholder = op ? "Preço (" + op.dataset.preco.replace(".", ",") + ")" : "Preço";
    if (preco && !op) preco.required = !!valor;
  });

  // Relatórios: "Escolher datas" mostra os campos De/Até
  document.addEventListener("change", function (e) {
    var sel = e.target.closest && e.target.closest("[data-periodo]");
    if (!sel) return;
    sel.form.querySelectorAll("[data-datas]").forEach(function (x) { x.hidden = sel.value !== "datas"; });
  });
})();
