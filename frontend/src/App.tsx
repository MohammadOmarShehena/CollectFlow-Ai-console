import { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  FileText,
  GitPullRequest,
  Inbox,
  Lock,
  Moon,
  Play,
  RefreshCw,
  Send,
  ShieldAlert,
  Sparkles,
  Sun,
} from 'lucide-react';
import { apiFetch, PERSONAS, Persona } from './api';

type TabKey = 'inbox' | 'brain' | 'specs' | 'sandbox' | 'knowledge';

const ICON_PROPS = { size: 18, strokeWidth: 1.75 };

const SAMPLE_SCENARIOS = [
  { label: 'Collection bug', text: 'The collection dashboard is showing incorrect numbers.' },
  { label: 'AI productivity', text: 'We need AI to improve agent productivity.' },
  { label: '7 PM dialer block', text: 'The system is not allowing agents to call customers after 7 PM. Please fix this.' },
  { label: 'Retry policy PRD', text: 'We need configurable auto-dialer retry rules: 2 hour cooldown and max 3 attempts per day.' },
  { label: 'Report export bug', text: 'Settlement report export totals and tenant cache have errors.' },
  { label: 'WhatsApp issue', text: 'Customers are not receiving WhatsApp messages.' },
];

function statusPillClass(status: string): string {
  if (['closed', 'approved', 'approved_merged', 'resolved', 'locked', 'active'].includes(status)) {
    return 'pill pill-success';
  }
  if (['escalated', 'conflict_paused', 'conflicted', 'rejected', 'blocked', 'reopened'].includes(status)) {
    return 'pill pill-danger';
  }
  if (['pr_review', 'awaiting_approval', 'awaiting_user', 'open_review', 'deprecated'].includes(status)) {
    return 'pill pill-warning';
  }
  return 'pill';
}

