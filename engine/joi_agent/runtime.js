// A fresh context per snippet. Only JSON crosses the host boundary.
((dispatch, names, hasHistory) => {
  const invoke = name => (...args) => {
    const reply = JSON.parse(dispatch(name, JSON.stringify(args)));
    if (!reply.ok) throw new Error(reply.error);
    return reply.data;
  };
  delete globalThis.__dispatch;
  globalThis.ls = invoke("ls");
  globalThis.read = invoke("read");
  globalThis.grep = invoke("grep");
  if (hasHistory) globalThis.history = Object.freeze({
    recent: invoke("history.recent"), search: invoke("history.search"), get: invoke("history.get")
  });
  globalThis.recall = invoke("recall");
  globalThis.api = Object.freeze(Object.fromEntries(names.map(n => [n, invoke("api." + n)])));
  const output = [];
  globalThis.print = (...args) => output.push(...args);
  globalThis.console = {log: print};
  const {parse, stringify} = JSON;
  return (value, ref) => {
    if (!ref) return JSON.stringify(output.length ? output : value) ?? "null";
    const raw = `recall(${stringify(ref)})`;
    if (output.length !== 1) return raw;
    const item = `${raw}[0]`;
    if (typeof output[0] === "string") {
      try {
        parse(output[0]);
        return `JSON.parse(${item})`;
      } catch {}
    }
    return item;
  };
})
