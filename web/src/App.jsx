import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import { examplesFor } from "./examples.js";

const ICONS = {
  asset: "M4 19V9l5 3V9l5 3V5h6v14zM8 16h1M12 16h1M16 16h1",
  hr: "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7M2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6M16 4.5a3.5 3.5 0 0 1 0 6.2M18 14.5c2.2.8 3.5 2.8 3.5 5.5",
  documents: "M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6",
};

function Icon({ path }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d={path} />
    </svg>
  );
}

async function call(path, body) {
  let reply;
  try {
    reply = await fetch(path, body && {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("The server can't be reached. Check that it is running.");
  }
  const data = await reply.json().catch(() => ({}));
  if (!reply.ok) throw Object.assign(new Error(data.error ?? "Something went wrong. Please try again."), { status: reply.status });
  return data;
}

/**
 * Dragging with the pointer. The browser's own drag and drop doesn't work on buttons in every browser.
 * On a touch screen a tap does the same, so that a finger can still scroll the page.
 */
function useDrag(onDrop) {
  const [drag, setDrag] = useState(null);
  const moved = useRef(false);

  const handle = (name) => ({
    onPointerDown: (down) => {
      moved.current = false;
      if (down.button !== 0 || down.pointerType === "touch" || down.target.closest("[data-remove]")) return;
      const zoneAt = (event) => document.elementFromPoint(event.clientX, event.clientY)?.closest("[data-zone]")?.dataset.zone;
      const move = (event) => {
        if (!moved.current && Math.hypot(event.clientX - down.clientX, event.clientY - down.clientY) < 6) return;
        moved.current = true;
        setDrag({ name, x: event.clientX, y: event.clientY, zone: zoneAt(event) });
      };
      const stop = (event) => {
        for (const [type, listener] of listeners) window.removeEventListener(type, listener);
        setDrag(null);
        if (event.type === "pointerup" && moved.current) onDrop(name, zoneAt(event));
      };
      const cancel = (event) => {
        if (event.key === "Escape") stop(event);
      };
      const listeners = [["pointermove", move], ["pointerup", stop], ["pointercancel", stop], ["blur", stop], ["keydown", cancel]];
      for (const [type, listener] of listeners) window.addEventListener(type, listener);
    },
  });
  /** A drag that ends on its own card also makes a click, which must not count. */
  const click = (action) => () => {
    if (!moved.current) action();
    moved.current = false;
  };
  return { drag, handle, click };
}

function Answer({ entry, titles }) {
  if (entry.error) return <p className="error" role="alert">{entry.error} {entry.signIn && <a href="/auth/login">Sign in</a>}</p>;
  if (!entry.reply) return <p className="working"><span className="spinner" />Working on it. This can take up to 30 seconds.</p>;
  const tools = new Map();
  for (const step of entry.reply.steps) tools.set(step.agent, [...(tools.get(step.agent) ?? []), ...step.tools]);
  return (
    <>
      <div className="answer">
        <Markdown disallowedElements={["img"]}>{entry.reply.answer}</Markdown>
      </div>
      {tools.size === 0 && <p className="none">No agent was asked.</p>}
      <details hidden={tools.size === 0}>
        <summary>Answered by: {[...tools.keys()].map((name) => titles[name]).join(", ")}</summary>
        <ul>
          {[...tools].map(([name, used]) => (
            <li key={name}>
              <span className={`tag ${name}`}>{titles[name]}</span> {[...new Set(used)].join(", ") || "used no tools"}
            </li>
          ))}
        </ul>
      </details>
    </>
  );
}

function Header({ name, children }) {
  return (
    <header>
      <img src="/icon.svg" alt="" />
      <h1>Digital Twin Assistant</h1>
      {children}
      {name && <span className="name">{name}</span>}
      {name && (
        <button type="button" className="quiet" onClick={() => fetch("/auth/logout", { method: "POST" }).finally(() => location.assign("/"))}>
          Sign out
        </button>
      )}
    </header>
  );
}

export function App() {
  const [me, setMe] = useState(null);
  const [problem, setProblem] = useState("");
  const load = () => {
    setProblem("");
    call("/api/me").then(setMe, (error) => setProblem(error.message));
  };
  useEffect(load, []);

  if (me && (!me.signIn || me.name)) return <Assistant name={me.name} />;
  return (
    <div className="app signed-out">
      <Header />
      <section className="welcome">
        {problem && <p className="error" role="alert">{problem} <button type="button" className="quiet" onClick={load}>Try again</button></p>}
        {me && (
          <>
            <h2>Sign in to ask the agents</h2>
            <p>You will see the agents that you have access to.</p>
            {location.search.includes("signin=failed") && <p className="error" role="alert">Sign-in didn't work. Please try again.</p>}
            <a className="primary" href="/auth/login">Sign in with Microsoft</a>
          </>
        )}
      </section>
    </div>
  );
}

function Assistant({ name: person }) {
  const [agents, setAgents] = useState(null);
  const [problem, setProblem] = useState("");
  const [selected, setSelected] = useState([]);
  const [entries, setEntries] = useState([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const latest = useRef(null);
  const input = useRef(null);

  const load = () => {
    setProblem("");
    call("/api/agents").then(setAgents, (error) => setProblem(error.message));
  };
  useEffect(load, []);
  useEffect(() => {
    latest.current?.scrollIntoView({ block: "start" }); // In braces: newer browsers return a promise, which React can't use.
  }, [entries]);

  const titles = Object.fromEntries((agents ?? []).map((agent) => [agent.name, agent.title]));
  const known = (name) => name in titles;
  const add = (name) => known(name) && setSelected((now) => (now.includes(name) ? now : [...now, name]));
  const remove = (name) => setSelected((now) => now.filter((one) => one !== name));
  const available = (agents ?? []).filter((agent) => !selected.includes(agent.name));
  const { drag, handle, click } = useDrag((name, zone) => {
    if (zone === "selected") add(name);
    if (zone === "available") remove(name);
  });
  const zone = (name) => ({ "data-zone": name, className: `${name} ${drag?.zone === name ? "over" : ""}` });
  const ready = selected.length > 0 && question.trim().length >= 3 && !busy;

  async function ask(event) {
    event?.preventDefault();
    if (!ready) return;
    const entry = { id: crypto.randomUUID(), question: question.trim(), agents: selected };
    const finish = (more) => setEntries((now) => now.map((one) => (one.id === entry.id ? { ...one, ...more } : one)));
    setEntries((now) => [...now, entry]);
    setQuestion("");
    setBusy(true);
    try {
      finish({ reply: await call("/api/ask", { question: entry.question, agents: entry.agents }) });
    } catch (error) {
      finish({ error: error.message, signIn: error.status === 401 });
    } finally {
      setBusy(false);
      input.current?.focus();
    }
  }

  return (
    <div className={`app ${drag ? "dragging" : ""}`}>
      <Header name={person}>
        {entries.length > 0 && (
          <button type="button" className="quiet" disabled={busy} onClick={() => setEntries([])}>Clear</button>
        )}
      </Header>

      <section {...zone("available")} aria-label="Available agents">
        <h2>Agents</h2>
        <p className="hint">Drag an agent to the right, or click it.</p>
        {problem && <p className="error" role="alert">{problem} <button type="button" className="quiet" onClick={load}>Try again</button></p>}
        {available.map((agent) => (
          <button type="button" className={`agent ${agent.name}`} key={agent.name} {...handle(agent.name)} onClick={click(() => add(agent.name))}>
            <Icon path={ICONS[agent.name]} />
            <span><strong>{agent.title}</strong><small>{agent.about}</small></span>
          </button>
        ))}
        {agents?.length === 0 && <p>You don't have access to any agent. Ask your administrator.</p>}
        {agents?.length > 0 && available.length === 0 && <p className="hint">All agents are selected.</p>}
      </section>

      <main>
        <section {...zone("selected")} aria-label="Selected agents">
          <h2>Selected</h2>
          {selected.length === 0 && <p className="hint">Drop agents here. Only these will be asked.</p>}
          {selected.filter(known).map((name) => (
            <span className={`chip ${name}`} key={name} {...handle(name)}>
              <Icon path={ICONS[name]} />
              {titles[name]}
              <button type="button" data-remove aria-label={`Remove ${titles[name]}`} onClick={() => remove(name)}>×</button>
            </span>
          ))}
        </section>

        <div className="conversation" aria-live="polite">
          {entries.length === 0 && (
            <div className="start">
              <h2>{selected.length ? "Ask a question" : "Select an agent to begin"}</h2>
              <p>{selected.length ? "Or start with one of these." : "Your questions go only to the agents you select."}</p>
              {examplesFor(selected).map((one) => (
                <button type="button" key={one.text} onClick={() => { setQuestion(one.text); input.current?.focus(); }}>{one.text}</button>
              ))}
            </div>
          )}
          {entries.map((entry) => (
            <article key={entry.id} ref={entry === entries.at(-1) ? latest : null}>
              <h3>{entry.question}</h3>
              <p className="asked" aria-label="Agents asked">
                {entry.agents.map((name) => <span className={`tag ${name}`} key={name}>{titles[name]}</span>)}
              </p>
              <Answer entry={entry} titles={titles} />
            </article>
          ))}
        </div>

        <form onSubmit={ask}>
          <textarea
            ref={input}
            rows={2}
            maxLength={2000}
            aria-label="Question"
            placeholder={selected.length ? "Ask about machines, staff or procedures" : "Select an agent first"}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) ask(event);
            }}
          />
          <button type="submit" disabled={!ready}>Ask</button>
          {question.trim() && !selected.length && <p className="notice">Select at least one agent to ask this.</p>}
          <p className="hint">Each question stands alone, so name the machine or site every time. Check important answers before you act on them.</p>
        </form>
      </main>

      {drag && (
        <div className={`ghost ${drag.name}`} style={{ left: drag.x, top: drag.y }}>
          <Icon path={ICONS[drag.name]} />
          {titles[drag.name]}
        </div>
      )}
    </div>
  );
}
