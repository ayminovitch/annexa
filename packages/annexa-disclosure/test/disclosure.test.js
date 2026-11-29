const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const modulePath = path.join(__dirname, "..", "ai-disclosure.js");

function load() {
  delete require.cache[require.resolve(modulePath)];
  return require(modulePath);
}

test("first message names the system and the organisation", () => {
  const { disclosureText } = load();
  const text = disclosureText({ variant: "first-message", system: "Ava", org: "Acme Bank" });
  assert.equal(
    text,
    "Hi, I'm Ava, an AI assistant for Acme Bank. I'm not a person, and I can make mistakes. Ask for a human at any time."
  );
});

test("language falls back to English and accepts region codes", () => {
  const { disclosureText } = load();
  assert.equal(disclosureText({ variant: "label", lang: "de-AT" }), "KI-Assistent");
  assert.equal(disclosureText({ variant: "label", lang: "fr_BE" }), "Assistant IA");
  assert.equal(disclosureText({ variant: "label", lang: "pt" }), "AI assistant");
});

test("content variant names the media", () => {
  const { disclosureText } = load();
  assert.equal(
    disclosureText({ variant: "content", media: "video" }),
    "This video was generated or altered with AI."
  );
  assert.equal(
    disclosureText({ variant: "content", media: "<b>" }),
    "This content was generated or altered with AI."
  );
});

test("every variant has wording in every language", () => {
  const { disclosureText, TEMPLATES, VARIANTS } = load();
  for (const lang of Object.keys(TEMPLATES)) {
    for (const variant of VARIANTS) {
      const text = disclosureText({ variant, lang, org: "Acme", system: "Ava" });
      assert.ok(text.length > 0);
      assert.doesNotMatch(text, /[{}]/);
    }
  }
});

test("unknown variants are rejected", () => {
  const { disclosureText } = load();
  assert.throws(() => disclosureText({ variant: "popup" }), /Unknown disclosure variant/);
});

function fakeDom() {
  class FakeNode {
    constructor(tag) {
      this.tagName = tag;
      this.attributes = {};
      this.children = [];
      this.textContent = "";
      this.innerHTML = "";
    }
    setAttribute(name, value) {
      this.attributes[name] = String(value);
    }
    appendChild(child) {
      this.children.push(child);
    }
  }
  class FakeElement {
    constructor() {
      this.attrs = {};
      this.isConnected = false;
    }
    attachShadow() {
      this.shadowRoot = {
        nodes: [],
        replaceChildren(...nodes) {
          this.nodes = nodes;
        }
      };
      return this.shadowRoot;
    }
    hasAttribute(name) {
      return name in this.attrs;
    }
    getAttribute(name) {
      return name in this.attrs ? this.attrs[name] : null;
    }
    setAttribute(name, value) {
      const old = this.getAttribute(name);
      this.attrs[name] = String(value);
      if (this.constructor.observedAttributes.includes(name) && this.attributeChangedCallback) {
        this.attributeChangedCallback(name, old, String(value));
      }
    }
  }
  const registry = new Map();
  return {
    HTMLElement: FakeElement,
    document: {
      documentElement: { lang: "es" },
      createElement: (tag) => new FakeNode(tag)
    },
    customElements: {
      get: (name) => registry.get(name),
      define: (name, cls) => registry.set(name, cls)
    }
  };
}

function shownText(element) {
  const box = element.shadowRoot.nodes[1];
  return box.children[0].textContent;
}

test("the element renders into its shadow root and follows the page language", () => {
  const dom = fakeDom();
  const saved = {};
  for (const key of Object.keys(dom)) {
    saved[key] = globalThis[key];
    globalThis[key] = dom[key];
  }
  try {
    const api = load();
    assert.equal(api.define(), false);
    const Element = dom.customElements.get("ai-disclosure");
    assert.ok(Element);
    const element = new Element();
    element.attrs.org = "Acme";
    element.isConnected = true;
    element.connectedCallback();
    assert.equal(element.getAttribute("variant"), "label");
    assert.equal(element.getAttribute("role"), "note");
    assert.equal(shownText(element), "Asistente de IA");

    element.setAttribute("variant", "banner");
    assert.equal(shownText(element), "Creado con IA por Acme.");

    element.setAttribute("lang", "en");
    element.setAttribute("variant", "first-message");
    element.setAttribute("system", "Ava");
    assert.equal(element.getAttribute("role"), "status");
    assert.match(shownText(element), /^Hi, I'm Ava, an AI assistant for Acme\./);
  } finally {
    for (const key of Object.keys(dom)) {
      globalThis[key] = saved[key];
    }
  }
});

test("text is never parsed as markup", () => {
  const dom = fakeDom();
  const saved = {};
  for (const key of Object.keys(dom)) {
    saved[key] = globalThis[key];
    globalThis[key] = dom[key];
  }
  try {
    load();
    const Element = dom.customElements.get("ai-disclosure");
    const element = new Element();
    element.attrs.variant = "banner";
    element.attrs.org = "<img src=x onerror=alert(1)>";
    element.connectedCallback();
    const box = element.shadowRoot.nodes[1];
    assert.doesNotMatch(box.innerHTML, /img/);
    assert.equal(box.children[0].textContent, "Creado con IA por <img src=x onerror=alert(1)>.");
  } finally {
    for (const key of Object.keys(dom)) {
      globalThis[key] = saved[key];
    }
  }
});
