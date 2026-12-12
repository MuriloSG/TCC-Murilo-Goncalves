(function () {
  "use strict";

  // Cadastro aberto pelo botão de mais: a opção criada entra no select do modal de baixo, já escolhida.
  document.addEventListener("quick-created", function (event) {
    var detail = event.detail || {};
    var select = document.querySelector('#modal select[name="' + detail.campo + '"]');
    if (select) {
      var option = Array.prototype.find.call(select.options, function (candidate) {
        return candidate.value === detail.valor;
      });
      if (!option) {
        option = new Option(detail.rotulo, detail.valor);
        select.add(option);
      }
      select.value = detail.valor;
      select.dispatchEvent(new Event("change", { bubbles: true }));
    }
    var dialog = document.querySelector("#submodal dialog");
    if (dialog && dialog.open) {
      dialog.close();
    }
  });
})();
