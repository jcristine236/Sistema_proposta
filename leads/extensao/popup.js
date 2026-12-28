// Lê a aba aberta SÓ quando você clica no ícone (permissão activeTab), mostra para conferir e envia ao CRM.
(function () {
  var f = document.getElementById("f"), msg = document.getElementById("msg"), btn = document.getElementById("salvar");
  var cfg = {};

  function mostrar(cls, html) { msg.className = cls; msg.textContent = html; }

  // Roda DENTRO da página (não pode usar nada de fora desta função).
  function lerPagina() {
    function t(sel, raiz) { var el = (raiz || document).querySelector(sel); return el ? el.innerText.trim() : ""; }
    function meta(n) { var el = document.querySelector('meta[property="' + n + '"],meta[name="' + n + '"]'); return el ? el.content.trim() : ""; }
    var url = location.href.split("?")[0].split("#")[0], d = { url: url };
    var texto = (document.body ? document.body.innerText : "").slice(0, 200000);
    if (/linkedin\.com/.test(url) && !/linkedin\.com\/(in|company)\//.test(url)) {
      // Busca, feed, mensagens, Sales Navigator...: não é um perfil
      return { url: url, aviso: "Esta página do LinkedIn não é um perfil. Abra o perfil da pessoa (linkedin.com/in/...) ou a página da empresa (linkedin.com/company/...) e clique de novo." };
    }
    if (/linkedin\.com\/in\//.test(url)) {
      d.linkedin = url.replace(/\/(details|recent-activity|overlay)\/.*$/, "");
      d.nome = t("h1");
      d.cargo = t(".text-body-medium.break-words") || t("[data-generated-suggestion-target]");
      var loc = t(".text-body-small.inline.t-black--light.break-words");
      if (loc) d.cidade = loc.split(",")[0];
      var emp = document.querySelector('button[aria-label^="Empresa atual"],button[aria-label^="Current company"],a[aria-label^="Empresa atual"],a[aria-label^="Current company"]');
      if (emp) d.organizacao = (emp.getAttribute("aria-label") || "").replace(/^(Empresa atual|Current company)\s*:\s*/i, "").replace(/\.?\s*(Clique|Click).*$/i, "").trim();
      if (!d.organizacao && d.cargo && / (na|no|em|at|@) /.test(d.cargo)) d.organizacao = d.cargo.split(/ (?:na|no|em|at|@) /).pop().split("|")[0].trim();
      var linkEmp = document.querySelector('a[href*="/company/"]');
      if (linkEmp) d.linkedin_empresa = linkEmp.href.split("?")[0];
    } else if (/linkedin\.com\/company\//.test(url)) {
      d.linkedin_empresa = url.replace(/\/(about|people|posts|jobs|life)\/?.*$/, "");
      d.organizacao = t("h1");
      var infos = Array.prototype.map.call(document.querySelectorAll(".org-top-card-summary-info-list__info-item, .org-top-card-summary-info-list div"), function (e) { return e.innerText.trim(); });
      infos.forEach(function (x) {
        if (/funcion|employee/i.test(x)) d.funcionarios = x;
        else if (!d.segmento && x.length < 60 && !/seguidor|follower/i.test(x)) d.segmento = x;
      });
      document.querySelectorAll("dt").forEach(function (dt) {
        var rot = dt.innerText.trim().toLowerCase(), dd = dt.nextElementSibling, v = dd ? dd.innerText.trim() : "";
        if (/^site|website/.test(rot)) d.site = v.split("\n")[0];
        else if (/setor|industry/.test(rot)) d.segmento = v;
        else if (/tamanho|company size/.test(rot)) d.funcionarios = v.split("\n")[0];
        else if (/sede|headquarters/.test(rot)) d.cidade = v.split(",")[0];
        else if (/telefone|phone/.test(rot)) d.telefone = v.split("\n")[0];
      });
    } else {
      d.organizacao = meta("og:site_name") || document.title.split(/[|\-–]/)[0].trim();
      d.site = location.origin;
      var mail = document.querySelector('a[href^="mailto:"]');
      var achado = mail ? mail.href.slice(7).split("?")[0] : ((texto.match(/[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}/i) || [""])[0]);
      d.email_empresa = achado.toLowerCase();
      var tel = document.querySelector('a[href^="tel:"]');
      if (tel) d.telefone = tel.href.slice(4);
      var cnpj = texto.match(/\d{2}\.?\d{3}\.?\d{3}\/?\d{4}-?\d{2}/);
      if (cnpj) d.cnpj = cnpj[0];
      var li = document.querySelector('a[href*="linkedin.com/company/"]');
      if (li) d.linkedin_empresa = li.href.split("?")[0];
    }
    Object.keys(d).forEach(function (k) { if (typeof d[k] === "string") d[k] = d[k].replace(/\s+/g, " ").trim().slice(0, 300); });
    return d;
  }

  chrome.storage.local.get(["servidor", "token"], function (c) {
    cfg = { servidor: (c.servidor || window.CRM_SERVIDOR || "").replace(/\/+$/, ""), token: c.token || "" };
    if (!cfg.servidor || !cfg.token) {
      mostrar("aviso", "Configure o endereço do CRM e a sua chave primeiro (link Configurar abaixo).");
      return;
    }
    chrome.tabs.query({ active: true, currentWindow: true }, function (abas) {
      var aba = abas[0];
      if (!aba || !/^https?:/.test(aba.url || "")) { mostrar("aviso", "Abra um perfil do LinkedIn ou o site de uma empresa."); return; }
      chrome.scripting.executeScript({ target: { tabId: aba.id }, func: lerPagina }, function (res) {
        var d = (res && res[0] && res[0].result) || { url: aba.url };
        if (d.aviso) { mostrar("aviso", d.aviso); return; }
        Object.keys(d).forEach(function (k) { if (f.elements[k]) f.elements[k].value = d[k] || ""; });
        f.hidden = false;
        if (/linkedin\.com/.test(d.url)) mostrar("aviso", "Salve só perfis que você abriu e quer abordar. O LinkedIn não permite coleta automática em massa.");
      });
    });
  });

  f.addEventListener("submit", function (e) {
    e.preventDefault();
    var dados = {};
    Array.prototype.forEach.call(f.elements, function (el) { if (el.name) dados[el.name] = el.value.trim(); });
    btn.disabled = true;
    fetch(cfg.servidor + "/api/leads/captura", {
      method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + cfg.token },
      body: JSON.stringify(dados)
    }).then(function (r) { return r.json().then(function (j) { return [r.ok, j]; }); })
      .then(function (x) {
        btn.disabled = false;
        if (!x[0]) { mostrar("erro", x[1].erro || "Não deu certo."); return; }
        mostrar("ok", (x[1].novo ? "Lead salvo no CRM." : "Já estava no CRM: dados completados.") + (x[1].avisos && x[1].avisos.length ? " " + x[1].avisos.join(" ") : ""));
        if (x[1].link) {
          var a = document.createElement("a"); a.href = x[1].link; a.target = "_blank"; a.textContent = " Abrir no CRM";
          msg.appendChild(a);
        }
      })
      .catch(function () { btn.disabled = false; mostrar("erro", "Não consegui falar com o CRM. Confira o endereço em Configurar."); });
  });
})();
