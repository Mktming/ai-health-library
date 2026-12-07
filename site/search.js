/* Bilingual metadata search for the static catalog. */
const LibrarySearch = (() => {
  "use strict";
  const han = /\p{Script=Han}/u;
  const clean = value => String(value || "").normalize("NFKC").toLowerCase()
    .replace(/&/g, " and ").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
  const journalKey = name => clean(name).replace(/^the /, "");
  const aliasKey = name => clean(name).replace(/(\p{Script=Han}) +(?=\p{Script=Han})/gu, "$1");
  const connectors = new Set(["的", "与", "與", "和", "及", "对", "對", "中的", "关于", "關於", "对于", "對於"]);
  const acronyms = new Set("ai genai llm llms nlp ehr ehrs emr emrs rct rcts rag vr ar".split(" "));

  function create(vocabulary, journalNames) {
    const aliases = new Map();
    const beginnings = new Map();
    for (const entry of vocabulary) {
      const english = [...new Set(entry.en.map(clean))];
      const forms = [...english, ...entry.zh.map(clean)];
      for (const name of entry.zh.map(clean)) {
        aliases.set(name, forms);
        if (!beginnings.has(name[0])) beginnings.set(name[0], []);
        beginnings.get(name[0]).push(name);
      }
      for (const abbr of english.filter(term => acronyms.has(term))) {
        if (!aliases.has(abbr)) aliases.set(abbr, forms);
      }
    }
    for (const words of beginnings.values()) words.sort((a,b) => b.length - a.length);
    const journalByAlias = new Map();
    const namesByJournal = new Map();
    for (const [name, names] of Object.entries(journalNames)) {
      const key = journalKey(name);
      namesByJournal.set(key, names);
      for (const alias of [name, ...names]) journalByAlias.set(aliasKey(alias), key);
    }

    function parse(input) {
      const text = clean(input);
      if (!text) return [];
      const doi = input.trim().match(/^(?:(?:https?:\/\/(?:dx\.)?doi\.org\/)|(?:doi:\s*))?(10\.\d{4,9}\/\S+)$/i);
      if (doi) return [{label:doi[1], doi:doi[1].toLowerCase()}];
      const terms = [];
      const emit = label => {
        const forms = aliases.get(label);
        terms.push({label, forms:forms || [label], literal:!forms});
      };
      const title = journalByAlias.get(aliasKey(input));
      if (title && (!aliases.has(text) || input.trim().startsWith("《"))) return [{label:input.trim(), journal:title}];
      for (const word of text.split(" ")) {
        if (journalByAlias.has(word) && !aliases.has(word) && (han.test(word) || word.length <= 4)) {
          terms.push({label:word, journal:journalByAlias.get(word)});
          continue;
        }
        let offset = 0;
        let unknown = "";
        const flush = () => {
          if (unknown && !connectors.has(unknown)) emit(unknown);
          unknown = "";
        };
        while (offset < word.length) {
          const known = beginnings.get(word[offset])?.find(alias => word.startsWith(alias,offset));
          if (known) {
            flush();
            emit(known);
            offset += known.length;
          } else if (!han.test(word[offset])) {
            flush();
            let end = offset + 1;
            while (end < word.length && !han.test(word[end])) end++;
            emit(word.slice(offset,end));
            offset = end;
          } else {
            unknown += word[offset++];
          }
        }
        flush();
      }
      if (!terms.length) emit(text);
      return terms;
    }

    const index = new WeakMap();
    function fieldsFor(p) {
      if (!index.has(p)) {
        const fields = [
          ["题名",p.title,12], ["选读标签",p.label,7], ["选读说明",p.summary,5],
          ["研究设计",p.kind,5], ["专题",p.topic,3], ["期刊",p.journal,3],
          ["作者",(p.authors || []).join(" "),3], ["DOI",p.doi,2]
        ];
        index.set(p, fields.filter(([,v]) => v).map(([name,v,weight]) => ({name,text:" "+clean(v)+" ",weight})));
      }
      return index.get(p);
    }
    function score(p, terms, hits) {
      let total = 0;
      for (const term of terms) {
        if (term.doi) return p.doi?.toLowerCase() === term.doi ? 100 : -1;
        if (term.journal) {
          if (![p.journal,p.annualJournal].some(j => j && journalKey(j) === term.journal)) return -1;
          total += 12;
          if (hits) hits.push("期刊 · "+(p.annualJournal || p.journal));
          continue;
        }
        let best = 0, evidence = "";
        for (const field of fieldsFor(p)) {
          if (field.weight <= best) continue;
          const form = term.forms.find(f => {
            if (han.test(f) || (term.literal && f.length > 3)) return field.text.includes(f);
            return field.text.includes(" "+f+" ");
          });
          if (form) {
            best = field.weight;
            evidence = (form === term.label ? form : term.label+" → "+form)+"（"+field.name+"）";
          }
        }
        if (!best) return -1;
        total += best;
        if (hits) hits.push(evidence);
      }
      return total;
    }
    return {parse, score, journalNames:name => namesByJournal.get(journalKey(name)) || [],
      exactJournal:input => journalByAlias.get(aliasKey(input))};
  }
  return {create,clean,journalKey};
})();
