/**
 * Smoke test for the API-token modal in web/js/auth.js.
 * Run: node tests/test_token_modal.js
 *
 * Provides a minimal DOM stub so the real auth.js can be loaded in Node,
 * then exercises showTokenModal / copyTextToClipboard:
 *   1. modal structure (overlay, readonly textarea with token, 2 buttons)
 *   2. opens with token preselected (focus + select)
 *   3. plain-HTTP copy fallback uses execCommand (no navigator.clipboard)
 *   4. secure-context copy uses navigator.clipboard API
 *   5. clipboard-API failure falls back to execCommand
 *   6. Close removes the overlay; re-show replaces any stale overlay
 */
const fs = require("fs");
const path = require("path");

// ---- minimal DOM stub ------------------------------------------------------
function makeClassList(el) {
  const set = new Set();
  return {
    add: (...c) => c.forEach((x) => set.add(x)),
    remove: (...c) => c.forEach((x) => set.delete(x)),
    toggle: (c, force) => {
      const on = force === undefined ? !set.has(c) : force;
      on ? set.add(c) : set.delete(c);
      return on;
    },
    replace: (a, b) => {
      if (set.has(a)) {
        set.delete(a);
        set.add(b);
      }
    },
    contains: (c) => set.has(c),
    _set: set,
  };
}

function makeElement(tag) {
  const el = {
    tagName: tag.toUpperCase(),
    children: [],
    attributes: {},
    listeners: {},
    className: "",
    value: "",
    textContent: "",
    readOnly: false,
    spellcheck: true,
    rows: null,
    type: "",
    hidden: false,
    disabled: false,
    calls: { focus: 0, select: 0, remove: 0 },
  };
  el.classList = makeClassList(el);
  el.setAttribute = (k, v) => (el.attributes[k] = v);
  el.getAttribute = (k) => el.attributes[k];
  el.appendChild = (child) => {
    el.children.push(child);
    child.parentNode = el;
    return child;
  };
  el.removeChild = (child) => {
    const i = el.children.indexOf(child);
    if (i >= 0) el.children.splice(i, 1);
  };
  el.addEventListener = (evt, fn) => {
    (el.listeners[evt] = el.listeners[evt] || []).push(fn);
  };
  el.fire = (evt, evtObj) =>
    (el.listeners[evt] || []).map((fn) => fn(evtObj || { target: el }));
  el.focus = () => el.calls.focus++;
  el.select = () => el.calls.select++;
  el.remove = () => {
    el.calls.remove++;
    if (el.parentNode) el.parentNode.removeChild(el);
  };
  Object.defineProperty(el, "id", {
    get: () => el.attributes.id || "",
    set: (v) => (el.attributes.id = v),
  });
  return el;
}

const body = makeElement("body");
const registry = {}; // getElementById registry
const execCommandCalls = [];

global.window = {
  location: { pathname: "/generate_token", protocol: "http:" },
  isSecureContext: false,
};
global.localStorage = {
  store: {},
  getItem: (k) => (k in global.localStorage.store ? global.localStorage.store[k] : null),
  setItem: (k, v) => (global.localStorage.store[k] = String(v)),
  removeItem: (k) => delete global.localStorage.store[k],
};
global.document = {
  body,
  createElement: makeElement,
  getElementById: (id) => registry[id] || null,
  addEventListener: () => {},
  execCommand: (cmd) => {
    execCommandCalls.push(cmd);
    return true;
  },
};
global.navigator = {}; // no clipboard API => legacy fallback path

// ---- load the real auth.js --------------------------------------------------
const src = fs.readFileSync(
  path.join(__dirname, "..", "web", "js", "auth.js"),
  "utf8"
);
// eslint-disable-next-line no-eval
eval(src);

// expose the functions under test (eval scoping)
const {
  showTokenModal: show,
  copyTextToClipboard: copyText,
} = {
  showTokenModal: eval("showTokenModal"),
  copyTextToClipboard: eval("copyTextToClipboard"),
};

