(function () {
  "use strict";

  // Escolhe a opção no select do modal, criando-a quando ainda não está na lista.
  function fill(name, value, label) {
    var select = document.querySelector('#modal select[name="' + name + '"]');
    if (!select) {
      return;
    }
    var option = Array.prototype.find.call(select.options, function (candidate) {
      return candidate.value === value;
    });
    if (!option) {
      option = new Option(label, value);
      select.add(option);
    }
    select.value = value;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // Cadastro aberto pelo botão de mais: a opção criada entra no select do modal de baixo, já escolhida.
  document.addEventListener("quick-created", function (event) {
    var detail = event.detail || {};
    fill(detail.campo, detail.valor, detail.rotulo);
    var dialog = document.querySelector("#submodal dialog");
    if (dialog && dialog.open) {
      dialog.close();
    }
  });

  // Sugestão de valor, como uma sala livre: o botão escolhe a opção no select.
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-fill-select]");
    if (button) {
      fill(button.dataset.fillSelect, button.dataset.value, button.dataset.label);
    }
  });
})();
