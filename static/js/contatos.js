/* Contatos: autopreenchimento por CNPJ e CEP (consulta no servidor, que usa a BrasilAPI). */
(function () {
  "use strict";

  function digitos(v) { return (v || "").replace(/\D/g, ""); }

  function preencher(form, dados, sobrescrever) {
    Object.keys(dados).forEach(function (k) {
      var el = form.querySelector('[name="' + k + '"]');
      if (!el || !dados[k]) return;
      if (sobrescrever || !el.value.trim()) el.value = dados[k];
    });
  }

  function aviso(campo, texto, erro) {
    var antigo = campo.parentNode.querySelector(".ajuda[data-consulta]");
    if (antigo) antigo.remove();
    if (!texto) return;
    var div = document.createElement("div");
    div.className = "ajuda";
    div.setAttribute("data-consulta", "");
    div.textContent = texto;
    if (erro) div.style.color = "var(--danger)";
    campo.parentNode.appendChild(div);
  }

  function consultar(campo, url, onOk) {
    aviso(campo, "Buscando...");
    fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (x) {
        if (!x.ok) { aviso(campo, x.j.erro || "Não encontrado.", true); return; }
        aviso(campo, "");
        onOk(x.j);
      })
      .catch(function () { aviso(campo, "Consulta indisponível. Preencha manualmente.", true); });
  }

  document.querySelectorAll("form[data-autopreencher]").forEach(function (form) {
    var ultimoCnpj = "", ultimoCep = "";
    var cnpj = form.querySelector("[data-cnpj]");
    if (cnpj) cnpj.addEventListener("blur", function () {
      var d = digitos(cnpj.value);
      if (d.length !== 14 || d === ultimoCnpj) return;
      ultimoCnpj = d;
      consultar(cnpj, "/admin/contatos/consulta/cnpj?cnpj=" + d, function (j) {
        preencher(form, j, false);
        if (j.situacao && j.situacao !== "ATIVA") aviso(cnpj, "Situação na Receita: " + j.situacao, true);
      });
    });
    var cep = form.querySelector("[data-cep]");
    if (cep) cep.addEventListener("blur", function () {
      var d = digitos(cep.value);
      if (d.length !== 8 || d === ultimoCep) return;
      ultimoCep = d;
      consultar(cep, "/admin/contatos/consulta/cep?cep=" + d, function (j) { preencher(form, j, true); });
    });
  });
})();
