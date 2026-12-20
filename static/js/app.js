/* Site-wide progressive enhancements. Every page works without this file. */
(function () {
  "use strict";
  document.documentElement.classList.add("has-js");

  function announce(message) {
    var region = document.getElementById("js-announcer");
    if (!region) {
      region = document.createElement("div");
      region.id = "js-announcer";
      region.className = "visually-hidden";
      region.setAttribute("role", "status");
      region.setAttribute("aria-live", "polite");
      document.body.appendChild(region);
    }
    region.textContent = "";
    window.setTimeout(function () { region.textContent = message; }, 30);
  }
  window.proofAnnounce = announce;

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.className = "visually-hidden";
      document.body.appendChild(area);
      area.select();
      try {
        document.execCommand("copy") ? resolve() : reject(new Error("copy failed"));
      } catch (err) {
        reject(err);
      } finally {
        document.body.removeChild(area);
      }
    });
  }

  // Server renders UTC; show the reader's local time instead (UI copy stays English).
  var FORMATS = {
    datetime: { dateStyle: "medium", timeStyle: "short" },
    date: { dateStyle: "long" },
    time: { hour: "2-digit", minute: "2-digit" },
  };
  function localizeTimes(root) {
    (root || document).querySelectorAll("time[data-local]").forEach(function (el) {
      var date = new Date(el.getAttribute("datetime"));
      if (isNaN(date.getTime())) return;
      var options = FORMATS[el.getAttribute("data-local")] || FORMATS.datetime;
      try {
        el.textContent = new Intl.DateTimeFormat("en", options).format(date);
        el.title = date.toISOString().replace("T", " ").slice(0, 16) + " UTC";
      } catch (err) { /* keep the server text */ }
    });
  }
  window.proofLocalizeTimes = localizeTimes;

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-js-reveal]").forEach(function (el) { el.hidden = false; });
    localizeTimes(document);
  });

  document.addEventListener("click", function (event) {
    var trigger = event.target.closest("[data-copy]");
    if (!trigger) return;
    var text = trigger.getAttribute("data-copy");
    var isButton = trigger.tagName === "BUTTON";
    if (isButton) event.preventDefault();
    copyText(text).then(function () {
      var label = trigger.getAttribute("data-copy-label") || "Link copied to clipboard";
      announce(label);
      if (isButton) {
        var original = trigger.getAttribute("data-original-html") || trigger.innerHTML;
        trigger.setAttribute("data-original-html", original);
        trigger.textContent = "Copied";
        window.setTimeout(function () { trigger.innerHTML = original; }, 1800);
      }
    }).catch(function () {
      if (isButton) window.prompt("Copy this link:", text);
    });
  });

  document.addEventListener("submit", function (event) {
    var form = event.target;
    var message = form.getAttribute("data-confirm");
    if (message && !window.confirm(message)) {
      event.preventDefault();
      return;
    }
    if (event.defaultPrevented) return;
    var button = event.submitter;
    if (button && button.hasAttribute("data-once")) {
      // Disable after the browser has captured the form data.
      window.setTimeout(function () {
        button.disabled = true;
        button.setAttribute("aria-busy", "true");
      }, 0);
    }
  });

  document.addEventListener("focusin", function (event) {
    if (event.target.matches && event.target.matches("[data-select-on-focus]")) {
      event.target.select();
    }
  });

  // Close open menus on Escape or an outside click.
  function closeMenus(except) {
    document.querySelectorAll("details.mobile-menu[open], details.version-picker[open]").forEach(function (d) {
      if (d !== except) d.removeAttribute("open");
    });
  }
  document.addEventListener("click", function (event) {
    closeMenus(event.target.closest("details.mobile-menu, details.version-picker"));
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      var open = document.querySelector("details.mobile-menu[open], details.version-picker[open]");
      if (open) {
        open.removeAttribute("open");
        var summary = open.querySelector("summary");
        if (summary) summary.focus();
      }
    }
  });
})();
