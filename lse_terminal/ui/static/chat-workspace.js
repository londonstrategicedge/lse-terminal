// Line comparison used by the Backtesting IDE. Trim unchanged ends before
// finding the longest common subsequence in the rewritten section.
function chatFileDiff(before, after, writing = false) {
  const lines = text => text.match(/[^\n]*\n|[^\n]+$/g) || [];
  const a = lines(before), b = lines(after);
  let start = 0, ae = a.length, be = b.length;
  while (start < ae && start < be && a[start] === b[start]) start++;
  while (ae > start && be > start && a[ae - 1] === b[be - 1]) { ae--; be--; }
  const n = ae - start, m = be - start, width = m + 1;
  if (n * m > 4000000) return null;
  const lengths = new Uint32Array((n + 1) * width);
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      lengths[i * width + j] = a[start + i] === b[start + j]
        ? 1 + lengths[(i + 1) * width + j + 1]
        : Math.max(lengths[(i + 1) * width + j], lengths[i * width + j + 1]);
    }
  }
  const hunks = [];
  function add(kind, text) {
    if (!text) return;
    const last = hunks.at(-1);
    if (last?.kind === kind) last.text += text;
    else hunks.push({kind, text});
  }
  add("same", a.slice(0, start).join(""));
  let i = 0, j = 0;
  while (i < n || j < m) {
    if (i < n && j < m && a[start + i] === b[start + j]) {
      add("same", a[start + i]); i++; j++;
    } else if (i < n && (j === m || lengths[(i + 1) * width + j] >= lengths[i * width + j + 1])) {
      // A partial reply has not reached the rest of the old file yet.
      if (!writing || be < b.length || lengths[i * width + j] > 0) add("del", a[start + i]);
      i++;
    } else {
      add("add", b[start + j]); j++;
    }
  }
  add("same", b.slice(be).join(""));
  return hunks;
}

