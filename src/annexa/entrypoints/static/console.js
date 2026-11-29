(() => {
  "use strict";

  const card = document.getElementById("top-card");
  if (card) {
    document.addEventListener("keydown", (event) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target;
      if (target.closest && target.closest("input, select, textarea, [contenteditable]")) return;
      const key = event.key.toLowerCase();
      const control = card.querySelector(`[data-key="${key}"]`);
      if (!control) return;
      event.preventDefault();
      if (key === "h") {
        const details = control.closest("details");
        details.open = true;
        details.querySelector("select").focus();
        return;
      }
      control.click();
    });
  }

  document.querySelectorAll("select[data-autosubmit]").forEach((select) => {
    select.addEventListener("change", () => select.form.requestSubmit());
  });

  document.querySelectorAll("button[data-example-name]").forEach((button) => {
    button.addEventListener("click", () => {
      const form = button.closest("form");
      form.querySelector("[name=name]").value = button.dataset.exampleName;
      const description = form.querySelector("[name=description]");
      description.value = button.dataset.exampleDescription;
      description.focus();
    });
  });

  document.querySelectorAll("button[data-copy]").forEach((button) => {
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(button.dataset.copy);
        button.textContent = "Copied";
      } catch (_) {
        button.textContent = "Select the text to copy";
      }
    });
  });

  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });

  document.querySelectorAll("form").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (event.defaultPrevented || form.id === "ask-form") return;
      const button = event.submitter;
      if (button && form.method.toLowerCase() === "post") {
        if (button.name) {
          const carry = document.createElement("input");
          carry.type = "hidden";
          carry.name = button.name;
          carry.value = button.value;
          form.appendChild(carry);
        }
        form.querySelectorAll("button").forEach((b) => { b.disabled = true; });
        button.setAttribute("aria-busy", "true");
      }
    });
  });

  const form = document.getElementById("ask-form");
  if (!form) return;
  const panel = document.getElementById("answer");
  const text = document.getElementById("answer-text");
  const sources = document.getElementById("answer-sources");
  const error = document.getElementById("answer-error");
  const button = form.querySelector("button");

  const showError = (message) => {
    error.textContent = message;
    error.hidden = false;
  };

  const renderSources = (items) => {
    sources.replaceChildren();
    items.forEach((item) => {
      const li = document.createElement("li");
      const ref = document.createElement("strong");
      ref.textContent = item.reference;
      const heading = document.createElement("span");
      heading.textContent = item.heading ? ` ${item.heading}` : "";
      const excerpt = document.createElement("p");
      excerpt.textContent = item.excerpt;
      li.append(ref, heading, excerpt);
      sources.appendChild(li);
    });
  };

  const handle = (event, data) => {
    if (event === "sources") renderSources(JSON.parse(data));
    else if (event === "token") text.textContent += JSON.parse(data);
    else if (event === "error") showError(JSON.parse(data).detail);
  };

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    text.textContent = "";
    sources.replaceChildren();
    panel.hidden = false;
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(form.action, {
        method: "POST",
        body: new FormData(form),
        headers: { Accept: "text/event-stream" },
        credentials: "same-origin",
      });
      if (!response.ok) {
        let detail = "The question couldn't be answered.";
        try { detail = (await response.json()).detail || detail; } catch (_) {}
        panel.hidden = true;
        showError(detail);
        return;
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let split;
        while ((split = buffer.indexOf("\n\n")) !== -1) {
          const frame = buffer.slice(0, split);
          buffer = buffer.slice(split + 2);
          let name = "message";
          const lines = [];
          frame.split("\n").forEach((line) => {
            if (line.startsWith("event: ")) name = line.slice(7);
            else if (line.startsWith("data: ")) lines.push(line.slice(6));
          });
          handle(name, lines.join("\n"));
        }
      }
    } catch (_) {
      showError("The connection dropped. Try again.");
    } finally {
      button.disabled = false;
      button.removeAttribute("aria-busy");
    }
  });
})();

document.addEventListener("click", (event) => {
  const chip = event.target.closest("[data-question]");
  if (!chip) return;
  const box = document.getElementById("question");
  if (!box) return;
  box.value = chip.dataset.question;
  box.focus();
  const form = document.getElementById("ask-form");
  if (form && form.requestSubmit) form.requestSubmit();
});
