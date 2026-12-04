(() => {
  const themes = new Map([
    ["dark", "Dark"],
    ["light", "Light"],
    ["midnight", "Midnight"],
    ["forest", "Forest"],
    ["contrast", "High Contrast"],
  ]);
  const preferenceKey = "lset-terminal-theme";
  const legacyKey = "lset-theme";
  const root = document.documentElement;
  let applied;
  let picker;

  function readPreference() {
    try {
      const saved = localStorage.getItem(preferenceKey);
      if (themes.has(saved)) return saved;
      if (localStorage.getItem(legacyKey) === "light") return "light";
    } catch { /* use the default when storage is unavailable */ }
    return "dark";
  }

  function apply(id) {
    if (id === applied) return;
    const base = id === "light" ? "light" : "dark";
    root.dataset.terminalTheme = id;
    root.dataset.theme = base;
    root.classList.toggle("dark", base === "dark");
    root.classList.toggle("light", base === "light");
    applied = id;
    window.dispatchEvent(new CustomEvent("theme-change", { detail: base }));
  }

  let selected = readPreference();
  apply(selected);

  function select(id) {
    if (!themes.has(id)) return;
    selected = id;
    apply(id);
    try {
      localStorage.setItem(preferenceKey, id);
      localStorage.setItem(legacyKey, root.dataset.theme);
    } catch { /* the choice still works for the current session */ }
    picker?.sync();
  }

  window.LSETerminalTheme = {
    current: () => applied,
    openPicker: () => picker?.open(),
    select,
  };

  window.addEventListener("storage", event => {
    if (event.key !== preferenceKey && event.key !== null) return;
    selected = readPreference();
    apply(selected);
    picker?.sync();
  });

  document.addEventListener("DOMContentLoaded", () => {
    const wrapper = document.getElementById("terminal-theme");
    const trigger = document.getElementById("theme-toggle");
    const menu = document.getElementById("theme-options");
    const options = [];
    for (const [id, label] of themes) {
      const option = document.createElement("button");
      option.type = "button";
      option.setAttribute("role", "menuitemradio");
      option.tabIndex = -1;
      option.dataset.themeChoice = id;
      option.textContent = label;
      option.addEventListener("focus", () => apply(id));
      option.addEventListener("click", () => {
        select(id);
        close(true);
      });
      options.push(option);
      menu.append(option);
    }

    function sync() {
      for (const option of options) {
        option.setAttribute("aria-checked", String(option.dataset.themeChoice === selected));
      }
      trigger.setAttribute("aria-label", `Colour theme, ${themes.get(selected)}`);
      trigger.title = `Colour theme · ${themes.get(selected)}`;
    }

    function positionMenu() {
      const rect = trigger.getBoundingClientRect();
      menu.style.top = Math.round(rect.bottom + 2) + "px";
      menu.style.right = Math.max(8, Math.round(window.innerWidth - rect.right)) + "px";
    }

    function open() {
      positionMenu();
      menu.hidden = false;
      trigger.setAttribute("aria-expanded", "true");
      options.find(option => option.dataset.themeChoice === selected).focus();
    }

    function close(restoreFocus = false) {
      if (menu.hidden) return;
      menu.hidden = true;
      trigger.setAttribute("aria-expanded", "false");
      apply(selected);
      if (restoreFocus) trigger.focus();
    }

    trigger.addEventListener("click", () => menu.hidden ? open() : close(true));
    trigger.addEventListener("keydown", event => {
      if (menu.hidden && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
        event.preventDefault();
        open();
      }
    });
    wrapper.addEventListener("keydown", event => {
      if (menu.hidden) return;
      if (event.key === "Escape" || event.key === "Tab") {
        if (event.key === "Escape") {
          event.preventDefault();
          event.stopPropagation();
        }
        close(true);
        return;
      }

      const index = options.indexOf(document.activeElement);
      let next;
      switch (event.key) {
        case "ArrowDown": next = (index + 1) % options.length; break;
        case "ArrowUp": next = (index + options.length - 1) % options.length; break;
        case "Home": next = 0; break;
        case "End": next = options.length - 1; break;
        default: return;
      }
      event.preventDefault();
      event.stopPropagation();
      options[next].focus();
    });
    wrapper.addEventListener("focusout", event => {
      if (!wrapper.contains(event.relatedTarget)) close();
    });
    document.addEventListener("pointerdown", event => {
      if (!wrapper.contains(event.target)) close();
    });
    window.addEventListener("resize", () => {
      if (!menu.hidden) positionMenu();
    });
    picker = { open, sync };
    sync();
  });
})();
