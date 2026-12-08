(() => {
  "use strict";
  let db = window.LIBRARY_DATA;
  const $ = id => document.getElementById(id);
  const status = $("catalog-status");
  const message = $("catalog-message");
  const retry = $("catalog-retry");
  if (!db) {
    if (!status) return;
    $("search-pane").hidden = true;
    status.hidden = false;
    message.textContent = "文献库加载失败，请检查网络后重试。";
    retry.hidden = false;
    retry.addEventListener("click", () => location.reload());
    return;
  }
  const shelfKey = "ai-health-library.prototype.saved.v1";
  const languageKey = "ai-health-library.reading-language.v1";
  let language = "en";
  try { if (localStorage.getItem(languageKey) === "zh") language = "zh"; } catch {}
  let openPaper;
  let detailOpener;
  const perPage = 8;
  const weeklyIds = new Set(db.weeklyIds);
  const annual = db.annual;
  let annualPapers = db.papers.filter(p => p.annual);
  const annualByJournal = new Map((annual?.journals || []).map(row => [row.name,row]));
  const annualMonths = db.facets?.annualMonths || [...new Set(annualPapers.map(p => (p.annualDate || p.date).slice(0,7)).filter(m=>m.length===7))].sort().reverse();
  const allJournals = db.facets?.journals || [...new Set(db.papers.map(p=>p.journal))].sort();
  const annualJournals = [...annualByJournal.keys()].sort();
  const years = db.facets?.years || [...new Set(db.papers.map(p => (p.date || "").slice(0,4)).filter(year => /^\d{4}$/.test(year)))].sort().reverse();
  const weekRange = db.weekStart + " 至 " + db.weekEnd;
  const end = db.asOf;
  const past = new Date(end + "T00:00:00Z");
  past.setUTCFullYear(past.getUTCFullYear() - 1);
  past.setUTCDate(past.getUTCDate() + 1);
  const start = past.toISOString().slice(0, 10);
  const blank = {q:"", period:"", month:"", journal:"", topic:"", access:"", sort:"recommended", page:1, group:""};
  let state = {...blank, view:"search"};
  const clean = LibrarySearch.clean;
  const search = LibrarySearch.create(db.searchTerms, db.journalAliases);
  const journalKeys = new Map();
  function journalKey(name) {
    if (!journalKeys.has(name)) journalKeys.set(name,LibrarySearch.journalKey(name));
    return journalKeys.get(name);
  }
  const annualView = () => state.view === "annual" || state.view === "missing";
  const pubDate = p => annualView() && p.annualDate ? p.annualDate : p.date;
  const pubJournal = p => annualView() && p.annualJournal ? p.annualJournal : p.journal;
  const journalLookup = new Map();
  for (const group of db.groups) {
    for (const journal of group.journals) {
      const key = journalKey(journal);
      if (!journalLookup.has(key)) journalLookup.set(key, {name:journal, groups:[], count:0});
      journalLookup.get(key).groups.push(group.id);
    }
  }
  let journalCountsReady = false;
  let byID = new Map(db.papers.map(p => [p.id,p]));
  function readShelf() {
    try {
      const ids = JSON.parse(localStorage.getItem(shelfKey) || "[]");
      return new Set(Array.isArray(ids) ? ids.filter(id => typeof id === "string" && (db.fullDataUrl || byID.has(id))) : []);
    } catch { return new Set(); }
  }
  let saved = readShelf();
  let sortRows = LibraryRanking.create(db.papers, db.coldOrderIds);
  let loadingFull = false;
  let waitingForFull = false;
  const groupNames = new Map(db.groups.map(g => [g.id,g.label]));
  const hasText = p => Boolean(p.fulltext || p.pdf);
  const doiURL = p => p.url || "https://doi.org/"+p.doi.split("/").map(encodeURIComponent).join("/");
  const originalLabel = p => p.doi ? "DOI 原文页" : "期刊原文页";
  function node(tag, cls, text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text != null) el.textContent = text;
    return el;
  }
  function button(label, cls, cb) {
    const el = node("button",cls,label);
    el.type = "button";
    el.addEventListener("click",cb);
    return el;
  }
  function link(label, url, cls) {
    const a = node("a",cls,label);
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  }
  function stateFromURL() {
    const p = new URLSearchParams(location.hash.slice(1));
    state = {...blank, view:["search","weekly","observations","journals","saved","annual","missing"].includes(p.get("view")) ? p.get("view") : "search"};
    for (const key of ["q","period","month","journal","topic","access","sort","group"]) {
      if (p.has(key)) state[key] = p.get(key);
    }
    if (!["recommended","new","cited"].includes(state.sort)) state.sort = blank.sort;
    if (!["","year","older",...years].includes(state.period)) state.period = "";
    if (!["","text","pdf","szu","doi"].includes(state.access)) state.access = "";
    if (!groupNames.has(state.group)) state.group = "";
    if (!annualView() || !annualMonths.includes(state.month)) state.month = "";
    state.page = Math.max(1, Number.parseInt(p.get("page"),10) || 1);
  }
  function go(changes, reset=false) {
    state = {...(reset ? {...blank,view:"search"} : state), page:1, ...changes};
    const p = new URLSearchParams();
    if (state.view !== "search") p.set("view",state.view);
    for (const [k,v] of Object.entries(blank)) if (state[k] !== v && state[k] !== "") p.set(k,state[k]);
    const hash = p.toString();
    if (location.hash.slice(1) !== hash) {
      const url = new URL(location.href);
      url.hash = hash;
      history.pushState(null,"",url.href);
    }
    render();
  }
  function dateBucket(date) {
    if (!date) return "";
    let from = date, to = date;
    if (date.length === 4) {from += "-01-01"; to += "-12-31";}
    if (date.length === 7) {from += "-01"; to = new Date(Date.UTC(+date.slice(0,4), +date.slice(5), 0)).toISOString().slice(0,10);}
    if (from >= start && to <= end) return "year";
    if (to < start) return "older";
    return "";
  }
  let resultKey = "";
  let cachedRows = [];
  let queryTerms = [];
  let savesRevision = 0;
  function resultPapers() {
    const key = JSON.stringify([state.view,state.q,state.period,state.month,state.journal,state.topic,state.access,state.sort,savesRevision]);
    if (resultKey === key) return cachedRows;
    queryTerms = search.parse(state.q);
    const rows = [];
    const journal = journalKey(state.journal);
    const scope = annualView() ? annualPapers : db.papers;
    for (const p of scope) {
      if (state.view === "missing" && hasText(p)) continue;
      if (state.view === "weekly" && !weeklyIds.has(p.id)) continue;
      if (state.view === "saved" && !saved.has(p.id)) continue;
      if (journal && journalKey(pubJournal(p)) !== journal) continue;
      if (state.topic && state.topic !== p.topic) continue;
      if (years.includes(state.period)) {
        if (pubDate(p).slice(0,4) !== state.period) continue;
      } else if (state.period && dateBucket(pubDate(p)) !== state.period) continue;
      if (state.month && !pubDate(p).startsWith(state.month)) continue;
      if (state.access === "text" && !hasText(p) || state.access === "pdf" && !p.pdf || state.access === "doi" && hasText(p)) continue;
      if (state.access === "szu" && !p.institutionUrl) continue;
      const score = queryTerms.length ? search.score(p,queryTerms) : 0;
      if (score >= 0) rows.push({p,score});
    }
    sortRows(rows, state.sort, saved, pubDate);
    resultKey = key;
    cachedRows = rows.map(x => x.p);
    return cachedRows;
  }
  const filterTrigger = $("filter-trigger");
  const filterPopup = $("filters");
  const categoryMenu = $("filter-categories");
  const optionMenu = $("filter-options");

  function closeOptions() {
    const category = categoryMenu.querySelector('[aria-expanded="true"]');
    category?.setAttribute("aria-expanded","false");
    optionMenu.hidden = true;
    return category;
  }
  function closeFilters() {
    closeOptions();
    filterPopup.hidden = true;
    filterTrigger.setAttribute("aria-expanded","false");
  }
  function categoryButton(key, title, options) {
    const category = button(title,"filter-category",() => openOptions(true));
    category.tabIndex = -1;
    category.setAttribute("role","menuitem");
    category.setAttribute("aria-haspopup","menu");
    category.setAttribute("aria-controls","filter-options");
    category.setAttribute("aria-expanded","false");
    category.dataset.active = String(Boolean(state[key]));
    category.addEventListener("pointerenter",event => {
      if (event.pointerType === "mouse" && window.matchMedia("(min-width: 681px) and (hover: hover)").matches) {
        category.focus({preventScroll:true});
        openOptions(false);
      }
    });
    function openOptions(focusOption) {
      if (category.getAttribute("aria-expanded") === "false") {
        closeOptions();
        category.setAttribute("aria-expanded","true");
        const back = button("返回筛选","filter-back",() => {closeOptions(); category.focus();});
        back.setAttribute("role","menuitem");
        back.tabIndex = -1;
        const choices = options.map(([value,label]) => {
          const choice = button(label,"filter-option",() => {
            go({[key]:value});
            filterTrigger.focus({preventScroll:true});
          });
          choice.tabIndex = -1;
          choice.setAttribute("role","menuitemradio");
          choice.setAttribute("aria-checked",String(value === state[key]));
          return choice;
        });
        optionMenu.setAttribute("aria-label",title);
        optionMenu.replaceChildren(back,...choices);
        filterPopup.style.setProperty("--flyout-top", category.offsetTop + "px");
        optionMenu.hidden = false;
        optionMenu.scrollTop = 0;
        const checked = optionMenu.querySelector('[aria-checked="true"]');
        if (checked) optionMenu.scrollTop = Math.max(0,checked.offsetTop - optionMenu.clientHeight / 2);
      }
      if (focusOption) (optionMenu.querySelector('[aria-checked="true"]') || optionMenu.querySelector(".filter-option")).focus();
    }
    return category;
  }
  function filters() {
    const journals = [...(annualView() ? annualJournals : allJournals)];
    if (state.journal && !journals.includes(state.journal)) journals.push(state.journal);
    const topics = [...new Set(db.topics.filter(Boolean))];
    const dateSelect = annualView()
      ? categoryButton("month","发表月份",[["","全部月份"],...annualMonths.map(m=>[m,m])])
      : categoryButton("period","发表时间",[["","不限时间"],["year","近一年"],["older","一年以前"],...years.map(year=>[year,year+" 年"])]);
    const controls = [
      dateSelect,
      categoryButton("journal","期刊",[["","全部期刊"],...journals.map(t=>[t,t])]),
    ];
    if (!annualView()) controls.push(categoryButton("topic","研究专题",[["","全部专题"],...topics.map(t=>[t,t])]));
    if (state.view !== "missing") controls.push(categoryButton("access","全文入口",[["","不限类型"],["text","有公开全文"],["pdf","站内 PDF"],["szu","深大订阅全文"],["doi","待查公开全文"]]));
    categoryMenu.replaceChildren(...controls);
    const chips = $("active-filters");
    chips.replaceChildren();
    const descriptions = {q:state.q,period:state.period==="year"?"近一年":state.period==="older"?"一年以前":state.period+" 年",month:state.month,journal:state.journal,topic:state.topic,access:{text:"有公开全文",pdf:"站内 PDF",szu:"深大订阅全文",doi:"待查公开全文"}[state.access]};
    for (const [key,label] of Object.entries(descriptions)) {
      if (!state[key]) continue;
      const el = button(label+" ×","filter-chip",()=>go({[key]:""}));
      el.setAttribute("aria-label","移除筛选："+label);
      chips.append(el);
    }
    if (chips.children.length > 1) chips.append(button("清除筛选","reset-link",()=>go({...blank})));
    if (state.period === "year") chips.append(node("span","range-note",start.replaceAll("-",".")+" – "+end.replaceAll("-",".")));
  }
  function authorsLine(p, limit=4) {
    const people = p.authors || [];
    const display = people.slice(0,limit).join(", ") + (people.length > limit ? " 等" : "");
    return [display,pubJournal(p),pubDate(p)].filter(Boolean).join(" · ");
  }
  function readLink(p) {
    if (p.pdf) return link("站内 PDF",p.pdf,"fulltext");
    if (p.fulltext) return link("公开全文",p.fulltext,"fulltext");
    if (p.institutionUrl) return link("出版社全文",p.institutionUrl,"fulltext");
    return link(originalLabel(p),doiURL(p),"fulltext doi-link");
  }
  function saveButton(p) {
    const control = button("", "save-paper", toggle);
    control.dataset.paper = p.id;
    control.setAttribute("aria-label", "收藏《" + paperTitle(p) + "》");
    control.append($("save-heart").content.cloneNode(true));
    function reflect() {
      control.setAttribute("aria-pressed", String(saved.has(p.id)));
      control.title = saved.has(p.id) ? "从我的清单移除" : "加入我的清单";
    }
    function toggle() {
      saved = new Set(saved);
      const adding = !saved.has(p.id);
      if (adding) saved.add(p.id); else saved.delete(p.id);
      savesRevision++;
      try { localStorage.setItem(shelfKey, JSON.stringify([...saved])); } catch {}
      $("saved-count").textContent = String(saved.size);
      if (state.view === "saved" && !adding) {
        const list = $("results-list");
        const index = [...list.querySelectorAll(".save-paper")].indexOf(control);
        renderSearch();
        const remaining = list.querySelectorAll(".save-paper");
        const next = remaining[Math.min(index,remaining.length-1)] || document.querySelector(".shelf-nav");
        next.focus({preventScroll:true});
        return;
      }
      reflect();
      control.classList.toggle("just-saved", adding);
    }
    reflect();
    return control;
  }
  function reviewStatus(p) {
    const status = [];
    if (p.kind && p.kind !== "期刊条目") status.push(p.kind);
    if (p.scope === "related_filtered" && p.source !== "精选") status.push("关键词筛选候选");
    return status.join(" · ");
  }
  function citationLabel(p) {
    return p.citationCount == null ? "暂无被引数据" : "被引 " + p.citationCount.toLocaleString("zh-CN") + " 次";
  }
  const paperTitle = p => language === "zh" && p.titleZh ? p.titleZh : p.title;
  const paperAbstract = p => language === "zh" ? p.abstractZh : p.abstractEn;
  function paperButton(p) {
    const title = button(paperTitle(p),"paper-title",event=>showDetail(p,event.currentTarget));
    title.lang = language === "zh" && p.titleZh ? "zh-CN" : "en";
    title.dataset.paper = p.id;
    return title;
  }
  function abstractSnippet(value) {
    const text = value.replace(/\s+/g," ");
    const width = language === "zh" ? 118 : 260;
    if (text.length <= width) return text;
    // Put an actual abstract match in view even when the abstract is several paragraphs long.
    const terms = queryTerms.flatMap(term => term.forms || []);
    const lower = text.toLowerCase();
    const positions = terms.map(term => lower.indexOf(term)).filter(pos => pos >= 0);
    const start = positions.length ? Math.max(0, Math.min(text.length-width,Math.min(...positions)-24)) : 0;
    return (start ? "…" : "")+text.slice(start,start+width)+(start+width < text.length ? "…" : "");
  }
  function row(p) {
    const article = node("article","paper");
    const main = node("div","paper-main");
    const head = node("h3","paper-heading");
    head.append(paperButton(p));
    main.append(head);
    main.append(node("p","paper-meta",authorsLine(p)),node("p","paper-meta",citationLabel(p)));
    if (/\p{Script=Han}/u.test(state.q)) {
      const hits = [];
      search.score(p,queryTerms,hits);
      if (hits.length) main.append(node("p","match-evidence","匹配词　"+[...new Set(hits)].join(" · ")));
    }
    const status = reviewStatus(p);
    if (status) main.append(node("p","paper-status",status));
    if (paperAbstract(p)) {
      const snippet = node("p","paper-summary",abstractSnippet(paperAbstract(p)));
      snippet.lang = language === "zh" ? "zh-CN" : "en";
      main.append(snippet);
    }
    const acts = node("div","paper-actions");
    if (p.abstractEn || p.abstractZh || p.abstractLocation || p.abstractUrl) {
      acts.append(button("查看摘要","abstract-action",event=>showDetail(p,event.currentTarget)));
    }
    if (p.topic) acts.append(button(p.topic,"paper-topic",()=>go({topic:p.topic})));
    acts.append(saveButton(p));
    main.append(acts);
    const side = node("div","paper-side");
    side.append(readLink(p));
    article.append(main,side);
    return article;
  }
  function appendEmphasis(paragraph, text, phrases) {
    const spans = phrases.map(phrase=>({phrase,start:text.indexOf(phrase)}))
      .filter(span=>span.phrase && span.start >= 0)
      .sort((a,b)=>a.start-b.start || b.phrase.length-a.phrase.length);
    let cursor = 0;
    for (const {phrase,start} of spans) {
      if (start < cursor) continue;
      paragraph.append(text.slice(cursor,start),node("strong","",phrase));
      cursor=start+phrase.length;
    }
    paragraph.append(text.slice(cursor));
  }
  function guidedAbstract(text, guide) {
    const el = node("div","abstract-text guided-abstract");
    const blocks = language === "zh"
      ? text.split(/(?<=\n\n)/u)
      : text.split(/(?<=\.\s)(?=(?:Objective|Methods|Results|Conclusions)\s+[A-Z])/u);
    for (const block of blocks) {
      const paragraph = node("p","guide-paragraph");
      appendEmphasis(paragraph,block,guide.emphasis || []);
      el.append(paragraph);
    }
    return el;
  }
  function renderDetail(p) {
    const body = $("detail-body");
    const title = node("h2","detail-title",paperTitle(p));
    title.lang = language === "zh" && p.titleZh ? "zh-CN" : "en";
    title.id="detail-title";
    body.replaceChildren(title);
    body.append(node("p","detail-meta",authorsLine(p,Infinity)));
    if (paperAbstract(p)) {
      const guide = p.abstractGuide?.[language];
      const text = guide ? guidedAbstract(paperAbstract(p),guide) : node("p","abstract-text",paperAbstract(p));
      text.lang = language === "zh" ? "zh-CN" : "en";
      body.append(node("h3","",language === "zh" ? "中文摘要 · 译文" : "Abstract"),text);
      if (guide?.take) {
        const note = node("section","abstract-take");
        note.lang = text.lang;
        note.append(node("h3","",language === "zh" ? "一句话点评" : "In plain language"),node("p","",guide.take));
        body.append(note);
      }
    } else if (language === "zh" && p.abstractEn) {
      const reader = node("section","abstract-reader");
      body.append(reader);
      LibraryAbstractReader.mount(reader,{url:p.abstractUrl || p.url},{language,sourceText:p.abstractEn});
    } else if (p.abstractLocation) {
      const reader = node("section","abstract-reader");
      body.append(reader);
      LibraryAbstractReader.mount(reader,p.abstractLocation,{language});
    } else if (p.abstractUrl) {
      const source = node("p","abstract-source",language === "zh" ? "中文摘要待翻译。" : "请从来源页查看摘要。");
      source.append(link("查看原摘要 · "+p.abstractSource,p.abstractUrl));
      body.append(source);
    } else {
      body.append(node("p","abstract-source","暂未收录原摘要。"));
    }
    if (p.abstractEn && p.abstractUrl) {
      const source = node("p","abstract-source");
      source.append(link("原摘要 · "+p.abstractSource,p.abstractUrl));
      if (p.abstractLicenseUrl) source.append(" · ",link(p.abstractLicense || "摘要许可",p.abstractLicenseUrl));
      else if (p.abstractLicense) source.append(" · "+p.abstractLicense);
      if (p.abstractAttribution) source.append(" · "+p.abstractAttribution);
      body.append(source);
    }
    if (language === "zh" && p.abstractKeywordsZh?.length) body.append(node("p","abstract-keywords","检索词（自动提取）　"+p.abstractKeywordsZh.join("、")));
    if (p.label || p.summary) body.append(node("h3","",p.label || "选读理由"));
    if (p.summary) body.append(node("p","",p.summary));
    const dl = node("dl","detail-facts");
    const citationDate = p.citationCheckedAt ? " · 更新于 " + p.citationCheckedAt : "";
    dl.append(node("dt","","被引次数"),node("dd","","Crossref · " + citationLabel(p) + citationDate));
    if (language === "zh" && (p.titleZh || p.abstractZh)) dl.append(node("dt","","中文译文"),node("dd","","机器辅助翻译"));
    const dateLabels = {"published-online":"Crossref 在线发表日期", "published-print":"Crossref 纸本刊期", "published":"Crossref 发表日期", "issued":"Crossref 登记刊期", "AIS eLibrary:online_date":"AIS 官网在线发表日期", "AIS eLibrary:issue-month":"AIS 官网卷期月份"};
    if (p.annualDateSource) dl.append(node("dt","","年度目录日期"),node("dd","",(p.annualDate || p.date)+" · "+(dateLabels[p.annualDateSource] || p.annualDateSource)));
    const source = p.annual && p.source !== "导师期刊年度目录" ? p.source+"、导师期刊年度目录" : p.source;
    for (const [label,value] of [["收录来源",source],["研究专题",p.topic],["收录说明",reviewStatus(p)],["公开全文来源",p.fulltextSource],["公开全文版本",p.fulltextVersion],["深大访问核查",p.wosStatus],["DOI",p.doi || "暂无已核实 DOI"]]) {
      if (!value) continue;
      dl.append(node("dt","",label),node("dd","",value));
    }
    if (p.pdf && p.pdfAttribution) dl.append(node("dt","","PDF 署名"),node("dd","",p.pdfAttribution));
    if (p.pdf && p.pdfLicenseUrl) {
      const license = node("dd","");
      license.append(link(p.pdfLicense || "查看许可",p.pdfLicenseUrl));
      dl.append(node("dt","","PDF 许可"),license);
    }
    const actions = node("div","paper-actions");
    actions.append(readLink(p));
    if (p.pdf && p.fulltext && p.pdf !== p.fulltext) actions.append(link("公开全文",p.fulltext));
    if (hasText(p) || p.institutionUrl) actions.append(link(originalLabel(p),doiURL(p)));
    if (hasText(p) && p.institutionUrl) actions.append(link("出版社全文",p.institutionUrl));
    if (p.note) actions.append(link("精读笔记",p.note));
    if (p.holdingsLookup) actions.append(link("在深大荔园学术查这篇", p.holdingsLookup));
    if (!hasText(p) && p.workingPaperLeads?.length) {
      for (const url of p.workingPaperLeads) actions.append(link("工作论文线索（待核）",url));
    }
    body.append(dl,actions);
  }
  function showDetail(p, opener) {
    openPaper = p;
    detailOpener = opener;
    renderDetail(p);
    const dlg = $("paper-dialog");
    dlg.setAttribute("aria-labelledby","detail-title");
    dlg.showModal();
    $("close-detail").focus();
  }
  function syncLanguageButtons() {
    document.querySelectorAll("[data-reading-language]").forEach(control => {
      control.setAttribute("aria-pressed",String(control.dataset.readingLanguage===language));
    });
  }
  function selectLanguage(value) {
    if (language === value) return;
    language = value;
    try { localStorage.setItem(languageKey,value); } catch {}
    syncLanguageButtons();
    if (state.view === "observations") {
      for (const title of $("observations-list").querySelectorAll(".paper-title[data-paper]")) {
        const p = byID.get(title.dataset.paper);
        title.textContent = paperTitle(p);
        title.lang = language === "zh" && p.titleZh ? "zh-CN" : "en";
      }
    }
    else if (state.view !== "journals") renderContent();
    if ($("paper-dialog").open && openPaper) renderDetail(openPaper);
  }
  function empty(container, title, desc, action, cb) {
    const box = node("div","empty");
    box.append(node("h3","",title),node("p","",desc),button(action,"reset-link",cb));
    container.append(box);
  }
  function pager(total) {
    const el = $("pager");
    el.replaceChildren();
    if (total <= 1) return;
    const prev = button("上一页","page-button",()=>pageTo(state.page-1));
    const next = button("下一页","page-button",()=>pageTo(state.page+1));
    prev.disabled = state.page===1;
    next.disabled = state.page===total;
    el.append(prev,node("span","page-index",state.page+" / "+total),next);
  }
  function pageTo(n) {
    go({page:n});
    $("results-title").scrollIntoView({block:"start"});
    $("results-title").focus({preventScroll:true});
  }
  function renderSearch() {
    filters();
    const rows = resultPapers();
    // The initial catalog contains the exact first page and the full library's count.
    const count = db.fullDataUrl && state.view === "search" ? db.paperCount : rows.length;
    const pages = Math.max(1,Math.ceil(count/perPage));
    state.page=Math.min(pages,state.page);
    const filtered = state.q || state.journal || state.period || state.topic || state.access;
    const titles = {annual:"期刊年度目录", missing:"待查公开全文", weekly:"本周新文", saved:"我的清单", search:filtered ? "检索结果" : "全部文献"};
    const accessTitles = {pdf:"站内 PDF",szu:"深大订阅全文"};
    $("results-title").textContent = (state.view === "search" && accessTitles[state.access]) || titles[state.view];
    let countLabel = count+" 条";
    if (state.view === "saved") countLabel += " · 清单保存在当前浏览器，每个浏览器各自收藏。";
    if (state.access === "szu") countLabel += " · 用深大账号认证后，在出版社页面选择 View PDF。";
    else if (state.view === "weekly") countLabel += " · " + weekRange;
    else if (annualView() && annual) {
      countLabel += " · "+annual.start+" 至 "+annual.end;
      if (state.view==="annual") countLabel += " · 其中 "+rows.filter(hasText).length+" 条有公开全文入口";
      else countLabel += " · 本站暂未确认公开全文入口";
    }
    $("results-count").textContent = countLabel;
    if (state.access === "szu") {
      $("results-count").append(" ",link("校外访问指南","https://www.lib.szu.edu.cn/er/sciencedirect"));
    }
    $("sort").value = state.sort;
    $("annual-tools").hidden = !annualView() || !annual;
    $("missing-link").hidden = state.view === "missing";
    $("annual-link").hidden = state.view !== "missing";
    $("szu-link").hidden = state.view !== "missing";
    const sibling = new URLSearchParams({view:state.view === "missing" ? "annual" : "missing"});
    for (const key of ["journal","month","q"]) if (state[key]) sibling.set(key,state[key]);
    $(state.view === "missing" ? "annual-link" : "missing-link").href = "#"+sibling.toString();
    const el = $("results-list");
    el.replaceChildren();
    for (const paper of rows.slice((state.page-1)*perPage,state.page*perPage)) {
      el.append(row(paper));
    }
    if (!rows.length) {
      if (state.view==="saved" && !saved.size) empty(el,"清单里还没有论文","点论文下方的空心爱心，就能在这里找到它。","浏览文献",()=>go({view:"search"},true));
      else if (state.view === "weekly" && !weeklyIds.size) empty(el,"本期暂无新文","可以查看往期已收录的论文。","浏览全部文献",()=>go({view:"search"},true));
      else {
        empty(el,"没有匹配的文献","可以减少一个关键词，改用英文术语，或放宽筛选条件。","清除检索条件",()=>go({view:state.view},true));
        if (queryTerms.length > 1 && /\p{Script=Han}/u.test(state.q)) {
          const alternatives = node("div","paper-actions");
          for (const label of [...new Set(queryTerms.filter(t => t.forms && !t.literal).map(t => t.label))].slice(0,4)) {
            alternatives.append(button("单搜「"+label+"」","reset-link",()=>go({q:label})));
          }
          el.append(alternatives);
        }
      }
    }
    pager(pages);
  }
  function renderJournals() {
    if (!journalCountsReady) {
      for (const paper of db.papers) {
        const entry = journalLookup.get(journalKey(paper.journal));
        if (entry) entry.count++;
      }
      journalCountsReady = true;
    }
    const groupBar = $("journal-groups");
    groupBar.replaceChildren();
    for (const [key,name] of [["","全部"],...groupNames]) {
      const btn = button(name,"group-button",()=>go({group:key}));
      btn.setAttribute("aria-pressed",String(state.group===key));
      groupBar.append(btn);
    }
    const terms = clean(state.q).split(" ").filter(Boolean);
    const exact = search.exactJournal(state.q);
    const rows = [...journalLookup.values()].filter(x=>{
      const text = clean([x.name,...search.journalNames(x.name),...x.groups.map(g=>groupNames.get(g))].join(" "));
      return (!state.group || x.groups.includes(state.group)) && (exact ? journalKey(x.name)===exact : terms.every(w=>text.includes(w)));
    }).sort((a,b)=>b.count-a.count || a.name.localeCompare(b.name,"en"));
    $("journal-count").textContent=rows.length+" 本期刊";
    const list=$("journal-list");
    list.replaceChildren();
    for (const j of rows) {
      const entry = node("div","journal-row");
      const info = node("div","journal-info");
      const stats = annualByJournal.get(j.name);
      const pick=()=>go({view:stats ? "annual" : "search",journal:j.name},true);
      info.append(button(j.name,"journal-name",pick));
      const groups = node("div","journal-tags");
      groups.textContent = [search.journalNames(j.name)[0], ...j.groups.map(id=>groupNames.get(id))].filter(Boolean).join(" · ");
      info.append(groups);
      const actions = node("div","journal-counts");
      if (stats) {
        actions.append(button("年度 "+stats.total+" 条","journal-status has-papers",pick));
        const openMissing=()=>go({view:"missing",journal:j.name},true);
        actions.append(button("待查全文 "+stats.missing+" 条","journal-status",openMissing));
      }
      actions.append(button("全库 "+j.count+" 条","journal-status",()=>go({view:"search",journal:j.name},true)));
      entry.append(info,actions);
      list.append(entry);
    }
    if (!rows.length) empty(list,"没有找到这本期刊","可以试试中英文刊名或缩写，或查看导师提供的全部分组。","显示全部期刊",()=>go({view:"journals"},true));
  }
  function weeklyFeature(digest) {
    const {feature, papers, news} = digest;
    const sources = new Map([...papers.map(entry => [entry.id,entry]), ...news.map(entry => [entry.url,entry])]);
    const numbers = new Map();
    const article = node("article","observation-story weekly-feature");
    const title = node("h2","story-headline",feature.headline);
    title.id = "weekly-headline";
    article.setAttribute("aria-labelledby",title.id);
    article.append(title);
    for (const text of feature.lead) article.append(node("p","story-lead",text));

    for (const section of feature.sections) {
      article.append(node("h3","story-subhead",section.heading));
      const sectionPaper = byID.get(section.paper);
      if (sectionPaper) article.append(node("p","story-byline",authorsLine(sectionPaper)));
      for (const paragraph of section.paragraphs) {
        const p = node("p","story-paragraph");
        if (paragraph.label) p.append(node("strong","",paragraph.label),"　");
        appendEmphasis(p,paragraph.text,paragraph.highlight ? [paragraph.highlight] : []);
        for (const key of new Set(paragraph.sources)) {
          const entry = sources.get(key);
          if (!entry) continue;
          if (!numbers.has(key)) numbers.set(key,numbers.size+1);
          const number = numbers.get(key);
          const paper = byID.get(key);
          const label = "["+number+"]";
          const citation = paper
            ? button(label,"story-citation",event => showDetail(paper,event.currentTarget))
            : link(label,entry.url,"story-citation");
          const description = (paper ? "论文" : entry.source)+" · "+entry.heading;
          citation.setAttribute("aria-label","来源 "+number+"，"+description);
          citation.title = description;
          p.append(citation);
        }
        article.append(p);
      }
    }
    const details = node("details","story-sources");
    details.append(node("summary","","本期来源 · "+papers.length+" 篇论文，"+news.length+" 条新闻"));
    const list = node("ol","story-source-list");
    for (const key of numbers.keys()) {
      const entry = sources.get(key);
      const paper = byID.get(key);
      const item = node("li","");
      if (paper) {
        const meta = node("p","paper-meta",paper.journal+" · "+paper.date+" · ");
        meta.append(link("论文原文",doiURL(paper)));
        if (entry.abstractLicense === "CC BY 4.0") {
          meta.append(" · 摘要中译自原文 · ", link(entry.abstractLicense,"https://creativecommons.org/licenses/by/4.0/"));
        }
        item.append(paperButton(paper),meta);
      } else {
        item.append(link(entry.heading,entry.url),node("p","paper-meta",[entry.region,entry.source,entry.date].join(" · ")));
      }
      list.append(item);
    }
    details.append(list);
    article.append(details);
    return article;
  }
  function renderObservations() {
    const issue = db.weeklyObservation;
    const period = $("observations-period");
    const list = $("observations-list");
    list.replaceChildren();
    if (issue?.reviewed && issue.digest?.feature) {
      period.textContent = issue.weekStart + " 至 " + issue.weekEnd;
      list.append(weeklyFeature(issue.digest));
    } else {
      period.textContent = "";
      empty(list,"首期观察正在准备中","可先浏览本周新收录的论文。","查看本周新文",()=>go({view:"weekly"},true));
    }
  }
  function needsFullCatalog() {
    if (!db.fullDataUrl || state.view === "observations") return false;
    if (state.view === "weekly") return state.sort === "recommended" && saved.size > 0;
    if (state.view === "saved") return saved.size > 0;
    if (state.view !== "search") return true;
    return Boolean(saved.size || state.page !== 1 || state.sort !== "recommended" ||
      state.q || state.period || state.journal || state.topic || state.access);
  }

  function loadFullCatalog() {
    if (!db.fullDataUrl || loadingFull) return;
    loadingFull = true;
    const script = document.createElement("script");
    script.src = db.fullDataUrl;
    function failed() {
      script.remove();
      loadingFull = false;
      if (waitingForFull) {
        message.textContent = "完整文献库加载失败，请检查网络后重试。";
        retry.hidden = false;
      }
    }
    script.onerror = failed;
    script.onload = () => {
      const full = window.LIBRARY_DATA;
      if (!Array.isArray(full?.papers) || full.fullDataUrl) { failed(); return; }
      script.remove();
      if (full.asOf !== db.asOf) {
        const latest = new URL(location.href);
        if (latest.searchParams.get("v") !== full.asOf) {
          latest.searchParams.set("v", full.asOf);
          location.replace(latest);
          return;
        }
      }
      db = full;
      byID = new Map(db.papers.map(p=>[p.id,p]));
      annualPapers = db.papers.filter(p=>p.annual);
      saved = new Set([...saved].filter(id=>byID.has(id)));
      sortRows = LibraryRanking.create(db.papers);
      resultKey = "";
      loadingFull = false;
      $("saved-count").textContent = String(saved.size);
      // A background load must not replace a focused control, dialog or unfinished query.
      if (waitingForFull) renderContent();
    };
    document.head.append(script);
  }

  function renderContent() {
    waitingForFull = needsFullCatalog();
    const journals = state.view === "journals";
    const observations = state.view === "observations";
    $("journals-pane").hidden = waitingForFull || !journals;
    $("observations-pane").hidden = !observations;
    $("search-pane").hidden = waitingForFull || journals || observations;
    if (status) status.hidden = !waitingForFull;
    if (waitingForFull) {
      message.textContent = "正在加载完整文献库…";
      retry.hidden = true;
      loadFullCatalog();
    } else if (journals) renderJournals();
    else if (observations) renderObservations();
    else renderSearch();
  }

  function render() {
    closeFilters();
    $("saved-count").textContent=String(saved.size);
    $("query").value=state.q;
    $("query").placeholder=state.view==="journals"?"中英文刊名或缩写":"题名、摘要、作者、期刊或 DOI";
    document.querySelectorAll("[data-view]").forEach(el=>{
      if (el.dataset.view===state.view || annualView() && el.dataset.view==="journals") el.setAttribute("aria-current","page");
      else el.removeAttribute("aria-current");
    });
    renderContent();
  }
  retry?.addEventListener("click", renderContent);
  $("query").addEventListener("focus", loadFullCatalog);
  document.querySelectorAll("[data-view]").forEach(el=>el.addEventListener("click",e=>{
    e.preventDefault(); go({view:el.dataset.view},true);
  }));
  $("search-form").addEventListener("submit",e=>{
    e.preventDefault();
    const q = $("query").value.trim();
    if (state.view === "observations") go({view:"search",q},true); else go({q});
  });
  $("sort").addEventListener("change",e=>go({sort:e.target.value}));
  $("close-detail").addEventListener("click",()=>$("paper-dialog").close());
  $("paper-dialog").addEventListener("close",()=>{
    const opener = detailOpener?.isConnected && !detailOpener.closest("[hidden]") ? detailOpener :
      [...document.querySelectorAll(".paper-title")].find(el => el.dataset.paper === openPaper?.id && !el.closest("[hidden]"));
    if (opener) opener.focus({preventScroll:true});
    openPaper = null;
    detailOpener = null;
  });
  for (const picker of document.querySelectorAll(".language-picker")) {
    for (const [value,label] of [["en","English"],["zh","中文"]]) {
      const control = button(label,"language-option",()=>selectLanguage(value));
      control.dataset.readingLanguage = value;
      control.lang = value === "zh" ? "zh-CN" : "en";
      picker.append(control);
    }
  }
  syncLanguageButtons();
  $("paper-dialog").addEventListener("click",e=>{if(e.target===e.currentTarget){const r=e.currentTarget.getBoundingClientRect();if (e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)e.currentTarget.close();}});
  function openFilters(last = false) {
    filterPopup.hidden = false;
    filterTrigger.setAttribute("aria-expanded","true");
    (last ? categoryMenu.lastElementChild : categoryMenu.firstElementChild)?.focus();
  }
  filterTrigger.addEventListener("click",() => filterPopup.hidden ? openFilters() : closeFilters());
  filterTrigger.addEventListener("keydown",event => {
    if (event.key === "Escape") closeFilters();
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    openFilters(event.key === "ArrowUp");
  });
  filterPopup.addEventListener("keydown",event => {
    const item = event.target.closest("button");
    if (!item) return;
    const inOptions = optionMenu.contains(item);
    if (event.key === "Escape" || event.key === "ArrowLeft" && !optionMenu.hidden) {
      event.preventDefault();
      if (!optionMenu.hidden) closeOptions()?.focus();
      else {closeFilters(); filterTrigger.focus();}
      return;
    }
    if (event.key === "ArrowRight" && !inOptions) {
      event.preventDefault();
      item.click();
      return;
    }
    const items = [...item.parentElement.children].filter(el => el.getClientRects().length);
    const index = items.indexOf(item);
    let next;
    switch (event.key) {
      case "ArrowDown": next = items[(index + 1) % items.length]; break;
      case "ArrowUp": next = items[(index + items.length - 1) % items.length]; break;
      case "Home": next = items[0]; break;
      case "End": next = items.at(-1); break;
      default:
        if (event.key.length !== 1 || !event.key.trim() || event.altKey || event.ctrlKey || event.metaKey) return;
        next = [...items.slice(index + 1),...items.slice(0,index + 1)].find(el => el.textContent.toLowerCase().startsWith(event.key.toLowerCase()));
    }
    if (next) {
      event.preventDefault();
      if (!inOptions) closeOptions();
      next.focus();
    }
  });
  document.addEventListener("pointerdown",event => {
    if (!filterPopup.hidden && !$("filter-panel").contains(event.target)) closeFilters();
  });
  $("filter-panel").addEventListener("focusout",event => {
    if (event.relatedTarget && !$("filter-panel").contains(event.relatedTarget)) closeFilters();
  });
  $("catalog-date").textContent = "目录更新于 " + db.asOf;
  if (annual) {
    $("annual-methods").href += "/" + encodeURIComponent(annual.end);
    $("annual-coverage").textContent = "年度目录覆盖 "+annual.start+" 至 "+annual.end+"。期刊沿用导师分组，同一本期刊可属于多个分组。";
  }
  $("results-title").tabIndex=-1;
  document.querySelector(".skip-link").addEventListener("click",e=>{e.preventDefault();$("main").focus();});
  const sync = () => {stateFromURL();render();};
  window.addEventListener("storage", event => {
    if (event.key !== shelfKey && event.key !== null) return;
    saved = readShelf();
    savesRevision++;
    render();
  });
  window.addEventListener("popstate",sync);
  window.addEventListener("hashchange",sync);
  sync();
})();
