(function (root, factory) {
  var api = factory(root);
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  } else {
    root.AnnexaDisclosure = api;
  }
  if (api.define) {
    api.define();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  "use strict";

  var TEMPLATES = {
    en: {
      chat_first_message:
        "Hi, I'm {system}, an AI assistant for {org}. I'm not a person, and I can make mistakes. Ask for a human at any time.",
      chat_label: "AI assistant",
      synthetic_label: "Created with AI by {org}.",
      deepfake_label: "This {media} was generated or altered with AI.",
      public_text_note: "This text was generated with AI and published by {org}."
    },
    fr: {
      chat_first_message:
        "Bonjour, je suis {system}, un assistant d'intelligence artificielle de {org}. Je ne suis pas une personne et je peux me tromper. Demandez un conseiller humain à tout moment.",
      chat_label: "Assistant IA",
      synthetic_label: "Créé avec l'IA par {org}.",
      deepfake_label: "Ce contenu a été généré ou modifié par l'IA.",
      public_text_note: "Ce texte a été généré par l'IA et publié par {org}."
    },
    de: {
      chat_first_message:
        "Hallo, ich bin {system}, ein KI-Assistent von {org}. Ich bin kein Mensch und kann Fehler machen. Sie können jederzeit nach einem Mitarbeiter fragen.",
      chat_label: "KI-Assistent",
      synthetic_label: "Mit KI erstellt von {org}.",
      deepfake_label: "Dieser Inhalt wurde mit KI erzeugt oder verändert.",
      public_text_note: "Dieser Text wurde mit KI erstellt und von {org} veröffentlicht."
    },
    es: {
      chat_first_message:
        "Hola, soy {system}, un asistente de inteligencia artificial de {org}. No soy una persona y puedo cometer errores. Puede pedir hablar con una persona en cualquier momento.",
      chat_label: "Asistente de IA",
      synthetic_label: "Creado con IA por {org}.",
      deepfake_label: "Este contenido ha sido generado o modificado con IA.",
      public_text_note: "Este texto ha sido generado con IA y publicado por {org}."
    }
  };

  var VARIANTS = {
    "first-message": "chat_first_message",
    label: "chat_label",
    banner: "synthetic_label",
    content: "deepfake_label",
    article: "public_text_note"
  };

  var MEDIA = { image: "image", audio: "audio", video: "video" };

  function pickLanguage(value) {
    var code = String(value || "").toLowerCase().split(/[-_]/)[0];
    return Object.prototype.hasOwnProperty.call(TEMPLATES, code) ? code : "en";
  }

  function disclosureText(options) {
    var opts = options || {};
    var variant = opts.variant || "label";
    var key = VARIANTS[variant];
    if (!key) {
      throw new Error("Unknown disclosure variant: " + variant);
    }
    var values = {
      system: opts.system || "the assistant",
      org: opts.org || "us",
      media: MEDIA[opts.media] || "content"
    };
    return TEMPLATES[pickLanguage(opts.lang)][key].replace(/\{(\w+)\}/g, function (_, name) {
      return values[name];
    });
  }

  var STYLE =
    ":host{display:inline-block;font:inherit;color:var(--ai-disclosure-color,inherit)}" +
    ":host([hidden]){display:none}" +
    ".box{display:inline-flex;align-items:center;gap:.4em;line-height:1.4}" +
    ".mark{flex:none;width:1em;height:1em}" +
    ":host([variant=label]) .box{font-size:var(--ai-disclosure-label-size,.75em);font-weight:600;" +
    "padding:.1em .55em;border-radius:var(--ai-disclosure-radius,999px);" +
    "background:var(--ai-disclosure-background,#e8eefc);color:var(--ai-disclosure-color,#1d3a8a)}" +
    ":host([variant=banner]),:host([variant=content]),:host([variant=article]){display:block}" +
    ":host([variant=banner]) .box,:host([variant=content]) .box,:host([variant=article]) .box{" +
    "display:flex;padding:var(--ai-disclosure-padding,.5em .75em);" +
    "border-radius:var(--ai-disclosure-radius,6px);" +
    "background:var(--ai-disclosure-background,#f3f5f9);" +
    "border-left:3px solid var(--ai-disclosure-accent,#3355cc);font-size:.9em}" +
    ":host([variant=first-message]){display:block}" +
    ":host([variant=first-message]) .box{display:block}";

  var ICON =
    '<svg class="mark" viewBox="0 0 16 16" aria-hidden="true" focusable="false">' +
    '<path fill="currentColor" d="M8 1l1.6 4.4L14 7l-4.4 1.6L8 13l-1.6-4.4L2 7l4.4-1.6z"/></svg>';

  function define(registry) {
    var target = registry || root.customElements;
    if (!target || typeof root.HTMLElement !== "function" || target.get("ai-disclosure")) {
      return false;
    }

    class AiDisclosure extends root.HTMLElement {
      static get observedAttributes() {
        return ["variant", "lang", "org", "system", "media"];
      }

      constructor() {
        super();
        this.attachShadow({ mode: "open" });
      }

      connectedCallback() {
        if (!this.hasAttribute("variant")) {
          this.setAttribute("variant", "label");
        }
        this.render();
      }

      attributeChangedCallback() {
        if (this.isConnected) {
          this.render();
        }
      }

      get text() {
        return disclosureText({
          variant: this.getAttribute("variant") || "label",
          lang: this.getAttribute("lang") || (root.document && root.document.documentElement.lang),
          org: this.getAttribute("org"),
          system: this.getAttribute("system"),
          media: this.getAttribute("media")
        });
      }

      render() {
        var variant = this.getAttribute("variant") || "label";
        var text = this.text;
        var box = root.document.createElement("span");
        box.className = "box";
        box.setAttribute("part", "box");
        if (variant !== "first-message") {
          box.innerHTML = ICON;
        }
        var words = root.document.createElement("span");
        words.setAttribute("part", "text");
        words.textContent = text;
        box.appendChild(words);
        var style = root.document.createElement("style");
        style.textContent = STYLE;
        this.shadowRoot.replaceChildren(style, box);
        this.setAttribute("role", variant === "first-message" ? "status" : "note");
      }
    }

    target.define("ai-disclosure", AiDisclosure);
    return true;
  }

  return {
    TEMPLATES: TEMPLATES,
    VARIANTS: Object.keys(VARIANTS),
    disclosureText: disclosureText,
    define: define
  };
});
