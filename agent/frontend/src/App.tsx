import { useEffect, useRef, useState } from "react";

type ToolCall = { name: string; args: Record<string, unknown>; id: string };
type Message = {
  role: "user" | "assistant" | "tool";
  content: string;
  tool_calls?: ToolCall[];
  tool_call_id?: string;
  name?: string;
};
type PendingApproval = { tool_calls: ToolCall[] };
type ChatResponse = {
  thread_id: string;
  messages: Message[];
  pending_approval?: PendingApproval | null;
};
type SandboxAction = {
  action_id: string;
  action_type: string;
  status: string;
  payload: Record<string, unknown>;
};
type SandboxState = {
  pending: SandboxAction[];
  applied: SandboxAction[];
  audit_log: Array<Record<string, unknown>>;
};

const THREAD_KEY = "rl_thread_id";

export default function App() {
  const [threadId, setThreadId] = useState<string | null>(
    () => localStorage.getItem(THREAD_KEY)
  );
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [sandbox, setSandbox] = useState<SandboxState | null>(null);
  const [pending, setPending] = useState<PendingApproval | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (threadId) {
      fetch(`/api/threads/${threadId}`)
        .then((r) => (r.ok ? r.json() : null))
        .then((d: ChatResponse | null) => {
          if (!d) return;
          setMessages(d.messages);
          setPending(d.pending_approval ?? null);
        })
        .catch(() => {});
    }
    refreshSandbox();
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, pending]);

  function refreshSandbox() {
    fetch("/api/sandbox").then((r) => r.json()).then(setSandbox).catch(() => {});
  }

  function applyResponse(data: ChatResponse) {
    setMessages(data.messages);
    setPending(data.pending_approval ?? null);
    if (!threadId) {
      setThreadId(data.thread_id);
      localStorage.setItem(THREAD_KEY, data.thread_id);
    }
    refreshSandbox();
  }

  async function send() {
    const text = input.trim();
    if (!text || busy || pending) return;
    setInput("");
    setMessages((m) => [...m, { role: "user", content: text }]);
    setBusy(true);
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, thread_id: threadId }),
      });
      const data: ChatResponse = await res.json();
      applyResponse(data);
    } catch (e) {
      setMessages((m) => [
        ...m,
        { role: "assistant", content: `Error: ${(e as Error).message}` },
      ]);
    } finally {
      setBusy(false);
    }
  }

  async function decide(decision: "approve" | "deny", reason?: string) {
    if (!threadId || busy) return;
    setBusy(true);
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          thread_id: threadId,
          decision,
          deny_reason: reason,
        }),
      });
      const data: ChatResponse = await res.json();
      applyResponse(data);
    } finally {
      setBusy(false);
    }
  }

  function newThread() {
    localStorage.removeItem(THREAD_KEY);
    setThreadId(null);
    setMessages([]);
    setPending(null);
  }

  const toolResults: Record<string, Message> = {};
  for (const m of messages) {
    if (m.role === "tool" && m.tool_call_id) toolResults[m.tool_call_id] = m;
  }

  return (
    <div className="app">
      <div className="chat">
        <div className="header">
          <h1>Revenue Leakage Agent</h1>
          <div>
            <span className="thread">
              {threadId ? `thread: ${threadId.slice(0, 8)}` : "new"}
            </span>
            <button
              onClick={newThread}
              style={{
                marginLeft: 10,
                background: "transparent",
                color: "#888",
                border: "1px solid #333",
                padding: "4px 10px",
                borderRadius: 6,
                cursor: "pointer",
                fontSize: 11,
              }}
            >
              New
            </button>
          </div>
        </div>
        <div className="messages">
          {messages
            .filter((m) => m.role !== "tool")
            .map((m, i) => (
              <div key={i} className={`msg ${m.role}`}>
                <div className="role">{m.role}</div>
                {m.content && <div className="bubble">{m.content}</div>}
                {m.tool_calls?.map((tc) => (
                  <div key={tc.id} className="tool-call">
                    <span className="tname">{tc.name}</span>(
                    {JSON.stringify(tc.args)})
                    {toolResults[tc.id] && (
                      <div className="tool-result">
                        {toolResults[tc.id].content}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            ))}
          {pending && <ApprovalPanel pending={pending} onDecide={decide} busy={busy} />}
          {busy && !pending && (
            <div className="msg assistant">
              <div className="bubble">…</div>
            </div>
          )}
          <div ref={endRef} />
        </div>
        <div className="composer">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                send();
              }
            }}
            placeholder={
              pending
                ? "Approve or deny the pending action above first…"
                : "Ask about a plan, find leakage, propose a fix…"
            }
            disabled={!!pending}
          />
          <button onClick={send} disabled={busy || !input.trim() || !!pending}>
            Send
          </button>
        </div>
      </div>
      <div className="sidebar">
        <h2>Pending drafts</h2>
        {sandbox?.pending.length ? (
          sandbox.pending.map((a) => <ActionCard key={a.action_id} action={a} />)
        ) : (
          <div className="empty">No pending drafts</div>
        )}
        <h2 style={{ marginTop: 20 }}>Applied</h2>
        {sandbox?.applied.length ? (
          sandbox.applied.map((a) => <ActionCard key={a.action_id} action={a} />)
        ) : (
          <div className="empty">Nothing applied yet</div>
        )}
      </div>
    </div>
  );
}

function ApprovalPanel({
  pending,
  onDecide,
  busy,
}: {
  pending: PendingApproval;
  onDecide: (d: "approve" | "deny", reason?: string) => void;
  busy: boolean;
}) {
  const [reason, setReason] = useState("");
  return (
    <div className="msg assistant">
      <div className="role">approval required</div>
      <div
        className="bubble"
        style={{ background: "#3a2f12", border: "1px solid #d5b97a" }}
      >
        <div style={{ fontWeight: 600, marginBottom: 8 }}>
          The agent wants to write to the sandbox. Approve?
        </div>
        {pending.tool_calls.map((tc) => (
          <div key={tc.id} className="tool-call" style={{ marginTop: 4 }}>
            <span className="tname">{tc.name}</span>({JSON.stringify(tc.args)})
          </div>
        ))}
        <div style={{ marginTop: 10, display: "flex", gap: 8 }}>
          <button
            onClick={() => onDecide("approve")}
            disabled={busy}
            style={btnStyle("#3a8044")}
          >
            Approve
          </button>
          <button
            onClick={() => onDecide("deny", reason || undefined)}
            disabled={busy}
            style={btnStyle("#8a3a3a")}
          >
            Deny
          </button>
          <input
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="optional reason for denial"
            style={{
              flex: 1,
              background: "#181b22",
              border: "1px solid #2a2f3a",
              color: "#e8eaed",
              borderRadius: 6,
              padding: "6px 10px",
              fontSize: 12,
            }}
          />
        </div>
      </div>
    </div>
  );
}

function btnStyle(bg: string): React.CSSProperties {
  return {
    background: bg,
    border: "none",
    color: "white",
    padding: "6px 14px",
    borderRadius: 6,
    fontWeight: 600,
    cursor: "pointer",
    fontSize: 12,
  };
}

function ActionCard({ action }: { action: SandboxAction }) {
  return (
    <div className={`action ${action.status}`}>
      <div className="atype">{action.action_type}</div>
      <div className="aid">{action.action_id}</div>
      <pre style={{ margin: "6px 0 0", fontSize: 11, whiteSpace: "pre-wrap" }}>
        {JSON.stringify(action.payload, null, 2)}
      </pre>
    </div>
  );
}