function assert(cond, msg) {
  if (!cond) {
    console.error("FAIL: " + msg);
    process.exit(1);
  }
  console.log("ok - " + msg);
}

const TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ0ZXN0In0.sig-signature-part";

// ---- 1. structure ----
show(TOKEN, "Token generated successfully");
let overlay = body.children.find((c) => c.id === "token-modal-overlay");
assert(overlay, "overlay attached to body");
const modal = overlay.children[0];
assert(modal.attributes.role === "dialog", "modal has role=dialog");
assert(modal.attributes["aria-modal"] === "true", "modal is aria-modal");
const title = modal.children.find((c) => c.tagName === "H2");
const warning = modal.children.find((c) => c.tagName === "P");
const field = modal.children.find((c) => c.tagName === "TEXTAREA");
const actions = modal.children.find((c) =>
  c.children.every?.(() => true) && c.tagName === "DIV" && c.children.length === 2
);
assert(title.textContent === "Token generated successfully", "title from message");
assert(/cannot be retrieved again/i.test(warning.textContent), "one-time warning shown");
assert(field.value === TOKEN, "textarea holds the token");
assert(field.readOnly === true, "textarea is readonly");
assert(field.spellcheck === false, "spellcheck disabled");
assert(actions && actions.children.length === 2, "copy + close buttons present");

// ---- 2. preselected on open ----
assert(field.calls.focus === 1 && field.calls.select === 1, "token auto-selected on open");

// ---- 3. copy via execCommand fallback (plain HTTP) ----
const copyBtn = actions.children[0];
const closeBtn = actions.children[1];
assert(copyBtn.textContent === "Copy to clipboard", "copy button label");
const execBefore = execCommandCalls.length;
copyBtn.fire("click");
// click handler is async; let microtasks run
setImmediate(async () => {
  assert(execCommandCalls.length === execBefore + 1, "fallback used execCommand");
  assert(copyBtn.textContent.includes("Copied"), "button confirms copy");
  assert(copyBtn.classList.contains("copied"), "copied style applied");

  // ---- 4. secure-context clipboard API ----
  let apiText = null;
  global.navigator.clipboard = {
    writeText: async (t) => {
      apiText = t;
    },
  };
  global.window.isSecureContext = true;
  assert((await copyText("secure-token")) === true, "secure copy returns true");
  assert(apiText === "secure-token", "clipboard API received the token");
  assert(execCommandCalls.length === execBefore + 1, "execCommand skipped in secure ctx");

  // ---- 5. API failure falls back ----
  global.navigator.clipboard = {
    writeText: async () => {
      throw new Error("denied");
    },
  };
  const fallbackEl = makeElement("textarea");
  assert((await copyText("t2", fallbackEl)) === true, "falls back after API error");
  assert(execCommandCalls.length === execBefore + 2, "fallback execCommand used");
  assert(fallbackEl.calls.select === 1, "fallback selected the textarea");
  global.navigator.clipboard = undefined;
  global.window.isSecureContext = false;

  // ---- 6. close + stale replacement ----
  closeBtn.fire("click");
  assert(!body.children.includes(overlay), "close removes the overlay");
  show("second.token.value", null);
  const overlay2 = body.children.find((c) => c.id === "token-modal-overlay");
  assert(overlay2 && overlay2 !== overlay, "re-show creates fresh overlay");
  assert(
    body.children.filter((c) => c.id === "token-modal-overlay").length === 1,
    "no stacked overlays"
  );
  const field2 = overlay2.children[0].children.find((c) => c.tagName === "TEXTAREA");
  assert(field2.value === "second.token.value", "second overlay shows new token");

  // no alert() anywhere in the file (comments stripped first)
  const codeOnly = src
    .split("\n")
    .filter((l) => !l.trim().startsWith("//"))
    .join("\n");
  assert(!/alert\s*\(/.test(codeOnly), "no alert() left in auth.js");

  console.log("\nALL TOKEN MODAL TESTS PASSED");
});
