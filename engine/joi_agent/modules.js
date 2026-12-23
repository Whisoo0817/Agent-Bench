// Local, synchronous CommonJS subset. Paths refer to the virtual project only.
(() => {
  const cache = new Map();
  globalThis.require = path => {
    if (typeof path !== "string" || !/^project\/(?:[\w-]+\/)*[\w.-]+\.js$/.test(path))
      throw new Error("Use a full project/*.js path from ls('project/')");
    if (cache.has(path)) return cache.get(path).exports;
    const source = read(path);
    const module = {exports: {}};
    cache.set(path, module);
    try {
      new Function("module", "exports", "require", '"use strict";\n' + source)(module, module.exports, require);
      return module.exports;
    } catch (error) {
      cache.delete(path);
      throw error;
    }
  };
})();