function createChatWorkspaceFiles(workspace) {
  const views = new WeakMap(), predecessors = new WeakMap(), queues = new Map();
  const writing = row => row.phase === "writing" || row.phase === "saving" && !row.complete;
  function label(row) {
    if (row.reason) return row.reason;
    if (row.phase === "saved") return row.localPath ? "Saved to Workspace" : "Saved in Backtesting IDE";
    return ({writing:"Writing…", saving:"Saving…", failed:"Save failed", local_error:"Local save failed",
      conflict:"Local file changed", interrupted:"Interrupted draft"})[row.phase] || "Draft";
  }
  function linkPrevious(messages, row) {
    const index = messages.indexOf(row);
    for (let i = (index < 0 ? messages.length : index) - 1; i >= 0; i--) {
      const prev = messages[i];
      if (prev.kind === "strategy" && prev.path === row.path &&
          (prev.phase === "saved" || prev.complete || prev.phase === "saving")) {
        predecessors.set(row, prev);
        break;
      }
    }
  }
  function restore(messages) {
    const result = [];
    for (let row of messages) {
      if (row.kind === "note" && /^Used [\d.]+ credits · (?:[\d.]+ credits|Unlimited credits|LSE credits)$/.test(row.text)) continue;
      if (row.kind === "toolcard" && ["Saved in Backtesting IDE", "Writing file"].includes(row.detail)) {
        row = {kind:"strategy", path:row.name, source:row.command || "", phase:row.detail === "Writing file" ? "interrupted" : "saved"};
      }
      if (row.kind === "strategy") {
        if (row.phase === "writing" || row.phase === "saving") {
          row = {...row, phase:row.complete ? "local_error" : "interrupted"};
        }
        linkPrevious(result, row);
      }
      result.push(row);
    }
    return result;
  }
  function changes(row) {
    const prev = predecessors.get(row);
    return chatFileDiff(row.before ?? prev?.source ?? "", row.source, writing(row));
  }
  function interrupt(session) {
    for (const row of session.msgs) {
      if (row.kind === "strategy" && writing(row)) {
        row.phase = "interrupted";
        workspace.update(row);
      }
    }
  }
  function updateView(row) {
    const view = views.get(row);
    if (view) {
      const active = row.phase === 'writing' || row.phase === 'saving';
      const transcript = view.root.closest('#air-msgs');
      const follow = active && transcript && transcript.scrollTop + transcript.clientHeight >= transcript.scrollHeight - 40;
      // The source stays in view when the file is done; only the person folds it.
      if (active && !view.details.open) view.details.open = true;
      view.active = active;
      view.root.dataset.phase = row.phase;
      view.status.textContent = label(row);
      if (view.text !== row.source) {
        const language = row.path.split('.').pop().toLowerCase();
        if (language === 'pine') ChatCharts.paintPine(view.code,row.source);
        else if (language === 'py') view.code.innerHTML = pyTokenHTML(row.source);
        else view.code.innerHTML = genTokenHTML(row.source,language);
        view.text = row.source;
        if (follow) { if (workspace.follow) workspace.follow(transcript); else transcript.scrollTop = transcript.scrollHeight; }
      }
      view.open.textContent = row.phase === "conflict" ? "Save this revision as a copy"
        : row.phase === "local_error" ? "Retry saving to Workspace"
        : row.phase === "saved" && !row.localPath ? "Save to Workspace" : "View in Workspace";
    }
    workspace.update(row);
  }
  function save(session, row, copy = false) {
    const scope = {id:session.id};
    const key = scope.id + "/" + row.path;
    const previous = queues.get(key) || Promise.resolve();
    const task = previous.then(async () => {
      row.phase = "saving"; delete row.reason; updateView(row);
      try {
        const prior = predecessors.get(row);
        const written = await workspace.save(scope, row, prior?.digest, copy);
        row.localPath = written.path; row.digest = written.digest; row.phase = "saved";
      } catch (error) {
        row.phase = error.status === 409 ? "conflict" : "local_error";
        row.reason = error.message || "Could not save this file to Workspace.";
      }
      updateView(row);
      workspace.settled(session, row, scope);
    });
    queues.set(key, task);
    void task.finally(() => { if (queues.get(key) === task) queues.delete(key); });
    return task;
  }
  function preview(session, row) {
    let view = views.get(row);
    if (!view) {
      const root = document.createElement("article");
      root.className = "air-artifact";
      root.innerHTML = '<div class="air-artifact-head"><strong></strong><span class="air-file-phase" role="status"></span></div><details><summary>Source</summary><pre tabindex="0"></pre></details><button type="button"></button>';
      root.querySelector("strong").textContent = row.path;
      view = {root, details:root.querySelector("details"), status:root.querySelector(".air-file-phase"), code:root.querySelector("pre"), open:root.querySelector("button")};
      view.code.setAttribute("aria-label", row.path + " source");
      view.details.open = !row.folded;
      view.details.addEventListener("toggle", () => {
        if (writing(row)) return;
        if (view.details.open) delete row.folded; else row.folded = true;
      });
      view.open.onclick = async () => {
        if (row.phase === "saving" && row.complete) { workspace.show(session, row); return; }
        if (row.phase === "local_error" || row.phase === "conflict" || row.phase === "saved" && !row.localPath) {
          row.complete = true;
          const copy = row.phase === "conflict";
          await save(session, row, copy);
        }
        workspace.show(session, row);
      };
      views.set(row, view);
    }
    updateView(row);
    return view.root;
  }
  function track(session, bot) {
    const rows = [], pending = [];
    let current, frame;
    function start(path) {
      const row = {kind:"strategy", path, source:"", phase:"writing"};
      linkPrevious(session.msgs, row);
      rows.push(row);
      session.msgs.splice(session.msgs.indexOf(bot), 0, row);
      workspace.begin(session, row);
      return row;
    }
    function accept(event) {
      if (!["file_start","file_delta","file_end","file_saved","file_error"].includes(event.type) || !event.path) return false;
      if (event.type === "file_start") { current = start(event.path); return true; }
      const receipt = event.type === "file_saved" || event.type === "file_error";
      const row = receipt ? rows.find(r => r.path === event.path && writing(r))
        : rows.findLast(r => r.path === event.path && r.phase === "writing");
      // A receipt without an observed write has no source to save.
      if (!row && event.type !== "file_delta") return true;
      current = row || start(event.path);
      if (event.type === "file_delta") current.source += event.text || "";
      else if (event.type === "file_end") current.phase = "saving";
      else if (event.type === "file_saved") {
        if (current.phase !== "saving" || Number.isSafeInteger(event.bytes) &&
            new TextEncoder().encode(current.source).length !== event.bytes) {
          current.phase = "failed";
          current.reason = "The complete file did not reach the terminal.";
        } else {
          current.complete = true;
          pending.push(save(session, current));
        }
      } else {
        current.phase = "failed"; current.reason = event.message || "The file could not be saved.";
      }
      if (event.type !== "file_delta") updateView(current);
      return true;
    }
    function paintDelta() {
      if (frame) return;
      frame = requestAnimationFrame(() => { frame = 0; if (current) updateView(current); });
    }
    return {accept, paintDelta, finish:() => Promise.all(pending)};
  }
  function recordLocal(session, edit) {
    if (!edit.localPath || typeof edit.source !== "string") return;
    const row = {...edit, kind:"strategy", phase:"saved"};
    const reply = session.msgs.findLast(m => m.kind === "text" && !m.done);
    session.msgs.splice(reply ? session.msgs.indexOf(reply) : session.msgs.length, 0, row);
    workspace.begin(session, row);
  }
  return {preview, track, restore, interrupt, changes, label, recordLocal};
}
