/* Editor de e-mail por blocos: edita, reordena, mostra a prévia e salva (marketing/modelo.html). */
(function () {
  var raiz = document.querySelector("[data-editor-email]");
  if (!raiz) return;
  var id = raiz.dataset.id, podeEditar = !!raiz.dataset.pode;
  var blocos = JSON.parse(document.getElementById("blocos-iniciais").textContent || "[]");
  var lista = raiz.querySelector("[data-blocos]"), iframe = raiz.querySelector("[data-iframe]");
  var msg = raiz.querySelector("[data-msg]"), assuntoPrevia = raiz.querySelector("[data-assunto-previa]");
  var NOMES = { titulo: "Título", texto: "Texto", botao: "Botão", imagem: "Imagem", divisor: "Divisor", espaco: "Espaço" };
  var NOVOS = {
    titulo: { tipo: "titulo", texto: "Novo título" },
    texto: { tipo: "texto", texto: "Novo parágrafo." },
    botao: { tipo: "botao", texto: "Saiba mais", url: "https://" },
    imagem: { tipo: "imagem", url: "https://", link: "", alt: "" },
    divisor: { tipo: "divisor" },
    espaco: { tipo: "espaco" }
  };
  var CAMPOS = {
    titulo: [["texto", "Texto", "input"]],
    texto: [["texto", "Texto (linha em branco separa parágrafos; **negrito**; [texto](https://link))", "textarea"]],
    botao: [["texto", "Texto do botão", "input"], ["url", "Endereço (https://...)", "input"]],
    imagem: [["url", "Endereço da imagem (https://...)", "input"], ["link", "Link ao clicar (opcional)", "input"], ["alt", "Descrição da imagem", "input"]],
    divisor: [], espaco: []
  };

  function csrf() {
    var x = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
    return x ? decodeURIComponent(x[1]) : "";
  }
  function campo(nome) { return raiz.querySelector('[data-campo="' + nome + '"]').value; }
  function dados() {
    return { nome: campo("nome"), assunto: campo("assunto"), pre_cabecalho: campo("pre_cabecalho"), blocos: blocos };
  }
  function aviso(texto, tipo) {
    msg.hidden = !texto;
    msg.className = "alerta " + (tipo || "erro");
    msg.textContent = texto || "";
  }
  function post(url, corpo) {
    return fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
      body: JSON.stringify(corpo)
    }).then(function (r) { return r.json().then(function (j) { j._ok = r.ok; return j; }); });
  }

  function el(tag, attrs, filhos) {
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === "texto") e.textContent = attrs[k]; else e.setAttribute(k, attrs[k]);
    });
    (filhos || []).forEach(function (f) { e.appendChild(f); });
    return e;
  }

  function desenhar() {
    lista.textContent = "";
    blocos.forEach(function (b, i) {
      var cab = el("div", { class: "ee-bloco-topo" }, [
        el("b", { texto: (i + 1) + ". " + (NOMES[b.tipo] || b.tipo) }),
        el("span", { class: "acoes-linha" }, [
          el("button", { type: "button", class: "btn claro pequeno", "data-mover": i + ":-1", "aria-label": "Subir", texto: "↑" }),
          el("button", { type: "button", class: "btn claro pequeno", "data-mover": i + ":1", "aria-label": "Descer", texto: "↓" }),
          el("button", { type: "button", class: "btn claro pequeno", "data-remover": i, "aria-label": "Remover", texto: "✕" })
        ])
      ]);
      var corpo = (CAMPOS[b.tipo] || []).map(function (c) {
        var entrada = el(c[2], { "data-i": i, "data-k": c[0] });
        entrada.value = b[c[0]] || "";
        if (c[2] === "textarea") entrada.rows = 5;
        return el("div", { class: "campo" }, [el("label", { texto: c[1] }), entrada]);
      });
      lista.appendChild(el("div", { class: "card ee-bloco" }, [cab].concat(corpo)));
    });
  }

  var tempo;
  function atualizar() {
    clearTimeout(tempo);
    tempo = setTimeout(function () {
      post("/admin/marketing/previa", dados()).then(function (j) {
        if (!j._ok) { aviso(j.erro); return; }
        if (msg.classList.contains("erro")) aviso("");
        assuntoPrevia.textContent = j.assunto;
        iframe.srcdoc = j.html;
      });
    }, 400);
  }

  lista.addEventListener("input", function (ev) {
    var t = ev.target;
    if (t.dataset.i === undefined) return;
    blocos[+t.dataset.i][t.dataset.k] = t.value;
    atualizar();
  });
  lista.addEventListener("click", function (ev) {
    var t = ev.target.closest("button");
    if (!t) return;
    if (t.dataset.remover !== undefined) {
      blocos.splice(+t.dataset.remover, 1);
    } else if (t.dataset.mover) {
      var p = t.dataset.mover.split(":"), i = +p[0], j = i + +p[1];
      if (j < 0 || j >= blocos.length) return;
      var x = blocos[i]; blocos[i] = blocos[j]; blocos[j] = x;
    } else return;
    desenhar(); atualizar();
  });
  raiz.querySelectorAll("[data-add]").forEach(function (b) {
    b.addEventListener("click", function () {
      blocos.push(JSON.parse(JSON.stringify(NOVOS[b.dataset.add])));
      desenhar(); atualizar();
      var ultimo = lista.lastElementChild;
      if (ultimo) { ultimo.scrollIntoView({ behavior: "smooth", block: "center" }); var f = ultimo.querySelector("input,textarea"); if (f) f.focus(); }
    });
  });
  raiz.querySelectorAll("[data-campo]").forEach(function (c) { c.addEventListener("input", atualizar); });
  raiz.querySelectorAll("[data-var]").forEach(function (b) {
    b.addEventListener("click", function () {
      var texto = "{{" + b.dataset.var + "}}";
      if (navigator.clipboard) navigator.clipboard.writeText(texto);
      aviso("Copiado: " + texto + " — cole no texto onde quiser.", "ok");
    });
  });
  raiz.querySelectorAll("[data-largura]").forEach(function (a) {
    a.addEventListener("click", function (ev) {
      ev.preventDefault();
      raiz.querySelectorAll("[data-largura]").forEach(function (x) { x.classList.toggle("on", x === a); });
      iframe.style.maxWidth = a.dataset.largura + "px";
    });
  });
  var salvar = raiz.querySelector("[data-salvar]");
  if (salvar) salvar.addEventListener("click", function () {
    salvar.disabled = true;
    post("/admin/marketing/modelos/" + id + "/salvar", dados()).then(function (j) {
      salvar.disabled = false;
      aviso(j._ok ? "Modelo salvo." : j.erro, j._ok ? "ok" : "erro");
    });
  });
  var testar = raiz.querySelector("[data-testar]");
  if (testar) testar.addEventListener("click", function () {
    testar.disabled = true;
    post("/admin/marketing/modelos/" + id + "/testar", dados()).then(function (j) {
      testar.disabled = false;
      aviso(j._ok ? "Teste enviado para " + j.para + (j.teste ? " (modo teste: não sai de verdade)" : "") + "." : j.erro, j._ok ? "ok" : "erro");
    });
  });
  if (!podeEditar) raiz.querySelectorAll("input,textarea").forEach(function (x) { x.readOnly = true; });
  desenhar();
  atualizar();
})();
