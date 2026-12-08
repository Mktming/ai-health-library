/* Rank papers locally. Only the current browser's saved set contributes to its profile. */
const LibraryRanking = (() => {
  "use strict";
  const stopWords = new Set(("the this that these those with without within from into toward towards during " +
    "under among between across through their there were been have having had are was can has when how " +
    "for and nor but not its use using used our out one may than which who what why also both new study " +
    "studies research methods results findings conclusions effect effects based analysis").split(" "));
  const broadTerms = new Set(["ai", "artificial", "intelligence", "health", "healthcare"]);

  function features(paper) {
    const terms = new Map();
    function addWords(text, weight) {
      for (const word of (text || "").toLowerCase().match(/[a-z][a-z0-9]+/g) || []) {
        if (stopWords.has(word)) continue;
        const value = broadTerms.has(word) ? weight * 0.35 : weight;
        terms.set(word, Math.max(value, terms.get(word) || 0));
      }
    }
    addWords(paper.title, 3);
    addWords(paper.abstractEn, 1);
    for (const keyword of paper.abstractKeywordsZh || []) terms.set("keyword:" + keyword, 1.5);
    if (paper.topic) terms.set("topic:" + paper.topic, 3);
    if (paper.journal) terms.set("journal:" + paper.journal.toLowerCase(), 0.8);
    return terms;
  }

  function documentVectors(papers) {
    const vectors = new Map();
    const frequency = new Map();
    for (const paper of papers) {
      const vector = features(paper);
      vectors.set(paper.id, vector);
      for (const term of vector.keys()) frequency.set(term, (frequency.get(term) || 0) + 1);
    }
    for (const vector of vectors.values()) {
      let squaredLength = 0;
      for (const [term, fieldWeight] of vector) {
        const weight = fieldWeight * (1 + Math.log((1 + papers.length) / (1 + frequency.get(term))));
        vector.set(term, weight);
        squaredLength += weight * weight;
      }
      const length = Math.sqrt(squaredLength);
      for (const [term, weight] of vector) vector.set(term, weight / length);
    }
    return vectors;
  }

  function similarities(vectors, saved) {
    const profile = new Map();
    let samples = 0;
    for (const id of saved) {
      const vector = vectors.get(id);
      if (!vector?.size) continue;
      samples++;
      for (const [term, weight] of vector) profile.set(term, (profile.get(term) || 0) + weight);
    }
    const scores = new Map();
    for (const [id, vector] of vectors) {
      let total = 0;
      for (const [term, weight] of vector) total += weight * (profile.get(term) || 0);
      // A saved paper should not win by matching itself.
      const self = saved.has(id) && vector.size ? 1 : 0;
      const similarity = samples > self ? Math.max(0, total - self) / (samples - self) : 0;
      // Leave room for new articles when multiple saved papers recommend one another.
      scores.set(id, self ? 0.3 * similarity : similarity);
    }
    return scores;
  }

  function coldOrder(papers) {
    const selected = papers.filter(p => p.source === "精选")
      .sort((a, b) => Number(Boolean(b.note)) - Number(Boolean(a.note)));
    const recent = papers.filter(p => p.source !== "精选")
      .sort((a, b) => b.date.localeCompare(a.date));
    const order = new Map();
    let pick = 0, next = 0;
    while (pick < selected.length || next < recent.length) {
      if (pick < selected.length) order.set(selected[pick++].id, order.size);
      for (let i = 0; i < 2 && next < recent.length; i++) order.set(recent[next++].id, order.size);
    }
    return order;
  }

  function create(papers, coldOrderIds) {
    const fallback = coldOrderIds ? new Map(coldOrderIds.map((id,index)=>[id,index])) : coldOrder(papers);
    let vectors, lastShelf, affinity;
    return function sort(rows, mode, saved, dateOf) {
      if (mode === "recommended" && saved !== lastShelf) {
        lastShelf = saved;
        affinity = null;
        if (saved.size) {
          vectors ||= documentVectors(papers);
          affinity = similarities(vectors, saved);
        }
      }
      rows.sort((a, b) => {
        if (mode === "recommended") {
          return b.score - a.score ||
            (affinity && affinity.get(b.p.id) - affinity.get(a.p.id)) ||
            fallback.get(a.p.id) - fallback.get(b.p.id);
        }
        if (mode === "cited") {
          const difference = (b.p.citationCount ?? -1) - (a.p.citationCount ?? -1);
          if (difference) return difference;
        }
        return dateOf(b.p).localeCompare(dateOf(a.p)) || a.p.id.localeCompare(b.p.id);
      });
    };
  }
  return {create};
})();
