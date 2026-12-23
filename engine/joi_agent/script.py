"""Accept scripts with a top-level return or await, which models write by habit."""

import quickjs

SETTLE = """((value, box) => {
  if (value instanceof Promise) value.then(v => { box.value = v }, e => { box.error = e; box.failed = true });
  else box.value = value;
})"""


def parses(ctx, code):
    try:
        ctx.compile(code)
        return True
    except quickjs.JSException:
        return False


def wrap(body):
    return "(async () => {" + body + "\n})()"


def accept(ctx, code):
    """Return code that parses. Nothing is run here, so no call can happen twice."""
    if parses(ctx, code) or not parses(ctx, wrap(code)):
        return code
    # A function body has no completion value: return the last expression instead.
    body = code.rstrip().rstrip(";").rstrip()
    cuts = [i + 1 for i, c in enumerate(body) if c in ";\n"]
    for cut in [*reversed(cuts), 0]:
        tail = body[cut:].strip()
        if not tail or tail.startswith(("return", "//")):
            continue
        # Without a semicolon before it, such a line continues the previous one.
        head = body[:cut].rstrip()
        if tail[0] in "+-*/([`.,?:&|=<>" and head and head[-1] != ";":
            continue
        changed = wrap(body[:cut] + "\nreturn (" + tail + "\n)")
        if parses(ctx, changed):
            return changed
    return wrap(code)


def run(ctx, code):
    value = ctx.eval(accept(ctx, code))
    box = ctx.eval("({})")
    ctx.eval(SETTLE)(value, box)
    while ctx.execute_pending_job():
        pass
    done = ctx.eval("(b => b.failed ? 'failed' : 'value' in b ? 'done' : 'waiting')")(box)
    if done == "failed":
        ctx.eval("(b => { throw b.error })")(box)
    if done == "waiting":
        raise ValueError("The script waits for a promise that never settles")
    return ctx.eval("(b => b.value)")(box)
