// Bridge for the shell powers the page needs: snapshotting this window into
// the agent workspace (Phase 3 vision), and driving the app updater behind
// the header's UPDATE button. Nothing else of Electron is exposed.
const { contextBridge, ipcRenderer } = require("electron");

const textInputTypes = new Set(["text", "search", "url", "tel", "email", "number", "password"]);

window.addEventListener("contextmenu", (event) => {
  if (!event.isTrusted || event.defaultPrevented) return;

  let field = event.target;
  let selected;
  let writable;
  if (field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement) {
    if (field.matches(":disabled") ||
        (field instanceof HTMLInputElement && !textInputTypes.has(field.type))) return;
    field.focus({ preventScroll: true });
    // CSS-masked API keys allow Copy only in controls that explicitly opt in.
    // Native password fields never offer Copy or Cut in this menu.
    const canExpose = field.type !== "password" &&
      (!field.classList.contains("cs-secret") || field.dataset.keyClipboard === "true");
    selected = canExpose && field.selectionStart !== field.selectionEnd;
    writable = !field.readOnly;
  } else if (field instanceof HTMLElement && field.isContentEditable) {
    while (field.parentElement?.isContentEditable) field = field.parentElement;
    if (document.activeElement !== field && !field.contains(document.activeElement)) {
      field.focus({ preventScroll: true });
    }
    const selection = document.getSelection();
    selected = Boolean(selection && !selection.isCollapsed &&
      field.contains(selection.anchorNode) && field.contains(selection.focusNode));
    writable = true;
  } else {
    return;
  }

  event.preventDefault();
  const bounds = field.getBoundingClientRect();
  const mouse = event.button === 2;
  ipcRenderer.send("lse-field-edit-menu", {
    canCopy: selected, writable,
    x: mouse ? event.clientX : bounds.left, y: mouse ? event.clientY : bounds.bottom,
  });
});

const chartScheme = process.argv.includes("--lse-chart-scheme=lse-demo-terminal") ? "lse-demo-terminal" : "lse-terminal";

contextBridge.exposeInMainWorld("lseShell", {
  chartLinks: {
    scheme: chartScheme,
    onOpen: (open) => {
      ipcRenderer.on("lse-chart-link", (_event, id) => open(id));
      ipcRenderer.send("lse-chart-ready");
    },
  },
  capture: () => ipcRenderer.invoke("lse-capture"),
  // Another window of the terminal on `view` ("workspace", "markets/sub-mk-
  // options", ...), for a second monitor. The shell places and remembers it.
  openWindow: (view) => ipcRenderer.invoke("lse-window-open", String(view || "")),
  update: {
    // Returns {supported, current, latest, available, phase, pct}. supported
    // is false on builds with no updater (mac, dev, no dep), where the page
    // offers the release download instead.
    check: () => ipcRenderer.invoke("lse-update-check"),
    // Restarts into a downloaded update, or starts the download if it has
    // not run yet; progress arrives on the state channel.
    install: () => ipcRenderer.invoke("lse-update-install"),
    onState: (cb) => ipcRenderer.on("lse-update-state", (_e, s) => cb(s)),
  },
});