export default function App() {
  const [theme, setTheme] = useState<'light' | 'dark'>('light');
  const [tab, setTab] = useState<TabKey>('inbox');
  const [persona, setPersona] = useState<Persona>(PERSONAS[0]);
  const [cases, setCases] = useState<any[]>([]);
  const [selectedCaseId, setSelectedCaseId] = useState<number | null>(null);
  const [detail, setDetail] = useState<any>(null);
  const [prdData, setPrdData] = useState<any>(null);
  const [prs, setPrs] = useState<any[]>([]);
  const [investigations, setInvestigations] = useState<any[]>([]);
  const [tickets, setTickets] = useState<any[]>([]);
  const [knowledge, setKnowledge] = useState<any[]>([]);
  const [feedbackList, setFeedbackList] = useState<any[]>([]);
  const [evalReport, setEvalReport] = useState<any>(null);
  const [telemetry, setTelemetry] = useState<any>(null);

  const [newCaseInput, setNewCaseInput] = useState('');
  const [replyInput, setReplyInput] = useState('');
  const [threadTopic, setThreadTopic] = useState('primary');
  const [kbSearch, setKbSearch] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
  }, [theme]);

  async function refreshAll(caseIdToLoad = selectedCaseId) {
    try {
      const [caseList, prList, invList, ticketList, kbRes, fbRes, evalRes, telRes] = await Promise.all([
        apiFetch<any[]>('/api/cases'),
        apiFetch<any[]>('/api/prs'),
        apiFetch<any[]>('/api/investigations'),
        apiFetch<any[]>('/api/tickets'),
        apiFetch<any>(`/api/knowledge?q=${encodeURIComponent(kbSearch)}`),
        apiFetch<any[]>('/api/feedback'),
        apiFetch<any>('/api/evals/latest'),
        apiFetch<any>('/api/telemetry/summary'),
      ]);
      setCases(caseList);
      setPrs(prList);
      setInvestigations(invList);
      setTickets(ticketList);
      setKnowledge(kbRes.items || []);
      setFeedbackList(fbRes);
      setEvalReport(evalRes);
      setTelemetry(telRes);

      const targetId = caseIdToLoad ?? (caseList[0]?.id ?? null);
      if (targetId) {
        setSelectedCaseId(targetId);
        const [d, p] = await Promise.all([
          apiFetch<any>(`/api/cases/${targetId}?viewer_role=${persona.role}`),
          apiFetch<any>(`/api/cases/${targetId}/prd`),
        ]);
        setDetail(d);
        setPrdData(p);
      } else {
        setDetail(null);
        setPrdData(null);
      }
    } catch (e: any) {
      setError(e.message);
    }
  }

  useEffect(() => {
    refreshAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [persona.role]);

  async function handleCreateCase(text: string) {
    if (!text.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await apiFetch<any>('/api/cases', {
        method: 'POST',
        body: JSON.stringify({
          message: text,
          reporter_id: persona.id,
          reporter_role: persona.role,
        }),
      });
      setNewCaseInput('');
      await refreshAll(res.case_id);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleSendReply() {
    if (!selectedCaseId || !replyInput.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/api/cases/${selectedCaseId}/messages`, {
        method: 'POST',
        body: JSON.stringify({
          message: replyInput,
          sender_id: persona.id,
          sender_role: persona.role,
          topic: threadTopic,
        }),
      });
      setReplyInput('');
      await refreshAll(selectedCaseId);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleOwnershipSweep() {
    setBusy(true);
    setError(null);
    try {
      await apiFetch('/api/ownership/sweep?force_nudge=true', { method: 'POST' });
      await refreshAll(selectedCaseId);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleLockClaim(claimId: number, status: 'agreed' | 'locked') {
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/api/prd-claims/${claimId}/status`, {
        method: 'POST',
        body: JSON.stringify({ status, actor_id: persona.id, actor_role: persona.role }),
      });
      await refreshAll(selectedCaseId);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleArbitrateConflict(conflictId: number, resolution: 'keep_existing' | 'replace' | 'merge') {
    let merged_statement: string | null = null;
    if (resolution === 'merge') {
      merged_statement = window.prompt('Enter merged policy-compliant requirement statement:');
      if (!merged_statement) return;
    }
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/api/conflicts/${conflictId}/arbitrate`, {
        method: 'POST',
        body: JSON.stringify({
          resolution,
          merged_statement,
          notes: `Arbitrated by ${persona.id}`,
          actor_id: persona.id,
          actor_role: persona.role,
        }),
      });
      await refreshAll(selectedCaseId);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleApprovePrd(prdId: number) {
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/api/prds/${prdId}/approve`, {
        method: 'POST',
        body: JSON.stringify({
          decision: 'approve',
          notes: 'Approved via Specs Console',
          actor_id: persona.id,
          actor_role: persona.role,
        }),
      });
      await refreshAll(selectedCaseId);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function handlePrReview(prId: number, decision: 'approve_merge' | 'reject') {
    let feedback = 'Verified diff and passing pytest results';
    if (decision === 'reject') {
      feedback = window.prompt('Provide rejection reason (recorded for Continuous Learning):') || 'Needs rework';
    }
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/api/prs/${prId}/review`, {
        method: 'POST',
        body: JSON.stringify({ decision, feedback, actor_id: persona.id, actor_role: persona.role }),
      });
      await refreshAll(selectedCaseId);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleValidateResolution(confirmed: boolean) {
    if (!selectedCaseId) return;
    const feedback = confirmed
      ? 'Verified resolved in CollectFlow workflow.'
      : window.prompt('Describe what is still failing so the agent reopens and learns:') || 'Issue persists';
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/api/cases/${selectedCaseId}/validate-resolution`, {
        method: 'POST',
        body: JSON.stringify({
          confirmed_resolved: confirmed,
          feedback,
          actor_id: persona.id,
          actor_role: persona.role,
        }),
      });
      await refreshAll(selectedCaseId);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleRunEvals() {
    setBusy(true);
    setError(null);
    try {
      const res = await apiFetch<any>(`/api/evals/run?actor_role=${persona.role}`, { method: 'POST' });
      setEvalReport({ ran: true, ...res });
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const activeCase = detail?.case;
  const openConflictCount = (prdData?.conflicts || []).filter((c: any) => c.resolution_status === 'open').length;
  const openPrCount = prs.filter((p) => p.status === 'open_review').length;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-block">
          <div className="brand-mark" aria-hidden="true">
            <Sparkles {...ICON_PROPS} />
          </div>
          <div>
            <div className="brand-title">CollectFlow AI Console</div>
            <div className="brand-subtitle">Autonomous Product &amp; Engineering Agent</div>
          </div>
        </div>

        <div className="topbar-controls">
          <label htmlFor="persona-select" className="meta-text">
            Persona
          </label>
          <select
            id="persona-select"
            value={persona.id}
            onChange={(e) => {
              const p = PERSONAS.find((x) => x.id === e.target.value);
              if (p) setPersona(p);
            }}
          >
            {PERSONAS.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label} · {p.role}
              </option>
            ))}
          </select>

          <button className="btn btn-tonal" onClick={handleOwnershipSweep} disabled={busy}>
            <RefreshCw {...ICON_PROPS} /> Follow-up sweep
          </button>

          <button
            className="icon-btn"
            aria-label={`Switch to ${theme === 'light' ? 'dark' : 'light'} mode`}
            title={`Switch to ${theme === 'light' ? 'dark' : 'light'} mode`}
            onClick={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
          >
            {theme === 'light' ? <Moon {...ICON_PROPS} /> : <Sun {...ICON_PROPS} />}
          </button>
        </div>
      </header>

      <div className="tabbar-wrapper">
        <nav className="tabbar" aria-label="Primary sections">
          <button className={`tab-item ${tab === 'inbox' ? 'active' : ''}`} onClick={() => setTab('inbox')}>
            <Inbox {...ICON_PROPS} />
            <span>Inbox</span>
          </button>
          <button className={`tab-item ${tab === 'brain' ? 'active' : ''}`} onClick={() => setTab('brain')}>
            <Activity {...ICON_PROPS} />
            <span>Brain</span>
          </button>
          <button className={`tab-item ${tab === 'specs' ? 'active' : ''}`} onClick={() => setTab('specs')}>
            <FileText {...ICON_PROPS} />
            <span>Specs</span>
            {openConflictCount > 0 && <span className="tab-badge">{openConflictCount}</span>}
          </button>
          <button className={`tab-item ${tab === 'sandbox' ? 'active' : ''}`} onClick={() => setTab('sandbox')}>
            <GitPullRequest {...ICON_PROPS} />
            <span>Sandbox</span>
            {openPrCount > 0 && <span className="tab-badge">{openPrCount}</span>}
          </button>
          <button className={`tab-item ${tab === 'knowledge' ? 'active' : ''}`} onClick={() => setTab('knowledge')}>
            <BookOpen {...ICON_PROPS} />
            <span>Knowledge</span>
          </button>
        </nav>
      </div>

      <div className="workspace">
        <aside className="sidebar">
          <div className="sidebar-header">
            <h2 className="section-heading">Cases ({cases.length})</h2>
            <button className="btn btn-tonal" onClick={() => refreshAll(selectedCaseId)}>
              Refresh
            </button>
          </div>

          <div className="case-list">
            {cases.length === 0 && (
              <div className="empty-state">No cases yet. Submit an issue or pick a sample scenario.</div>
            )}
            {cases.map((c) => (
              <button
                key={c.id}
                className={`case-row ${c.id === selectedCaseId ? 'selected' : ''}`}
                onClick={() => refreshAll(c.id)}
              >
                <div className="between" style={{ width: '100%' }}>
                  <span style={{ fontSize: 12, fontWeight: 600 }}>{c.case_key}</span>
                  <span className={statusPillClass(c.status)}>{c.status}</span>
                </div>
                <div className="case-row-title">{c.title}</div>
                <div className="between meta-text" style={{ width: '100%' }}>
                  <span>{c.current_category}</span>
                  <span>{Math.round((c.classification_confidence || 0) * 100)}%</span>
                </div>
              </button>
            ))}
          </div>
        </aside>

        <main className="main-pane">
          {error && (
            <div className="alert-banner" role="alert">
              <AlertTriangle {...ICON_PROPS} />
              <span>{error}</span>
            </div>
          )}

          {tab === 'inbox' && (
            <>
              <section className="surface-card">
                <div className="card-title-row">
                  <div>
                    <h3 className="card-title">Report an issue or product need</h3>
                    <p className="card-subtitle">
                      Describe the problem in plain language. The agent investigates telemetry before asking follow-ups.
                    </p>
                  </div>
                </div>

                <textarea
                  rows={2}
                  placeholder="e.g., The collection dashboard is showing incorrect numbers..."
                  value={newCaseInput}
                  onChange={(e) => setNewCaseInput(e.target.value)}
                />

                <div className="between" style={{ marginTop: 12 }}>
                  <details className="disclosure" style={{ marginTop: 0 }}>
                    <summary>Try mandatory scenario examples</summary>
                    <div className="preset-grid" style={{ marginTop: 8 }}>
                      {SAMPLE_SCENARIOS.map((sc) => (
                        <button
                          key={sc.label}
                          className="btn btn-tonal"
                          disabled={busy}
                          onClick={() => handleCreateCase(sc.text)}
                        >
                          <Play {...ICON_PROPS} /> {sc.label}
                        </button>
                      ))}
                    </div>
                  </details>

                  <button
                    className="btn btn-primary"
                    disabled={busy || !newCaseInput.trim()}
                    onClick={() => handleCreateCase(newCaseInput)}
                  >
                    <Send {...ICON_PROPS} /> Submit case
                  </button>
                </div>
              </section>

              {activeCase ? (
                <section className="surface-card">
                  <div className="card-title-row">
                    <div>
                      <h3 className="card-title">
                        {activeCase.case_key} · {activeCase.title}
                      </h3>
                      <div className="row" style={{ marginTop: 8 }}>
                        <span className={statusPillClass(activeCase.status)}>{activeCase.status}</span>
                        <span className="pill">{activeCase.current_category}</span>
                        <span className="pill">{activeCase.tokens_used} tokens</span>
                        <span className="pill">${activeCase.cost_usd}</span>
                      </div>
                    </div>

                    <div className="row">
                      <button className="btn" disabled={busy} onClick={() => handleValidateResolution(true)}>
                        <CheckCircle2 {...ICON_PROPS} /> Confirm resolved
                      </button>
                      <button
                        className="btn btn-danger-outline"
                        disabled={busy}
                        onClick={() => handleValidateResolution(false)}
                      >
                        <AlertTriangle {...ICON_PROPS} /> Reopen
                      </button>
                    </div>
                  </div>

                  <div className="thread-stream">
                    {(detail?.messages || []).map((m: any) => (
                      <div key={m.id} className={`bubble ${m.sender_type === 'user' ? 'bubble-user' : 'bubble-agent'}`}>
                        <div className="bubble-meta">
                          <strong>
                            {m.sender_id} · {m.sender_role}
                          </strong>
                          <span>Thread #{m.thread_id}</span>
                        </div>
                        {m.content}
                      </div>
                    ))}
                  </div>

                  <div className="subgroup">
                    <div className="row" style={{ marginBottom: 10 }}>
                      <label htmlFor="thread-topic" className="meta-text">
                        Thread topic
                      </label>
                      <input
                        id="thread-topic"
                        value={threadTopic}
                        onChange={(e) => setThreadTopic(e.target.value)}
                        style={{ width: 200 }}
                      />
                      <span className="meta-text">
                        Switch Persona above to simulate multi-stakeholder threads
                      </span>
                    </div>
                    <textarea
                      rows={2}
                      placeholder={`Reply as ${persona.id} (${persona.role})...`}
                      value={replyInput}
                      onChange={(e) => setReplyInput(e.target.value)}
                    />
                    <div className="row" style={{ justifyContent: 'flex-end', marginTop: 10 }}>
                      <button
                        className="btn btn-primary"
                        disabled={busy || !replyInput.trim()}
                        onClick={handleSendReply}
                      >
                        <Send {...ICON_PROPS} /> Send message
                      </button>
                    </div>
                  </div>
                </section>
              ) : (
                <section className="surface-card empty-state">
                  Select a case from the sidebar or submit a new issue above to inspect the agent workflow.
                </section>
              )}
            </>
          )}

          {tab === 'brain' && (
            activeCase ? (
              <div className="grid-2">
                <section className="surface-card">
                  <div className="card-title-row">
                    <h3 className="card-title">Case belief state</h3>
                  </div>
                  <div className="subgroup">
                    <div className="section-heading" style={{ marginBottom: 6 }}>Known facts</div>
                    <ul style={{ margin: 0, paddingLeft: 18 }}>
                      {(activeCase.belief_state?.known_facts || []).map((f: string, i: number) => (
                        <li key={i}>{f}</li>
                      ))}
                    </ul>
                  </div>
                  <div className="subgroup">
                    <div className="section-heading" style={{ marginBottom: 6 }}>Open unknowns</div>
                    <ul style={{ margin: 0, paddingLeft: 18 }}>
                      {(activeCase.belief_state?.open_unknowns || []).length === 0 ? (
                        <li className="meta-text">None remaining</li>
                      ) : (
                        (activeCase.belief_state?.open_unknowns || []).map((u: string, i: number) => (
                          <li key={i}>{u}</li>
                        ))
                      )}
                    </ul>
                  </div>
                  <div className="subgroup">
                    <div className="section-heading" style={{ marginBottom: 6 }}>Assumptions challenged</div>
                    <ul style={{ margin: 0, paddingLeft: 18 }}>
                      {(activeCase.belief_state?.assumptions_detected || []).length === 0 ? (
                        <li className="meta-text">No unverified assumptions flagged</li>
                      ) : (
                        (activeCase.belief_state?.assumptions_detected || []).map((a: string, i: number) => (
                          <li key={i}>{a}</li>
                        ))
                      )}
                    </ul>
                  </div>
                </section>

                <section className="surface-card">
                  <div className="card-title-row">
                    <h3 className="card-title">Classification revisions</h3>
                  </div>
                  <div className="divider-list">
                    {(detail?.classification_revisions || []).map((r: any) => (
                      <div key={r.id} className="divider-row">
                        <div className="between">
                          <span className="pill">{r.category} · {Math.round(r.confidence * 100)}%</span>
                          <span className="meta-text">via {r.triggered_by}</span>
                        </div>
                        <div style={{ marginTop: 6 }}>{r.reasoning}</div>
                        <div className="meta-text" style={{ marginTop: 4 }}>
                          Evidence: {(r.evidence_refs || []).join(', ')}
                        </div>
                      </div>
                    ))}
                  </div>
                </section>

                <section className="surface-card">
                  <div className="card-title-row">
                    <h3 className="card-title">Immutable audit trail</h3>
                  </div>
                  <div className="divider-list">
                    {(detail?.audit_events || []).map((a: any) => (
                      <div key={a.id} className="divider-row">
                        <div className="between meta-text">
                          <strong>{a.event_type}</strong>
                          <span>{a.actor_id} ({a.actor_role})</span>
                        </div>
                        <div style={{ marginTop: 4 }}>{a.summary}</div>
                      </div>
                    ))}
                  </div>
                </section>

                <section className="surface-card">
                  <div className="card-title-row">
                    <h3 className="card-title">Model telemetry and cost</h3>
                  </div>
                  <div className="divider-list">
                    {(detail?.telemetry_spans || []).map((s: any) => (
                      <div key={s.id} className="divider-row">
                        <div className="between">
                          <strong>{s.operation}</strong>
                          <span className="pill">{s.provider} · {s.tier}</span>
                        </div>
                        <div className="meta-text" style={{ marginTop: 4 }}>
                          {s.model} · {s.input_tokens} in / {s.output_tokens} out · ${s.cost_usd} · {s.latency_ms} ms
                        </div>
                      </div>
                    ))}
                  </div>
                </section>
              </div>
            ) : (
              <section className="surface-card empty-state">
                Select or create a case in Inbox to inspect its reasoning trace, belief state, and telemetry.
              </section>
            )
          )}

          {tab === 'specs' && (
            <section className="surface-card">
              <div className="card-title-row">
                <div>
                  <h3 className="card-title">Claim-locked PRD studio</h3>
                  <p className="card-subtitle">
                    Agreed requirements are protected at the claim level so conflicting inputs never overwrite decisions silently.
                  </p>
                </div>
                {prdData?.prd && (
                  <button
                    className="btn btn-primary"
                    disabled={busy || prdData.prd.status === 'conflict_paused' || prdData.prd.status === 'approved'}
                    onClick={() => handleApprovePrd(prdData.prd.id)}
                  >
                    Approve PRD &amp; create tickets
                  </button>
                )}
              </div>

              {!prdData?.prd ? (
                <div className="empty-state">
                  No product requirement document exists for this case yet. Try “AI productivity” or “Retry policy PRD” in Inbox.
                </div>
              ) : (
                <>
                  <div className="subgroup">
                    <div className="between">
                      <strong>{prdData.prd.title}</strong>
                      <div className="row">
                        <span className="pill">v{prdData.prd.version}</span>
                        <span className={statusPillClass(prdData.prd.status)}>{prdData.prd.status}</span>
                      </div>
                    </div>
                    <p className="card-subtitle">{prdData.prd.summary}</p>
                  </div>

                  {(prdData.conflicts || []).map((cf: any) => (
                    <div
                      key={cf.id}
                      className="subgroup"
                      style={{
                        marginTop: 14,
                        background: cf.resolution_status === 'open' ? 'var(--color-danger-bg)' : 'var(--color-success-bg)',
                      }}
                    >
                      <div className="between">
                        <strong style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                          <ShieldAlert {...ICON_PROPS} /> Stakeholder conflict #{cf.id}
                        </strong>
                        <span className={statusPillClass(cf.resolution_status === 'open' ? 'conflicted' : 'resolved')}>
                          {cf.resolution_status}
                        </span>
                      </div>
                      <div style={{ marginTop: 8 }}>
                        <strong>Incoming ({cf.incoming_stakeholder_id}):</strong> {cf.incoming_statement}
                      </div>
                      <div className="meta-text" style={{ marginTop: 4 }}>{cf.conflict_reason}</div>
                      {cf.policy_impact && (
                        <div className="pill pill-danger" style={{ marginTop: 8 }}>{cf.policy_impact}</div>
                      )}
                      {cf.resolution_status === 'open' && (
                        <div className="row" style={{ marginTop: 12 }}>
                          <button
                            className="btn btn-primary"
                            disabled={busy}
                            onClick={() => handleArbitrateConflict(cf.id, 'keep_existing')}
                          >
                            Keep locked claim
                          </button>
                          <button
                            className="btn"
                            disabled={busy}
                            onClick={() => handleArbitrateConflict(cf.id, 'merge')}
                          >
                            Merge compromise
                          </button>
                          <button
                            className="btn btn-danger-outline"
                            disabled={busy}
                            onClick={() => handleArbitrateConflict(cf.id, 'replace')}
                          >
                            Replace existing
                          </button>
                        </div>
                      )}
                    </div>
                  ))}

                  <div style={{ marginTop: 20 }}>
                    <h4 className="section-heading" style={{ marginBottom: 8 }}>Atomic PRD claims</h4>
                    <div className="divider-list">
                      {(prdData.claims || []).map((c: any) => (
                        <div key={c.id} className="divider-row">
                          <div className="between">
                            <div className="row">
                              <strong>{c.claim_code}</strong>
                              <span className="pill">{c.section}</span>
                              <span className={statusPillClass(c.status)}>{c.status}</span>
                              <span className="meta-text">Owner: {c.stakeholder_id}</span>
                            </div>
                            {c.status !== 'locked' && c.status !== 'superseded' && (
                              <button className="btn" disabled={busy} onClick={() => handleLockClaim(c.id, 'locked')}>
                                <Lock {...ICON_PROPS} /> Lock decision
                              </button>
                            )}
                          </div>
                          <div style={{ marginTop: 6 }}>{c.statement}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                </>
              )}
            </section>
          )}

          {tab === 'sandbox' && (
            <div className="grid-2">
              <section className="surface-card">
                <div className="card-title-row">
                  <div>
                    <h3 className="card-title">Sandbox pull requests</h3>
                    <p className="card-subtitle">Isolated Git branches verified by pytest awaiting engineer review</p>
                  </div>
                </div>
                {prs.length === 0 ? (
                  <div className="empty-state">
                    No sandbox pull requests opened yet. Submit “Collection bug” in Inbox to trigger an autonomous fix.
                  </div>
                ) : (
                  <div className="divider-list">
                    {prs.map((pr) => (
                      <div key={pr.id} className="divider-row">
                        <div className="between">
                          <strong>PR #{pr.id} · {pr.title}</strong>
                          <span className={statusPillClass(pr.status)}>{pr.status}</span>
                        </div>
                        <div className="meta-text" style={{ marginTop: 4 }}>
                          {pr.branch_name} -&gt; {pr.base_branch}
                        </div>

                        <details className="disclosure">
                          <summary>Inspect patch diff &amp; pytest verification</summary>
                          <pre className="code-surface">{pr.diff_text}</pre>
                          <pre className="code-surface">{pr.test_summary}</pre>
                        </details>

                        {pr.status === 'open_review' && (
                          <div className="row" style={{ marginTop: 10 }}>
                            <button
                              className="btn btn-primary"
                              disabled={busy}
                              onClick={() => handlePrReview(pr.id, 'approve_merge')}
                            >
                              Approve &amp; merge
                            </button>
                            <button
                              className="btn btn-danger-outline"
                              disabled={busy}
                              onClick={() => handlePrReview(pr.id, 'reject')}
                            >
                              Reject &amp; record feedback
                            </button>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section className="surface-card">
                <div className="card-title-row">
                  <div>
                    <h3 className="card-title">Investigations &amp; engineering tickets</h3>
                    <p className="card-subtitle">Root-cause dossiers, failed-fix rollbacks, and tracked tasks</p>
                  </div>
                </div>

                {investigations.length === 0 && tickets.length === 0 ? (
                  <div className="empty-state">No investigations or tickets recorded yet.</div>
                ) : (
                  <>
                    <div className="divider-list">
                      {investigations.map((inv) => (
                        <div key={inv.id} className="divider-row">
                          <div className="between">
                            <strong>Investigation #{inv.id} (Case #{inv.case_id})</strong>
                            <span className={statusPillClass(inv.status)}>{inv.status}</span>
                          </div>
                          <div style={{ marginTop: 6 }}>{inv.root_cause}</div>
                          {inv.escalation_dossier?.failing_test_output && (
                            <details className="disclosure">
                              <summary>Inspect escalation dossier &amp; failing test trace</summary>
                              <pre className="code-surface">{inv.escalation_dossier.failing_test_output}</pre>
                            </details>
                          )}
                        </div>
                      ))}
                    </div>

                    {tickets.length > 0 && (
                      <div style={{ marginTop: 18 }}>
                        <h4 className="section-heading" style={{ marginBottom: 6 }}>Tracked tickets</h4>
                        <div className="divider-list">
                          {tickets.map((t) => (
                            <div key={t.id} className="divider-row">
                              <div className="between">
                                <strong>{t.ticket_key} · {t.title}</strong>
                                <span className={statusPillClass(t.status)}>{t.status}</span>
                              </div>
                              <div className="meta-text" style={{ marginTop: 4 }}>{t.description}</div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </>
                )}
              </section>
            </div>
          )}

          {tab === 'knowledge' && (
            <div className="grid-2">
              <section className="surface-card">
                <div className="card-title-row">
                  <div>
                    <h3 className="card-title">Knowledge base</h3>
                    <p className="card-subtitle">Authority-ranked policies, product docs, and learned corrections</p>
                  </div>
                </div>

                <div className="row" style={{ marginBottom: 14 }}>
                  <input
                    aria-label="Search knowledge base"
                    placeholder="Search policies, resolved bugs, lessons..."
                    value={kbSearch}
                    onChange={(e) => setKbSearch(e.target.value)}
                    style={{ flex: 1 }}
                  />
                  <button className="btn btn-primary" onClick={() => refreshAll(selectedCaseId)}>
                    Search
                  </button>
                </div>

                <div className="divider-list">
                  {knowledge.map((k) => (
                    <div key={k.doc_key} className="divider-row">
                      <div className="between">
                        <strong>{k.doc_key} · {k.title}</strong>
                        <span className={statusPillClass(k.status)}>Tier {k.authority_tier} · {k.status}</span>
                      </div>
                      <div style={{ marginTop: 6 }}>{k.content}</div>
                      {k.warning && (
                        <div className="pill pill-warning" style={{ marginTop: 6 }}>{k.warning}</div>
                      )}
                    </div>
                  ))}
                </div>

                {feedbackList.length > 0 && (
                  <div style={{ marginTop: 18 }}>
                    <h4 className="section-heading" style={{ marginBottom: 6 }}>
                      Continuous learning lessons ({feedbackList.length})
                    </h4>
                    <div className="divider-list">
                      {feedbackList.map((f) => (
                        <div key={f.id} className="divider-row">
                          <strong>{f.feedback_type}</strong> · {f.corrected_by}
                          <div className="meta-text" style={{ marginTop: 4 }}>{f.lesson_extracted}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </section>

              <section className="surface-card">
                <div className="card-title-row">
                  <div>
                    <h3 className="card-title">AI evaluation benchmark</h3>
                    <p className="card-subtitle">Deterministic invariants, RBAC checks, and scenario assertions</p>
                  </div>
                  <button className="btn btn-primary" disabled={busy} onClick={handleRunEvals}>
                    <Play {...ICON_PROPS} /> Run 12-case eval
                  </button>
                </div>

                {telemetry && (
                  <div className="row" style={{ marginBottom: 14 }}>
                    <span className="pill">{telemetry.total_calls} LLM calls</span>
                    <span className="pill">Avg {telemetry.avg_latency_ms} ms</span>
                    <span className="pill">Total ${telemetry.total_cost_usd}</span>
                  </div>
                )}

                {evalReport?.summary ? (
                  <>
                    <div className="subgroup">
                      <div className="between">
                        <strong>
                          Passed {evalReport.summary.passed}/{evalReport.summary.total} ({evalReport.summary.pass_rate_pct}%)
                        </strong>
                        <span className="pill pill-success">
                          Score {evalReport.summary.avg_rubric_score_5} / 5.0
                        </span>
                      </div>
                      <div className="meta-text" style={{ marginTop: 4 }}>
                        Duration: {evalReport.summary.total_duration_ms} ms · Provider: {evalReport.summary.provider}
                      </div>
                    </div>

                    <div className="divider-list" style={{ marginTop: 8 }}>
                      {(evalReport.results || []).map((r: any) => (
                        <div key={r.id} className="divider-row">
                          <div className="between">
                            <strong>{r.id} · {r.name}</strong>
                            <span className={statusPillClass(r.passed ? 'approved' : 'rejected')}>
                              {r.passed ? 'PASS' : 'FAIL'} · {r.rubric_score}/5
                            </span>
                          </div>
                          <div className="meta-text" style={{ marginTop: 4 }}>
                            {r.details} · {r.latency_ms} ms
                          </div>
                        </div>
                      ))}
                    </div>
                  </>
                ) : (
                  <div className="empty-state">
                    Run the 12-case evaluation suite (as Engineer or Compliance Admin) to view benchmark results.
                  </div>
                )}
              </section>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
