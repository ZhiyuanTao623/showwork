/* Composer: autosave, uploads with progress and retry, structural edits and live
   preview. Without JavaScript the same form posts normally and still works. */
(function () {
  "use strict";

  var form = document.getElementById("draft-form");
  if (!form) return;

  var statusEl = document.getElementById("save-status");
  var revisionInput = document.getElementById("draft-revision");
  var region = document.getElementById("composer-region");
  var checklist = document.getElementById("checklist-region");
  var previewRegion = document.getElementById("preview-region");
  var previewFrame = document.getElementById("preview");
  var csrfToken = form.querySelector("input[name=csrfmiddlewaretoken]").value;
  // Not form.action: the submit buttons named "action" shadow that property.
  var saveUrl = form.getAttribute("action");
  var maxUpload = parseInt(form.getAttribute("data-max-upload"), 10) || 0;
  var maxUploadLabel = form.getAttribute("data-max-upload-label") || "";

  var dirty = false;
  var conflict = false;
  var activeUploads = 0;
  var saveTimer = null;
  var previewTimer = null;
  var chain = Promise.resolve();

  function announce(text) {
    if (window.proofAnnounce) window.proofAnnounce(text);
  }

  function formatBytes(bytes) {
    var units = ["bytes", "KB", "MB", "GB"];
    var size = bytes;
    var unit = 0;
    while (size >= 1024 && unit < units.length - 1) { size /= 1024; unit += 1; }
    return unit === 0 ? size + " bytes" : size.toFixed(1) + " " + units[unit];
  }

  function setStatus(state, text, extra) {
    statusEl.className = "save-status " + state;
    statusEl.textContent = text;
    if (extra) statusEl.appendChild(extra);
  }

  function actionButton(label, handler) {
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn-link";
    btn.textContent = label;
    btn.addEventListener("click", handler);
    var wrap = document.createElement("span");
    wrap.textContent = " ";
    wrap.appendChild(btn);
    return wrap;
  }

  // Run saves and structural actions one at a time, in order.
  function enqueue(task) {
    var next = chain.then(task);
    chain = next.catch(function () {});
    return next;
  }

  function collectFormData(action) {
    var data = new FormData(form);
    var fileKeys = [];
    data.forEach(function (value, key) {
      if (typeof File !== "undefined" && value instanceof File) fileKeys.push(key);
    });
    fileKeys.forEach(function (key) { data.delete(key); });
    data.set("action", action || "save");
    return data;
  }

  function save(action) {
    if (conflict) return Promise.resolve(null);
    window.clearTimeout(saveTimer);
    dirty = false;
    setStatus("saving", "Saving…");
    return fetch(saveUrl, {
      method: "POST",
      body: collectFormData(action),
      credentials: "same-origin",
      headers: { "X-Requested-With": "fetch", Accept: "application/json" },
    })
      .then(function (res) {
        return res.json().catch(function () { return null; }).then(function (data) {
          return { res: res, data: data };
        });
      })
      .then(function (result) {
        var res = result.res;
        var data = result.data;
        if (res.status === 409) {
          conflict = true;
          setStatus(
            "error",
            (data && data.error) || "This draft changed elsewhere.",
            actionButton("Reload draft", function () { window.location.reload(); })
          );
          return null;
        }
        if (res.status === 403) {
          setStatus("error", "Your session expired. ", actionButton("Reload and sign in", function () { window.location.reload(); }));
          dirty = true;
          return null;
        }
        if (!res.ok || !data || !data.ok) {
          throw new Error((data && data.error) || "HTTP " + res.status);
        }
        revisionInput.value = data.revision;
        if (data.checklist_html) checklist.innerHTML = data.checklist_html;
        if (data.region_html) replaceRegion(data.region_html, data.focus);
        if (data.notices && data.notices.length) {
          setStatus("error", data.notices.join(" "));
          announce(data.notices.join(" "));
        } else if (!dirty) {
          var now = new Date().toLocaleTimeString("en", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
          setStatus("saved", "All changes saved · " + now);
        }
        schedulePreview();
        return data;
      })
      .catch(function (err) {
        dirty = true;
        var offline = navigator.onLine === false;
        setStatus(
          "error",
          offline ? "You are offline. Changes are not saved yet." : "Could not save (" + err.message + ").",
          actionButton("Retry", function () { enqueue(function () { return save("save"); }); })
        );
        return null;
      });
  }

  function scheduleSave() {
    if (conflict) return;
    dirty = true;
    setStatus("pending", "Unsaved changes");
    window.clearTimeout(saveTimer);
    saveTimer = window.setTimeout(function () {
      enqueue(function () { return dirty ? save("save") : null; });
    }, 900);
  }

  function schedulePreview() {
    window.clearTimeout(previewTimer);
    previewTimer = window.setTimeout(function () {
      if (previewFrame) previewFrame.classList.add("is-loading");
      fetch(form.getAttribute("data-preview-url"), {
        credentials: "same-origin",
        headers: { "X-Requested-With": "fetch" },
      })
        .then(function (res) { return res.ok ? res.text() : null; })
        .then(function (html) { if (html !== null) previewRegion.innerHTML = html; })
        .catch(function () {})
        .then(function () { if (previewFrame) previewFrame.classList.remove("is-loading"); });
    }, 200);
  }

  function visibleField(container) {
    var candidates = container.querySelectorAll("input:not([type=hidden]):not([type=radio]), select, textarea");
    for (var i = 0; i < candidates.length; i += 1) {
      if (candidates[i].offsetParent !== null) return candidates[i];
    }
    return null;
  }

  function replaceRegion(html, focusId) {
    var more = document.getElementById("section-more");
    var moreOpen = more ? more.open : false;
    region.innerHTML = html;
    var newMore = document.getElementById("section-more");
    if (newMore && moreOpen) newMore.open = true;
    bindRegion();
    if (focusId) {
      var target = document.getElementById(focusId);
      if (target) {
        if (target.tagName === "DETAILS") target.open = true;
        var parentDetails = target.closest("details");
        if (parentDetails) parentDetails.open = true;
        target.scrollIntoView({ block: "center" });
        var field = target.classList.contains("material") ? visibleField(target) : null;
        if (field) {
          field.focus({ preventScroll: true });
        } else {
          target.setAttribute("tabindex", "-1");
          target.focus({ preventScroll: true });
        }
      }
    }
  }

  // ---- Uploads ---------------------------------------------------------

  function showUploadError(row, file, message, retryable) {
    var box = row.querySelector(".file-status");
    box.innerHTML = "";
    var p = document.createElement("p");
    p.className = "status-bad";
    p.textContent = "Upload failed: " + message + " ";
    box.appendChild(p);
    if (retryable && file) {
      var retry = document.createElement("button");
      retry.type = "button";
      retry.className = "btn btn-sm";
      retry.textContent = "Retry upload";
      retry.addEventListener("click", function () { upload(row, file); });
      box.appendChild(retry);
    }
    row.classList.add("has-error");
    announce("Upload failed: " + message);
  }

  function upload(row, file) {
    var box = row.querySelector(".file-status");
    var input = row.querySelector("input[type=file]");
    if (maxUpload && file.size > maxUpload) {
      showUploadError(
        row,
        file,
        "“" + file.name + "” is " + formatBytes(file.size) + "; the limit is " + maxUploadLabel + ". Add an HTTPS link instead.",
        false
      );
      if (input) input.value = "";
      return;
    }
    row.classList.remove("has-error");
    activeUploads += 1;
    box.innerHTML =
      '<p class="status-pending"><span data-name></span> · <span data-state>Uploading 0%</span></p>' +
      '<div class="progress" role="progressbar" aria-label="Upload progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><span></span></div>';
    box.querySelector("[data-name]").textContent = file.name;
    var stateEl = box.querySelector("[data-state]");
    var bar = box.querySelector(".progress");
    var fill = bar.querySelector("span");

    var xhr = new XMLHttpRequest();
    xhr.open("POST", row.getAttribute("data-upload-url"));
    xhr.setRequestHeader("X-CSRFToken", csrfToken);
    xhr.setRequestHeader("X-Requested-With", "fetch");
    xhr.upload.addEventListener("progress", function (event) {
      if (!event.lengthComputable) return;
      var pct = Math.min(100, Math.round((event.loaded / event.total) * 100));
      fill.style.width = pct + "%";
      bar.setAttribute("aria-valuenow", String(pct));
      stateEl.textContent = pct < 100 ? "Uploading " + pct + "%" : "Received · storing and computing checksum…";
    });

    function finish() {
      activeUploads = Math.max(0, activeUploads - 1);
    }

    xhr.addEventListener("load", function () {
      finish();
      var data = null;
      try { data = JSON.parse(xhr.responseText); } catch (e) { data = null; }
      if (xhr.status === 200 && data && data.ok) {
        box.innerHTML = data.file_html;
        if (data.checklist_html) checklist.innerHTML = data.checklist_html;
        var label = row.querySelector("input[name$='-label']");
        if (label && !label.value && data.label) label.value = data.label;
        if (input) input.value = "";
        announce("Uploaded " + data.file.name);
        schedulePreview();
      } else {
        var retryable = xhr.status === 0 || xhr.status >= 500 || xhr.status === 429 || xhr.status === 409;
        showUploadError(row, file, (data && data.error) || "the server responded with HTTP " + xhr.status + ".", retryable);
      }
    });
    xhr.addEventListener("error", function () {
      finish();
      showUploadError(row, file, "the connection was interrupted.", true);
    });
    xhr.addEventListener("abort", function () {
      finish();
      showUploadError(row, file, "the upload was cancelled.", true);
    });

    var data = new FormData();
    data.append("file", file);
    xhr.send(data);
  }

  function waitForUploads() {
    return new Promise(function (resolve) {
      (function check() {
        if (activeUploads === 0) return resolve();
        window.setTimeout(check, 200);
      })();
    });
  }

  // ---- Binding ---------------------------------------------------------

  function updateCounter(area) {
    var counter = document.getElementById(area.getAttribute("data-counter"));
    if (!counter) return;
    var count = counter.querySelector("[data-count]");
    var length = area.value.trim().length;
    if (count) count.textContent = String(length);
    counter.classList.toggle("over", length > 300);
  }

  function bindRegion() {
    region.querySelectorAll("input[type=file][data-upload]").forEach(function (input) {
      input.addEventListener("change", function () {
        if (input.files && input.files[0]) upload(input.closest(".material"), input.files[0]);
      });
    });
    region.querySelectorAll(".file-drop").forEach(function (zone) {
      zone.addEventListener("dragover", function (event) {
        event.preventDefault();
        zone.classList.add("dragover");
      });
      zone.addEventListener("dragleave", function () { zone.classList.remove("dragover"); });
      zone.addEventListener("drop", function (event) {
        event.preventDefault();
        zone.classList.remove("dragover");
        var file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
        if (file) upload(zone.closest(".material"), file);
      });
    });
    region.querySelectorAll("textarea[data-counter]").forEach(function (area) {
      updateCounter(area);
      area.addEventListener("input", function () { updateCounter(area); });
    });
  }

  form.addEventListener("input", function (event) {
    if (event.target.type === "file") return;
    scheduleSave();
  });
  form.addEventListener("change", function (event) {
    if (event.target.type === "file") return;
    if (event.target.type === "radio" || event.target.type === "checkbox" || event.target.tagName === "SELECT") scheduleSave();
  });

  form.addEventListener("submit", function (event) {
    var submitter = event.submitter;
    var action = (submitter && submitter.value) || "save";
    event.preventDefault();
    if (conflict) return;
    if (submitter && submitter.hasAttribute("data-confirm-if-filled")) {
      var row = submitter.closest(".material");
      var filled = row && (row.querySelector(".file-ready") ||
        Array.prototype.some.call(row.querySelectorAll("input[type=text], input[type=url]"), function (i) { return i.value.trim(); }));
      if (filled && !window.confirm("Remove this item? An uploaded file is kept only if a published version uses it.")) return;
    }
    var ready = activeUploads && action === "review"
      ? (setStatus("saving", "Waiting for uploads to finish…"), waitForUploads())
      : Promise.resolve();
    if (submitter) submitter.disabled = true;
    ready
      .then(function () { return enqueue(function () { return save(action); }); })
      .then(function (data) {
        if (data && data.redirect) window.location.assign(data.redirect);
      })
      .then(function () { if (submitter && document.body.contains(submitter)) submitter.disabled = false; });
  });

  window.addEventListener("beforeunload", function (event) {
    if (dirty || activeUploads) {
      event.preventDefault();
      event.returnValue = "";
    }
  });

  window.addEventListener("online", function () {
    if (dirty) enqueue(function () { return save("save"); });
  });

  bindRegion();
})();
