const TerminalModels = (() => {
  const deepseek = "deepseek-v4.1-flash-1017";
  const glm = "glm-5.3-flash";
  const names = { [deepseek]: "DeepSeek V4.1 Flash", [glm]: "GLM 5.3 Flash" };
  const state = { profiles: [], presets: [], connected: false, site: "", models: null, credits: null, loaded: false };

  // The picker can show the shipped adapters before the local engine
  // responds. Connection forms still use the engine's exact preset data.
  const presetNames = {
    gemini: "Gemini", deepseek: "DeepSeek", glm: "Z.AI (GLM)", openrouter: "OpenRouter", kimi: "Kimi",
    anthropic: "Claude API", openai: "OpenAI API", azure: "Azure OpenAI", groq: "Groq",
    lmstudio: "LM Studio", ollama: "Ollama",
  };
  const localPresets = new Set(["lmstudio", "ollama"]);
  function presetChoices(current) {
    const advertised = new Map(state.presets.map(preset => [preset.id, preset]));
    return [...new Set([...Object.keys(presetNames), ...advertised.keys()])].map(id => {
      const spec = advertised.get(id);
      const match = state.profiles.find(p => p.provider === id && p.id === current)
        || state.profiles.find(p => p.provider === id);
      const local = spec ? !spec.keys_url : localPresets.has(id);
      return {id, label:presetNames[id] || spec.label, selected:match?.id || "",
        status:match ? (match.verified_at ? "Saved connection" : "Saved · untested") : local ? "Local server" : "API key"};
    });
  }

  const managedNames = new Map(Object.entries(names));
  const managed = id => managedNames.has(id);
  const rememberManaged = (id, name) => {
    if (typeof id === "string" && !managed(id) && !id.startsWith("ext-") && !["lse", "claude", "codex"].includes(id)) {
      managedNames.set(id, name || id);
    }
  };
  const managedIds = () => state.models?.map(model => model.id) ?? Object.keys(names);
  const defaultManaged = () => state.models?.find(model => model.default)?.id || managedIds()[0];
  const personal = id => typeof id === "string" && id.startsWith("ext-");
  const profile = id => state.profiles.find(p => p.id === id);
  const label = id => state.models?.find(model => model.id === id)?.name || managedNames.get(id) || profile(id)?.label || (personal(id) ? "Removed model" : "");
  const available = id => !managed(id) || state.models?.some(m => m.id === id);
  const managedUnavailable = id => managed(id) && state.catalogueStatus === "live" && !available(id);
  function managedStatus(id) {
    if (managedUnavailable(id)) return "Unavailable on LSE";
    if (state.catalogueStatus === "offline") return "Availability unknown";
    if (!available(id)) return "Checking availability";
    if (state.expired) return "Check LSE API key";
    if (!state.connected) return "LSE API key required";
    if (state.credits?.left === 0) return "No LSE credits";
    const model = state.models.find(m => m.id === id);
    return Number.isFinite(model.rate) ? model.rate + "× credits" : "LSE credits";
  }
  const balance = credits => credits?.left === null ? "Unlimited credits" : Number.isFinite(credits?.left) ? credits.left + " credits" : "LSE credits";

  async function request(path, method = "GET", body) {
    const headers = body ? {"Content-Type": "application/json"} : {};
    if (["credits", "files"].includes(path) && state.account_revision) {
      headers["X-LSE-Account-Revision"] = state.account_revision;
    }
    const response = await fetch("/api/models/" + path, { method, headers,
      body: body ? JSON.stringify(body) : undefined });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = new Error(data.detail || "The terminal could not complete that request.");
      error.status = response.status;
      throw error;
    }
    return data;
  }

  let connectionRequest = 0;
  async function refreshConnections() {
    const id = ++connectionRequest;
    const next = await request("connections");
    if (id !== connectionRequest) return;
    const changed = state.loaded && (next.account_revision !== state.account_revision || next.auth_method !== state.auth_method);
    if (state.site !== next.site) {
      ++catalogueRequest;
      state.models = null;
      state.catalogueStatus = "";
      catalogueAt = 0;
    }
    Object.assign(state, next, { loaded: true });
    if (changed) {
      state.expired = false;
      setCredits(null);
      document.dispatchEvent(new Event("terminal-account-switch"));
    }
  }
  let creditRequest = 0;
  function creditsChanged() { document.dispatchEvent(new Event("terminal-credits")); }
  function setCredits(credits) {
    ++creditRequest;
    state.credits = credits;
    state.creditsPending = false;
    creditsChanged();
  }
  async function refreshCredits() {
    if (!state.connected) { setCredits(null); return; }
    const requestId = ++creditRequest;
    state.creditsPending = true;
    creditsChanged();
    try {
      const data = await request("credits");
      if (requestId === creditRequest) {
        state.expired = false;
        setCredits(data.credits || null);
      }
    } catch (error) {
      if (requestId === creditRequest) {
        if (error.status === 401) state.expired = true;
        setCredits(null);
        if (error.status === 412) {
          try { await refreshConnections(); } catch { /* Usage can retry. */ }
        }
      }
    }
  }
  let catalogueRequest = 0, catalogueAt = 0;
  async function refreshCatalogue(force = false) {
    if (!force && Date.now() - catalogueAt < 45000) return false;
    const id = ++catalogueRequest;
    let models, status = "live";
    try {
      models = (await request("catalogue")).models;
      if (!Array.isArray(models)) throw new Error("Invalid catalogue");
    } catch {
      models = state.models;
      status = "offline";
    }
    if (id !== catalogueRequest) return false;
    const changed = status !== state.catalogueStatus || JSON.stringify(models) !== JSON.stringify(state.models);
    state.models = models;
    state.catalogueStatus = status;
    if (status === "live") {
      catalogueAt = Date.now();
      for (const {id, name} of models) managedNames.set(id, name);
    }
    return changed;
  }

  function logo(id) {
    const provider = id === deepseek ? "deepseek" : id === glm ? "glm" : personal(id) ? profile(id)?.provider : id;
    const name = {claude:"anthropic", codex:"openai"}[provider] || provider;
    if (!["gemini", "openai", "deepseek", "glm", "ollama", "openrouter", "anthropic", "kimi", "azure", "groq", "lmstudio"].includes(name)) return "";
    return '<span class="air-logo provider-logo logo-' + name + '" aria-hidden="true"></span>';
  }

  function bindDialog(select, repaint) {
    const el = id => document.getElementById(id);
    const dialog = el("model-connection");
    const message = message => { el("model-status").textContent = message; };
    const account = el("model-account-form"), custom = el("model-custom-form");
    const picker = el("model-provider-step"), back = el("model-back"), mark = el("model-dialog-logo");
    const options = el("model-options"), secret = el("model-secret"), save = el("model-save");
    let preset, opening = 0, submitting = false, fromUsage = false, fromProviderList = false, selectedProfile = null, resetTimer;
    let modelVisit = 0;
    const model = el("model-id"), catalogue = el("model-discovered"), pin = el("model-pin");
    const loadModelList = el("model-load-catalogue"), listLabel = el("model-discovered-label");
    const resetModelList = () => {
      ++modelVisit; catalogue.replaceChildren(); listLabel.hidden = true;
      loadModelList.disabled = false; loadModelList.textContent = "Load models";
    };
    function showModelList(result) {
      catalogue.replaceChildren(new Option("Choose a model", ""));
      for (const id of result.models) catalogue.add(new Option(id, id));
      listLabel.hidden = !result.models.length;
      loadModelList.textContent = "Refresh models";
      const when = new Date(result.checked_at * 1000).toLocaleString();
      message(result.provenance === "offline" ? "Provider unavailable. Last checked " + when + "."
        : !result.models.length ? "The provider returned no compatible models."
        : result.provenance === "cached" ? "Catalogue checked " + when + "." : "");
    }
    loadModelList.onclick = async () => {
      if (!preset || !custom.reportValidity()) return;
      const visit = ++modelVisit, refresh = loadModelList.textContent === "Refresh models";
      const body = {preset: preset.id, key: secret.value.trim(), refresh};
      loadModelList.disabled = true;
      message("Finding available models…");
      try {
        const result = await request("discover", "POST", body);
        if (dialog.open && visit === modelVisit) showModelList(result);
      } catch (error) {
        if (dialog.open && visit === modelVisit) { listLabel.hidden = true; message(error.message); }
      } finally {
        if (visit === modelVisit) loadModelList.disabled = false;
      }
    };
    catalogue.onchange = () => {
      if (!catalogue.value) return;
      model.value = catalogue.value;
      options.open = true;
    };
    secret.addEventListener("input", () => {
      if (preset && preset.id !== "azure" && !pin.checked) model.value = "";
      resetModelList();
    });
    pin.onchange = () => { if (pin.checked) { options.open = true; model.focus(); } };
    const trigger = el("air-connection");
    const usageOpen = () => dialog.open && dialog.dataset.page === "usage";
    function positionUsage() {
      if (!usageOpen()) return;
      const anchor = trigger.getBoundingClientRect();
      const rail = el("ai-rail").getBoundingClientRect();
      const pad = 8, gap = 4;
      const width = Math.min(304, window.innerWidth - 2 * pad, rail.width > 180 ? rail.width - 2 * pad : 304);
      dialog.style.setProperty("--usage-width", width + "px");
      const height = dialog.offsetHeight;
      const x = anchor.width ? anchor.right - width : (window.innerWidth - width) / 2;
      const below = anchor.bottom + gap;
      const y = !anchor.height ? (window.innerHeight - height) / 2
        : below + height > window.innerHeight - pad && anchor.top >= height + gap + pad ? anchor.top - height - gap : below;
      dialog.style.setProperty("--usage-x", Math.max(pad, Math.min(x, window.innerWidth - width - pad)) + "px");
      dialog.style.setProperty("--usage-y", Math.max(pad, Math.min(y, window.innerHeight - height - pad)) + "px");
    }
    function showSurface(modal) {
      if (dialog.open && dialog.matches(":modal") !== modal) dialog.close();
      if (!dialog.open) {
        if (modal) dialog.showModal(); else dialog.show();
      }
      trigger.setAttribute("aria-expanded", String(!modal));
    }
    const sizeObserver = new ResizeObserver(positionUsage);
    for (const node of [dialog, trigger, el("ai-rail")]) sizeObserver.observe(node);
    window.addEventListener("resize", positionUsage);
    document.addEventListener("scroll", positionUsage, {capture:true, passive:true});
    document.addEventListener("pointerdown", event => {
      if (usageOpen() && !dialog.contains(event.target) && !trigger.contains(event.target)) dialog.close();
    }, true);
    document.addEventListener("keydown", event => {
      if (usageOpen() && event.key === "Escape" && !event.isComposing) {
        event.preventDefault(); dialog.close(); trigger.focus();
      }
    });
    function renderUsage() {
      if (!dialog.open || dialog.dataset.page !== "usage") return;
      clearTimeout(resetTimer);
      const paired = state.connected && !state.expired;
      const view = paired ? ModelUsage.describe(state.credits) : null;
      el("usage-details").hidden = !paired;
      el("usage-plan-fields").hidden = !view;
      el("usage-details-label").textContent = view ? "Plan details" : "Account";
      const pairTarget = el(paired ? "usage-account-actions" : "model-signin");
      if (el("model-pair").parentElement !== pairTarget) pairTarget.append(el("model-pair"));
      el("model-signin").hidden = paired;
      el("model-usage-balance").hidden = !paired;
      ModelUsage.render(el, view, state.creditsPending);
      const retry = el("usage-refresh");
      retry.hidden = state.loaded && !paired;
      retry.disabled = !!state.creditsPending;
      el("model-account-help").textContent = !state.loaded ? "Account details are unavailable. Refresh to try again."
        : state.expired ? "Your LSE connection cannot access these credits. Check your account key."
        : "Connect your Global Markets API key to use LSE credits.";
      el("model-pair").hidden = !state.loaded;
      el("model-pair").textContent = !paired ? (state.expired ? "Check account key" : "Connect LSE account")
        : state.auth_method === "lse_key" ? "Change LSE API key" : "Disconnect account";
      const upgrade = el("usage-upgrade");
      upgrade.hidden = !state.site;
      if (state.site) upgrade.href = state.site + "/pricing";
      upgrade.firstChild.textContent = view?.upgrade ? "Upgrade plan " : "View plans ";
      positionUsage();
      if (view?.again && !state.creditsPending) {
        const delay = Math.max(15000, Math.min(view.again - Date.now() + 1000, 86400000));
        resetTimer = setTimeout(refreshUsage, delay);
      }
    }
    async function refreshUsage() {
      if (!dialog.open || dialog.dataset.page !== "usage") return;
      try { await refreshConnections(); } catch { renderUsage(); return; }
      if (state.connected) await refreshCredits();
      renderUsage();
    }
    document.addEventListener("terminal-credits", renderUsage);
    document.addEventListener("terminal-account-switch", () => repaint(true));
    window.addEventListener("focus", () => { if (!state.creditsPending) refreshUsage(); });
    el("usage-refresh").onclick = refreshUsage;
    el("usage-connect-model").onclick = () => {
      fromUsage = true;
      account.hidden = true;
      clearTimeout(resetTimer);
      providerList();
    };
    el("usage-manage-model").onclick = () => openDialog("profile", selectedProfile?.id, true);

    function setup(provider) {
      dialog.dataset.page = "setup";
      back.setAttribute("aria-label", "Back to providers");
      preset = provider;
      custom.reset();
      resetModelList();
      picker.hidden = true; custom.hidden = false; back.hidden = false;
      const other = !provider, local = provider && !provider.keys_url, azure = provider?.id === "azure";
      el("model-dialog-title").textContent = other ? "Custom endpoint" : "Connect " + provider.label;
      mark.innerHTML = provider ? logo(provider.id) : ""; mark.hidden = !mark.innerHTML;
      el("model-setup-help").textContent = other
        ? "Give your connection a name. Paste the base URL and model ID from your server, then add its API key if required. The server must support OpenAI Chat Completions."
        : local ? "Start " + provider.label + " locally and load a chat model."
          + (provider.id === "ollama" ? "" : " Add an API token if your server requires one.")
          + " The terminal tests a short reply before saving."
        : (azure ? "Enter the resource endpoint, deployment name and API key from Microsoft Foundry."
          : "Use your " + provider.label + " API key and choose a model, or let the terminal select one.")
          + " Connecting sends one short test message. Provider charges may apply."
          + (provider.id === "openai" ? " For ChatGPT account sign-in, choose ChatGPT under Agent accounts." : "");
      const idField = el("model-id-caption").parentElement;
      if (other || azure) el("model-endpoint-fields").append(idField);
      else options.querySelector("summary").after(idField);
      el("model-endpoint-fields").hidden = !other && !azure;
      el("model-label-field").hidden = !other; el("model-label").required = other;
      el("model-base-caption").textContent = azure ? "Azure resource endpoint" : "API base URL";
      el("model-base").required = other || azure;
      el("model-base").placeholder = azure ? "https://your-resource.openai.azure.com" : "http://localhost:11434/v1";
      el("model-id-caption").textContent = azure ? "Deployment name" : "Model ID";
      model.required = other || azure;
      model.placeholder = azure ? "Deployment name from your Azure resource" : other ? "Model name served by your endpoint" : "Exact model ID from your provider";
      options.open = false; secret.required = !local && !other;
      el("model-preset-actions").hidden = other || azure;
      el("model-key-label").hidden = local && provider.id === "ollama";
      el("model-key-caption").textContent = other || local ? "API key (optional)" : "API key";
      const help = el("model-get-key");
      help.hidden = !local && !provider?.keys_url;
      help.textContent = local ? provider.label + " setup guide ↗" : "Get an API key ↗";
      if (!help.hidden) help.href = local ? provider.help_url : provider.keys_url;
      save.textContent = other ? "Save connection" : "Test and connect";
      message("");
      (other ? el("model-label") : local ? save : secret).focus();
    }
    function providerList() {
      dialog.dataset.page = "providers";
      resetModelList();
      showSurface(true);
      preset = null; custom.reset(); custom.hidden = true; picker.hidden = false;
      mark.hidden = true; back.hidden = !fromUsage; back.setAttribute("aria-label", "Back to usage"); message("");
      el("model-dialog-title").textContent = el("usage-connect-model").textContent;
      const list = el("model-provider-list"), localList = el("model-local-list");
      list.replaceChildren(); localList.replaceChildren();
      for (const provider of state.presets || []) {
        const b = document.createElement("button");
        b.type = "button"; b.dataset.preset = provider.id;
        b.innerHTML = logo(provider.id);
        const text = document.createElement("span"); text.textContent = provider.label; b.append(text);
        b.onclick = () => setup(provider);
        (provider.keys_url ? list : localList).append(b);
      }
      const saved = el("model-saved-list");
      el("model-saved-providers").hidden = !state.profiles.length;
      saved.replaceChildren();
      for (const profile of state.profiles) {
        const b = document.createElement("button");
        b.type = "button"; b.dataset.profile = profile.id;
        b.textContent = profile.label + " · " + profile.model;
        b.onclick = () => openDialog("listedProfile", profile.id, fromUsage);
        saved.append(b);
      }
      (list.firstElementChild || el("model-other")).focus();
    }
    el("model-other").onclick = () => setup(null);
    back.onclick = () => {
      if (dialog.dataset.page === "setup" || fromProviderList) {
        fromProviderList = false; providerList();
      }
      else {
        openDialog("account", selectedProfile?.id);
        el("usage-connect-model").focus();
      }
    };
    el("model-close").onclick = () => dialog.close();
    dialog.addEventListener("close", () => {
      if (dialog.open) return;
      ++opening; resetModelList(); clearTimeout(resetTimer); custom.reset(); account.reset(); message("");
      trigger.setAttribute("aria-expanded", "false");
    });
    const run = async (button, action) => {
      const visit = opening;
      button.disabled = true;
      message("");
      try { await action(); }
      catch (error) { if (dialog.open && opening === visit) message(error.message); }
      finally { button.disabled = false; }
    };
    account.onsubmit = e => {
      e.preventDefault();
      if (state.auth_method !== "paired" || state.expired) {
        dialog.close();
        focusLseKeyEntry();
        return;
      }
      run(el("model-pair"), async () => {
        await request("account", "DELETE");
        await refreshConnections();
        renderUsage();
        repaint(true);
      });
    };
    custom.onsubmit = e => {
      e.preventDefault();
      if (submitting) return;
      const visit = opening, chosen = preset;
      const body = {model: el("model-id").value.trim(), key: secret.value.trim(), tools: el("model-tools").checked};
      if (chosen) {
        body.preset = chosen.id; body.pinned = pin.checked;
        body.verify = true;
        if (chosen.id === "azure") body.base = el("model-base").value.trim();
      }
      else { body.label = el("model-label").value; body.base = el("model-base").value; }
      submitting = true; back.disabled = true; save.setAttribute("aria-busy", "true");
      run(save, async () => {
        if (chosen) message("Testing a reply from your model…");
        const result = await request("connections", "POST", body);
        await refreshConnections();
        if (dialog.open && visit === opening) { dialog.close(); select(result.id); }
        repaint();
      }).finally(() => { submitting = false; back.disabled = false; save.removeAttribute("aria-busy"); });
    };
    async function openPreset(id, visit) {
      const provider = state.presets.find(item => item.id === id);
      if (provider) { setup(provider); return; }
      dialog.dataset.page = "loading-provider";
      el("model-dialog-title").textContent = "Connect " + (presetNames[id] || "provider");
      message("Loading provider details…");
      el("model-dialog-title").focus({preventScroll:true});
      try {
        await refreshConnections();
        if (!dialog.open || opening !== visit) return;
        const found = state.presets.find(item => item.id === id);
        if (found) { setup(found); return; }
        message("This adapter is unavailable in the terminal engine.");
      } catch {
        if (!dialog.open || opening !== visit) return;
        message("Could not load the provider. Check the terminal connection.");
      }
      const retry = document.createElement("button");
      retry.type = "button"; retry.className = "ad-link"; retry.textContent = "Retry";
      retry.onclick = () => openPreset(id, visit);
      el("model-status").append(" ", retry);
      retry.focus();
    }

    function openDialog(mode, id, returnToUsage = false) {
      ++opening; clearTimeout(resetTimer);
      fromUsage = returnToUsage;
      fromProviderList = mode === "listedProfile";
      selectedProfile = profile(id);
      const current = mode === "profile" || fromProviderList ? selectedProfile : null;
      const isAccount = mode === "account";
      picker.hidden = true; back.hidden = true; mark.hidden = true; preset = null;
      account.hidden = !isAccount;
      custom.hidden = true;
      const details = el("model-saved");
      details.hidden = !current;
      message("");
      dialog.dataset.page = isAccount ? "usage" : current ? "profile" : "providers";
      if (isAccount || current) el("model-dialog-title").textContent = isAccount ? "Usage" : current.label;
      el("usage-manage-model").hidden = !selectedProfile;
      if (selectedProfile) el("usage-manage-model").textContent = "Manage " + selectedProfile.label;
      if ((fromProviderList || returnToUsage) && current) {
        back.hidden = false; back.setAttribute("aria-label", fromProviderList ? "Back to providers" : "Back to usage");
      }
      if (current) {
        mark.innerHTML = logo(current.id); mark.hidden = !mark.innerHTML;
        const origin = {discovered:"Provider catalogue", pinned:"Pinned model ID", deployment:"Azure deployment", custom:"Custom endpoint", saved:"Saved model ID"};
        const describe = verified => {
          el("model-saved-info").textContent = current.model + " · " + (origin[current.provenance] || origin.saved)
            + (verified ? " · Last successful test " + new Date(verified * 1000).toLocaleString() : "");
        };
        describe(current.verified_at);
        const test = el("model-test-saved");
        test.onclick = () => run(test, async () => {
          const visit = opening;
          message("Testing a reply from your model…");
          const result = await request("connections/" + encodeURIComponent(id) + "/test", "POST", {});
          current.verified_at = result.verified_at;
          if (dialog.open && opening === visit) {
            describe(result.verified_at);
            message("Received a complete reply from " + current.model + ".");
          }
        });
        const refreshSaved = el("model-refresh-saved"), savedChoice = el("model-saved-choice");
        const savedModel = el("model-saved-model"), addSaved = el("model-add-saved");
        savedChoice.hidden = addSaved.hidden = true;
        refreshSaved.hidden = !["discovered", "pinned"].includes(current.provenance);
        refreshSaved.onclick = () => run(refreshSaved, async () => {
          const visit = opening;
          const result = await request("connections/" + encodeURIComponent(id) + "/catalogue?refresh=true");
          if (!dialog.open || visit !== opening) return;
          const others = result.models.filter(model => model !== current.model);
          savedModel.replaceChildren(...others.map(model => new Option(model, model)));
          savedChoice.hidden = addSaved.hidden = result.provenance === "offline" || !others.length;
          message(result.provenance === "offline" ? "Provider unavailable. The saved model has not changed."
            : result.models.includes(current.model) ? "The provider currently lists this model."
            : "The provider no longer lists this model.");
        });
        addSaved.onclick = () => run(addSaved, async () => {
          const visit = opening;
          const verify = presetChoices().some(p => p.id === current.provider);
          if (verify) message("Testing a reply from your model…");
          const result = await request("connections/" + encodeURIComponent(id) + "/models", "POST", {model: savedModel.value, verify});
          await refreshConnections();
          if (dialog.open && visit === opening) { dialog.close(); select(result.id); }
          repaint();
        });
        el("model-remove").onclick = () => run(el("model-remove"), async () => {
          await request("connections/" + encodeURIComponent(id), "DELETE");
          await refreshConnections(); dialog.close(); select(deepseek); repaint();
        });
      }
      if (isAccount) el("usage-details").open = false;
      showSurface(!isAccount);
      if (isAccount) {
        renderUsage(); refreshUsage();
        el("model-dialog-title").focus({preventScroll:true});
      } else if (mode === "preset") {
        openPreset(id, opening);
      } else if (mode === "custom") {
        setup(null);
      } else if (!current) providerList();
    }
    const settingsButton = el("cs-models");
    settingsButton.hidden = false;
    settingsButton.onclick = async () => {
      closeConnScreen();
      openDialog("new");
      const visit = opening;
      const loaded = state.loaded, previousIds = state.profiles.map(p => p.id).join(" ");
      try {
        await refreshConnections();
        const changed = !loaded || previousIds !== state.profiles.map(p => p.id).join(" ");
        if (changed && dialog.open && opening === visit && dialog.dataset.page === "providers") providerList();
      } catch (error) { if (dialog.open && opening === visit) message(error.message); }
    };
    return openDialog;
  }

  async function readStream(response, onEvent) {
    const reader = response.body.getReader(), decoder = new TextDecoder();
    let buffer = "", finished = false;
    try {
      while (true) {
        const result = await reader.read();
        buffer += decoder.decode(result.value || new Uint8Array(), {stream: !result.done});
        const lines = buffer.split("\n");
        buffer = lines.pop();
        if (result.done && buffer) lines.push(buffer);
        for (const line of lines) {
          if (!line.startsWith("data:")) continue;
          const data = JSON.parse(line.slice(5).trim());
          onEvent(data);
          if (data.type === "done" || data.type === "error") finished = true;
        }
        if (result.done) break;
      }
      if (!finished) throw new Error("The stream ended before the model finished.");
    } finally { reader.releaseLock(); }
  }
  return { deepseek, glm, state, managed, managedIds, defaultManaged, rememberManaged, personal, api: id => managed(id) || personal(id), profile, label,
    available, managedUnavailable, managedStatus, balance, logo, presetChoices, request, setCredits, refreshConnections, refreshCredits, refreshCatalogue, bindDialog, readStream };
})();
