/* Kanban do Comercial: arrastar cartões entre etapas (SortableJS) e salvar no servidor. */
(function () {
  "use strict";
  var quadro = document.querySelector("[data-kanban]");
  if (!quadro) return;
  var erroBox = document.querySelector("[data-erro-kanban]");
  var dialogo = document.querySelector("[data-dialogo-perda]");

  function csrf() {
    var el = document.querySelector("input[name=csrfmiddlewaretoken]");
    return el ? el.value : "";
  }

  function mostrarErro(texto, url) {
    erroBox.textContent = texto + " ";
    if (url) {
      var a = document.createElement("a");
      a.href = url;
      a.textContent = "Abrir o negócio";
      erroBox.appendChild(a);
    }
    erroBox.hidden = !texto;
  }

  function ordem(coluna) {
    return Array.prototype.map.call(coluna.querySelectorAll(".cartao"), function (c) { return c.dataset.id; });
  }

  function atualizarContagens() {
    quadro.querySelectorAll(".coluna").forEach(function (col) {
      var n = col.querySelectorAll(".cartao").length;
      var span = col.querySelector(".coluna-topo b span");
      if (span) span.textContent = n;
    });
  }

  function pedirMotivo() {
    return new Promise(function (resolve) {
      if (!dialogo || !dialogo.showModal) { resolve(window.prompt("Motivo da perda:") ? { motivo: "Outro" } : null); return; }
      var form = dialogo.querySelector("form");
      form.reset();
      dialogo.addEventListener("close", function fechar() {
        dialogo.removeEventListener("close", fechar);
        if (dialogo.returnValue !== "ok") { resolve(null); return; }
        resolve({ motivo: form.motivo.value, detalhe: form.detalhe.value });
      });
      dialogo.showModal();
    });
  }

  function enviar(id, etapa, coluna, extra) {
    var corpo = Object.assign({ etapa: etapa, ordem: ordem(coluna) }, extra || {});
    return fetch("/admin/comercial/negocios/" + encodeURIComponent(id) + "/mover", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
      body: JSON.stringify(corpo)
    }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); });
  }

  function desfazer(ev) {
    var ref = ev.from.children[ev.oldIndex] || null;
    ev.from.insertBefore(ev.item, ref);
    atualizarContagens();
  }

  if (quadro.dataset.podeMover !== "1" || !window.Sortable) return;

  quadro.querySelectorAll(".cartoes").forEach(function (coluna) {
    window.Sortable.create(coluna, {
      group: "negocios", animation: 150, ghostClass: "cartao-fantasma", delay: 120, delayOnTouchOnly: true,
      onEnd: function (ev) {
        if (ev.from === ev.to && ev.oldIndex === ev.newIndex) return;
        var destino = ev.to, id = ev.item.dataset.id;
        mostrarErro("");
        atualizarContagens();
        var cor = getComputedStyle(destino.closest(".coluna")).getPropertyValue("--cor");
        ev.item.style.setProperty("--cor", cor);
        var tentar = function (extra) {
          return enviar(id, destino.dataset.etapa, destino, extra).then(function (x) {
            if (x.ok) return;
            if (x.j.precisaMotivo) {
              return pedirMotivo().then(function (m) { if (m) return tentar(m); desfazer(ev); });
            }
            desfazer(ev);
            mostrarErro(x.j.erro || "Não foi possível mover.", x.j.faltam && x.j.faltam.length ? x.j.url : null);
          });
        };
        tentar().catch(function () { desfazer(ev); mostrarErro("Sem conexão. Tente de novo."); });
      }
    });
  });

  var botao = document.querySelector("[data-alternar-cartao]");
  if (botao) botao.addEventListener("click", function () {
    var compacto = quadro.classList.toggle("compacto");
    document.cookie = "crm_cartao=" + (compacto ? "compacto" : "detalhado") + ";path=/;max-age=31536000;samesite=lax";
    botao.textContent = compacto ? "Cartão detalhado" : "Cartão compacto";
  });

  // O quadro vai até o fim da janela: a barra de rolagem horizontal fica sempre no rodapé
  function ajustarAltura() {
    var q = document.querySelector("[data-kanban]");
    if (!q || window.innerWidth <= 900) { if (q) q.style.height = ""; return; }
    var topo = q.getBoundingClientRect().top + window.scrollY;
    q.style.height = Math.max(360, window.innerHeight - topo - 16) + "px";
  }
  document.addEventListener("DOMContentLoaded", ajustarAltura);
  window.addEventListener("resize", ajustarAltura);
})();
