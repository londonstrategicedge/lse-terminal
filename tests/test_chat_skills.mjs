// Skills in the chat (the page's side of engine/skills.py): what the "/" menu lists, how a skill's turn is sent, and
// what the chat says when an agent saves one. The chat's code lives inside app.js, so these read the source, as the
// other chat tests do, for the lines the behaviour rests on.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const app = readFileSync(new URL("../lse_terminal/ui/static/app.js", import.meta.url), "utf8");
const guide = readFileSync(new URL("../lse_terminal/ui/static/guide.md", import.meta.url), "utf8");

test("the slash menu lists the saved skills for every kind of assistant, and the way to save one", () => {
  assert.match(app, /ai\.skills\.map\(\(k\) => \(\{ id: "skill:" \+ k\.name, label: "\/" \+ k\.name, desc: k\.description \}\)\)/);
  assert.match(app, /\{ id: "skill-new", label: "Save this chat as a skill…"/);
  // the hosted models' menu and the agents' own (the saved tools between the skills and the modes)
  // for every kind of assistant the skills and tools come first, the chat's own commands after
  assert.match(app, /return skillRows\(\)\.concat\(toolRows\(\), \[/);
  assert.match(app, /const rows = \[\.\.\.skillRows\(\), \.\.\.toolRows\(\),/);
  assert.match(app, /return rows\.concat\(modeRows\(\)\);/);
  assert.match(app, /fetch\("\/api\/ai\/skills"\)/);
});

test("a skill runs as one turn with its steps in front, whatever words follow its name", () => {
  // typed as /name: before the panel's own commands, and never mistaken for a mode
  assert.match(app, /const skill = modeCmd \? null : skillByName\(cmd\.slice\(1\)\);\n    if \(skill\) \{ skillRun\(skill, arg\); return; \}/);
  // one turn (a one-shot stance), the agent's whole: not intercepted as an import
  assert.match(app, /void sendChat\(arg \|\| `Run my skill \/\$\{skill\.name\}\.`, skillStance\(skill\), true\);/);
  // a name typed whole and chosen from the menu runs; a name picked from the menu waits for what to run it on
  assert.match(app, /if \(\$\("air-input"\)\.value\.trim\(\) === "\/" \+ name\) \{ menuInsertText\(""\); runSlash\("\/" \+ name\); \}\n      else menuInsertText\("\/" \+ name \+ " "\);/);
  // a skill saved a moment ago is found before "unknown command" is said
  assert.match(app, /const late = skillByName\(cmd\.slice\(1\)\);/);
});

test("a hosted or personal model gets the steps in the message, not in the context the service cuts", () => {
  assert.match(app, /if \(stance\?\.skill && typeof own\.at\(-1\)\?\.content === "string"\) own\[own\.length - 1\] = \{\.\.\.own\.at\(-1\), content: stance\.brief \+ "\\n\\n" \+ own\.at\(-1\)\.content\};/);
  assert.match(app, /const whole = \[\.\.\.previous, \.\.\.own\], recent = chatRecentMessages\(whole\);/);
  assert.match(app, /\(stance && !stance\.skill \? "\\nRequested analysis style: " \+ stance\.brief : ""\)/);
  // the chat keeps the person's own words: the stored turn is not the one that was lengthened
  assert.match(app, /const own = chatFiles\.messages\(user\)\.slice\(\);/);
});

test("the chat says when a skill is saved or removed, and reads its list again", () => {
  assert.match(app, /\} else if \(ev\.type === "skills_changed"\) \{/);
  assert.match(app, /`Skill \/\$\{ev\.name\} \$\{ev\.replaced \? "updated" : "saved"\}\. Type \/\$\{ev\.name\} to run it\./);
  assert.match(app, /if \(String\(ev\.path \|\| ""\)\.startsWith\("skills\/"\)\) aiSkillsChanged\(\{ quiet: true \}\);/);
  assert.match(app, /m\.mode\.startsWith\("skill:"\)/);          // a turn sent with a skill carries its name
});

test("the cards of the data and skill tools are named in words", () => {
  assert.match(app, /const AIR_TOOL_TITLES = \{ lse_data: "LSE Data", save_skill: "Save skill", read_skill: "Skill", list_skills: "Skills", my_tools: "My tools", terminal: "Terminal" \};/);
  assert.match(app, /AIR_TOOL_TITLES\[String\(m\.name\)\.replace\(\/\^\.\*__\/, ""\)\]/);
});

test("the walkthrough tells the person what a skill is and that the assistants read LSE Data", () => {
  assert.match(guide, /### Skills\n/);
  assert.match(guide, /skills\/<name>\/SKILL\.md/);
  assert.match(guide, /### LSE Data in the chat\n/);
});

test("a skill's task and depth go to a model on LSE credits, and to nobody else", () => {
  assert.match(app, /task: skill\.task \|\| "", dial: skill\.depth \|\| "",/);
  assert.match(app, /managed \? \(stance\?\.skill && stance\.task \|\| s\.ideTask \|\| "auto"\) : undefined,/);
  assert.match(app, /dial:managed && !user\.chartIntent && stance\?\.skill && stance\.dial \|\| undefined,/);
});
