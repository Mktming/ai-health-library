const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const script = readFileSync(path.join(__dirname, "../site/ranking.js"), "utf8");
const ranking = vm.runInNewContext(script + "\nLibraryRanking");
const papers = [
  {id:"fundus", title:"Retinal fundus photographs for diabetic retinopathy screening", date:"2022", source:"精选", citationCount:210},
  {id:"warning", title:"Designing safety warnings for conversational assistants", date:"2026-11", source:"精选", note:"yes", citationCount:0},
  {id:"eye", title:"Automated screening for diabetic retinopathy in retinal photographs", date:"2023", citationCount:210},
  {id:"finance", title:"Debt and credit in banking", date:"2026-12-01"},
  {id:"chat", title:"Safety warnings in conversational assistants", date:"2024", citationCount:1}
];
const dateOf = p => p.date;
function list(sort, mode, saved, hits = {}) {
  const rows = papers.map(p => ({p, score:hits[p.id] || 0}));
  sort(rows, mode, saved, dateOf);
  return rows.map(row => row.p.id);
}

test("an empty shelf alternates editorial picks and recently published articles", () => {
  assert.deepEqual(list(ranking.create(papers), "recommended", new Set()),
    ["warning","finance","chat","fundus","eye"]);
});

test("two shelves produce different recommendations, a cleared shelf restores the default", () => {
  const sort = ranking.create(papers);
  assert.equal(list(sort, "recommended", new Set(["warning"]))[0], "chat");
  assert.equal(list(sort, "recommended", new Set(["fundus"]))[0], "eye");
  assert.equal(list(sort, "recommended", new Set())[0], "warning");
});

test("a stronger search match outranks a personal recommendation", () => {
  const ids = list(ranking.create(papers), "recommended", new Set(["fundus"]), {finance:10, eye:2});
  assert.deepEqual(ids.slice(0,2), ["finance","eye"]);
});

test("related unsaved papers can outrank a pair of mutually similar saved papers", () => {
  const catalog = [
    {id:"a", title:"Retinal screening for diabetic retinopathy", date:"2023"},
    {id:"b", title:"Retinal screening for diabetic retinopathy", date:"2024"},
    {id:"new", title:"Retinal screening for diabetic macular edema", date:"2025"},
  ];
  const rank = ranking.create(catalog);
  const saved = new Set(["a","b"]);
  const rows = catalog.map(p => ({p, score:0}));
  rank(rows, "recommended", saved, dateOf);
  assert.equal(rows[0].p.id, "new");
  rows.find(row => row.p.id === "a").score = 14;
  rank(rows, "recommended", saved, dateOf);
  assert.equal(rows[0].p.id, "a");
});

test("citation counts sort descending, ties use publication date, zero precedes unknown", () => {
  assert.deepEqual(list(ranking.create(papers), "cited", new Set(["fundus"])),
    ["eye","fundus","chat","warning","finance"]);
});

test("latest sorts by publication date regardless of search score or shelf", () => {
  assert.deepEqual(list(ranking.create(papers), "new", new Set(["fundus"]), {chat:10}),
    ["finance","warning","chat","eye","fundus"]);
});

test("a shared subject term in abstract keywords contributes even when the titles differ", () => {
  const records = [
    {id:"one",date:"2024",title:"Measuring outcomes",abstractKeywordsZh:["风险沟通"]},
    {id:"two",date:"2024",title:"Evaluating care",abstractKeywordsZh:["风险沟通"]},
    {id:"three",date:"2026",title:"Tracing responsibility",abstractKeywordsZh:["平台治理"]},
  ];
  const rows = records.map(p => ({p,score:0}));
  ranking.create(records)(rows,"recommended",new Set(["one"]),dateOf);
  assert.equal(rows[0].p.id,"two");
});
