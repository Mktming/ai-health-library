const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const read = file => readFileSync(path.join(__dirname, "..", file), "utf8");
const librarySearch = vm.runInNewContext(read("site/search.js") + "\nLibrarySearch");
const search = librarySearch.create(
  JSON.parse(read("config/search-terms.json")),
  JSON.parse(read("config/journal-search-aliases.json"))
);
const matches = (query, paper) => search.score(paper, search.parse(query)) >= 0;

test("Chinese words outside the synonym list can match the translated title or full abstract", () => {
  const paper = {title:"A field study", titleZh:"错峰挂号的田野研究", abstractZh:"受访者在等候区经历了反复折返。"};
  for (const query of ["错峰挂号", "反复折返", "错峰挂号 反复折返"]) assert.ok(matches(query,paper));
  assert.ok(!matches("错峰挂号 橙色长颈鹿",paper));
  assert.ok(matches("field study",paper));
  const hits = [];
  search.score(paper,search.parse("反复折返"),hits);
  assert.ok(hits.some(evidence => evidence.includes("中文摘要")));
});

test("abstract-derived keywords are identified separately from translated abstract prose", () => {
  const paper = {title:"A case study",abstractKeywordsZh:["门诊预约"]};
  const hits = [];
  assert.ok(search.score(paper,search.parse("门诊预约"),hits) >= 0);
  assert.ok(hits.every(hit => hit.includes("摘要关键词")));
});

test("unquoted Chinese journal aliases can also be searched inside the translated paper", () => {
  const paper = {journal:"Other Journal",titleZh:"管理科学视角下的创新"};
  assert.ok(matches("管理科学",paper));
  assert.ok(!matches("《管理科学》",paper));
});

test("connected Chinese concepts must both match and can match different metadata fields", () => {
  const paper = {title:"How patients receive a diagnosis", summary:"Researchers compared levels of trust."};
  const hits = [];
  assert.ok(search.score(paper, search.parse("患者的信任"), hits) >= 0);
  assert.ok(hits.some(hit => hit.includes("patients")));
  assert.ok(hits.some(hit => hit.includes("trust")));
  assert.ok(!matches("患者的信任", {title:"Patient-centered workflows"}));
  assert.ok(!matches("患者的信任", {title:"Consumer trust in marketing"}));
});

test("mixed Chinese and English accept full-width punctuation but short acronyms need word boundaries", () => {
  const query = "患者（ＡＩ）信任";
  assert.ok(matches(query, {title:"Patients’ trust in artificial intelligence"}));
  assert.ok(matches(query, {title:"Trust in AI-assisted care", summary:"Patients evaluated the system."}));
  assert.ok(!matches(query, {title:"Patient trust after failed treatment"}));
});

test("a DOI and its resolver URL match only that complete identifier", () => {
  const doi = "10.1016/j.ijhcs.2026.103824";
  const same = {doi, title:"When AI disagrees"};
  for (const query of [doi, "https://doi.org/" + doi, "DOI: " + doi.toUpperCase()]) {
    assert.ok(matches(query, same));
    assert.ok(!matches(query, {doi:doi + "1", title:doi}));
  }
});

test("unknown names stay literal even inside a recognized Chinese query", () => {
  const query = "蚂蚁阿福的信任";
  assert.ok(matches(query, {title:"Trust in health chatbots", summary:"组会讨论蚂蚁阿福。"}));
  assert.ok(!matches(query, {title:"Trust in health chatbots"}));
});

test("journal aliases and acronyms select the journal, not a mention in another title", () => {
  const journal = "Journal of Medical Internet Research";
  for (const query of ["《医学互联网研究杂志》", "JMIR"]) {
    assert.ok(matches(query, {journal, title:"Engagement with digital care"}));
    assert.ok(!matches(query, {journal:"Nature Medicine", title:"A bibliometric study of " + journal}));
  }
  assert.ok(matches("管理信息系统季刊", {journal:"MIS Quarterly"}));
});

test("the NLP term is not split into the Chinese journal name for Nature", () => {
  assert.ok(matches("自然语言处理", {journal:"Science", title:"Natural language processing in health care"}));
  assert.ok(!matches("自然语言处理", {journal:"Nature", title:"A survey of treatment outcomes"}));
  assert.ok(matches("《自然》", {journal:"Nature"}));
});

test("digital humans and digital twins retrieve distinct concepts", () => {
  const human = {title:"The role of virtual humans in coaching"};
  const twin = {title:"Adoption of digital twins for remote monitoring"};
  assert.ok(matches("数字人", human));
  assert.ok(!matches("数字人", twin));
  assert.ok(matches("数字孪生", twin));
  assert.ok(!matches("数字孪生", human));
});
