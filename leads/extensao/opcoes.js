(function () {
  var f = document.getElementById("f"), msg = document.getElementById("msg");
  function mostrar(cls, texto) { msg.className = cls; msg.textContent = texto; }
  chrome.storage.local.get(["servidor", "token"], function (c) {
    f.servidor.value = c.servidor || window.CRM_SERVIDOR || "";
    f.token.value = c.token || "";
  });
  f.addEventListener("submit", function (e) {
    e.preventDefault();
    var servidor = f.servidor.value.trim().replace(/\/+$/, ""), token = f.token.value.trim();
    chrome.storage.local.set({ servidor: servidor, token: token }, function () {
      fetch(servidor + "/api/leads/eu", { headers: { Authorization: "Bearer " + token } })
        .then(function (r) { return r.json().then(function (d) { return [r.ok, d]; }); })
        .then(function (x) {
          if (x[0]) mostrar("ok", "Tudo certo: " + x[1].usuario + " · " + x[1].empresa + ".");
          else mostrar("erro", x[1].erro || "Não deu certo.");
        })
        .catch(function () { mostrar("erro", "Não consegui falar com o CRM. Confira o endereço."); });
    });
  });
})();
