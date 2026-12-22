// Browser half of @penguinai/ai-assistant: a chat button with the Penguin AI logo and a panel.
// When opened, it asks the visitor which AI to talk to (the ones Penguin AI turned on for your key,
// e.g. Gemini, Claude, ChatGPT, Llama), then sends every message to that AI and shows its
// answers. It talks only to your own backend route (see createAssistantHandler), never to Penguin AI
// with a key.
//
//   import { mountAssistant } from "@penguinai/ai-assistant/widget";
//   mountAssistant({ endpoint: "/api/assistant", onAction: (action) => { ... } });
//
// Or with a <script src=".../widget.js"> tag: window.PenguinAssistant.mountAssistant({...}).
//
// Actions from the model: "navigate" goes to the page unless onAction handles it; start/stop
// mission and the rest are passed to onAction, after the visitor confirms anything that would
// move a vehicle. Model text is always inserted as text, never as HTML.
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.PenguinAssistant = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var PENGUIN_LOGO = "data:image/png;base64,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";
  var STORAGE_KEY = "penguin-assistant-provider";
  var KEY_PREFIX = "penguin-assistant-key:";
  var NICK_PREFIX = "penguin-assistant-nickname:";
  var NICKNAME_MAX = 40;

  function cleanNickname(text) {
    return String(text || "").replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim().slice(0, NICKNAME_MAX);
  }
  // Nicknames of AIs whose keys stay in this browser (sites that don't save keys in Penguin AI)
  function storeNickname(id, nickname) {
    try {
      if (nickname) window.localStorage.setItem(NICK_PREFIX + id, nickname);
      else window.localStorage.removeItem(NICK_PREFIX + id);
    } catch (e) { /* storage blocked */ }
  }
  function storedNickname(id) {
    try { return window.localStorage.getItem(NICK_PREFIX + id) || ""; } catch (e) { return ""; }
  }

  // How a visitor connects their own account, per AI. Override with options.keyGuides.
  var KEY_GUIDES = {
    gemini: {
      console: "Google AI Studio",
      url: "https://aistudio.google.com/apikey",
      steps: [
        "Open Google AI Studio and sign in with your Google account.",
        "Click \u201cCreate API key\u201d (choose or create a Google Cloud project if asked), then copy the key.",
        "Paste the key below and press Connect. We check it before you start chatting.",
      ],
    },
    openai: {
      console: "the OpenAI platform",
      url: "https://platform.openai.com/api-keys",
      steps: [
        "Open the OpenAI platform and sign in. A ChatGPT Plus plan doesn't include API use: add a payment method or credits under Billing first.",
        "Go to API keys, click \u201cCreate new secret key\u201d and copy it (it starts with sk-).",
        "Paste the key below and press Connect. We check it before you start chatting.",
      ],
    },
    claude: {
      console: "the Claude Console",
      url: "https://platform.claude.com/",
      steps: [
        "Open the Claude Console and sign in (or sign up). A claude.ai Pro or Max plan doesn't include API use: add credits under Billing first.",
        "Go to API keys, click \u201cCreate key\u201d and copy it (it starts with sk-ant-).",
        "Paste the key below and press Connect. We check it before you start chatting.",
      ],
    },
  };

  function storeKey(id, key, onDevice) {
    try {
      window.sessionStorage.setItem(KEY_PREFIX + id, key);
      if (onDevice) window.localStorage.setItem(KEY_PREFIX + id, key);
      else window.localStorage.removeItem(KEY_PREFIX + id);
    } catch (e) { /* storage blocked: the key lives in memory only */ }
  }
  function storedKey(id) {
    try {
      return window.sessionStorage.getItem(KEY_PREFIX + id) || window.localStorage.getItem(KEY_PREFIX + id);
    } catch (e) { return null; }
  }
  function forgetKey(id) {
    try {
      window.sessionStorage.removeItem(KEY_PREFIX + id);
      window.localStorage.removeItem(KEY_PREFIX + id);
    } catch (e) { /* nothing stored */ }
  }
  var CONFIRM_TYPES = { start_mission: true, stop_mission: true };

  var STYLES =
    ":host{all:initial}" +
    ".fab{position:fixed;bottom:var(--pa-bottom,24px);right:var(--pa-right,24px);width:60px;height:60px;border-radius:50%;border:2px solid var(--accent);" +
    "cursor:pointer;background:#fff;padding:10px;box-shadow:0 6px 18px rgba(0,0,0,.25);z-index:2147483000}" +
    ".fab img{width:100%;height:100%;object-fit:contain;display:block}" +
    ".panel{position:fixed;bottom:calc(var(--pa-bottom,24px) + 72px);right:var(--pa-right,24px);width:min(380px,calc(100vw - 32px));height:min(560px,calc(100vh - var(--pa-bottom,24px) - 100px));" +
    "display:none;flex-direction:column;background:#fff;color:#1f2937;border-radius:14px;overflow:hidden;" +
    "box-shadow:0 12px 40px rgba(0,0,0,.25);font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;z-index:2147483000}" +
    ".panel.open{display:flex}" +
    ".head{display:flex;align-items:center;gap:10px;padding:10px 12px;background:var(--accent);color:#fff}" +
    ".head .logo{width:30px;height:30px;border-radius:8px;background:#fff;padding:4px;box-sizing:border-box;object-fit:contain}" +
    ".head .title{flex:1;font-weight:600}" +
    ".switch{background:rgba(255,255,255,.18);border:1px solid rgba(255,255,255,.5);color:#fff;border-radius:999px;" +
    "padding:3px 10px;font:inherit;font-size:12px;cursor:pointer;display:none}" +
    ".switch.show{display:inline-block}" +
    ".close{background:none;border:none;color:#fff;font-size:22px;line-height:1;cursor:pointer}" +
    ".list{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:8px}" +
    ".msg{max-width:85%;padding:8px 12px;border-radius:12px;white-space:pre-wrap;word-wrap:break-word}" +
    ".bot{align-self:flex-start;background:#f3f4f6}.me{align-self:flex-end;background:var(--accent);color:#fff}" +
    ".who{align-self:flex-start;font-size:11px;color:#6b7280;margin:4px 0 -4px 4px}" +
    ".note{align-self:center;font-size:12px;color:#6b7280}" +
    ".chips{display:flex;flex-wrap:wrap;gap:6px}" +
    ".chip{border:1px solid #d1d5db;background:#fff;border-radius:999px;padding:4px 10px;font:inherit;font-size:12px;cursor:pointer}" +
    ".chip:hover{border-color:var(--accent)}" +
    ".picker{flex:1;overflow-y:auto;padding:20px 16px;display:none;flex-direction:column;gap:10px}" +
    ".picker.show{display:flex}.picker h2{margin:0 0 4px;font-size:16px}.picker p{margin:0 0 8px;color:#6b7280}" +
    ".pick{display:flex;align-items:center;gap:12px;width:100%;text-align:left;padding:12px;border:1px solid #e5e7eb;" +
    "border-radius:12px;background:#fff;font:inherit;cursor:pointer}" +
    ".pick:hover,.pick:focus-visible{border-color:var(--accent);outline:none;box-shadow:0 0 0 3px rgba(0,0,0,.06)}" +
    ".pick .badge{width:34px;height:34px;border-radius:50%;display:flex;align-items:center;justify-content:center;" +
    "background:var(--accent);color:#fff;font-weight:700}" +
    ".pick .name{font-weight:600}.pick .current{margin-left:auto;font-size:12px;color:var(--accent)}" +
    "form{display:flex;gap:8px;padding:10px;border-top:1px solid #e5e7eb}" +
    "form.hide{display:none}" +
    "input{flex:1;padding:8px 10px;border:1px solid #d1d5db;border-radius:8px;font:inherit}" +
    "form button{padding:8px 14px;border:none;border-radius:8px;background:var(--accent);color:#fff;font:inherit;cursor:pointer}" +
    "form button:disabled{opacity:.5;cursor:default}" +
    ".typing{align-self:flex-start;color:#6b7280;font-style:italic}" +
    ".pick .sub{display:block;font-weight:400;font-size:12px;color:#6b7280}" +
    ".pick .text{display:flex;flex-direction:column}" +
    ".row{display:flex;align-items:center;gap:6px}.row .pick{flex:1}" +
    ".rename{background:none;border:none;color:#6b7280;font:inherit;font-size:12px;text-decoration:underline;cursor:pointer;padding:4px}" +
    ".forget{background:none;border:none;color:#6b7280;font:inherit;font-size:12px;text-decoration:underline;cursor:pointer;padding:4px}" +
    ".setup{flex:1;overflow-y:auto;padding:18px 16px;display:none;flex-direction:column;gap:10px}" +
    ".setup.show{display:flex}.setup h2{margin:0;font-size:16px}" +
    ".setup ol{margin:0;padding-left:20px;display:flex;flex-direction:column;gap:6px}" +
    ".setup a{color:var(--accent);font-weight:600}" +
    ".setup label.key{font-weight:600;font-size:13px;margin-top:4px}" +
    ".setup input[type=password]{width:100%;box-sizing:border-box}" +
    ".setup .remember{display:flex;align-items:center;gap:6px;font-size:12px;color:#374151;cursor:pointer}" +
    ".setup .remember input{flex:none;width:auto;margin:0;padding:0}" +
    ".setup .actions{display:flex;gap:8px;align-items:center}" +
    ".setup .connect{padding:8px 16px;border:none;border-radius:8px;background:var(--accent);color:#fff;font:inherit;cursor:pointer}" +
    ".setup .connect:disabled{opacity:.5;cursor:default}" +
    ".setup .back{background:none;border:none;color:#6b7280;font:inherit;cursor:pointer;text-decoration:underline}" +
    ".setup .error{color:#b91c1c;font-size:13px}.setup .privacy{font-size:12px;color:#6b7280;margin:0}";

  function describe(action) {
    if (action.type === "start_mission") {
      return 'Start the mission "' + action.mission + '" on ' + (action.vehicleName || action.vehicleId) + "?";
    }
    if (action.type === "stop_mission") return "Stop the running mission on " + (action.vehicleName || action.vehicleId) + "?";
    return "";
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function readJson(res) {
    return res.json().catch(function () { return {}; }).then(function (data) {
      if (!res.ok) {
        var err = new Error(data.error || "The assistant is unavailable right now.");
        err.code = data.code;
        throw err;
      }
      return data;
    });
  }

  function remember(id) {
    try { window.localStorage.setItem(STORAGE_KEY, id); } catch (e) { /* storage blocked */ }
  }
  function remembered() {
    try { return window.localStorage.getItem(STORAGE_KEY); } catch (e) { return null; }
  }

  function mountAssistant(options) {
    options = options || {};
    var endpoint = options.endpoint || "/api/assistant";
    var title = options.title || "Penguin assistant";
    var logo = options.logo || PENGUIN_LOGO;
    var askProvider = options.askProvider !== false;
    var confirmAction = options.confirm || function (text) { return window.confirm(text); };
    var onAction = options.onAction;
    var navigate = options.navigate || function (path) { window.location.assign(path); };
    var getHeaders = options.headers || function () { return {}; };

    var host = el("div");
    host.setAttribute("data-penguin-assistant", "");
    var shadow = host.attachShadow ? host.attachShadow({ mode: "open" }) : host;
    host.style.setProperty("--accent", options.accentColor || "#e3262b");
    // offset: { bottom, right } in px, to keep the button clear of the site's own floating buttons
    if (options.offset && options.offset.bottom != null) host.style.setProperty("--pa-bottom", Number(options.offset.bottom) + "px");
    if (options.offset && options.offset.right != null) host.style.setProperty("--pa-right", Number(options.offset.right) + "px");

    var fab = el("button", "fab");
    fab.setAttribute("aria-label", "Open " + title);
    var fabImg = el("img");
    fabImg.src = logo;
    fabImg.alt = "";
    fab.appendChild(fabImg);

    var panel = el("div", "panel");
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", title);
    var head = el("div", "head");
    var headLogo = el("img", "logo");
    headLogo.src = logo;
    headLogo.alt = "";
    var switchBtn = el("button", "switch");
    switchBtn.type = "button";
    switchBtn.setAttribute("aria-label", "Change AI");
    var close = el("button", "close", "\u00d7");
    close.setAttribute("aria-label", "Close");
    head.appendChild(headLogo);
    head.appendChild(el("span", "title", title));
    head.appendChild(switchBtn);
    head.appendChild(close);

    var picker = el("div", "picker");
    var setup = el("div", "setup");
    var list = el("div", "list");
    list.setAttribute("aria-live", "polite");
    var form = el("form");
    var input = el("input");
    input.placeholder = options.placeholder || "Ask something\u2026";
    input.setAttribute("aria-label", "Message");
    var send = el("button", null, "Send");
    send.type = "submit";
    form.appendChild(input);
    form.appendChild(send);

    panel.appendChild(head);
    panel.appendChild(picker);
    panel.appendChild(setup);
    panel.appendChild(list);
    panel.appendChild(form);
    shadow.appendChild(el("style", null, STYLES));
    shadow.appendChild(fab);
    shadow.appendChild(panel);
    (options.container || document.body).appendChild(host);

    var history = [];
    var busy = false;
    var providers = null; // [{ id, label }] once loaded
    var current = null; // the chosen { id, label, needsKey }
    var keyGuides = options.keyGuides || {};
    // True when the site signs users in and Penguin AI keeps their keys (encrypted, under their
    // email): Connect saves the key there, Disconnect deletes it, and this browser keeps nothing
    var keysOnServer = false;
    var hasKey = function (p) {
      if (!p.needsKey) return true;
      return keysOnServer ? Boolean(p.connected) : Boolean(storedKey(p.id));
    };

    // What to call an AI: the nickname the user gave it ("My work Gemini"), else its own name
    function nameOf(p) { return (p && (p.nickname || p.label)) || ""; }

    function setNickname(p, nickname) {
      nickname = cleanNickname(nickname);
      var done = keysOnServer
        ? post({ rename: true, provider: p.id, nickname: nickname })
        : Promise.resolve(storeNickname(p.id, nickname));
      return done.then(function () {
        if (nickname) p.nickname = nickname;
        else delete p.nickname;
        if (current && current.id === p.id) switchBtn.textContent = nameOf(p) + " \u25be";
      });
    }

    function post(body) {
      return fetch(endpoint, {
        method: "POST",
        credentials: "same-origin",
        headers: Object.assign({ "Content-Type": "application/json" }, getHeaders()),
        body: JSON.stringify(body),
      }).then(readJson);
    }

    // Disconnect: deletes the saved key (and, with it, the user's email) in Penguin AI
    function disconnect(p) {
      forgetKey(p.id);
      if (!keysOnServer) {
        storeNickname(p.id, "");
        delete p.nickname;
        return Promise.resolve();
      }
      return post({ disconnect: true, provider: p.id }).then(function () {
        p.connected = false;
        delete p.keyHint;
        delete p.nickname;
      });
    }

    function scroll() { list.scrollTop = list.scrollHeight; }

    function showChat() {
      picker.classList.remove("show");
      setup.classList.remove("show");
      list.style.display = "";
      form.classList.remove("hide");
      switchBtn.textContent = current ? nameOf(current) + " \u25be" : "";
      switchBtn.classList.toggle("show", Boolean(current) && askProvider && providers && providers.length > 1);
      input.focus();
    }

    function addMessage(role, text, suggestions, who) {
      if (who) list.appendChild(el("div", "who", who));
      list.appendChild(el("div", "msg " + (role === "user" ? "me" : "bot"), text));
      if (suggestions && suggestions.length) {
        var chips = el("div", "chips");
        suggestions.forEach(function (s) {
          var chip = el("button", "chip", s);
          chip.type = "button";
          chip.addEventListener("click", function () { ask(s); });
          chips.appendChild(chip);
        });
        list.appendChild(chips);
      }
      scroll();
    }

    // auto: picked for the visitor (only one AI, or askProvider: false); not remembered, so the
    // picker still appears once more AIs are offered
    function choose(provider, auto) {
      if (!hasKey(provider)) return showSetup(provider);
      var switched = current && current.id !== provider.id;
      current = provider;
      if (!auto) remember(provider.id);
      if (switched) list.appendChild(el("div", "note", "Now chatting with " + nameOf(provider)));
      if (!list.childNodes.length) {
        addMessage("assistant", options.greeting || "Hi! You're chatting with " + nameOf(provider) + ". How can I help?", null, nameOf(provider));
      }
      showChat();
      scroll();
      if (typeof options.onProviderChange === "function") options.onProviderChange(provider.id);
    }

    function showPicker() {
      picker.textContent = "";
      picker.appendChild(el("h2", null, options.pickerTitle || "Choose your AI"));
      picker.appendChild(el("p", null, "Your messages go to the AI you pick. You can change it any time."));
      providers.forEach(function (p) {
        var row = el("div", "row");
        var btn = el("button", "pick");
        btn.type = "button";
        btn.appendChild(el("span", "badge", nameOf(p).charAt(0).toUpperCase()));
        var text = el("span", "text");
        text.appendChild(el("span", "name", nameOf(p)));
        if (p.needsKey) {
          text.appendChild(el("span", "sub", hasKey(p)
            ? (p.nickname ? p.label + " \u00b7 " : "") + "Your account \u00b7 connected" + (p.keyHint ? " (\u2026" + p.keyHint + ")" : "")
            : "Connect your own " + p.label + " account"));
        }
        btn.appendChild(text);
        if (current && current.id === p.id) btn.appendChild(el("span", "current", "Current"));
        btn.addEventListener("click", function () { choose(p); });
        row.appendChild(btn);
        if (p.needsKey && hasKey(p)) {
          var renameBtn = el("button", "rename", "Nickname");
          renameBtn.type = "button";
          renameBtn.setAttribute("aria-label", "Set a nickname for " + p.label);
          renameBtn.addEventListener("click", function () {
            var answer = window.prompt("Nickname for your " + p.label + " (leave empty to use \u201c" + p.label + "\u201d):", p.nickname || "");
            if (answer === null) return;
            renameBtn.disabled = true;
            setNickname(p, answer)
              .then(showPicker)
              .catch(function (err) {
                renameBtn.disabled = false;
                window.alert(err.message || "Couldn't save the nickname. Please try again.");
              });
          });
          row.appendChild(renameBtn);
          var forget = el("button", "forget", "Disconnect");
          forget.type = "button";
          forget.setAttribute("aria-label", "Disconnect " + p.label + " and delete the saved key");
          forget.addEventListener("click", function () {
            forget.disabled = true;
            forget.textContent = "Disconnecting\u2026";
            disconnect(p)
              .then(function () {
                if (current && current.id === p.id) current = null;
                showPicker();
              })
              .catch(function (err) {
                forget.disabled = false;
                forget.textContent = "Disconnect";
                window.alert(err.message || "Couldn't disconnect. Please try again.");
              });
          });
          row.appendChild(forget);
        }
        picker.appendChild(row);
      });
      setup.classList.remove("show");
      list.style.display = "none";
      form.classList.add("hide");
      switchBtn.classList.remove("show");
      picker.classList.add("show");
      var first = picker.querySelector(".pick");
      if (first) first.focus();
    }

    function showPanel(node) {
      picker.classList.remove("show");
      list.style.display = "none";
      form.classList.add("hide");
      switchBtn.classList.remove("show");
      setup.classList.add("show");
      var focus = node && node.querySelector("button, input");
      if (focus) focus.focus();
    }

    // Sites that sign users in: the key is typed on Penguin AI's own page, in its own window, so
    // it never touches this site (its page, scripts or server). The window tells us when it's done.
    var connectWindow = null;
    var connectWatch = null;
    function showHostedSetup(provider, errorText) {
      setup.textContent = "";
      setup.appendChild(el("h2", null, "Connect your " + provider.label + " account"));
      setup.appendChild(el("p", "privacy",
        "You'll type your " + provider.label + " API key on Penguin AI's own page, in a new window, not on this website. " +
        "It shows the steps to get a key and lets you give it a nickname."));
      var error = el("div", "error", errorText || "");
      error.setAttribute("role", "alert");
      var actions = el("div", "actions");
      var open = el("button", "connect", "Connect on Penguin AI \u2197");
      open.type = "button";
      var back = el("button", "back", "Back");
      back.type = "button";
      actions.appendChild(open);
      actions.appendChild(back);
      setup.appendChild(error);
      setup.appendChild(actions);
      setup.appendChild(el("p", "privacy",
        "Penguin AI saves the key encrypted with your account's email and uses it only to reach " + provider.label +
        " when you chat. Usage is billed to your " + provider.label + " account. Disconnect deletes the key and your email from Penguin AI."));

      function finished(info) {
        provider.connected = true;
        if (info && info.last4) provider.keyHint = info.last4;
        if (info && info.nickname) provider.nickname = cleanNickname(info.nickname);
        else if (info) delete provider.nickname;
        if (current && current.id !== provider.id) {
          list.appendChild(el("div", "note", "Connected to your " + provider.label + " account" + (provider.nickname ? " as \u201c" + provider.nickname + "\u201d" : "")));
        }
        choose(provider);
      }

      open.addEventListener("click", function () {
        error.textContent = "";
        // Opened right away (inside the click) so pop-up blockers allow it; filled in once we have the link
        var win = window.open("", "penguin-ai-connect", "popup,width=500,height=720");
        open.disabled = true;
        open.textContent = "Opening\u2026";
        post({ connectSession: true, provider: provider.id, origin: window.location.origin })
          .then(function (data) {
            var penguinOrigin = new URL(data.url).origin;
            if (win && !win.closed) win.location.replace(data.url);
            else win = window.open(data.url, "penguin-ai-connect", "popup,width=500,height=720");
            if (!win) {
              error.textContent = "Your browser blocked the Penguin AI window. Allow pop-ups for this site and try again.";
              return;
            }
            connectWindow = win;
            open.textContent = "Waiting for Penguin AI\u2026";
            var onMessage = function (e) {
              if (e.origin !== penguinOrigin || e.source !== win || !e.data || e.data.type !== "penguin-ai:connected") return;
              if (e.data.provider !== provider.id) return;
              stop();
              finished(e.data);
            };
            var stop = function () {
              window.removeEventListener("message", onMessage);
              clearInterval(connectWatch);
              connectWatch = null;
              connectWindow = null;
              open.disabled = false;
              open.textContent = "Connect on Penguin AI \u2197";
            };
            window.addEventListener("message", onMessage);
            clearInterval(connectWatch);
            // Closed without a message (or messages blocked): ask the site whether it worked
            connectWatch = setInterval(function () {
              if (!win.closed) return;
              stop();
              fetch(endpoint, { method: "GET", credentials: "same-origin", headers: getHeaders() })
                .then(readJson)
                .then(function (fresh) {
                  var p = (fresh.providers || []).filter(function (x) { return x.id === provider.id; })[0];
                  if (p && p.connected) finished({ last4: p.keyHint, nickname: p.nickname || "" });
                })
                .catch(function () { /* still on the Connect screen; they can try again */ });
            }, 700);
          })
          .catch(function (err) {
            if (win && !win.closed) win.close();
            error.textContent = err.message || "Couldn't open Penguin AI. Please try again.";
            open.disabled = false;
            open.textContent = "Connect on Penguin AI \u2197";
          });
      });
      back.addEventListener("click", function () {
        if (connectWindow && !connectWindow.closed) connectWindow.close();
        current ? showChat() : showPicker();
      });
      showPanel(setup);
    }

    // Steps for connecting the visitor's own account to the chosen AI, then a key check
    function showSetup(provider, errorText) {
      if (keysOnServer) return showHostedSetup(provider, errorText);
      var guide = keyGuides[provider.id] || KEY_GUIDES[provider.id] || {
        console: provider.label + "'s developer console",
        steps: [
          "Sign in to " + provider.label + "'s developer console and create an API key.",
          "Paste the key below and press Connect. We check it before you start chatting.",
        ],
      };
      setup.textContent = "";
      setup.appendChild(el("h2", null, "Connect your " + provider.label + " account"));
      setup.appendChild(el("p", "privacy", "Chat with " + provider.label + " on your own account in three steps:"));
      var steps = el("ol");
      guide.steps.forEach(function (text, i) {
        var li = el("li", null, text);
        if (i === 0 && guide.url) {
          li.appendChild(document.createTextNode(" "));
          var link = el("a", null, "Open " + guide.console + " \u2197");
          link.href = guide.url;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          li.appendChild(link);
        }
        steps.appendChild(li);
      });
      setup.appendChild(steps);

      var inputId = "penguin-key-" + provider.id;
      var label = el("label", "key", "Your " + provider.label + " API key");
      label.setAttribute("for", inputId);
      var keyInput = el("input");
      keyInput.type = "password";
      keyInput.id = inputId;
      keyInput.autocomplete = "off";
      keyInput.spellcheck = false;
      keyInput.placeholder = "Paste your key";
      var nickId = "penguin-nickname-" + provider.id;
      var nickLabel = el("label", "key", "Nickname (optional)");
      nickLabel.setAttribute("for", nickId);
      var nickInput = el("input");
      nickInput.type = "text";
      nickInput.id = nickId;
      nickInput.maxLength = NICKNAME_MAX;
      nickInput.autocomplete = "off";
      nickInput.placeholder = "e.g. My work " + provider.label;
      nickInput.value = provider.nickname || "";
      var remember = el("label", "remember");
      var rememberBox = el("input");
      rememberBox.type = "checkbox";
      remember.appendChild(rememberBox);
      remember.appendChild(document.createTextNode("Remember on this device"));
      var error = el("div", "error", errorText || "");
      error.setAttribute("role", "alert");
      var actions = el("div", "actions");
      var connect = el("button", "connect", "Connect");
      connect.type = "button";
      var back = el("button", "back", "Back");
      back.type = "button";
      actions.appendChild(connect);
      actions.appendChild(back);
      setup.appendChild(label);
      setup.appendChild(keyInput);
      setup.appendChild(nickLabel);
      setup.appendChild(nickInput);
      if (!keysOnServer) setup.appendChild(remember);
      setup.appendChild(error);
      setup.appendChild(actions);
      setup.appendChild(el("p", "privacy", keysOnServer
        ? "Your key is saved by Penguin AI, encrypted, with your account's email, so you can use it from any device you sign in on. It's used only to reach " +
          provider.label + " when you chat, and is never shown again. Usage is billed to your " + provider.label +
          " account. Disconnect deletes the key and your email from Penguin AI."
        : "Your key is kept in this browser tab (or on this device if you tick Remember). It's sent through this site to Penguin AI only to reach " +
          provider.label + " when you chat, and Penguin AI doesn't store it. Usage is billed to your " + provider.label + " account. You can disconnect any time."));

      function submit() {
        var key = keyInput.value.trim();
        if (!key) { error.textContent = "Paste your " + provider.label + " API key first."; return; }
        connect.disabled = true;
        connect.textContent = "Checking\u2026";
        error.textContent = "";
        // Sites that don't sign users in: the key is only checked, and kept in this browser
        var nickname = cleanNickname(nickInput.value);
        post({ verify: true, provider: provider.id, providerKey: key })
          .then(function () {
            storeKey(provider.id, key, rememberBox.checked);
            storeNickname(provider.id, nickname);
            if (nickname) provider.nickname = nickname;
            else delete provider.nickname;
            keyInput.value = "";
            if (current && current.id !== provider.id) list.appendChild(el("div", "note", "Connected to your " + provider.label + " account" + (provider.nickname ? " as \u201c" + provider.nickname + "\u201d" : "")));
            choose(provider);
          })
          .catch(function (err) {
            error.textContent = err.message || "Couldn't check the key. Please try again.";
            connect.disabled = false;
            connect.textContent = "Connect";
            keyInput.focus();
          });
      }
      connect.addEventListener("click", submit);
      keyInput.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); submit(); } });
      back.addEventListener("click", function () { current ? showChat() : showPicker(); });

      picker.classList.remove("show");
      list.style.display = "none";
      form.classList.add("hide");
      switchBtn.classList.remove("show");
      setup.classList.add("show");
      keyInput.focus();
    }

    function pickInitial(data) {
      var offered = (data.providers || []).filter(function (p) {
        return !options.providers || options.providers.indexOf(p.id) !== -1;
      });
      providers = offered;
      keysOnServer = data.storesKeys === true;
      offered.forEach(function (p) {
        if (!p.needsKey) return;
        var nick = keysOnServer ? cleanNickname(p.nickname) : storedNickname(p.id);
        if (nick && hasKey(p)) p.nickname = nick;
        else delete p.nickname;
      });
      if (!offered.length) {
        list.textContent = "";
        addMessage("assistant", "No AI is available right now.");
        form.classList.add("hide");
        return;
      }
      var find = function (id) { return offered.filter(function (p) { return p.id === id; })[0]; };
      var preset = find(options.defaultProvider) || find(remembered());
      if (!askProvider) return choose(preset || find(data.default) || offered[0], true);
      if (offered.length === 1) return choose(offered[0], true);
      if (preset) return choose(preset);
      showPicker();
    }

    function loadProviders() {
      list.textContent = "";
      list.appendChild(el("div", "typing", "Loading\u2026"));
      form.classList.add("hide");
      fetch(endpoint, { method: "GET", credentials: "same-origin", headers: getHeaders() })
        .then(readJson)
        .then(function (data) { list.textContent = ""; pickInitial(data); })
        .catch(function (err) {
          list.textContent = "";
          addMessage("assistant", err.message || "The assistant is unavailable right now.");
          providers = null; // try again next time the panel opens
        });
    }

    function runAction(action) {
      if (CONFIRM_TYPES[action.type]) {
        if (!onAction) return addMessage("assistant", "This site can't do that from here.");
        if (!confirmAction(describe(action), action)) return addMessage("assistant", "OK, cancelled.");
      }
      var handled = false;
      if (onAction) {
        try {
          handled = onAction(action) === true;
        } catch (err) {
          console.error("[PenguinAssistant] onAction failed:", err);
        }
      }
      if (!handled && action.type === "navigate" && typeof action.path === "string") navigate(action.path);
    }

    function ask(text) {
      text = String(text || "").trim();
      if (!text || busy || !current) return;
      busy = true;
      send.disabled = true;
      input.value = "";
      var provider = current;
      history.push({ role: "user", content: text });
      addMessage("user", text);
      var typing = el("div", "typing", nameOf(provider) + " is thinking\u2026");
      list.appendChild(typing);
      scroll();

      fetch(endpoint, {
        method: "POST",
        credentials: "same-origin",
        headers: Object.assign({ "Content-Type": "application/json" }, getHeaders()),
        body: JSON.stringify({
          messages: history.slice(-12),
          provider: provider.id === "default" ? undefined : provider.id,
          // With keys saved in Penguin AI, the server adds the user's key: the browser has none
          providerKey: provider.needsKey && !keysOnServer ? storedKey(provider.id) || undefined : undefined,
          currentPath: window.location.pathname,
        }),
      })
        .then(readJson)
        .then(function (data) {
          typing.remove();
          history.push({ role: "assistant", content: data.reply || "" });
          var answeredBy = (providers || []).filter(function (p) { return p.id === data.provider; })[0] || provider;
          addMessage("assistant", data.reply || "", data.suggestions, nameOf(answeredBy));
          (data.actions || []).forEach(runAction);
        })
        .catch(function (err) {
          typing.remove();
          history.pop();
          // The visitor's key no longer works (revoked, deleted): ask them to connect again
          if (err.code === "provider_key_invalid" || err.code === "provider_key_required") {
            forgetKey(provider.id);
            provider.connected = false;
            input.value = text;
            return showSetup(provider, err.message);
          }
          addMessage("assistant", err.message || "Something went wrong.");
        })
        .then(function () {
          busy = false;
          send.disabled = false;
          input.focus();
        });
    }

    function open() {
      panel.classList.add("open");
      if (!providers) loadProviders();
      else if (current) showChat();
    }
    function hide() { panel.classList.remove("open"); }

    fab.addEventListener("click", function () { panel.classList.contains("open") ? hide() : open(); });
    close.addEventListener("click", hide);
    switchBtn.addEventListener("click", showPicker);
    form.addEventListener("submit", function (e) { e.preventDefault(); ask(input.value); });

    return {
      open: open,
      close: hide,
      ask: ask,
      chooseProvider: function (id) {
        var match = (providers || []).filter(function (p) { return p.id === id; })[0];
        if (match) choose(match);
        return Boolean(match);
      },
      getProvider: function () { return current && current.id; },
      destroy: function () { host.remove(); },
    };
  }

  return { mountAssistant: mountAssistant };
});
