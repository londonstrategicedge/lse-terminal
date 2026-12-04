"use strict";
const ChartRequests = (() => {
  const blocks = /\border[\s-]*blocks?\b/i;
  const action = /\b(?:show|draw|plot|mark|add|apply|put|overlay|code|write|create|make|build|give|open|switch|navigate|go to|take me to|want|need)\b/i;
  const discussion = /^\s*(?:(?:can|could|would) you\s+)?(?:please\s+)?(?:what\b|why\b|explain\b|describe\b|tell me about\b|how\b|can (?:i|it|the terminal)\b)/i;
  const negative = /\b(?:don't|don’t|do not|never|remove|delete|hide|disable|avoid|instead of|except)\b|\bwithout\s+(?:opening|moving|switching|applying|plotting|(?:any |the )?order[\s-]*blocks?)\b/i;
  const vocabulary = new Set(("a an the some my this that your our me us please can could would you i want need " +
    "go to open switch navigate take on onto at for of with as using in and then from show draw plot mark add apply put " +
    "overlay code write create make build give see watch live default standard basic regular usual " +
    "chart charts screen indicator indicators study script pinescript pine v6 blocks order block orderblocks orderblock " +
    "cme level 3 l3 data futures contract book").split(" "));

  function normalize(text) {
    return String(text || "").replace(/\bdataand\b/gi, "data and").replace(/\bode me\b/gi, "code me");
  }
  function orderBlocks(text) {
    const words = normalize(text);
    return blocks.test(words) && !discussion.test(words) && !negative.test(words) &&
      (action.test(words) || /^\s*(?:pine(?:script)?\s+)?order[\s-]*blocks?(?: indicator)?[.!]?\s*$/i.test(words));
  }
  function parse(text, task) {
    if (task && !["auto", "chart"].includes(task)) return null;
    const words = normalize(text), studies = orderBlocks(words);
    if (discussion.test(words) || negative.test(words)) return null;
    const qualified = /\bCME\s*:\s*([A-Z0-9](?:[A-Z0-9_-]|\.(?=[A-Z0-9]))*)/i.exec(words);
    const move = /\b(?:go to|switch to|open|navigate to|take me to|show me)\s+(?:a |an |the |my )?(?:[\w:-]+\s+){0,3}CME\b/i.test(words);
    const venue = /\bCME\b/i.test(words) && (move || (studies && /\b(?:on|onto|for)\s+(?:a |the |my )?CME\b/i.test(words)) || (studies && qualified)) ? "cme" : "";
    if (!studies && !venue) return null;
    const level = /\b(?:level[\s-]*3|l3)\b/i.test(words) ? 3 : 0;
    // A root is resolved against the venue's current leader for that product.
    const ticker = venue && (qualified?.[1] || /\b([A-Z\d]{1,4}[FGHJKMNQUVXZ]\d{1,2})\b/i.exec(words)?.[1] ||
      /\b(?:ES|MES|NQ|MNQ|YM|MYM|RTY|M2K|CL|MCL|NG|GC|MGC|SI|HG|ZB|ZN|ZF|ZT|ZC|ZW|ZS|6[A-Z])\b/i.exec(words)?.[0]);
    const symbol = (ticker || "").toUpperCase();
    const tokenText = words.toLowerCase().replace(/\blevel-?3\b/g, "level 3").replace(/\bpine\s+script\b/g, "pinescript");
    const simple = (tokenText.match(/[a-z0-9_]+/g) || []).every(word => vocabulary.has(word) || (symbol && word === symbol.toLowerCase()));
    // Block definitions based on market depth need a model turn and data-source context.
    const bookRule = /\b(?:using|based on|derived from|from)\s+(?:the\s+)?(?:live\s+)?(?:book|level[\s-]*3|l3)\b/i.test(words) ||
      /\border[\s-]*blocks?\s+(?:with|at)\s+(?:level[\s-]*3|l3)\b/i.test(words);
    const justNavigation = !/\b(?:indicator|study|script|code|make|build|create|plot|draw|mark|overlay|write)\b/i.test(words);
    return {orderBlocks:studies, standard:studies && simple && !bookRule && (!level || !!venue),
      navigationOnly:!studies && !!venue && simple && justNavigation, venue, symbol, level};
  }
  return {parse, orderBlocks};
})();
if (typeof module !== "undefined" && module.exports) module.exports = ChartRequests;
