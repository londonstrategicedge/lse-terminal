const ChatFiles = (() => {
  const maxBytes = 64 * 1024;
  function messages(turn) {
    const result = [];
    const file = turn.attachment;
    if (file?.kind === "computer") {
      // The shared IDE accepts 12,000 characters per user message. Keep UTF-16
      // surrogate pairs together and put the actual request last for task routing.
      const chunks = file.text.match(/[\s\S]{1,8000}/gu) || [""];
      chunks.forEach((chunk, i) => {
        const part = chunks.length > 1 ? " (part " + (i + 1) + " of " + chunks.length + ")" : "";
        result.push({role:"user", content:"Attached file " + JSON.stringify(file.name) + part + ":\n" + chunk});
      });
    }
    result.push({role:"user", content:turn.text});
    return result;
  }
  async function read(file) {
    if (!file || !file.size) throw new Error("Choose a non-empty text, code or CSV file.");
    if (file.size > maxBytes) throw new Error("Choose a file up to 64 KB.");
    const bytes = new Uint8Array(await file.arrayBuffer());
    const encoding = bytes[0] === 255 && bytes[1] === 254 ? "utf-16le" : bytes[0] === 254 && bytes[1] === 255 ? "utf-16be" : "utf-8";
    let text;
    try { text = new TextDecoder(encoding, {fatal:true}).decode(bytes); } catch { /* checked below */ }
    if (!text || /[\x00-\x08\x0e-\x1f]/.test(text)) throw new Error("This file contains binary data. Choose a text, code or CSV file.");
    return {kind:"computer", name:file.name, text};
  }
  return {messages, read};
})();

function createChatFiles(get, session, agent, pair, repaint) {
  const dialog = get("ide-files"), upload = get("attach-upload"), drop = get("attach-computer");
  const error = get("attach-error"), list = get("ide-file-list"), status = get("ide-files-status");
  let visit = 0;
  function render() {
    const file = session().attachment;
    const chip = get("air-draft-file");
    chip.hidden = !file;
    chip.querySelector(".attach-filename").textContent = file?.name || "";
    get("air-ide-file").hidden = false;
    get("air-ide-file").title = file ? "Choose a different attachment" : "Attach a file";
  }
  function choose(file) {
    if (!dialog.open) return;
    session().attachment = file; dialog.close(); render(); get("air-input").focus();
  }
  async function fromComputer(file) {
    const ticket = visit;
    try {
      const item = await ChatFiles.read(file);
      if (dialog.open && ticket === visit) choose(item);
    } catch (e) { if (dialog.open && ticket === visit) {error.textContent = e.message; error.hidden = false;} }
    upload.value = "";
  }
  async function loadWorkspace() {
    const ticket = ++visit;
    list.replaceChildren(); get("attach-retry").hidden = true;
    const paired = TerminalModels.state.connected && !TerminalModels.state.expired;
    get("attach-pair").hidden = paired;
    status.textContent = paired ? "Loading files…" : "Connect your LSE account to choose a Backtesting IDE file.";
    if (!paired) return;
    try {
      const {files} = await TerminalModels.request("files");
      if (!dialog.open || visit !== ticket) return;
      const paths = files.filter(f => typeof f.path === "string" && !f.dir && !f.is_dir && f.type !== "directory");
      status.textContent = paths.length ? "" : "No workspace files yet. Choose a file from your computer above.";
      for (const file of paths) {
        const b = document.createElement("button"); b.type = "button";
        b.textContent = file.path; b.onclick = () => choose({kind:"ide",name:file.path}); list.append(b);
      }
    } catch (e) {
      if (dialog.open && ticket === visit) {status.textContent = e.message; get("attach-retry").hidden = false;}
    }
  }
  get("air-ide-file").onclick = () => {
    visit++; error.hidden = true; upload.value = ""; list.replaceChildren();
    const managed = TerminalModels.managed(agent());
    get("attach-workspace").hidden = !managed;
    dialog.showModal(); drop.focus();
    if (managed) loadWorkspace();
  };
  document.addEventListener("terminal-account-switch", () => {
    if (dialog.open && TerminalModels.managed(agent())) loadWorkspace();
  });
  get("attach-retry").onclick = loadWorkspace;
  get("attach-pair").onclick = () => { dialog.close(); pair(); };
  get("attach-close").onclick = () => dialog.close();
  dialog.addEventListener("close", () => { visit++; drop.classList.remove("dragging"); });
  drop.onclick = () => upload.click();
  upload.onchange = () => {if (upload.files[0]) fromComputer(upload.files[0]);};
  drop.ondragover = e => { e.preventDefault(); drop.classList.add("dragging"); };
  drop.ondragleave = () => drop.classList.remove("dragging");
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove("dragging"); if (e.dataTransfer.files.length === 1) fromComputer(e.dataTransfer.files[0]); else {error.textContent="Choose one file per message."; error.hidden=false;} };
  get("air-remove-file").onclick = () => {session().attachment = null; repaint(); get("air-input").focus();};
  function take(s, turn) {
    if (s.attachment) {turn.attachment = s.attachment; s.attachment = null; render();}
  }
  return {render,take,messages:ChatFiles.messages};
}

// A long conversation is sent as its newest whole exchanges. The engine and the service refuse more than 400 messages
// or about 1.9 MB, and a cut may fall only before a person's own message: a tool's answer needs the call before it.
function chatRecentMessages(messages, most = 360, size = 1400000) {
  const weigh = m => JSON.stringify(m).length;
  let start = 0, total = messages.reduce((sum, m) => sum + weigh(m), 0);
  while (messages.length - start > most || total > size) {
    let next = start + 1;
    while (next < messages.length && messages[next].role !== "user") next++;
    if (next >= messages.length) break;      // the newest exchange goes whole, whatever its size
    for (let i = start; i < next; i++) total -= weigh(messages[i]);
    start = next;
  }
  return start ? messages.slice(start) : messages;
}
