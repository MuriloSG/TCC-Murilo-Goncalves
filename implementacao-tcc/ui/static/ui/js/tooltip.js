(function () {
  "use strict";

  // A dica é posicionada em relação à tela, para não ser cortada por modal, tabela ou outro contêiner com rolagem.
  // Fica acima do elemento e passa para baixo quando não há espaço; nunca sai pelas laterais.
  // Só uma dica por vez: a do foco (ex.: devolvido ao botão que abriu um modal) some quando o mouse mostra outra.
  var GAP = 4;
  var EDGE = 8;
  var current = null;

  function tipOf(target) {
    var host = target.closest && target.closest("a, button, [tabindex], .hint, .icon-btn");
    if (!host) {
      return null;
    }
    var tip = host.querySelector(":scope > .tip");
    return tip ? { host: host, tip: tip } : null;
  }

  function place(pair) {
    var tip = pair.tip;
    var box = pair.host.getBoundingClientRect();
    tip.style.position = "fixed";
    tip.style.translate = "none";
    tip.style.bottom = "auto";
    tip.style.right = "auto";
    tip.style.left = "0px";
    tip.style.top = "0px";
    var width = tip.offsetWidth;
    var height = tip.offsetHeight;
    var below = tip.classList.contains("is-below") || tip.classList.contains("tip-below");
    var top = below ? box.bottom + GAP : box.top - height - GAP;
    if (!below && top < EDGE) {
      top = box.bottom + GAP;
    } else if (below && top + height > window.innerHeight - EDGE) {
      top = box.top - height - GAP;
    }
    var left = box.left + box.width / 2 - width / 2;
    left = Math.max(EDGE, Math.min(left, window.innerWidth - width - EDGE));
    tip.style.top = top + "px";
    tip.style.left = left + "px";
  }

  function reset(pair) {
    ["position", "translate", "bottom", "right", "left", "top"].forEach(function (prop) {
      pair.tip.style.removeProperty(prop);
    });
  }

  function show(event) {
    var pair = tipOf(event.target);
    if (!pair) {
      return;
    }
    if (current && current.tip !== pair.tip) {
      current.tip.classList.add("is-suppressed");
      reset(current);
    }
    pair.tip.classList.remove("is-suppressed");
    current = pair;
    place(pair);
  }

  function hide(event) {
    var pair = tipOf(event.target);
    if (pair && !pair.host.contains(event.relatedTarget)) {
      reset(pair);
      if (current && current.tip === pair.tip) {
        current = null;
      }
    }
  }

  document.addEventListener("mouseover", show);
  document.addEventListener("focusin", show);
  document.addEventListener("mouseout", hide);
  document.addEventListener("focusout", hide);
  document.addEventListener("scroll", function () {
    document.querySelectorAll('.tip[style*="fixed"]').forEach(function (tip) {
      reset({ tip: tip });
    });
  }, true);
})();
