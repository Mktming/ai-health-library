/* Optional on-device inference for readers without a built-in browser translator. */
let pipelinePromise;
async function load() {
  const {env, pipeline} = await import("https://cdn.jsdelivr.net/npm/@xenova/transformers@2.17.2/dist/transformers.min.js");
  env.allowLocalModels = false;
  env.backends.onnx.wasm.numThreads = 1;
  return pipeline("translation","Xenova/opus-mt-en-zh",{
    revision:"046f55aec303cdee3e0318604406d4df20f1e8ea", quantized:true
  });
}
let jobs = Promise.resolve();
self.onmessage = ({data}) => {
  jobs = jobs.then(async () => {
    const {id,text} = data;
    try {
      self.postMessage({id,progress:"正在载入离线翻译模型，首次使用需要下载…"});
      pipelinePromise ||= load();
      const translate = await pipelinePromise;
      const parts = text.match(/[^.!?。！？]+(?:[.!?。！？]+\s*|$)|[.!?。！？]+/g) || [text];
      const chunks = [];
      let chunk = "";
      for (const sentence of parts) {
        if (chunk.length + sentence.length > 650 && chunk) {chunks.push(chunk); chunk = "";}
        for (const word of sentence.trim().split(/\s+/)) {
          if (chunk.length + word.length > 650 && chunk) {chunks.push(chunk); chunk="";}
          chunk += (chunk ? " " : "")+word;
        }
      }
      if (chunk) chunks.push(chunk);
      const out = [];
      for (const [idx,part] of chunks.entries()) {
        self.postMessage({id,progress:"正在本机翻译摘要（"+(idx+1)+"/"+chunks.length+"）…"});
        const [result] = await translate(part, {max_new_tokens:512});
        if (!result?.translation_text?.trim()) throw new Error("Empty translation");
        out.push(result.translation_text);
      }
      self.postMessage({id,text:out.join("\n")});
    } catch {
      pipelinePromise = undefined;
      self.postMessage({id,error:"离线翻译未完成，请检查网络和可用内存后重试。"});
    }
  });
};
