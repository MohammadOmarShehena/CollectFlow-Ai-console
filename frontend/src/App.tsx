import { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Bot,
  BookOpen,
  CheckCircle2,
  FlaskConical,
  GitPullRequest,
  Lock,
  MessageSquare,
  Play,
  RefreshCw,
  ShieldAlert,
  Wrench,
} from 'lucide-react';
import { apiFetch, PERSONAS, Persona } from './api';

type TabKey = 'chat' | 'brain' | 'prd' | 'engineering' | 'knowledge';

const QUICK_SCENARIOS = [
  { label: 'S1: Dashboard Bug', text: 'The collection dashboard is showing incorrect numbers.' },
  { label: 'S2: AI Productivity', text: 'We need AI to improve agent productivity.' },
  { label: 'S3: 7 PM Call Block', text: 'The system is not allowing agents to call customers after 7 PM. Please fix this.' },
  { label: 'S4: Retry Policy PRD', text: 'We need configurable auto-dialer retry rules: 2 hour cooldown and max 3 attempts per day.' },
  { label: 'S5: Report Export Bug', text: 'Settlement report export totals and tenant cache have errors.' },
  { label: 'Ops: WhatsApp Failing', text: 'Customers are not receiving WhatsApp messages.' },
];

export default function App() {
  const [tab, setTab] = useState<TabKey>('chat');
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
          notes: 'Approved via PRD Studio',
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
    let feedback = 'Looks good and tests pass';
    if (decision === 'reject') {
      feedback = window.prompt('Provide rejection reason (stored as Continuous Learning lesson):') || 'Patch needs rework';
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
      ? 'Verified resolved in production workflow.'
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

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <Bot size={20} color="#5b8cff" />
          <span>CollectFlow Autonomous AI Product &amp; Engineering Platform</span>
        </div>
        <div className="row">
          <span className="small">Active Persona (RBAC):</span>
          <select
            value={persona.id}
            onChange={(e) => {
              const p = PERSONAS.find((x) => x.id === e.target.value);
              if (p) setPersona(p);
            }}
          >
            {PERSONAS.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label} — [{p.role}]
              </option>
            ))}
          </select>
          <button className="btn" onClick={handleOwnershipSweep} disabled={busy}>
            <RefreshCw size={14} /> Run Ownership Sweep
          </button>
        </div>
      </header>

      <nav className="tabs">
        <button className={`tab-btn ${tab === 'chat' ? 'active' : ''}`} onClick={() => setTab('chat')}>
          <MessageSquare size={15} /> Intake &amp; Threads
        </button>
        <button className={`tab-btn ${tab === 'brain' ? 'active' : ''}`} onClick={() => setTab('brain')}>
          <Activity size={15} /> Case Brain &amp; Audit
        </button>
        <button className={`tab-btn ${tab === 'prd' ? 'active' : ''}`} onClick={() => setTab('prd')}>
          <Lock size={15} /> PRD Studio &amp; Conflicts
        </button>
        <button className={`tab-btn ${tab === 'engineering' ? 'active' : ''}`} onClick={() => setTab('engineering')}>
          <GitPullRequest size={15} /> Engineering Sandbox &amp; PRs
        </button>
        <button className={`tab-btn ${tab === 'knowledge' ? 'active' : ''}`} onClick={() => setTab('knowledge')}>
          <FlaskConical size={15} /> Knowledge, Learning &amp; Evals
        </button>
      </nav>

      <div className="workspace">
        <aside className="sidebar">
          <div className="between">
            <strong style={{ fontSize: 13 }}>Cases ({cases.length})</strong>
            <button className="btn" onClick={() => refreshAll(selectedCaseId)}>Refresh</button>
          </div>
          {cases.map((c) => (
            <div
              key={c.id}
              className={`case-item ${c.id === selectedCaseId ? 'selected' : ''}`}
              onClick={() => refreshAll(c.id)}
            >
              <div className="between">
                <strong style={{ fontSize: 12 }}>{c.case_key}</strong>
                <span className={`badge ${c.status === 'escalated' || c.status === 'conflict_paused' ? 'bug' : c.status === 'closed' ? 'ok' : 'info'}`}>
                  {c.status}
                </span>
              </div>
              <div style={{ fontSize: 13 }}>{c.title}</div>
              <div className="between small">
                <span>{c.current_category}</span>
                <span>{Math.round((c.classification_confidence || 0) * 100)}%</span>
              </div>
            </div>
          ))}
        </aside>

        <main className="main-pane">
          {error && <div className="error-banner">{error}</div>}

          {tab === 'chat' && (
            <>
              <div className="card">
                <h3>Report a New Issue or Requirement</h3>
                <div className="row" style={{ marginBottom: 10 }}>
                  {QUICK_SCENARIOS.map((sc) => (
                    <button key={sc.label} className="btn" disabled={busy} onClick={() => handleCreateCase(sc.text)}>
                      <Play size={12} /> {sc.label}
                    </button>
                  ))}
                </div>
                <div className="row">
                  <textarea
                    rows={2}
                    placeholder="Describe any problem in natural language..."
                    value={newCaseInput}
                    onChange={(e) => setNewCaseInput(e.target.value)}
                  />
                  <button className="btn primary" disabled={busy || !newCaseInput.trim()} onClick={() => handleCreateCase(newCaseInput)}>
                    Submit Case as {persona.id}
                  </button>
                </div>
              </div>

              {activeCase && (
                <div className="card">
                  <div className="between" style={{ marginBottom: 12 }}>
                    <div>
                      <strong style={{ fontSize: 16 }}>{activeCase.case_key}: {activeCase.title}</strong>
                      <div className="row" style={{ marginTop: 6 }}>
                        <span className="badge info">Category: {activeCase.current_category}</span>
                        <span className="badge purple">Status: {activeCase.status}</span>
                        <span className="badge">Tokens: {activeCase.tokens_used}</span>
                        <span className="badge">Cost: ${activeCase.cost_usd}</span>
                      </div>
                    </div>
                    <div className="row">
                      <button className="btn success" disabled={busy} onClick={() => handleValidateResolution(true)}>
                        <CheckCircle2 size={14} /> Confirm Resolved
                      </button>
                      <button className="btn danger" disabled={busy} onClick={() => handleValidateResolution(false)}>
                        <AlertTriangle size={14} /> Reopen (Unsuccessful)
                      </button>
                    </div>
                  </div>

                  <div>
                    {(detail?.messages || []).map((m: any) => (
                      <div key={m.id} className={`msg ${m.sender_type === 'user' ? 'user' : 'agent'}`}>
                        <div className="between small" style={{ marginBottom: 4 }}>
                          <strong>{m.sender_id} ({m.sender_role})</strong>
                          <span>Thread #{m.thread_id}</span>
                        </div>
                        {m.content}
                      </div>
                    ))}
                  </div>

                  <div style={{ marginTop: 12 }}>
                    <div className="row" style={{ marginBottom: 8 }}>
                      <span className="small">Thread Topic:</span>
                      <input
                        value={threadTopic}
                        onChange={(e) => setThreadTopic(e.target.value)}
                        style={{ width: 200 }}
                      />
                      <span className="small">(Switch persona above to simulate multi-stakeholder conflict!)</span>
                    </div>
                    <textarea
                      rows={2}
                      placeholder={`Reply as ${persona.id} (${persona.role})...`}
                      value={replyInput}
                      onChange={(e) => setReplyInput(e.target.value)}
                    />
                    <div style={{ marginTop: 8 }}>
                      <button className="btn primary" disabled={busy || !replyInput.trim()} onClick={handleSendReply}>
                        Send Message
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </>
          )}

          {tab === 'brain' && activeCase && (
            <div className="grid-2">
              <div className="card">
                <h3>Case Belief State (Dynamic Memory)</h3>
                <p className="small">Known Facts</p>
                <ul>{(activeCase.belief_state?.known_facts || []).map((f: string, i: number) => <li key={i}>{f}</li>)}</ul>
                <p className="small">Open Unknowns</p>
                <ul>{(activeCase.belief_state?.open_unknowns || []).map((u: string, i: number) => <li key={i}>{u}</li>)}</ul>
                <p className="small">Assumptions Challenged</p>
                <ul>{(activeCase.belief_state?.assumptions_detected || []).map((a: string, i: number) => <li key={i}>{a}</li>)}</ul>
              </div>

              <div className="card">
                <h3>Classification Revision History</h3>
                {(detail?.classification_revisions || []).map((r: any) => (
                  <div key={r.id} className="msg agent">
                    <div className="between">
                      <span className="badge info">{r.category} ({Math.round(r.confidence * 100)}%)</span>
                      <span className="small">via {r.triggered_by}</span>
                    </div>
                    <div style={{ marginTop: 6 }}>{r.reasoning}</div>
                    <div className="small" style={{ marginTop: 4 }}>Evidence: {(r.evidence_refs || []).join(', ')}</div>
                  </div>
                ))}
              </div>

              <div className="card">
                <h3>Immutable Audit Log</h3>
                {(detail?.audit_events || []).map((a: any) => (
                  <div key={a.id} className="msg agent">
                    <div className="between small">
                      <strong>{a.event_type}</strong>
                      <span>{a.actor_id} ({a.actor_role})</span>
                    </div>
                    <div>{a.summary}</div>
                  </div>
                ))}
              </div>

              <div className="card">
                <h3>LLM Telemetry &amp; Cost Awareness</h3>
                {(detail?.telemetry_spans || []).map((s: any) => (
                  <div key={s.id} className="msg agent">
                    <div className="between">
                      <strong>{s.operation}</strong>
                      <span className="badge">{s.provider} / {s.tier}</span>
                    </div>
                    <div className="small">Model: {s.model} | In: {s.input_tokens} | Out: {s.output_tokens} | Cost: ${s.cost_usd} | {s.latency_ms}ms</div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {tab === 'prd' && (
            <div className="card">
              <h3>Claim-Locked PRD Studio &amp; Conflict Arbitration</h3>
              {!prdData?.prd ? (
                <p className="small">No PRD generated for this case yet. Try Scenario 2 or Scenario 4!</p>
              ) : (
                <>
                  <div className="between" style={{ marginBottom: 12 }}>
                    <div>
                      <strong>{prdData.prd.title}</strong> <span className="badge info">v{prdData.prd.version}</span>{' '}
                      <span className={`badge ${prdData.prd.status === 'conflict_paused' ? 'bug' : 'ok'}`}>{prdData.prd.status}</span>
                      <div className="small" style={{ marginTop: 4 }}>{prdData.prd.summary}</div>
                    </div>
                    <button
                      className="btn success"
                      disabled={busy || prdData.prd.status === 'conflict_paused' || prdData.prd.status === 'approved'}
                      onClick={() => handleApprovePrd(prdData.prd.id)}
                    >
                      Approve PRD &amp; Spawn Engineering Tickets
                    </button>
                  </div>

                  {(prdData.conflicts || []).map((cf: any) => (
                    <div key={cf.id} className="card" style={{ borderColor: cf.resolution_status === 'open' ? '#ef4444' : '#22c55e', marginBottom: 12 }}>
                      <h4><ShieldAlert size={16} color="#ef4444" /> Stakeholder Conflict #{cf.id} [{cf.resolution_status}]</h4>
                      <div><strong>Incoming ({cf.incoming_stakeholder_id}):</strong> {cf.incoming_statement}</div>
                      <div className="small" style={{ marginTop: 4 }}>{cf.conflict_reason}</div>
                      {cf.policy_impact && <div className="badge bug" style={{ marginTop: 6 }}>{cf.policy_impact}</div>}
                      {cf.resolution_status === 'open' && (
                        <div className="row" style={{ marginTop: 10 }}>
                          <button className="btn primary" disabled={busy} onClick={() => handleArbitrateConflict(cf.id, 'keep_existing')}>
                            Keep Existing Locked Claim
                          </button>
                          <button className="btn danger" disabled={busy} onClick={() => handleArbitrateConflict(cf.id, 'replace')}>
                            Replace with Incoming
                          </button>
                          <button className="btn" disabled={busy} onClick={() => handleArbitrateConflict(cf.id, 'merge')}>
                            Merge Custom Compromise
                          </button>
                        </div>
                      )}
                    </div>
                  ))}

                  <h4>Atomic PRD Claims (Protected Against Silent Overwrite)</h4>
                  {(prdData.claims || []).map((c: any) => (
                    <div key={c.id} className="msg agent">
                      <div className="between">
                        <div>
                          <strong>{c.claim_code}</strong> <span className="badge">{c.section}</span>{' '}
                          <span className={`badge ${c.status === 'conflicted' ? 'bug' : c.status === 'locked' ? 'ok' : 'info'}`}>
                            {c.status}
                          </span>
                        </div>
                        <div className="row">
                          <span className="small">Owner: {c.stakeholder_id}</span>
                          {c.status !== 'locked' && c.status !== 'superseded' && (
                            <button className="btn" disabled={busy} onClick={() => handleLockClaim(c.id, 'locked')}>
                              <Lock size={12} /> Lock Decision
                            </button>
                          )}
                        </div>
                      </div>
                      <div style={{ marginTop: 6 }}>{c.statement}</div>
                    </div>
                  ))}
                </>
              )}
            </div>
          )}

          {tab === 'engineering' && (
            <div className="grid-2">
              <div className="card">
                <h3><GitPullRequest size={16} /> Sandbox Pull Requests</h3>
                {prs.length === 0 && <p className="small">No PRs yet. Run Scenario 1 to see an autonomous sandbox PR.</p>}
                {prs.map((pr) => (
                  <div key={pr.id} className="msg agent">
                    <div className="between">
                      <strong>PR #{pr.id}: {pr.title}</strong>
                      <span className={`badge ${pr.status === 'approved_merged' ? 'ok' : pr.status === 'rejected' ? 'bug' : 'warn'}`}>
                        {pr.status}
                      </span>
                    </div>
                    <div className="small">Branch: {pr.branch_name} -&gt; {pr.base_branch}</div>
                    <pre className="codebox">{pr.diff_text}</pre>
                    <pre className="codebox">{pr.test_summary}</pre>
                    {pr.status === 'open_review' && (
                      <div className="row">
                        <button className="btn success" disabled={busy} onClick={() => handlePrReview(pr.id, 'approve_merge')}>
                          Approve &amp; Merge to Main
                        </button>
                        <button className="btn danger" disabled={busy} onClick={() => handlePrReview(pr.id, 'reject')}>
                          Reject &amp; Teach AI
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>

              <div className="card">
                <h3><Wrench size={16} /> Investigation Dossiers &amp; Tickets</h3>
                {investigations.map((inv) => (
                  <div key={inv.id} className="msg agent">
                    <div className="between">
                      <strong>Investigation #{inv.id} (Case #{inv.case_id})</strong>
                      <span className={`badge ${inv.status === 'escalated' ? 'bug' : 'ok'}`}>{inv.status}</span>
                    </div>
                    <div><strong>Root Cause:</strong> {inv.root_cause}</div>
                    {inv.escalation_dossier?.failing_test_output && (
                      <pre className="codebox">{inv.escalation_dossier.failing_test_output}</pre>
                    )}
                  </div>
                ))}
                <h4 style={{ marginTop: 14 }}>Tracked Tickets</h4>
                {tickets.map((t) => (
                  <div key={t.id} className="msg agent">
                    <div className="between">
                      <strong>{t.ticket_key}: {t.title}</strong>
                      <span className={`badge ${t.status === 'blocked' ? 'bug' : t.status === 'done' ? 'ok' : 'info'}`}>{t.status}</span>
                    </div>
                    <div className="small">{t.description}</div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {tab === 'knowledge' && (
            <div className="grid-2">
              <div className="card">
                <h3><BookOpen size={16} /> Knowledge Base (Authority Precedence)</h3>
                <div className="row" style={{ marginBottom: 10 }}>
                  <input
                    placeholder="Search policies, resolved bugs, lessons..."
                    value={kbSearch}
                    onChange={(e) => setKbSearch(e.target.value)}
                    style={{ flex: 1 }}
                  />
                  <button className="btn primary" onClick={() => refreshAll(selectedCaseId)}>Search</button>
                </div>
                {knowledge.map((k) => (
                  <div key={k.doc_key} className="msg agent">
                    <div className="between">
                      <strong>{k.doc_key}: {k.title}</strong>
                      <span className={`badge ${k.status === 'deprecated' ? 'warn' : 'ok'}`}>Tier {k.authority_tier} · {k.status}</span>
                    </div>
                    <div style={{ marginTop: 4 }}>{k.content}</div>
                    {k.warning && <div className="badge warn" style={{ marginTop: 6 }}>{k.warning}</div>}
                  </div>
                ))}

                <h4 style={{ marginTop: 14 }}>Continuous Learning Lessons ({feedbackList.length})</h4>
                {feedbackList.map((f) => (
                  <div key={f.id} className="msg agent">
                    <strong>{f.feedback_type}</strong> by {f.corrected_by}: {f.lesson_extracted}
                  </div>
                ))}
              </div>

              <div className="card">
                <div className="between" style={{ marginBottom: 10 }}>
                  <h3 style={{ margin: 0 }}><FlaskConical size={16} /> AI Evaluation Harness</h3>
                  <button className="btn primary" disabled={busy} onClick={handleRunEvals}>
                    <Play size={14} /> Run 12-Case Eval Suite
                  </button>
                </div>
                {telemetry && (
                  <div className="row" style={{ marginBottom: 10 }}>
                    <span className="badge">Total LLM Calls: {telemetry.total_calls}</span>
                    <span className="badge">Avg Latency: {telemetry.avg_latency_ms}ms</span>
                    <span className="badge">Cost: ${telemetry.total_cost_usd}</span>
                  </div>
                )}
                {evalReport?.summary ? (
                  <>
                    <div className="row" style={{ marginBottom: 10 }}>
                      <span className="badge ok">Passed: {evalReport.summary.passed}/{evalReport.summary.total} ({evalReport.summary.pass_rate_pct}%)</span>
                      <span className="badge info">Rubric: {evalReport.summary.avg_rubric_score_5}/5.0</span>
                      <span className="badge">Duration: {evalReport.summary.total_duration_ms}ms</span>
                    </div>
                    {(evalReport.results || []).map((r: any) => (
                      <div key={r.id} className="msg agent">
                        <div className="between">
                          <strong>{r.id}: {r.name}</strong>
                          <span className={`badge ${r.passed ? 'ok' : 'bug'}`}>{r.passed ? 'PASS' : 'FAIL'} ({r.rubric_score}/5)</span>
                        </div>
                        <div className="small">{r.details} · {r.latency_ms}ms</div>
                      </div>
                    ))}
                  </>
                ) : (
                  <p className="small">Click "Run 12-Case Eval Suite" (as Engineer or Compliance Admin) to execute benchmarks.</p>
                )}
              </div>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
