/* Fetch an author's abstract from its source only when a reader opens it. */
const LibraryAbstractReader = (() => {
  "use strict";
  const language = {sourceLanguage:"en", targetLanguage:"zh-Hans"};
  const sources = new Set(["api.crossref.org", "www.ebi.ac.uk", "api.openalex.org", "api.elsevier.com", "api.openaire.eu", "api.datacite.org"]);
  function plain(markup) {
    const text = document.createElement("textarea");
    text.innerHTML = String(markup || "").replace(/<\/?(?:[\w-]+:)?(?:p|br|sec|title|div|h[1-6])\b[^>]*>/gi," ").replace(/<\/?[A-Za-z_][\w:.-]*(?:\s+[^<>]*?)?\s*\/?>/g,"");
    return text.value.replace(/\s+/g," ").trim();
  }
  async function read(location) {
    const url = new URL(location.api_url);
    if (url.protocol !== "https:" || !sources.has(url.hostname)) throw new Error("来源不支持站内读取");
    const response = await fetch(url, {credentials:"omit", headers:{Accept:"application/json"}, signal:AbortSignal.timeout(30000)});
    if (!response.ok) throw new Error("来源暂时无法访问");
    const json = await response.json();
    let text;
    if (url.hostname === "api.crossref.org") text = json.message?.abstract;
    if (url.hostname === "www.ebi.ac.uk") text = json.resultList?.result?.[0]?.abstractText;
    if (url.hostname === "api.openaire.eu") {
      const row = json.results?.[0] || json;
      text = row.descriptions?.find(value => typeof value === "string" && plain(value).length >= 50 && plain(value) !== plain(row.mainTitle));
    }
    if (url.hostname === "api.datacite.org") {
      const item = json.data?.attributes;
      const doi = decodeURIComponent(url.pathname.slice("/dois/".length)).toLowerCase();
      if (item?.doi?.toLowerCase() === doi) {
        text = item.descriptions?.find(entry => entry.descriptionType === "Abstract" && entry.description)?.description;
      }
    }
    if (url.hostname === "api.elsevier.com") text = json["full-text-retrieval-response"]?.coredata?.["dc:description"];
    if (url.hostname === "api.openalex.org") {
      const positions = [];
      for (const [word,indexes] of Object.entries(json.abstract_inverted_index || {})) {
        for (const index of indexes) positions.push([index,word]);
      }
      positions.sort((a,b) => a[0]-b[0]);
      if (positions.every(([index],i) => index === i)) text = positions.map(pair => pair[1]).join(" ");
    }
    const result = plain(text);
    if (!result) throw new Error("来源未返回摘要");
    return result;
  }
  let engine;
  function translateOffline(text, onStatus) {
    if (!engine) engine = new Worker("./abstract-worker.js", {type:"module"});
    const id = crypto.randomUUID();
    const worker = engine;
    return new Promise((resolve,reject) => {
      const cleanup = () => {
        worker.removeEventListener("message", receive);
        worker.removeEventListener("error", failure);
      };
      const failure = () => {
        cleanup();
        worker.terminate();
        if (engine === worker) engine = undefined;
        reject(new Error("未能加载本机翻译模型"));
      };
      const receive = ({data}) => {
        if (data.id !== id) return;
        if (data.progress) { onStatus(data.progress); return; }
        cleanup();
        if (data.error) reject(new Error(data.error)); else resolve(data.text);
      };
      worker.addEventListener("message",receive);
      worker.addEventListener("error",failure);
      worker.postMessage({id,text});
    });
  }
  // Only keep source text and local translations for the current visit.
  const readings = new Map();
  function mount(container, location, options = {}) {
    const actions = document.createElement("div");
    actions.className = "paper-actions";
    const status = document.createElement("p");
    status.setAttribute("role","status");
    const content = document.createElement("p");
    const original = document.createElement("a");
    original.textContent = "前往摘要来源";
    original.href = location.url;
    original.target = "_blank";
    original.rel = "noopener noreferrer";
    const make = label => {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      actions.append(button);
      return button;
    };
    const preferred = options.language || "en";
    const supplied = options.sourceText || "";
    const canRead = Boolean(supplied || location.api_url);
    const saved = readings.get(location.url) || {};
    readings.set(location.url,saved);
    const manual = document.createElement("details");
    const caption = document.createElement("summary");
    caption.textContent = "粘贴英文摘要，在本机翻译";
    const pasted = document.createElement("textarea");
    pasted.rows = 5;
    pasted.style.width = "100%";
    pasted.setAttribute("aria-label","英文摘要原文");
    manual.append(caption,pasted);
    manual.open = !canRead;
    manual.hidden = Boolean(supplied);
    {
      const show = make("查看英文摘要");
      show.hidden = !canRead;
      const translate = make("在本机翻译摘要");
      const hasNative = typeof globalThis.Translator?.create === "function";
      let offline = !hasNative;
      const offerModel = () => { offline = true; translate.textContent = "用离线模型翻译（首次约 115 MB）"; };
      if (!hasNative) offerModel();
      const getText = async () => {
        if (pasted.value.trim()) return pasted.value.trim();
        if (supplied) return supplied;
        if (!location.api_url) throw new Error("请先粘贴来源页的英文摘要。");
        saved.original ||= read(location).catch(err => {delete saved.original; throw err;});
        return saved.original;
      };
      const loading = active => { show.disabled = active; translate.disabled = active; };
      show.onclick = async () => {
        loading(true);
        status.textContent = "正在从来源读取英文摘要…";
        try {
          content.textContent = await getText(); content.lang = "en";
          status.textContent = "英文原摘要";
        } catch { status.textContent = "未能从来源读取摘要，可以打开来源页查看。"; }
        finally { loading(false); }
      };
      translate.onclick = async () => {
        if (!canRead && !pasted.value.trim()) {
          manual.open = true; pasted.focus(); status.textContent = "请先粘贴来源页的英文摘要。"; return;
        }
        loading(true);
        status.textContent = "正在准备本机翻译…";
        let translator;
        try {
          if (!offline) {
            // Native model creation must start within the user's click.
            try { translator = await globalThis.Translator.create(language); }
            catch { offerModel(); throw new Error("浏览器内置翻译暂不可用，可改用离线模型。"); }
          }
          let text;
          try { text = await getText(); }
          catch { throw new Error("未能从摘要来源读取原文，可以打开来源页查看。"); }
          status.textContent = "正在翻译摘要…";
          const result = translator ? await translator.translate(text)
            : await translateOffline(text, message => {status.textContent=message;});
          if (!result?.trim()) throw new Error("没有获得译文。");
          if (!pasted.value.trim()) saved.zh = result;
          content.textContent = result; content.lang = "zh-Hans";
          status.textContent = "中文摘要 · 本机机器翻译";
        } catch (err) {
          status.textContent = (err.message || "翻译暂不可用")+" 也可以查看英文摘要。";
        } finally { translator?.destroy(); loading(false); }
      };
      if (preferred === "en" && canRead) {
        show.onclick();
      } else if (preferred === "zh" && saved.zh) {
        content.textContent = saved.zh; content.lang = "zh-Hans";
        status.textContent = "中文摘要 · 本机机器翻译";
      } else if (preferred === "zh" && supplied) {
        status.textContent = "目录译文待补。你可以查看英文原文，也可以在本机生成一份未经校对的译文。";
      } else if (preferred === "zh" && location.api_url && (hasNative || engine)) {
        translate.onclick();
      } else if (preferred === "zh" && location.api_url) {
        status.textContent = "首次翻译需载入离线模型。";
      }
    }
    actions.append(original);
    container.append(actions,manual,status,content);
  }
  return {mount};
})();
