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
        var socios = j.socios || [];
        var dados = {};
        Object.keys(j).forEach(function (k) { if (k !== "socios") dados[k] = j[k]; });
        preencher(form, dados, false);
        var tel = form.querySelector('[name="telefone"]');
        if (tel && j.telefone2 && !tel.value.trim()) tel.value = j.telefone2;
        var end = form.querySelector("[data-endereco]");
        if (end && (j.cep || j.endereco)) end.open = true;
        var resumo = form.querySelector("[data-receita]");
        if (resumo) {
          var partes = [];
          if (j.situacao) partes.push("Situação: " + j.situacao);
          if (j.porteNome) partes.push(j.porteNome);
          if (j.abertura) partes.push("aberta em " + j.abertura.split("-").reverse().join("/"));
          if (j.segmento) partes.push(j.segmento);
          resumo.textContent = "Dados da Receita: " + partes.join(" · ");
          resumo.hidden = !partes.length;
        }
        var caixa = form.querySelector("[data-socios]");
        var campo = form.querySelector('[name="socios"]');
        if (caixa && campo) {
          campo.value = socios.map(function (s) { return s.nome + "|" + (s.cargo || ""); }).join("\n");
          caixa.hidden = !socios.length;
          var nomes = caixa.querySelector("[data-socios-nomes]");
          if (nomes) nomes.textContent = socios.length ? "(" + socios.map(function (s) { return s.nome; }).join(", ") + ")" : "";
        }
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
