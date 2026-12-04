/* The balance includes purchased credits. Plan details show the allowance separately. */
const ModelUsage = (() => {
  const count = new Intl.NumberFormat(undefined, {maximumFractionDigits: 1});
  const valid = n => Number.isFinite(n) && n >= 0;
  function describe(credits, locales, timeZone) {
    if (!credits || !(valid(credits.left) || credits.left === null)) return null;
    const allowance = credits.allowance || {};
    const unlimited = credits.left === null;
    const daily = allowance.kind === "daily", monthly = allowance.kind === "monthly";
    const capped = !unlimited && (daily || monthly) && valid(allowance.of) && allowance.of > 0 && valid(allowance.left);
    const again = (monthly || daily) && typeof allowance.again === "string" ? Date.parse(allowance.again) : NaN;
    const reset = Number.isFinite(again) ? new Intl.DateTimeFormat(locales, {
      year:"numeric", month:"short", day:"numeric", hour:"numeric", minute:"2-digit", timeZoneName:"short", timeZone
    }).format(again) : null;
    const topup = valid(credits.bought) ? credits.bought : null;
    let rule = "";
    if (!unlimited && daily && valid(allowance.a_day) && valid(allowance.of)) {
      rule = 'Adds up to ' + count.format(allowance.a_day) + ' credits daily, capped at ' + count.format(allowance.of) + '.';
    } else if (!unlimited && monthly && valid(allowance.of)) {
      rule = 'Your plan resets to ' + count.format(allowance.of) + ' credits each month.';
    }
    return {
      total: unlimited ? "Unlimited" : count.format(credits.left), plan: credits.name || "",
      allowanceLabel: capped ? count.format(allowance.left) + " of " + count.format(allowance.of) : null,
      resetLabel: daily && !unlimited ? "Next refill" : "Next reset",
      reset: unlimited ? "No reset needed" : reset || "Schedule unavailable",
      again: unlimited || !Number.isFinite(again) ? null : again,
      topup: topup === null ? null : count.format(topup), rule, hasTopup: topup > 0,
      upgrade: !unlimited && (daily || ["global:standard","global:standardplus"].includes(credits.plan))
    };
  }
  function render(el, view, pending) {
    el("usage-summary").hidden = !view;
    const note = el("usage-loading");
    note.hidden = !!view;
    if (!view) {
      note.textContent = pending ? "Checking your balance…" : "Your balance is unavailable. Try refreshing it.";
      return;
    }
    el("usage-total").textContent = view.total;
    el("usage-plan").textContent = view.plan;
    el("usage-plan-row").hidden = !view.plan;
    el("usage-allowance-row").hidden = !view.allowanceLabel;
    el("usage-fraction").textContent = view.allowanceLabel || "";
    el("usage-reset-label").textContent = view.resetLabel;
    el("usage-reset").textContent = view.reset;
    el("usage-topup-row").hidden = view.topup === null;
    el("usage-topup").textContent = view.topup || "";
    el("usage-topup-note").hidden = !view.hasTopup;
    el("usage-rule").textContent = view.rule;
    el("usage-rule").hidden = !view.rule;
  }
  return {describe, render};
})();
if (typeof module !== "undefined" && module.exports) module.exports = ModelUsage;
