/* Portal CADDI — comportamento comum a todas as páginas */
(function () {
  // tema claro/escuro
  var b = document.getElementById("btnTema");
  function icone() {
    if (b) b.innerHTML = document.documentElement.getAttribute("data-bs-theme") === "dark"
      ? '<i class="bi bi-sun"></i>' : '<i class="bi bi-moon-stars"></i>';
  }
  icone();
  if (b) b.addEventListener("click", function () {
    var t = document.documentElement.getAttribute("data-bs-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-bs-theme", t);
    try { localStorage.setItem("tema", t); } catch (e) {}
    icone(); document.dispatchEvent(new Event("tema-mudou"));
  });

  // linhas de tabela clicáveis
  document.querySelectorAll("tr[data-href]").forEach(function (tr) {
    tr.classList.add("linha-link");
    tr.addEventListener("click", function (e) {
      if (!e.target.closest("a,button,form,input,select,label")) location.href = tr.dataset.href;
    });
  });

  // confirmação com o visual do sistema: <form data-confirmar="Texto"> ou <button data-confirmar="Texto">
  var modalEl = document.getElementById("modalConfirmar");
  if (modalEl && window.bootstrap) {
    var modal = new bootstrap.Modal(modalEl), pendente = null;
    document.addEventListener("submit", function (e) {
      var f = e.target, msg = f.dataset.confirmar || (e.submitter && e.submitter.dataset.confirmar);
      if (!msg || f.dataset.confirmado) return;
      e.preventDefault();
      pendente = f;
      modalEl.querySelector(".texto").textContent = msg;
      var ok = modalEl.querySelector(".confirmar");
      ok.className = "btn confirmar " + (f.dataset.perigo !== undefined ? "btn-danger" : "btn-primary");
      ok.textContent = f.dataset.botao || "Confirmar";
      modal.show();
    }, true);
    modalEl.querySelector(".confirmar").addEventListener("click", function () {
      if (!pendente) return;
      pendente.dataset.confirmado = "1"; modal.hide(); pendente.requestSubmit ? pendente.requestSubmit() : pendente.submit();
    });
  }

  // menu no celular
  var bm = document.getElementById("btnMenu");
  if (bm) bm.addEventListener("click", function () { document.getElementById("sidebar").classList.toggle("aberta"); });

  // atalho "/" foca a busca global
  document.addEventListener("keydown", function (e) {
    var bg = document.getElementById("buscaGlobal");
    if (e.key === "/" && bg && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { e.preventDefault(); bg.focus(); }
  });
})();
/* botão copiar: <button data-copiar="idDoElemento"> */
document.addEventListener("click", function (e) {
  var b = e.target.closest("[data-copiar]"); if (!b) return;
  var el = document.getElementById(b.dataset.copiar); if (!el || !navigator.clipboard) return;
  navigator.clipboard.writeText(el.innerText.trim()); b.innerHTML = '<i class="bi bi-check2"></i>';
});
