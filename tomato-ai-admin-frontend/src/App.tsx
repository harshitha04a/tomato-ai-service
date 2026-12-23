import { useCallback, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import {
  Activity, ArrowDownRight, ArrowUpRight, Bot, Boxes, Check, ChevronDown, CircleDollarSign,
  Clock3, Command, Cpu, Database, FileText, Gauge, GitBranch, KeyRound, LayoutDashboard,
  Menu, RefreshCw, Search, Settings, ShieldCheck, Sparkles, Workflow, X, Zap, MessageSquareText, TerminalSquare, Server, Radio
} from "lucide-react";
import {
  Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis,
  BarChart, Bar
} from "recharts";
import { api, post, getBaseUrl, getApiKey, setApiKey, getAdminKey, setAdminKey, type Dashboard, type Trace, type Template, type Version, type Dataset, type EvalRun } from "./api";

type Page = "overview" | "usage" | "providers" | "routing" | "admin" | "prompts" | "evaluations" | "traces" | "shadow" | "agent" | "playground" | "diagnostics" | "settings";
const nav: { id: Page; label: string; icon: typeof LayoutDashboard; group: string }[] = [
  { id: "overview", label: "Overview", icon: LayoutDashboard, group: "Workspace" },
  { id: "playground", label: "Gateway playground", icon: MessageSquareText, group: "Workspace" },
  { id: "usage", label: "Usage & spend", icon: CircleDollarSign, group: "Workspace" },
  { id: "providers", label: "Providers", icon: Boxes, group: "Control plane" },
  { id: "routing", label: "Routing policy", icon: GitBranch, group: "Control plane" },
  { id: "admin", label: "Platform admin", icon: KeyRound, group: "Control plane" },
  { id: "prompts", label: "Prompt registry", icon: FileText, group: "AI operations" },
  { id: "evaluations", label: "Evaluations", icon: Workflow, group: "AI operations" },
  { id: "traces", label: "Trace explorer", icon: Activity, group: "Observability" },
  { id: "shadow", label: "Shadow report", icon: Radio, group: "Observability" },
  { id: "agent", label: "Refund agent", icon: Bot, group: "AI operations" },
  { id: "diagnostics", label: "API test bench", icon: TerminalSquare, group: "Control plane" },
  { id: "settings", label: "Settings", icon: Settings, group: "Workspace" }
];
const fmt = (n?: number, digits = 0) => n == null ? "—" : n.toLocaleString("en-IN", { maximumFractionDigits: digits });
const money = (n?: number) => n == null ? "—" : `₹${fmt(n, 4)}`;
const date = (s?: string) => s ? new Date(s).toLocaleString() : "—";
type ModelOption = { value: string; label: string; kind: string };
const configuredModelOptions = (providers: string[]): ModelOption[] => [
  ...(providers.includes("groq") ? [{value:"groq/openai/gpt-oss-20b",label:"Groq · openai/gpt-oss-20b",kind:"Primary hosted provider · usage may be billed"}] : []),
  ...(providers.includes("gemini") ? [{value:"gemini/gemini-helium",label:"Gemini · gemini-helium",kind:"Free-tier quota · Google may use free-tier data to improve products"}] : []),
  ...(providers.includes("ollama") ? [{value:"ollama/qwen2.5:3b",label:"Ollama · qwen2.5:3b",kind:"Local development model"}] : []),
  ...(providers.includes("ollama") ? [{value:"ollama/llama3.2:3b",label:"Ollama · llama3.2:3b",kind:"Local development model"}] : []),
];

function App() {
  const [page, setPage] = useState<Page>("overview");
  const [mobileOpen, setMobileOpen] = useState(false);
  const [keyInput, setKeyInput] = useState("");
  const [connected, setConnected] = useState(false);
  const [health, setHealth] = useState<"checking" | "online" | "offline">("checking");
  const [dash, setDash] = useState<Dashboard | null>(null);
  const [traces, setTraces] = useState<Trace[]>([]);
  const [providers, setProviders] = useState<string[]>([]);
  const [templates, setTemplates] = useState<Template[]>([]);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [runs, setRuns] = useState<EvalRun[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [selectedTrace, setSelectedTrace] = useState<Trace | null>(null);
  const [traceSpans, setTraceSpans] = useState<Trace[]>([]);
  const [selectedEval, setSelectedEval] = useState<EvalRun | null>(null);
  const [evalDetail, setEvalDetail] = useState<EvalRun | null>(null);
  const [evalDetailLoading, setEvalDetailLoading] = useState(false);
  const [selectedTemplate, setSelectedTemplate] = useState<Template | null>(null);
  const [versions, setVersions] = useState<Version[]>([]);
  const [newTemplate, setNewTemplate] = useState({ name: "", description: "", variables: "" });
  const [newVersion, setNewVersion] = useState({ prompt_text: "", model_config_data: '{"temperature":0.2,"max_tokens":500}' });
  const [showTemplateForm, setShowTemplateForm] = useState(false);
  const [showVersionForm, setShowVersionForm] = useState(false);
  const [datasetForm, setDatasetForm] = useState({ name: "", description: "", examples: '[{"variables":{"question":"What is Tomato?"},"expected_output":"Tomato is an AI gateway."}]' });
  const [showDatasetForm, setShowDatasetForm] = useState(false);
  const [runDataset, setRunDataset] = useState("");
  const [runVersion, setRunVersion] = useState("");
  const [runModels, setRunModels] = useState<string[]>(["ollama/qwen2.5:3b"]);
  const [query, setQuery] = useState("");

  const load = useCallback(async () => {
    if (!getApiKey()) { setConnected(false); return; }
    setBusy(true); setError("");
    try {
      const [h, d, t, p, pr, ds, rs] = await Promise.all([
        api<any>("/health"),
        api<Dashboard>("/api/traces/dashboard?hours=24"),
        api<{ traces: Trace[] }>("/api/traces?limit=100"),
        api<{ providers: string[] }>("/api/eval/providers"),
        api<{ templates: Template[] }>("/api/prompts/templates"),
        api<{ datasets: Dataset[] }>("/api/evaluations/datasets"),
        api<{ runs: EvalRun[] }>("/api/evaluations/runs")
      ]);
      setHealth(h.status === "healthy" ? "online" : "offline");
      setDash(d); setTraces(t.traces || []); setProviders(p.providers || []);
      setTemplates(pr.templates || []); setDatasets(ds.datasets || []); setRuns(rs.runs || []);
      setConnected(true);
    } catch (e) {
      setHealth("offline"); setConnected(false);
      setError(e instanceof Error ? e.message : "Unable to connect to API");
    } finally { setBusy(false); }
  }, []);

  useEffect(() => { if (getApiKey()) void load(); }, [load]);
  useEffect(() => { if (notice) { const id = window.setTimeout(() => setNotice(""), 3500); return () => window.clearTimeout(id); } }, [notice]);

  const connect = async () => {
    if (!keyInput.trim()) { setError("Enter your team API key."); return; }
    setApiKey(keyInput); setError(""); await load();
  };
  const launchDemo = async () => {
    setBusy(true); setError("");
    try {
      const result = await api<{api_key:string;team_name:string;expires_at:string;limits:{requests_per_minute:number;budget_inr:number;token_budget:number}}>("/api/demo/workspace", { method: "POST", body: JSON.stringify({}) });
      setApiKey(result.api_key);
      setKeyInput("");
      await load();
      setNotice(`Demo workspace ${result.team_name} created. Key expires ${new Date(result.expires_at).toLocaleString()}.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not create demo workspace");
    } finally { setBusy(false); }
  };
  const openEval = async (run: EvalRun) => {
    setSelectedEval(run); setEvalDetail(null); setEvalDetailLoading(true);
    try { const r = await api<{run: EvalRun}>(`/api/evaluations/runs/${encodeURIComponent(run.id)}`); setEvalDetail(r.run); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not load evaluation details"); }
    finally { setEvalDetailLoading(false); }
  };
  const openTrace = async (trace: Trace) => {
    setSelectedTrace(trace); setTraceSpans([]);
    try {
      const r = await api<{ spans: Trace[] }>(`/api/traces/${encodeURIComponent(trace.trace_id)}`);
      setTraceSpans(r.spans || []);
    } catch (e) { setError(e instanceof Error ? e.message : "Could not load trace spans"); }
  };
  const openTemplate = async (template: Template) => {
    setSelectedTemplate(template);
    try {
      const r = await api<{ template: Template; versions: Version[] }>(`/api/prompts/templates/${template.id}`);
      setVersions(r.versions || []);
    } catch (e) { setError(e instanceof Error ? e.message : "Could not load versions"); }
  };
  const createTemplate = async () => {
    try {
      await post("/api/prompts/templates", { name: newTemplate.name, description: newTemplate.description || null, variables: newTemplate.variables.split(",").map(x => x.trim()).filter(Boolean) });
      setShowTemplateForm(false); setNewTemplate({ name: "", description: "", variables: "" }); setNotice("Prompt template created."); await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Template creation failed"); }
  };
  const createVersion = async () => {
    if (!selectedTemplate) return;
    try {
      await post(`/api/prompts/templates/${selectedTemplate.id}/versions`, { prompt_text: newVersion.prompt_text, model_config_data: JSON.parse(newVersion.model_config_data) });
      setShowVersionForm(false); setNewVersion({ prompt_text: "", model_config_data: '{"temperature":0.2,"max_tokens":500}' });
      setNotice("Prompt version created."); await openTemplate(selectedTemplate);
    } catch (e) { setError(e instanceof Error ? e.message : "Version creation failed"); }
  };
  const promote = async (v: Version) => {
    if (!selectedTemplate) return;
    try { await post(`/api/prompts/templates/${selectedTemplate.id}/promote/${v.version}`, {}); setNotice(`Version ${v.version} promoted.`); await openTemplate(selectedTemplate); }
    catch (e) { setError(e instanceof Error ? e.message : "Promotion failed"); }
  };
  const createDataset = async () => {
    try {
      await post("/api/evaluations/datasets", { name: datasetForm.name, description: datasetForm.description || null, examples: JSON.parse(datasetForm.examples) });
      setShowDatasetForm(false); setNotice("Evaluation dataset created."); await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Dataset creation failed"); }
  };
  const startRun = async (promptVersionIds: string[] = [runVersion]): Promise<boolean> => {
    try {
      const queued = await post<{ job_id: string }>(
        `/api/evaluations/datasets/${runDataset}/run`,
        { prompt_version_ids: promptVersionIds, models: runModels }
      );
      setNotice("Evaluation queued. Waiting for the background worker…");
      for (let attempt = 0; attempt < 150; attempt += 1) {
        await new Promise(resolve => window.setTimeout(resolve, 2000));
        const status = await api<{ job: { status: string } }>(
          `/api/evaluations/jobs/${encodeURIComponent(queued.job_id)}`
        );
        if (["completed", "partial_failed", "failed"].includes(status.job.status)) {
          setNotice(
            status.job.status === "completed"
              ? "Evaluation completed and saved."
              : `Evaluation finished with status: ${status.job.status}.`
          );
          await load();
          return true;
        }
      }
      setNotice("Evaluation is still running in the background. Refresh runs later to see results.");
      await load();
      return false;
    } catch (e) { setError(e instanceof Error ? e.message : "Evaluation run failed"); return false; }
  };

  const chartData = useMemo(() => {
    const buckets = new Map<string, { time: string; requests: number; spend: number }>();
    traces.slice().reverse().forEach(t => {
      const d = t.created_at ? new Date(t.created_at) : new Date();
      const label = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      const row = buckets.get(label) || { time: label, requests: 0, spend: 0 };
      row.requests += 1; row.spend += t.cost_inr || 0; buckets.set(label, row);
    });
    return [...buckets.values()].slice(-18);
  }, [traces]);
  const filteredTraces = traces.filter(t => [t.trace_id, t.request_id, t.provider, t.model_name, t.status].join(" ").toLowerCase().includes(query.toLowerCase()));

  const sidebar = <aside className={`sidebar ${mobileOpen ? "mobile-open" : ""}`}>
    <div className="brand"><div className="brand-mark"><Command size={20}/></div><div><b>tomato<span>.</span></b><small>AI CONTROL PLANE</small></div><button className="icon-btn close-nav" onClick={() => setMobileOpen(false)}><X size={18}/></button></div>
    <div className="workspace-pill"><div className="workspace-avatar">T</div><div><b>Team workspace</b><small>Development environment</small></div><ChevronDown size={15}/></div>
    {["Workspace", "Control plane", "AI operations", "Observability"].map(group => <div className="nav-group" key={group}><div className="nav-label">{group}</div>{nav.filter(n => n.group === group).map(item => <button key={item.id} className={`nav-item ${page === item.id ? "active" : ""}`} onClick={() => { setPage(item.id); setMobileOpen(false); }}><item.icon size={17}/><span>{item.label}</span>{item.id === "traces" && <i className="nav-dot"/>}</button>)}</div>)}
    <div className="sidebar-bottom"><div className="secure-note"><ShieldCheck size={16}/><span>Team-scoped API access</span></div><div className="profile"><div className="profile-avatar">HA</div><div><b>Platform admin</b><small>{connected ? "API connected" : "Not connected"}</small></div><button className="icon-btn" onClick={() => setPage("settings")}><Settings size={16}/></button></div></div>
  </aside>;

  return <div className="app-shell">
    {sidebar}
    {mobileOpen && <div className="scrim" onClick={() => setMobileOpen(false)}/>}
    <main className="main">
      <header className="topbar"><div className="top-left"><button className="icon-btn menu-btn" onClick={() => setMobileOpen(true)}><Menu size={19}/></button><span className="crumb">Workspace</span><span className="slash">/</span><b>{nav.find(n => n.id === page)?.label}</b></div><div className="top-actions"><div className={`connection ${health}`}><i/>{health === "online" ? "API connected" : health === "offline" ? "API unavailable" : "Not connected"}</div><button className="icon-btn" title="Refresh data" onClick={() => void load()} disabled={busy}><RefreshCw size={17} className={busy ? "spin" : ""}/></button><button className="avatar">HA</button></div></header>
      <div className="page-wrap">
        {error && <div className="alert error"><X size={16}/><span>{error}</span><button onClick={() => setError("")}><X size={15}/></button></div>}
        {notice && <div className="alert success"><Check size={16}/>{notice}</div>}
        {!connected ? <ConnectPanel keyInput={keyInput} setKeyInput={setKeyInput} connect={connect} launchDemo={launchDemo} busy={busy} error={error} /> : <>
          {page === "overview" && <Overview dash={dash} traces={traces} chartData={chartData} providers={providers} setPage={setPage} openTrace={openTrace}/>}
          {page === "usage" && <Usage dash={dash} traces={traces} chartData={chartData}/>}
          {page === "providers" && <Providers providers={providers}/>}
          {page === "routing" && <Routing providers={providers}/>}
          {page === "admin" && <AdminPage/>}
          {page === "prompts" && <Prompts templates={templates} selected={selectedTemplate} versions={versions} open={openTemplate} create={() => setShowTemplateForm(true)} addVersion={() => setShowVersionForm(true)} promote={promote} />}
          {page === "evaluations" && <Evaluations datasets={datasets} runs={runs} templates={templates} showForm={() => setShowDatasetForm(true)} datasetForm={datasetForm} setDatasetForm={setDatasetForm} showDatasetForm={showDatasetForm} setShowDatasetForm={setShowDatasetForm} createDataset={createDataset} runDataset={runDataset} setRunDataset={setRunDataset} runVersion={runVersion} setRunVersion={setRunVersion} runModels={runModels} setRunModels={setRunModels} providers={providers} startRun={startRun} openEval={openEval}/> }
          {page === "traces" && <Traces traces={filteredTraces} query={query} setQuery={setQuery} openTrace={openTrace}/>}
          {page === "shadow" && <ShadowReport/>}
          {page === "agent" && <RefundAgent providers={providers} onTraceRefresh={load} traces={traces} openTrace={openTrace}/>}
          {page === "playground" && <GatewayPlayground providers={providers} onTraceRefresh={load}/> }
          {page === "diagnostics" && <ApiTestBench providers={providers} onTraceRefresh={load} />}
          {page === "settings" && <SettingsPage base={getBaseUrl()} connected={connected} disconnect={() => { setApiKey(""); setAdminKey(""); setConnected(false); setHealth("checking"); setDash(null); setNotice("Disconnected. API keys cleared from this session."); }}/>}
        </>}
      </div>
      <footer className="footer"><span>Tomato AI Platform</span><span>Control plane · Backend API integration</span><span>v1.0.0</span></footer>
    </main>

    {selectedEval && <Modal title="Evaluation sample results" close={() => {setSelectedEval(null);setEvalDetail(null);}}><div className="modal-subtitle mono">Run {selectedEval.id}</div>{evalDetailLoading ? <div className="empty">Loading individual sample results…</div> : evalDetail ? <><div className="detail-grid"><Detail label="Model" value={evalDetail.model_name}/><Detail label="Status" value={evalDetail.status}/><Detail label="Accuracy (token F1)" value={evalDetail.accuracy_score == null ? "—" : `${fmt(evalDetail.accuracy_score*100,1)}%`}/><Detail label="Average latency" value={evalDetail.average_latency_ms == null ? "—" : `${fmt(evalDetail.average_latency_ms)} ms`}/><Detail label="Estimated cost" value={money(evalDetail.total_cost_inr)}/><Detail label="Completed" value={date(evalDetail.completed_at)}/></div><h4>Individual examples ({Array.isArray(evalDetail.results)?evalDetail.results.length:0})</h4>{Array.isArray(evalDetail.results)&&evalDetail.results.map((item:any,i)=><div className="sample-card" key={i}><div className="sample-head"><b>Sample {item.example_index == null ? i+1 : item.example_index+1}</b><span className={`status-pill ${item.status==="completed"?"success-pill":"error-pill"}`}>{item.status||"unknown"}</span></div>{item.error&&<div className="panel-note warning-note">{item.error}</div>}<div className="detail-grid"><Detail label="Score (token F1)" value={item.accuracy_score==null?"—":`${fmt(item.accuracy_score*100,1)}%`}/><Detail label="Latency" value={item.latency_ms==null?"—":`${fmt(item.latency_ms)} ms`}/><Detail label="Prompt tokens" value={fmt(item.prompt_tokens)}/><Detail label="Completion tokens" value={fmt(item.completion_tokens)}/><Detail label="Cost" value={money(item.cost_inr)}/></div><Field label="Input variables"><pre className="sample-output">{JSON.stringify(item.input_variables||{},null,2)}</pre></Field><Field label="Expected output"><pre className="sample-output">{item.expected_output||"—"}</pre></Field><Field label="Actual model output"><pre className="sample-output">{item.actual_output||"—"}</pre></Field></div>)}</> : <div className="panel-note warning-note">Could not load this run's sample details. Check the error banner and retry.</div>}</Modal>}
    {selectedTrace && <Modal title="Trace details" close={() => setSelectedTrace(null)}><div className="modal-subtitle mono">{selectedTrace.trace_id}</div><div className="detail-grid"><Detail label="Status" value={selectedTrace.status}/><Detail label="Provider" value={selectedTrace.provider || "—"}/><Detail label="Model" value={selectedTrace.model_name || "—"}/><Detail label="Latency" value={`${fmt(selectedTrace.latency_ms)} ms`}/><Detail label="Prompt tokens" value={fmt(selectedTrace.prompt_tokens)}/><Detail label="Completion tokens" value={fmt(selectedTrace.completion_tokens)}/><Detail label="Cost" value={money(selectedTrace.cost_inr)}/><Detail label="Created" value={date(selectedTrace.created_at)}/><Detail label="Request ID" value={selectedTrace.request_id||"—"}/><Detail label="Route" value={selectedTrace.route||"—"}/><Detail label="Cache hit" value={selectedTrace.cache_hit?"Yes":"No"}/><Detail label="Fallback used" value={selectedTrace.fallback_used?"Yes":"No"}/><Detail label="Error type" value={selectedTrace.error_type||"—"}/></div><h4>Trace spans ({traceSpans.length})</h4>{traceSpans.map(s => <div className="span-row" key={s.id}><span className="span-mark"/><div className="span-main"><b>{s.operation}</b><small>{s.provider || "gateway"} · {s.model_name||"—"} · {s.status} · {fmt(s.latency_ms)} ms</small><small>Tokens: {fmt(s.prompt_tokens)} prompt / {fmt(s.completion_tokens)} completion · Cost: {money(s.cost_inr)}</small>{s.error_type&&<small className="warn-text">{s.error_type}</small>}</div></div>)}<h4>Request metadata</h4><pre className="sample-output">{JSON.stringify(selectedTrace.metadata||{},null,2)}</pre></Modal>}
    {showTemplateForm && <Modal title="Create prompt template" close={() => setShowTemplateForm(false)}><div className="form-stack"><Field label="Name"><input value={newTemplate.name} onChange={e => setNewTemplate({...newTemplate,name:e.target.value})} placeholder="e.g. support-assistant"/></Field><Field label="Description"><input value={newTemplate.description} onChange={e => setNewTemplate({...newTemplate,description:e.target.value})} placeholder="What this prompt is for"/></Field><Field label="Variables (comma-separated)"><input value={newTemplate.variables} onChange={e => setNewTemplate({...newTemplate,variables:e.target.value})} placeholder="question, customer_name"/></Field><button className="btn primary" onClick={createTemplate}>Create template</button></div></Modal>}
    {showVersionForm && <Modal title={`New version · ${selectedTemplate?.name || ""}`} close={() => setShowVersionForm(false)}><div className="form-stack"><Field label="Prompt text"><textarea rows={7} value={newVersion.prompt_text} onChange={e => setNewVersion({...newVersion,prompt_text:e.target.value})} placeholder="You are a helpful assistant. Answer {question}..."/></Field><Field label="Model config JSON"><textarea rows={3} value={newVersion.model_config_data} onChange={e => setNewVersion({...newVersion,model_config_data:e.target.value})}/></Field><button className="btn primary" onClick={createVersion}>Create version</button></div></Modal>}
  </div>;
}

function ConnectPanel({keyInput,setKeyInput,connect,launchDemo,busy,error}:{keyInput:string;setKeyInput:(s:string)=>void;connect:()=>void;launchDemo:()=>void;busy:boolean;error:string}) {
  return <div className="connect-screen"><div className="connect-card"><div className="connect-icon"><KeyRound size={24}/></div><div className="eyebrow">RECRUITER & DEVELOPER ACCESS</div><h1>Explore the<br/><em>Tomato</em> platform.</h1><p>Launch an isolated, quota-limited demo workspace instantly, or connect with an existing team API key.</p><button className="btn primary wide" onClick={launchDemo} disabled={busy}>{busy ? "Creating demo workspace…" : "Launch recruiter demo"} <ArrowUpRight size={16}/></button><div className="connect-foot"><ShieldCheck size={15}/> Demo keys are temporary and quota-limited.</div><div className="login-divider"><span>OR USE DEVELOPER ACCESS</span></div><label className="field-label">TEAM API KEY</label><input className="key-input" type="password" autoComplete="off" placeholder="Paste your Tomato API key" value={keyInput} onChange={e=>setKeyInput(e.target.value)} onKeyDown={e=>e.key==="Enter"&&connect()}/><button className="btn secondary wide" onClick={connect}>Connect workspace</button><div className="connect-foot"><ShieldCheck size={15}/> Developer key is held in session memory only.</div>{error&&<div className="inline-error">{error}</div>}</div><div className="connect-art"><div className="orb orb-one"/><div className="orb orb-two"/><div className="art-grid"/><div className="floating-card"><span className="pulse"/><span>Gateway telemetry</span><b>Live</b></div><div className="art-center"><div className="art-logo"><Command size={38}/></div><span>ONE GATEWAY. MANY MODELS.</span></div></div></div>;
}
function PageHead({eyebrow,title,description,action}:{eyebrow:string;title:string;description:string;action?:ReactNode}) { return <div className="page-head"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{description}</p></div>{action}</div>; }
function Stat({label,value,sub,icon:Icon,tone="green",trend}:{label:string;value:string;sub:string;icon:any;tone?:string;trend?:string}) { return <div className="stat-card"><div className="stat-top"><span>{label}</span><div className={`stat-icon ${tone}`}><Icon size={17}/></div></div><div className="stat-value">{value}</div><div className="stat-foot">{trend&&<span className="trend"><ArrowUpRight size={13}/>{trend}</span>}{sub}</div></div>; }
function Overview({dash,traces,chartData,providers,setPage,openTrace}:{dash:Dashboard|null;traces:Trace[];chartData:any[];providers:string[];setPage:(p:Page)=>void;openTrace:(t:Trace)=>void}) {
  return <><PageHead eyebrow="MONITORING / OVERVIEW" title="Good to see you." description="A live view of your AI gateway's health, usage and operational signals." action={<button className="btn secondary" onClick={()=>setPage("traces")}><Activity size={15}/> Explore traces</button>}/>
    <div className="stat-grid">
      <Stat label="Total requests" value={fmt(dash?.requests)} sub="Last 24 hours" icon={Activity} trend="Gateway traffic"/>
      <Stat label="Error rate" value={`${fmt((dash?.error_rate||0)*100,2)}%`} sub={`${fmt(dash?.errors)} failed requests`} icon={ShieldCheck} tone="blue"/>
      <Stat label="P95 latency" value={`${fmt(dash?.latency_ms.p95)} ms`} sub={`P50 ${fmt(dash?.latency_ms.p50)} ms`} icon={Gauge} tone="purple"/>
      <Stat label="Gateway overhead P95" value={`${fmt(dash?.gateway_overhead_ms?.p95)} ms`} sub="Provider wait excluded" icon={Cpu} tone="blue"/>
      <Stat label="Total spend" value={money(dash?.spend_inr)} sub="Recorded trace cost · INR" icon={CircleDollarSign} tone="amber"/>
    </div>
    <div className="content-grid overview-grid"><section className="panel chart-panel"><div className="panel-head"><div><h3>Request activity</h3><p>Recent gateway requests · based on latest 100 traces</p></div><span className="live-tag"><i/> RECENT</span></div><div className="chart-wrap">{chartData.length?<ResponsiveContainer width="100%" height="100%"><AreaChart data={chartData}><defs><linearGradient id="reqFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#4bc69a" stopOpacity={.24}/><stop offset="95%" stopColor="#4bc69a" stopOpacity={0}/></linearGradient></defs><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e9efec"/><XAxis dataKey="time" tickLine={false} axisLine={false} tick={{fontSize:11,fill:"#87958f"}}/><YAxis allowDecimals={false} tickLine={false} axisLine={false} tick={{fontSize:11,fill:"#87958f"}}/><Tooltip contentStyle={{borderRadius:12,border:"1px solid #e7eeea",fontSize:12}}/><Area type="monotone" dataKey="requests" stroke="#269b73" strokeWidth={2.5} fill="url(#reqFill)"/></AreaChart></ResponsiveContainer>:<Empty text="No trace activity yet. Send a chat request to populate this chart."/>}</div></section>
      <section className="panel provider-panel"><div className="panel-head"><div><h3>Provider registry</h3><p>Configured model providers</p></div><button className="text-link" onClick={()=>setPage("providers")}>View all <ArrowUpRight size={14}/></button></div>{providers.length?providers.map((p,i)=><div className="provider-row" key={p}><div className="provider-logo">{p.slice(0,1).toUpperCase()}</div><div className="provider-info"><b>{p}</b><small>Registered in gateway</small></div><span className="status-pill neutral">Configured</span></div>):<Empty text="No configured providers returned."/>}<div className="panel-note"><ShieldCheck size={15}/> Registry presence is not a live provider health probe.</div></section></div>
    <section className="panel agent-entry"><div className="agent-entry-copy"><div className="agent-entry-icon"><Bot size={20}/></div><div><h3>Refund-resolution agent</h3><p>Try the reference agent with mock orders. All model calls go through the gateway.</p></div></div><button className="btn secondary" onClick={()=>setPage("agent")}>Open agent <ArrowUpRight size={14}/></button></section>
    <section className="panel table-panel"><div className="panel-head"><div><h3>Latest gateway requests</h3><p>Recent top-level request traces</p></div><button className="text-link" onClick={()=>setPage("traces")}>Open trace explorer <ArrowUpRight size={14}/></button></div><TraceTable traces={traces.slice(0,6)} openTrace={openTrace}/></section>
  </>;
}
function Usage({dash,traces,chartData}:{dash:Dashboard|null;traces:Trace[];chartData:any[]}) {
  const providerSpend = Object.entries(traces.reduce((a,t)=>{const k=t.provider||"unknown";a[k]=(a[k]||0)+(t.cost_inr||0);return a;},{} as Record<string,number>));
  return <><PageHead eyebrow="ANALYTICS / USAGE" title="Usage & spend" description="Understand request volume, token consumption, caching and recorded provider costs."/><div className="stat-grid"><Stat label="Requests · 24h" value={fmt(dash?.requests)} sub="Gateway requests" icon={Activity}/><Stat label="Tokens" value={fmt(traces.reduce((a,t)=>a+t.prompt_tokens+t.completion_tokens,0))} sub="From latest 100 traces" icon={Zap} tone="blue"/><Stat label="Cache hit rate" value={`${fmt((dash?.cache_hit_rate||0)*100,1)}%`} sub={`${fmt(dash?.cache_hits)} cache hits`} icon={Database} tone="purple"/><Stat label="Fallbacks" value={fmt(dash?.fallback_count)} sub="Recorded fallback events" icon={RefreshCw} tone="amber"/></div><div className="content-grid"><section className="panel chart-panel"><div className="panel-head"><div><h3>Request volume</h3><p>Recent trace activity</p></div></div><div className="chart-wrap"><ResponsiveContainer width="100%" height="100%"><BarChart data={chartData}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e9efec"/><XAxis dataKey="time" tickLine={false} axisLine={false}/><YAxis allowDecimals={false} tickLine={false} axisLine={false}/><Tooltip/><Bar dataKey="requests" fill="#269b73" radius={[5,5,0,0]}/></BarChart></ResponsiveContainer></div></section><section className="panel"><div className="panel-head"><div><h3>Spend by provider</h3><p>Latest trace sample · INR</p></div></div>{providerSpend.length?providerSpend.map(([name,cost])=><div className="spend-row" key={name}><span>{name}</span><b>{money(cost)}</b></div>):<Empty text="No provider spend records yet."/>}<div className="panel-note">Spend reflects configured input/output rates. A zero value can mean rates are unset; it does not mean provider usage is free.</div></section></div><section className="panel table-panel"><div className="panel-head"><div><h3>Usage records from traces</h3><p>Cost and token totals are derived from the latest trace list returned by the API.</p></div></div><TraceTable traces={traces} openTrace={()=>{}} compact/></section></>;
}
function Providers({providers}:{providers:string[]}) { return <><PageHead eyebrow="CONTROL PLANE / PROVIDERS" title="Provider registry" description="Providers currently registered in your gateway configuration."/><div className="stat-grid"><Stat label="Configured providers" value={fmt(providers.length)} sub="Returned by /api/eval/providers" icon={Boxes}/><Stat label="Provider probes" value="Not exposed" sub="No live health endpoint available" icon={Activity} tone="amber"/><Stat label="Fallback policy" value="Enabled" sub="Validated in backend smoke tests" icon={RefreshCw} tone="blue"/><Stat label="Routing" value="Team policy" sub="Request-time model selection" icon={GitBranch} tone="purple"/></div><div className="provider-cards">{providers.map((p,i)=><div className="panel provider-card" key={p}><div className="provider-card-top"><div className="provider-logo large">{p.slice(0,1).toUpperCase()}</div><span className="status-pill neutral">Registered</span></div><h3>{p}</h3><p>Provider is included in the runtime registry. Runtime reachability is not checked by this endpoint.</p><div className="provider-meta"><span>Registry status</span><b>Configured</b></div><div className="provider-meta"><span>Health probe</span><b className="muted">Not available</b></div></div>)}</div>{!providers.length&&<div className="panel"><Empty text="No providers are currently registered."/></div>}</>; }
function Routing({providers}:{providers:string[]}) {
  const [settings,setSettings]=useState<any>(null);
  const [stats,setStats]=useState<any>(null);
  const [message,setMessage]=useState("");
  const [busy,setBusy]=useState(false);
  const choices=[["cheapest","Lowest cost","Prioritize configured input/output token rates."],["fastest","Lowest latency","Prioritize estimated provider latency."],["best-quality","Best quality","Prioritize provider quality score."],["auto","Automatic","Use the saved team policy."]];
  const refresh=async()=>{
    setBusy(true);setMessage("");
    try {
      const [saved,ab]=await Promise.all([api<any>("/api/workspace/settings"),api<any>("/api/workspace/ab-test/stats")]);
      setSettings(saved);setStats(ab);
    } catch(e) { setMessage(e instanceof Error?e.message:"Could not load routing settings"); }
    finally { setBusy(false); }
  };
  useEffect(()=>{void refresh();},[]);
  const save=async()=>{
    if(!settings)return;
    setBusy(true);setMessage("");
    try {
      await api("/api/workspace/settings",{method:"PATCH",body:JSON.stringify(settings)});
      setMessage("Team routing policy saved.");
    } catch(e) { setMessage(e instanceof Error?e.message:"Could not save routing policy"); }
    finally { setBusy(false); }
  };
  return <><PageHead eyebrow="CONTROL PLANE / ROUTING" title="Routing policy" description="Persist team-level routing, optional A/B traffic, and online outcomes." action={<button className="btn secondary" disabled={busy} onClick={()=>void refresh()}><RefreshCw size={14}/> Refresh</button>}/>
    <div className="routing-layout"><section className="panel"><div className="panel-head"><div><h3>Default team strategy</h3><p>Used when requests specify model: auto.</p></div><span className="status-pill success-pill">Persisted policy</span></div>{settings&&<><div className="strategy-list">{choices.map(([id,title,desc])=><button key={id} className={`strategy-option ${settings.routing_strategy===id?"selected":""}`} onClick={()=>setSettings({...settings,routing_strategy:id})}><span className="radio-dot"/><span className="strategy-copy"><b>{title}</b><small>{desc}</small></span><code>{id}</code></button>)}</div><div className="code-preview"><div className="code-head">OPENAI-COMPATIBLE REQUEST</div><pre>{`{\n  "model": "auto",\n  "messages": [{ "role": "user", "content": "..." }]\n}`}</pre></div><h4>Optional A/B routing</h4><label className="toggle-line"><input type="checkbox" checked={Boolean(settings.ab_test_enabled)} onChange={e=>setSettings({...settings,ab_test_enabled:e.target.checked})}/><span><b>Enable candidate traffic</b><small>Deterministically assign requests to control or candidate based on request ID.</small></span></label>{settings.ab_test_enabled&&<div className="run-form"><Field label="Candidate provider"><select value={settings.ab_candidate_provider||""} onChange={e=>setSettings({...settings,ab_candidate_provider:e.target.value})}><option value="">Choose provider</option>{providers.map(provider=><option key={provider} value={provider}>{provider}</option>)}</select></Field><Field label="Candidate traffic (%)"><input type="number" min="1" max="50" value={settings.ab_traffic_percent||10} onChange={e=>setSettings({...settings,ab_traffic_percent:Number(e.target.value)})}/></Field></div>}<button className="btn primary" disabled={busy} onClick={()=>void save()}>Save routing policy</button></>}{message&&<div className="panel-note">{message}</div>}</section>
    <section className="panel"><div className="panel-head"><div><h3>Online A/B results · 24h</h3><p>Gateway request traces by assigned variant.</p></div></div>{stats?["control","candidate"].map(variant=><div className="version-card" key={variant}><div className="version-head"><b>{variant==="control"?"Control":"Candidate"} {variant==="candidate"&&stats.candidate_provider?`· ${stats.candidate_provider}`:""}</b><span>{fmt(stats.variants?.[variant]?.requests)} requests</span></div><div className="detail-grid"><Detail label="Error rate" value={`${fmt((stats.variants?.[variant]?.error_rate||0)*100,2)}%`}/><Detail label="P50 latency" value={`${fmt(stats.variants?.[variant]?.p50_latency_ms)} ms`}/><Detail label="P95 latency" value={`${fmt(stats.variants?.[variant]?.p95_latency_ms)} ms`}/><Detail label="Spend" value={money(stats.variants?.[variant]?.spend_inr)}/></div></div>):<Empty text="No A/B metrics have been recorded yet."/>}<div className="panel-note">A/B assignment applies to auto-routed requests only. Cache is bypassed while A/B is active so variant samples are not skewed by cached completions.</div></section></div>
    <section className="panel"><div className="panel-head"><div><h3>Available providers</h3><p>Registry names accepted by routing and the chaos-test header.</p></div></div>{providers.map(provider=><div className="provider-row" key={provider}><div className="provider-logo">{provider[0].toUpperCase()}</div><div className="provider-info"><b>{provider}</b><small>Configured provider</small></div><span className="status-pill neutral">In registry</span></div>)}</section>
  </>;
}
function Prompts({templates,selected,versions,open,create,addVersion,promote}:{templates:Template[];selected:Template|null;versions:Version[];open:(t:Template)=>void;create:()=>void;addVersion:()=>void;promote:(v:Version)=>void}) {
  const [renderVersion,setRenderVersion]=useState("promoted");
  const [renderVariables,setRenderVariables]=useState('{"question":"How does the gateway protect API requests?"}');
  const [rendered,setRendered]=useState<any>(null);
  const [renderError,setRenderError]=useState("");
  const [renderBusy,setRenderBusy]=useState(false);
  const render=async()=>{if(!selected)return;setRenderBusy(true);setRendered(null);setRenderError("");try{const variables=JSON.parse(renderVariables);const payload:any={variables};if(renderVersion!=="promoted")payload.version=Number(renderVersion);const result=await post(`/api/prompts/templates/${selected.id}/render`,payload);setRendered(result);}catch(e){setRenderError(e instanceof Error?e.message:"Prompt rendering failed. Check the variables JSON.");}finally{setRenderBusy(false);}};
  return <><PageHead eyebrow="AI OPERATIONS / PROMPTS" title="Prompt registry" description="Version, inspect, render and promote reusable prompt templates." action={<button className="btn primary" onClick={create}>＋ New template</button>}/><div className="split-layout"><section className="panel"><div className="panel-head"><div><h3>Templates</h3><p>{templates.length} registered prompts</p></div></div>{templates.length?templates.map(t=><button className={`template-row ${selected?.id===t.id?"selected":""}`} key={t.id} onClick={()=>{setRendered(null);open(t);}}><div className="template-icon"><FileText size={17}/></div><div className="template-copy"><b>{t.name}</b><small>{t.description||"No description"} · {(t.variables||[]).length} variables</small></div><ArrowUpRight size={15}/></button>):<Empty text="No prompt templates yet. Create one to get started."/>}</section><section className="panel"><div className="panel-head"><div><h3>{selected?selected.name:"Prompt versions"}</h3><p>{selected?"Version history and promotion status":"Select a template to inspect its versions"}</p></div>{selected&&<button className="btn secondary small" onClick={addVersion}>＋ Add version</button>}</div>{selected?(versions.length?versions.map(v=><div className="version-card" key={v.id}><div className="version-head"><div><b>Version {v.version}</b>{v.is_promoted&&<span className="status-pill success-pill">Promoted</span>}</div><span className="muted">{date(v.created_at)}</span></div><pre className="prompt-preview">{v.prompt_text}</pre><div className="version-foot"><span>{Object.keys(v.model_config||{}).length} model config fields</span>{!v.is_promoted&&<button className="text-link" onClick={()=>promote(v)}>Promote version <ArrowUpRight size={14}/></button>}</div></div>):<Empty text="No versions yet. Add the first version."/>):<Empty text="Choose a prompt template from the list."/>}</section></div>{selected&&<section className="panel prompt-render-panel"><div className="panel-head"><div><h3>Render prompt</h3><p>POST /api/prompts/templates/{'{template_id}'}/render · substitute variables and inspect the rendered result.</p></div><span className="status-pill neutral">Live API</span></div><div className="run-form"><Field label="Version"><select value={renderVersion} onChange={e=>setRenderVersion(e.target.value)}><option value="promoted">Currently promoted version</option>{versions.map(v=><option key={v.id} value={String(v.version)}>Version {v.version}{v.is_promoted?" · promoted":""}</option>)}</select></Field><Field label="Variables JSON"><textarea rows={4} value={renderVariables} onChange={e=>setRenderVariables(e.target.value)} spellCheck={false}/></Field></div><button className="btn primary" disabled={renderBusy||!versions.length} onClick={()=>void render()}>{renderBusy?"Rendering…":"Render prompt"}</button>{renderError&&<div className="panel-note warning-note">{renderError}</div>}{rendered&&<><h4>Rendered prompt</h4><pre className="sample-output">{JSON.stringify(rendered,null,2)}</pre></>}</section>}</>;
}

function Evaluations({datasets,runs,templates,showForm,datasetForm,setDatasetForm,showDatasetForm,setShowDatasetForm,createDataset,runDataset,setRunDataset,runVersion,setRunVersion,runModels,setRunModels,providers,startRun,openEval}:{datasets:Dataset[];runs:EvalRun[];templates:Template[];showForm:()=>void;datasetForm:any;setDatasetForm:(v:any)=>void;showDatasetForm:boolean;setShowDatasetForm:(v:boolean)=>void;createDataset:()=>void;runDataset:string;setRunDataset:(v:string)=>void;runVersion:string;setRunVersion:(v:string)=>void;runModels:string[];setRunModels:(v:string[])=>void;providers:string[];startRun:(promptVersionIds?:string[])=>Promise<boolean>;openEval:(run:EvalRun)=>Promise<void>}) {
  const [versions,setVersions]=useState<Version[]>([]);
  const [selectedVersions,setSelectedVersions]=useState<string[]>([]);
  const [templateId,setTemplateId]=useState("");
  const [loadingVersions,setLoadingVersions]=useState(false);
  const [running,setRunning]=useState(false);
  const [runMessage,setRunMessage]=useState("");
  const [runError,setRunError]=useState("");
  const [comparison,setComparison]=useState<Array<{run_id:string;prompt_version_id:string;model:string;accuracy_score:number|null;average_latency_ms:number|null;total_cost_inr:number|null}>>([]);
  const [comparisonError,setComparisonError]=useState("");
  const [comparisonRefresh,setComparisonRefresh]=useState(0);
  const [datasetDetail,setDatasetDetail]=useState<any>(null);
  const [datasetDetailError,setDatasetDetailError]=useState("");
  const inspectDataset=async(id:string)=>{setDatasetDetail(null);setDatasetDetailError("");try{const r=await api<{dataset:Dataset}>(`/api/evaluations/datasets/${id}`);setDatasetDetail(r.dataset);}catch(e){setDatasetDetailError(e instanceof Error?e.message:"Could not load dataset details");}};

  const modelOptions = configuredModelOptions(providers);
  const [customModel,setCustomModel]=useState("");
  useEffect(()=>{
    const availableSelected=runModels.filter(value=>modelOptions.some(option=>option.value===value));
    if(!availableSelected.length&&modelOptions.length) {
      setRunModels(modelOptions.slice(0,2).map(option=>option.value));
    }
  },[providers]);
  const chooseTemplate=async(id:string)=>{
    setTemplateId(id); setVersions([]); setRunVersion(""); setSelectedVersions([]); setRunError(""); setRunMessage("");
    if(!id) return;
    setLoadingVersions(true);
    try {
      const r=await api<{versions:Version[]}>(`/api/prompts/templates/${id}/versions`);
      const found=r.versions||[]; setVersions(found);
      const preferred=found.find(v=>v.is_promoted)||found[0];
      if(preferred) { setRunVersion(preferred.id); setSelectedVersions([preferred.id]); }
    } catch(e) { setRunError(e instanceof Error?e.message:"Could not load prompt versions"); }
    finally { setLoadingVersions(false); }
  };
  useEffect(()=>{ if(!runDataset&&datasets.length) setRunDataset(datasets[0].id); },[datasets,runDataset,setRunDataset]);
  useEffect(()=>{ if(!templateId&&templates.length) void chooseTemplate(templates[0].id); },[templates]);
  useEffect(()=>{
    if(!runDataset) { setComparison([]); return; }
    let active=true;
    api<{comparison:Array<{run_id:string;prompt_version_id:string;model:string;accuracy_score:number|null;average_latency_ms:number|null;total_cost_inr:number|null}>}>(`/api/evaluations/datasets/${runDataset}/compare`)
      .then(r=>{if(active){setComparison(r.comparison||[]);setComparisonError("");}})
      .catch(e=>{if(active){setComparison([]);setComparisonError(e instanceof Error?e.message:"Could not load comparison results");}});
    return ()=>{active=false;};
  },[runDataset,comparisonRefresh]);
  const launch=async()=>{
    setRunError(""); setRunMessage("");
    if(!runDataset||!selectedVersions.length||!runModels.length) { setRunError("Choose a dataset, at least one prompt version, and at least one model."); return; }
    setRunning(true);
    try {
      const ok=await startRun(selectedVersions);
      if(ok) {
        setRunMessage("Evaluation job finished. Review each run status and the comparison results below.");
        setComparisonRefresh(v=>v+1);
      } else setRunError("The evaluation is still running or failed. Check the run list for its current status.");
    } finally { setRunning(false); }
  };
  const toggleModel=(value:string)=>setRunModels(runModels.includes(value)?runModels.filter(x=>x!==value):[...runModels,value]);
  const versionComparison=comparison.filter(item=>selectedVersions.includes(item.prompt_version_id));
  const toggleVersion=(id:string)=>{const next=selectedVersions.includes(id)?selectedVersions.filter(x=>x!==id):[...selectedVersions,id];setSelectedVersions(next);setRunVersion(next[0]||"");};
  const addCustomModel=()=>{
    const value=customModel.trim();
    const provider=value.split("/",1)[0];
    if(value && (!value.includes("/")||!providers.includes(provider))) { setRunError("Use an explicit configured provider/model identifier, such as groq/openai/gpt-oss-20b or gemini/gemini-helium."); return; }
    if(value&&!runModels.includes(value)) setRunModels([...runModels,value]);
    setCustomModel("");
  };
  return <><PageHead eyebrow="AI OPERATIONS / EVALUATIONS" title="Evaluation lab" description="Run prompt versions against datasets and compare model quality, latency and cost." action={<button className="btn primary" onClick={showForm}>＋ New dataset</button>}/><div className="stat-grid"><Stat label="Datasets" value={fmt(datasets.length)} sub="Team-owned datasets" icon={Database}/><Stat label="Evaluation runs" value={fmt(runs.length)} sub="Recorded runs" icon={Workflow} tone="blue"/><Stat label="Completed" value={fmt(runs.filter(r=>r.status==="completed").length)} sub="Completed evaluations" icon={Check} tone="green"/><Stat label="Avg. accuracy" value={runs.length?`${fmt(runs.filter(r=>r.accuracy_score!=null).reduce((a,r)=>a+(r.accuracy_score||0),0)/Math.max(1,runs.filter(r=>r.accuracy_score!=null).length)*100,1)}%`:"—"} sub="Token-overlap F1 baseline" icon={Gauge} tone="purple"/></div>
  <section className="panel run-panel"><div className="panel-head"><div><h3>Launch evaluation</h3><p>Use the same dataset and prompt version across one or more models for a fair comparison.</p></div><span className="status-pill neutral">Gateway-backed</span></div>
  <div className="run-form"><Field label="Dataset"><select value={runDataset} onChange={e=>setRunDataset(e.target.value)}><option value="">Choose dataset</option>{datasets.map(d=><option value={d.id} key={d.id}>{d.name} ({d.example_count})</option>)}</select></Field>
  <Field label="Prompt template"><select value={templateId} onChange={e=>void chooseTemplate(e.target.value)}><option value="">Choose template</option>{templates.map(t=><option key={t.id} value={t.id}>{t.name}</option>)}</select></Field>
  <div className="form-field model-picker"><label className="field-label">Prompt versions to compare</label>{loadingVersions?<small>Loading versions…</small>:versions.length?<div className="model-options">{versions.map(v=><label className="model-option" key={v.id}><input type="checkbox" checked={selectedVersions.includes(v.id)} onChange={()=>toggleVersion(v.id)}/><span><b>Version {v.version}{v.is_promoted?" · promoted":""}</b><small>{v.id}</small></span></label>)}</div>:<small>No prompt versions available.</small>}</div>
  <div className="form-field model-picker"><label className="field-label">Models to evaluate</label>
    {modelOptions.length ? <div className="model-options">{modelOptions.map(m=><label className="model-option" key={m.value}><input type="checkbox" checked={runModels.includes(m.value)} onChange={()=>toggleModel(m.value)}/><span><b>{m.label}</b><small>{m.kind}</small></span></label>)}</div> : <div className="panel-note warning-note">No known model defaults found in the provider registry. Add a provider/model identifier below.</div>}
    <div className="custom-model-row"><input value={customModel} onChange={e=>setCustomModel(e.target.value)} placeholder="provider/model-name (e.g. groq/openai/gpt-oss-20b)"/><button type="button" className="btn secondary small" onClick={addCustomModel} disabled={!customModel.trim()}>Add</button></div>
    {runModels.length>0&&<div className="selected-models">{runModels.map(model=><button type="button" key={model} onClick={()=>toggleModel(model)} title="Remove model">{model} ×</button>)}</div>}
    <small className="field-hint">In the hosted demo, Groq is primary and Gemini Helium is the quota-limited fallback. Gemini's free tier may use prompts to improve Google products; use synthetic evaluation data. Select two prompt versions and both hosted models to compare them.</small>
  </div>
  <button className="btn primary" disabled={running||loadingVersions||!runDataset||!selectedVersions.length||!runModels.length} onClick={()=>void launch()}>{running?"Running evaluation…":"Run evaluation"} {running?<RefreshCw size={15} className="spin"/>:<ArrowUpRight size={15}/>}</button></div>
  {runError&&<div className="panel-note warning-note">{runError}</div>}{runMessage&&<div className="panel-note">{runMessage}</div>}
  {!datasets.length&&<div className="panel-note warning-note">Create a dataset first. Each example needs a variables object and an expected_output string.</div>}
  {!templates.length&&<div className="panel-note warning-note">Create a prompt template and at least one prompt version in the Prompts tab first.</div>}
  </section>
  <section className="panel table-panel"><div className="panel-head"><div><h3>Model comparison</h3><p>Completed runs for the selected dataset and prompt versions.</p></div><span className="status-pill neutral">Same dataset · selected prompt versions</span></div>
    {comparisonError?<div className="panel-note warning-note">{comparisonError}</div>:versionComparison.length?<div className="table-scroll"><table><thead><tr><th>Prompt version</th><th>Model</th><th>Accuracy (F1)</th><th>Avg latency</th><th>Estimated cost</th><th>Run ID</th></tr></thead><tbody>{versionComparison.map((r,i)=><tr key={r.run_id}><td><b>{versions.find(v=>v.id===r.prompt_version_id)?.version ? `v${versions.find(v=>v.id===r.prompt_version_id)?.version}` : r.prompt_version_id.slice(0,8)}</b></td><td><b>{r.model}</b></td><td>{r.accuracy_score==null?"—":`${fmt(r.accuracy_score*100,1)}%`}</td><td>{r.average_latency_ms==null?"—":`${fmt(r.average_latency_ms)} ms`}</td><td>{money(r.total_cost_inr??undefined)}</td><td><code>{r.run_id.slice(0,12)}</code></td></tr>)}</tbody></table></div>:<Empty text="No completed runs for this prompt version yet. Select multiple models above and run an evaluation to compare them."/>}
    <div className="panel-note">Accuracy is the current token-overlap F1 metric, not a semantic LLM judge. Estimated cost depends on the provider rates configured in the backend.</div>
  </section>
  <section className="panel table-panel"><div className="panel-head"><div><h3>Datasets</h3><p>Evaluation examples registered for this team</p></div></div>{datasets.length?<div className="dataset-list">{datasets.map(d=><div className="dataset-row" key={d.id}><div className="dataset-icon"><Database size={17}/></div><div><b>{d.name}</b><small>{d.description||"No description"} · {d.example_count} examples</small></div><span className="muted">{date(d.created_at)}</span><button className="text-link" onClick={()=>void inspectDataset(d.id)}>Inspect</button></div>)}</div>:<Empty text="No evaluation datasets created yet."/>}</section>
  {datasetDetailError&&<div className="panel-note warning-note">{datasetDetailError}</div>}{datasetDetail&&<Modal title={`Dataset · ${datasetDetail.name}`} close={()=>setDatasetDetail(null)}><div className="detail-grid"><Detail label="Dataset ID" value={datasetDetail.id}/><Detail label="Examples" value={String(datasetDetail.example_count??datasetDetail.examples?.length??0)}/></div><pre className="sample-output">{JSON.stringify(datasetDetail.examples,null,2)}</pre></Modal>}
  <section className="panel table-panel"><div className="panel-head"><div><h3>Recent evaluation runs</h3><p>Run history across models and prompt versions.</p></div></div>{runs.length?<div className="table-scroll"><table><thead><tr><th>Model</th><th>Status</th><th>Accuracy</th><th>Avg latency</th><th>Cost</th><th>Started</th><th>Details</th></tr></thead><tbody>{runs.map(r=><tr key={r.id}><td><b>{r.model_name}</b><small className="mono">{r.id.slice(0,12)}</small></td><td><span className={`status-pill ${r.status==="completed"?"success-pill":"neutral"}`}>{r.status}</span></td><td>{r.accuracy_score==null?"—":`${fmt(r.accuracy_score*100,1)}%`}</td><td>{r.average_latency_ms==null?"—":`${fmt(r.average_latency_ms)} ms`}</td><td>{money(r.total_cost_inr)}</td><td>{date(r.started_at)}</td><td><button className="text-link" onClick={()=>void openEval(r)}>View samples <ArrowUpRight size={13}/></button></td></tr>)}</tbody></table></div>:<Empty text="No evaluation runs yet."/>}</section>
  {showDatasetForm&&<Modal title="Create evaluation dataset" close={()=>setShowDatasetForm(false)}><div className="form-stack"><Field label="Dataset name"><input value={datasetForm.name} onChange={e=>setDatasetForm({...datasetForm,name:e.target.value})}/></Field><Field label="Description"><input value={datasetForm.description} onChange={e=>setDatasetForm({...datasetForm,description:e.target.value})}/></Field><Field label="Examples JSON"><textarea rows={8} value={datasetForm.examples} onChange={e=>setDatasetForm({...datasetForm,examples:e.target.value})}/></Field><div className="panel-note">Example format: <code>{'[{"variables":{"question":"What is Tomato?"},"expected_output":"Tomato is an AI gateway."}]'}</code></div><button className="btn primary" onClick={createDataset}>Create dataset</button></div></Modal>}</>;
}


function RefundAgent({providers,onTraceRefresh,traces,openTrace}:{providers:string[];onTraceRefresh:()=>Promise<void>;traces:Trace[];openTrace:(t:Trace)=>void}) {
  const [orderId,setOrderId]=useState("ORD-1001");
  const [message,setMessage]=useState("Please check whether this order is eligible for a refund and explain the next steps.");
  const [model,setModel]=useState(()=>providers.includes("ollama")?"ollama/qwen2.5:3b":"auto");
  const modelOptions=configuredModelOptions(providers);
  const [submitting,setSubmitting]=useState(false);
  const [result,setResult]=useState<any>(null);
  const [order,setOrder]=useState<any>(null);
  const [localError,setLocalError]=useState("");
  const [showTools,setShowTools]=useState(true);
  useEffect(()=>{
    if(model!=="auto"&&!modelOptions.some(option=>option.value===model)) setModel("auto");
  },[providers]);
  const inspectOrder=async()=>{setLocalError("");setOrder(null);if(!orderId.trim())return;try{const r=await api<{order:any}>(`/api/agents/refund/orders/${encodeURIComponent(orderId.trim())}`);setOrder(r.order);}catch(e){setLocalError(e instanceof Error?e.message:"Order lookup failed");}};
  const submit=async()=>{setSubmitting(true);setLocalError("");setResult(null);try{const r=await post("/api/agents/refund",{message,order_id:orderId.trim()||null,model});setResult(r);await onTraceRefresh();}catch(e){setLocalError(e instanceof Error?e.message:"Agent request failed");}finally{setSubmitting(false);}};
  const relatedTrace=result?.gateway_request_id?traces.find(t=>t.request_id===result.gateway_request_id||t.trace_id===result.gateway_request_id):undefined;
  return <>
    <PageHead eyebrow="AI OPERATIONS / AGENTS" title="Refund resolution agent" description="Run the demo refund assistant through the secured gateway, inspect its tool calls and review its answer."/>
    <div className="agent-layout">
      <section className="panel">
        <div className="panel-head"><div><h3>Customer request</h3><p>Uses the demo mock-orders database. Refunds require explicit customer confirmation.</p></div><span className="status-pill neutral">Gateway only</span></div>
        <div className="form-stack">
          <Field label="Order ID"><div className="inline-field"><input value={orderId} onChange={e=>setOrderId(e.target.value)} placeholder="ORD-1001"/><button className="btn secondary small" type="button" onClick={()=>void inspectOrder()}>Look up</button></div></Field>
          {order&&<div className="order-preview"><div className="sample-head"><b>{order.order_id} · {order.product}</b><span className="status-pill neutral">{order.status}</span></div><div className="detail-grid"><Detail label="Customer" value={order.customer_name}/><Detail label="Amount" value={`₹${order.amount_inr}`}/><Detail label="Payment" value={order.payment_status}/><Detail label="Refund status" value={order.refund_status}/><Detail label="Return window" value={order.return_window_open?"Open":"Closed"}/></div><small className="field-hint">Demo data only; order state is held in memory by the backend.</small></div>}
          <Field label="Customer message"><textarea rows={5} value={message} onChange={e=>setMessage(e.target.value)} placeholder="Describe the customer's request. Include explicit confirmation if authorizing a refund."/></Field>
          <Field label="Model / provider">
            <select value={model} onChange={e=>setModel(e.target.value)}>
              <option value="auto">Auto · team routing policy</option>
              {modelOptions.map(option=><option key={option.value} value={option.value}>{option.label}</option>)}
            </select>
          </Field>
          <div className="panel-note warning-note">A refund is only issued when the customer's message explicitly confirms it (for example, “Yes, issue the refund”). The agent uses mock orders, not a real payment processor. All model calls go through the gateway. Gemini's free tier is quota-limited and may use prompts to improve Google products; use synthetic data.</div>
          <button className="btn primary" disabled={submitting||!message.trim()} onClick={()=>void submit()}>{submitting?"Running agent…":"Run refund agent"} {submitting?<RefreshCw size={15} className="spin"/>:<ArrowUpRight size={15}/>}</button>
          {localError&&<div className="panel-note warning-note">{localError}</div>}
        </div>
      </section>
      <section className="panel agent-result">
        <div className="panel-head"><div><h3>Agent response</h3><p>Answer and gateway tool execution details</p></div>{result&&<span className="status-pill success-pill">Completed</span>}</div>
        {result?<><div className="agent-answer">{result.answer||"No answer returned."}</div><div className="detail-grid"><Detail label="Model" value={result.model||model}/><Detail label="Agent" value={result.agent||"refund-resolution"}/><Detail label="LLM access" value={result.llm_access||"gateway_only"}/><Detail label="Gateway request" value={result.gateway_request_id||"—"}/></div><div className="sample-head tool-toggle"><h4>Tool calls ({(result.tool_results||[]).length})</h4><button className="text-link" onClick={()=>setShowTools(v=>!v)}>{showTools?"Hide":"Show"}</button></div>{showTools&&(result.tool_results||[]).map((tool:any,i:number)=><div className="tool-result" key={i}><b>{tool.tool}</b><pre className="sample-output">{JSON.stringify(tool.result,null,2)}</pre></div>)}{relatedTrace?<button className="btn secondary" onClick={()=>openTrace(relatedTrace)}>Open associated trace <ArrowUpRight size={14}/></button>:<div className="panel-note">Gateway request ID is shown above. A matching trace may appear after telemetry is flushed; refresh Trace explorer to inspect it.</div>}</>:<Empty text="Submit a customer request to see the agent response, order checks and tool results here."/>}
      </section>
    </div>
  </>;
}


function TraceTable({traces,openTrace,compact=false}:{traces:Trace[];openTrace:(t:Trace)=>void;compact?:boolean}) {
  if(!traces.length) return <Empty text="No gateway traces available yet. Send a chat request to populate this table."/>;
  return <div className="table-scroll"><table><thead><tr><th>Request</th><th>Provider / Model</th><th>Status</th><th>Latency</th>{!compact&&<th>Tokens</th>}<th>Cost</th><th>Created</th></tr></thead><tbody>{traces.map(trace=><tr key={trace.id} className={compact?"":"click-row"} onClick={()=>openTrace(trace)}><td><b>{trace.operation||trace.route||"Gateway request"}</b><small className="mono">{(trace.trace_id||"").slice(0,12)}</small></td><td><b>{trace.provider||"—"}</b><small>{trace.model_name||"—"}</small></td><td><span className={`status-pill ${trace.status==="success"||trace.status==="completed"?"success-pill":"error-pill"}`}>{trace.status}</span></td><td>{fmt(trace.latency_ms)} ms</td>{!compact&&<td>{fmt((trace.prompt_tokens||0)+(trace.completion_tokens||0))}</td>}<td>{money(trace.cost_inr)}</td><td>{date(trace.created_at)}</td></tr>)}</tbody></table></div>;
}
function Traces({traces,query,setQuery,openTrace}:{traces:Trace[];query:string;setQuery:(s:string)=>void;openTrace:(t:Trace)=>void}) {
  return <><PageHead eyebrow="OBSERVABILITY / TRACES" title="Trace explorer" description="Inspect gateway requests, provider execution, latency, token usage and cost."/><section className="panel table-panel"><div className="trace-toolbar"><div><h3>Gateway traces</h3><p className="muted">{traces.length} matching records · latest 100 loaded</p></div><div className="search-box"><Search size={15}/><input value={query} onChange={e=>setQuery(e.target.value)} placeholder="Search trace, provider, model or status"/></div></div><TraceTable traces={traces} openTrace={openTrace}/></section></>;
}

function ShadowReport() {
  const [report,setReport]=useState<any>(null);
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const refresh=async()=>{
    setBusy(true);setError("");
    try { setReport(await api<any>("/api/eval/shadow/report?hours=24")); }
    catch(e) { setError(e instanceof Error?e.message:"Could not load shadow comparison report"); }
    finally { setBusy(false); }
  };
  useEffect(()=>{void refresh();},[]);
  const summaries=Object.entries(report?.comparisons||{}) as Array<[string,any]>;
  return <><PageHead eyebrow="OBSERVABILITY / SHADOW TRAFFIC" title="Shadow comparison report" description="Compare primary and candidate outcomes without returning candidate responses to customers." action={<button className="btn secondary" disabled={busy} onClick={()=>void refresh()}><RefreshCw size={14}/> Refresh</button>}/>
    {error&&<div className="panel-note warning-note">{error}</div>}
    <section className="panel"><div className="panel-head"><div><h3>Candidate summary · last {report?.period_hours||24} hours</h3><p>Output similarity is token F1 after PII redaction; it is not a quality judgment.</p></div></div>{summaries.length?<div className="table-scroll"><table><thead><tr><th>Candidate provider</th><th>Requests</th><th>Success rate</th><th>Primary / candidate latency</th><th>Primary / candidate cost</th><th>Output similarity F1</th></tr></thead><tbody>{summaries.map(([provider,value])=><tr key={provider}><td><b>{provider}</b></td><td>{fmt(value.requests)}</td><td>{fmt(value.candidate_success_rate*100,1)}%</td><td>{fmt(value.average_primary_latency_ms)} / {fmt(value.average_candidate_latency_ms)} ms</td><td>{money(value.average_primary_cost_inr)} / {money(value.average_candidate_cost_inr)}</td><td>{value.average_output_similarity_f1==null?"—":fmt(value.average_output_similarity_f1*100,1)+"%"}</td></tr>)}</tbody></table></div>:<Empty text="No shadow comparisons have been recorded. Enable shadow traffic and send non-streaming requests without tools."/>}</section>
    <section className="panel table-panel"><div className="panel-head"><div><h3>Recent comparisons</h3><p>{report?.recent?.length||0} records · outputs and prompts are not stored.</p></div></div>{report?.recent?.length?<div className="table-scroll"><table><thead><tr><th>Time</th><th>Primary → candidate</th><th>Status</th><th>Latency</th><th>Cost</th><th>Similarity</th><th>A/B variant</th></tr></thead><tbody>{report.recent.slice(0,100).map((item:any)=><tr key={item.request_id}><td>{date(item.created_at)}</td><td>{item.primary_provider} → {item.candidate_provider}</td><td>{item.primary_status} / {item.candidate_status}</td><td>{fmt(item.primary_latency_ms)} / {fmt(item.candidate_latency_ms)} ms</td><td>{money(item.primary_cost_inr)} / {money(item.candidate_cost_inr)}</td><td>{item.output_similarity_f1==null?"—":fmt(item.output_similarity_f1*100,1)+"%"}</td><td>{item.routing_variant||"—"}</td></tr>)}</tbody></table></div>:<Empty text="Comparison rows will appear after the first shadow run."/>}</section>
    <div className="panel-note">Shadow calls are billable, quota-accounted, and asynchronous. Similarity is computed after PII redaction, and raw model responses are not persisted.</div>
  </>;
}


function GatewayPlayground({providers,onTraceRefresh}:{providers:string[];onTraceRefresh:()=>Promise<void>}) {
  const [model,setModel]=useState(()=>providers.includes("ollama")?"ollama/qwen2.5:3b":"auto");
  const modelOptions=configuredModelOptions(providers);
  const [message,setMessage]=useState("Get the current weather for Hyderabad and Bangalore. Use the weather tool for both cities.");
  const [systemInstruction,setSystemInstruction]=useState("You are a helpful assistant. When the user asks for weather, call get_weather separately for every city requested. Do not invent weather data.");
  const [temperature,setTemperature]=useState("0.2");
  const [maxTokens,setMaxTokens]=useState("500");
  const [stream,setStream]=useState(false);
  const [chaos,setChaos]=useState("");
  const [tools,setTools]=useState("");
  const [responseFormat,setResponseFormat]=useState("");
  const [extraFields,setExtraFields]=useState("{\n  \"top_p\": 1.0,\n  \"frequency_penalty\": 0,\n  \"presence_penalty\": 0\n}");
  const [advanced,setAdvanced]=useState(false);
  const [toolMode,setToolMode]=useState(false);
  const [busy,setBusy]=useState(false);
  const [answer,setAnswer]=useState("");
  const [raw,setRaw]=useState<any>(null);
  const [meta,setMeta]=useState<any>(null);
  const [toolResults,setToolResults]=useState<any[]>([]);
  const [localError,setLocalError]=useState("");
  const [showRaw,setShowRaw]=useState(false);
  useEffect(()=>{
    if(model!=="auto"&&!modelOptions.some(option=>option.value===model)) setModel("auto");
  },[providers]);

  const useExampleTool=()=>{
    setTools(JSON.stringify([{type:"function",function:{name:"get_weather",description:"Return a clearly labelled demo weather fixture for a city (not live weather).",parameters:{type:"object",properties:{city:{type:"string",description:"City name"}},required:["city"],additionalProperties:false}}}],null,2));
    setToolMode(true);
    setStream(false);
  };
  const useExampleSchema=()=>setResponseFormat(JSON.stringify({type:"json_schema",json_schema:{name:"support_answer",strict:true,schema:{type:"object",properties:{answer:{type:"string"},category:{type:"string"}},required:["answer","category"],additionalProperties:false}}},null,2));

  const executeTool=async(call:any)=>{
    const name=call?.function?.name;
    let args:any={};
    try { args=typeof call?.function?.arguments==="string"?JSON.parse(call.function.arguments||"{}"):call?.function?.arguments||{}; }
    catch { return {tool:name||"unknown",arguments:call?.function?.arguments,result:{error:"Tool arguments were not valid JSON."},status:"error",source:"Local tool runner"}; }
    if(name!=="get_weather") return {tool:name||"unknown",arguments:args,result:{error:`No local executor is registered for '${name}'.`},status:"unsupported",source:"Local tool runner"};
    const city=String(args.city||"").trim();
    if(!city) return {tool:name,arguments:args,result:{error:"The city argument is required."},status:"error",source:"Local tool runner"};
    const fixtures:Record<string,any>={
      hyderabad:{temperature_c:29,condition:"Partly cloudy",humidity_percent:48,wind_kph:13},
      bangalore:{temperature_c:24,condition:"Cloudy",humidity_percent:62,wind_kph:10},
      bengaluru:{temperature_c:24,condition:"Cloudy",humidity_percent:62,wind_kph:10}
    };
    const data=fixtures[city.toLowerCase()];
    if(!data) return {tool:name,arguments:args,result:{error:`No demo fixture configured for ${city}. Try Hyderabad or Bangalore.`},status:"error",source:"Local mock fixture"};
    return {tool:name,arguments:args,result:{city, ...data, data_mode:"SIMULATED_DEMO_FIXTURE_NOT_LIVE_WEATHER"},status:"success",source:"Local mock fixture · not live weather"};
  };

  const send=async()=>{
    setBusy(true);setAnswer("");setRaw(null);setMeta(null);setToolResults([]);setLocalError("");
    let parsedTools:any,parsedFormat:any,parsedExtra:any;
    try {
      if(!message.trim()) throw new Error("Enter a message first.");
      if(tools.trim()) { parsedTools=JSON.parse(tools); if(!Array.isArray(parsedTools)) throw new Error("Tools must be a JSON array. Wrap each tool definition inside [ ]."); }
      if(responseFormat.trim()) parsedFormat=JSON.parse(responseFormat);
      if(extraFields.trim()) parsedExtra=JSON.parse(extraFields);
      if(parsedExtra && (Array.isArray(parsedExtra)||typeof parsedExtra!=="object")) throw new Error("Additional request fields must be a JSON object.");
      if(toolMode && !parsedTools?.length) throw new Error("Load or provide at least one tool definition before enabling tool execution.");
      if(toolMode && stream) throw new Error("Turn off streaming to run the automatic tool-execution loop. Streaming remains available for normal text requests.");
    } catch(e) { setLocalError(e instanceof Error?e.message:"Invalid request options");setBusy(false);return; }

    const messages:any[]=[];
    if(systemInstruction.trim()) messages.push({role:"system",content:systemInstruction.trim()});
    messages.push({role:"user",content:message.trim()});
    const headers:Record<string,string>={"Accept":stream?"text/event-stream":"application/json","Content-Type":"application/json"};
    if(getApiKey()) headers.Authorization=`Bearer ${getApiKey()}`;
    if(chaos.trim()) headers["X-Tomato-Chaos"]=`fail-provider=${chaos.trim()}`;
    const started=performance.now();
    const requestGateway=async(msgs:any[],includeTools:boolean,allowStream:boolean)=>{
      const body:any={...(parsedExtra||{}),model,messages:msgs,temperature:Number(temperature),stream:allowStream};
      if(maxTokens.trim()) body.max_tokens=Number(maxTokens);
      if(includeTools&&parsedTools) body.tools=parsedTools;
      if(parsedFormat) body.response_format=parsedFormat;
      const response=await fetch(`${getBaseUrl()}/v1/chat/completions`,{method:"POST",headers:{...headers,Accept:allowStream?"text/event-stream":"application/json"},body:JSON.stringify(body)});
      if(!response.ok){let detail=`${response.status} ${response.statusText}`;try{const j=await response.json();detail=j?.error?.message||j?.detail||JSON.stringify(j);}catch{}throw new Error(String(detail));}
      if(!allowStream) { const data=await response.json(); data._gateway_request_id=response.headers.get("X-Request-ID"); data._http_status=response.status; return data; }
      if(!response.body) throw new Error("Streaming response body is unavailable.");
      const reader=response.body.getReader(),decoder=new TextDecoder();let buffer="",collected="",last:any=null;
      while(true){const {value,done}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true});const lines=buffer.split("\n");buffer=lines.pop()||"";for(const line of lines){const t=line.trim();if(!t.startsWith("data:"))continue;const payload=t.slice(5).trim();if(!payload||payload==="[DONE]")continue;try{const chunk=JSON.parse(payload);last=chunk;const delta=chunk.choices?.[0]?.delta?.content;if(typeof delta==="string"){collected+=delta;setAnswer(collected);}}catch{}}}
      const result=last||{choices:[{message:{content:collected},finish_reason:"stop"}]}; result._gateway_request_id=response.headers.get("X-Request-ID"); result._http_status=response.status; return result;
    };
    try {
      let first=await requestGateway(messages,!!parsedTools,stream);
      let finalData=first;
      const firstMessage=first?.choices?.[0]?.message||{};
      const calls=Array.isArray(firstMessage.tool_calls)?firstMessage.tool_calls:[];
      if(toolMode&&calls.length){
        const assistantToolMessage={role:"assistant",content:firstMessage.content||null,tool_calls:calls};
        const executed=[];
        for(const call of calls){executed.push(await executeTool(call));}
        setToolResults(executed);
        const toolMessages=executed.map((item:any,index:number)=>({role:"tool",tool_call_id:calls[index]?.id,content:JSON.stringify(item.result)}));
        const followupMessages=[...messages,assistantToolMessage,...toolMessages];
        finalData=await requestGateway(followupMessages,false,false);
        const finalContent=finalData?.choices?.[0]?.message?.content;
        setAnswer(typeof finalContent==="string"?finalContent:JSON.stringify(finalData?.choices?.[0]?.message||finalData,null,2));
        setRaw({initial_tool_call_response:first,tool_execution_results:executed,final_gateway_response:finalData});
      } else {
        const content=firstMessage.content;
        setAnswer(typeof content==="string"&&content?content:JSON.stringify(firstMessage.tool_calls||first,null,2));
        setRaw(first);
      }
      setMeta({http_status:first?._http_status||200,elapsed_ms:Math.round(performance.now()-started),stream,request_id:finalData?._gateway_request_id||first?._gateway_request_id||"See trace explorer",model:finalData?.model||first?.model||model,usage:finalData?.usage||first?.usage,finish_reason:finalData?.choices?.[0]?.finish_reason||first?.choices?.[0]?.finish_reason,tool_call_count:calls.length,tools_executed:toolMode&&calls.length>0});
      await onTraceRefresh();
    } catch(e){setLocalError(e instanceof Error?e.message:"Gateway request failed");}
    finally{setBusy(false);}
  };

  return <>
    <PageHead eyebrow="GATEWAY / OPENAI-COMPATIBLE API" title="Gateway playground" description="Test the gateway with a simple chat message. Advanced API controls and raw JSON are optional."/>
    <div className="playground-grid">
      <section className="panel">
        <div className="panel-head"><div><h3>Chat with your gateway</h3><p>Write a normal message; the UI builds the OpenAI-compatible request for you.</p></div><span className="status-pill success-pill">Live API</span></div>
        <div className="form-stack">
          <Field label="Model / provider">
            <select value={model} onChange={e=>setModel(e.target.value)}>
              <optgroup label="Configured providers">{modelOptions.map(option=><option key={option.value} value={option.value}>{option.label}</option>)}</optgroup>
              <optgroup label="Gateway routing policy">
                <option value="auto">Auto · team routing policy</option>
                <option value="cheapest">Cheapest</option>
                <option value="fastest">Fastest</option>
                <option value="best-quality">Best quality</option>
              </optgroup>
            </select>
          </Field>
          <div className="panel-note warning-note"><ShieldCheck size={14}/> {providers.includes("groq")?"Groq is available as a configured provider. ":""}{providers.includes("gemini")?"Gemini free-tier quota can be exhausted, and Google may use free-tier prompts to improve products. ":""}Requests are sent through the gateway; use synthetic data with hosted providers.</div>
          <Field label="Your message"><textarea rows={5} value={message} onChange={e=>setMessage(e.target.value)} placeholder="Ask something…"/></Field>
          <label className="toggle-line"><input type="checkbox" checked={toolMode} onChange={e=>{setToolMode(e.target.checked);if(e.target.checked)setStream(false);}}/><span><b>Enable tool execution demo</b><small>Automatically execute supported demo tools, return results to the model, and ask it for a final answer.</small></span></label>
          {toolMode&&<div className="panel-note warning-note">The built-in get_weather executor uses clearly labelled local demo fixtures for Hyderabad and Bangalore. It does not fetch live weather. Other function names are displayed as unsupported unless an executor is registered.</div>}
          <label className="toggle-line"><input type="checkbox" checked={stream} disabled={toolMode} onChange={e=>setStream(e.target.checked)}/><span><b>Stream response (SSE)</b><small>{toolMode?"Disable tool execution to enable streaming.":"Read incremental response deltas from the gateway."}</small></span></label>
          <button className="text-link" onClick={()=>setAdvanced(v=>!v)}>{advanced?"Hide":"Show"} advanced request options</button>
          {advanced&&<>
            <Field label="System instructions (optional)"><textarea rows={3} value={systemInstruction} onChange={e=>setSystemInstruction(e.target.value)} placeholder="Optional instructions for the assistant"/></Field>
            <Field label="Chaos testing · selected provider failure"><select value={chaos} onChange={e=>setChaos(e.target.value)}><option value="">Disabled</option>{providers.map(provider=><option key={provider} value={provider}>{provider} · simulate provider failure</option>)}</select></Field>
            <Field label="Tools definition JSON (optional)"><textarea rows={7} value={tools} onChange={e=>setTools(e.target.value)} placeholder="OpenAI-compatible tools array" spellCheck={false}/></Field>
            <button className="btn secondary small" onClick={useExampleTool}>Load get_weather demo tool</button>
            <Field label="Response format JSON (optional)"><textarea rows={6} value={responseFormat} onChange={e=>setResponseFormat(e.target.value)} placeholder="json_object or json_schema response format" spellCheck={false}/></Field>
            <button className="btn secondary small" onClick={useExampleSchema}>Load JSON Schema example</button>
            <Field label="Additional OpenAI-compatible request fields JSON"><textarea rows={5} value={extraFields} onChange={e=>setExtraFields(e.target.value)} spellCheck={false}/></Field>
            <div className="panel-note">PII redaction and blocked-topic checks are applied by the backend before provider calls. Use synthetic test data only.</div>
          </>}
        </div>
        <button className="btn primary playground-send" disabled={busy||!message.trim()} onClick={()=>void send()}>{busy?"Sending request…":"Send message"} {busy?<RefreshCw size={15} className="spin"/>:<Zap size={15}/>}</button>
        {localError&&<div className="panel-note warning-note">{localError}</div>}
      </section>
      <section className="panel response-panel">
        <div className="panel-head"><div><h3>Assistant response</h3><p>Final answer, tool execution, usage and gateway timing</p></div>{meta&&<span className="status-pill success-pill">HTTP {meta.http_status}</span>}</div>
        {meta?<>
          <div className="detail-grid"><Detail label="Model" value={meta.model||model}/><Detail label="Elapsed" value={`${fmt(meta.elapsed_ms)} ms`}/><Detail label="Prompt tokens" value={fmt(meta.usage?.prompt_tokens)}/><Detail label="Completion tokens" value={fmt(meta.usage?.completion_tokens)}/><Detail label="Total tokens" value={fmt(meta.usage?.total_tokens)}/><Detail label="Finish reason" value={meta.finish_reason||"—"}/><Detail label="Tool calls" value={String(meta.tool_call_count||0)}/><Detail label="Gateway request" value={meta.request_id||"—"}/></div>
          <h4>Final answer</h4><pre className="playground-answer">{answer}</pre>
          {toolResults.length>0&&<><div className="sample-head"><b>Tool execution results ({toolResults.length})</b><span className="status-pill success-pill">Executed in UI</span></div>{toolResults.map((item:any,i:number)=><div className="tool-result" key={`${item.tool}-${i}`}><div className="sample-head"><b>{item.tool}</b><span className={`status-pill ${item.status==="success"?"success-pill":"warning-pill"}`}>{item.status}</span></div><small className="field-hint">Arguments</small><pre className="sample-output">{JSON.stringify(item.arguments,null,2)}</pre><small className="field-hint">Result · {item.source}</small><pre className="sample-output">{JSON.stringify(item.result,null,2)}</pre></div>)}</>}
          {meta.tools_executed&&<div className="panel-note">Tool cycle completed: model tool calls → local executor → tool result messages → second gateway request → final assistant answer.</div>}
          <div className="sample-head"><b>Raw request / response details</b><button className="text-link" onClick={()=>setShowRaw(v=>!v)}>{showRaw?"Hide":"Show"}</button></div>
          {showRaw&&<pre className="sample-output">{JSON.stringify(raw,null,2)}</pre>}
        </>:<Empty text="Enter a message and send it to see the gateway response here."/>}
        <div className="panel-note">Normal chat requires only your message. Advanced settings are optional. Tool execution runs clearly labelled demo fixtures; the refund agent has its own mock-order tool workflow.</div>
      </section>
    </div>
  </>;
}

function ApiTestBench({providers,onTraceRefresh}:{providers:string[];onTraceRefresh:()=>Promise<void>}) {
  const [health,setHealth]=useState<any>(null);const [providerData,setProviderData]=useState<any>(null);const [cache,setCache]=useState<any>(null);const [shadow,setShadow]=useState<any>(null);const [busy,setBusy]=useState("");const [error,setError]=useState("");const [team,setTeam]=useState({rpm:60,budget_inr:1000,blocked_topics:"",routing_strategy:"auto"});const [createdKey,setCreatedKey]=useState("");
  const run=async(name:string,fn:()=>Promise<any>)=>{setBusy(name);setError("");try{const r=await fn();if(name==="health")setHealth(r);if(name==="providers")setProviderData(r);if(name==="cache")setCache(r);if(name==="shadow")setShadow(r);}catch(e){setError(`${name}: ${e instanceof Error?e.message:"Request failed"}`);}finally{setBusy("");}};
  const refreshAll=async()=>{await run("health",()=>api<any>("/health"));await run("providers",()=>api<any>("/api/eval/providers"));await run("cache",()=>api<any>("/api/eval/cache/stats"));await run("shadow",()=>api<any>("/api/eval/shadow/stats"));};
  const createTeam=async()=>{setBusy("team");setError("");setCreatedKey("");try{const r:any=await post("/api/eval/team",{rpm:team.rpm,budget_inr:team.budget_inr,blocked_topics:team.blocked_topics.split(",").map(x=>x.trim()).filter(Boolean),routing_strategy:team.routing_strategy});setCreatedKey(r.api_key||"");}catch(e){setError(e instanceof Error?e.message:"Could not create evaluation team. Check whether evaluation hooks are enabled.");}finally{setBusy("");}};
  return <><PageHead eyebrow="PLATFORM / API COVERAGE" title="API test bench" description="Run the backend's existing diagnostics and evaluation-hook endpoints from the UI. These are live calls—not mocked status cards." action={<button className="btn secondary" disabled={!!busy} onClick={()=>void refreshAll()}><RefreshCw size={14}/> Refresh all</button>}/>{error&&<div className="panel-note warning-note">{error}</div>}<div className="diagnostic-grid"><DiagnosticCard title="API / dependency health" endpoint="GET /health" value={health?.status||"Not checked"} detail={health?.dependencies||health?.reason||"Checks API, PostgreSQL and Redis readiness."} loading={busy==="health"} onClick={()=>void run("health",()=>api<any>("/health"))}/><DiagnosticCard title="Provider registry" endpoint="GET /api/eval/providers" value={`${(providerData?.providers||providers).length} registered`} detail={providerData?.providers||providers} loading={busy==="providers"} onClick={()=>void run("providers",()=>api<any>("/api/eval/providers"))}/><DiagnosticCard title="Semantic cache metrics" endpoint="GET /api/eval/cache/stats" value={cache?"Loaded":"Not checked"} detail={cache||"Team-scoped cache hit/miss counters and metrics."} loading={busy==="cache"} onClick={()=>void run("cache",()=>api<any>("/api/eval/cache/stats"))}/><DiagnosticCard title="Shadow traffic metrics" endpoint="GET /api/eval/shadow/stats" value={shadow?"Loaded":"Not checked"} detail={shadow||"Team-scoped shadow success/failure counters."} loading={busy==="shadow"} onClick={()=>void run("shadow",()=>api<any>("/api/eval/shadow/stats"))}/></div><section className="panel team-hook-panel"><div className="panel-head"><div><h3>Evaluation team / API key hook</h3><p>POST /api/eval/team · creates a test team and returns its one-time bearer key.</p></div><span className="status-pill neutral">Evaluation hook</span></div><div className="run-form"><Field label="Requests per minute"><input type="number" min="1" value={team.rpm} onChange={e=>setTeam({...team,rpm:Number(e.target.value)})}/></Field><Field label="Budget (INR)"><input type="number" min="1" step="0.01" value={team.budget_inr} onChange={e=>setTeam({...team,budget_inr:Number(e.target.value)})}/></Field><Field label="Routing strategy"><select value={team.routing_strategy} onChange={e=>setTeam({...team,routing_strategy:e.target.value})}><option value="auto">auto</option><option value="cheapest">cheapest</option><option value="fastest">fastest</option><option value="best-quality">best-quality</option></select></Field><Field label="Blocked topics (comma-separated)"><input value={team.blocked_topics} onChange={e=>setTeam({...team,blocked_topics:e.target.value})} placeholder="e.g. medical diagnosis, investment advice"/></Field></div><button className="btn primary" disabled={!!busy} onClick={()=>void createTeam()}>{busy==="team"?"Creating…":"Create evaluation team and key"}</button>{createdKey&&<div className="created-key"><b>One-time API key returned by backend</b><code>{createdKey}</code><button className="btn secondary small" onClick={()=>{void navigator.clipboard?.writeText(createdKey);}}>Copy key</button><small>Save this key now. The backend only returns the raw key at creation time. It does not switch the current workspace automatically.</small></div>}<div className="panel-note warning-note">If this returns 404, evaluation hooks are disabled in the backend configuration. This endpoint creates a new test team each time; avoid repeated clicks.</div></section><section className="panel"><div className="panel-head"><div><h3>Other API workflows covered in this console</h3><p>Use the dedicated pages to exercise these routes with real data.</p></div></div><div className="api-route-list">{[["POST /v1/chat/completions","Gateway playground","Chat, streaming, routing, fallback, guardrails, structured output and tool schemas"],["GET /api/traces · GET /api/traces/{trace_id} · GET /api/traces/dashboard","Trace explorer / Overview","Trace list, span details and latency, reliability, cache and spend metrics"],["/api/prompts/templates/*","Prompt registry","Create templates, create versions, list versions, promote and render prompts"],["/api/evaluations/*","Evaluations","Create/list datasets, run prompt/model comparisons, inspect individual samples and compare runs"],["GET /api/agents/refund/orders/{order_id} · POST /api/agents/refund","Refund agent","Mock order lookup, agent workflow, tool results and gateway trace" ]].map(([route,page,desc])=><div className="api-route-row" key={route}><code>{route}</code><b>{page}</b><small>{desc}</small></div>)}</div></section></>;
}
function DiagnosticCard({title,endpoint,value,detail,loading,onClick}:{title:string;endpoint:string;value:string;detail:any;loading:boolean;onClick:()=>void}) { return <section className="panel diagnostic-card"><div className="diagnostic-card-head"><div><h3>{title}</h3><small>{endpoint}</small></div><button className="btn secondary small" disabled={loading} onClick={onClick}>{loading?"Loading…":"Run"}</button></div><b className="diagnostic-value">{value}</b><pre className="sample-output">{typeof detail==="string"?detail:JSON.stringify(detail,null,2)}</pre></section>; }

function AdminPage() {
  const [adminInput,setAdminInput]=useState(getAdminKey());
  const [teams,setTeams]=useState<any[]>([]);
  const [providers,setProviders]=useState<any[]>([]);
  const [selectedId,setSelectedId]=useState("");
  const [selected,setSelected]=useState<any>(null);
  const [draft,setDraft]=useState<any>(null);
  const [teamName,setTeamName]=useState("");
  const [newKeyName,setNewKeyName]=useState("team-api-key");
  const [oneTimeKey,setOneTimeKey]=useState("");
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const load=async()=>{
    setBusy(true);setError("");
    try {
      const [teamResult,providerResult]=await Promise.all([
        api<{teams:any[]}>("/api/admin/teams"),
        api<{providers:any[]}>("/api/admin/providers")
      ]);
      setTeams(teamResult.teams||[]);setProviders(providerResult.providers||[]);
      if(selectedId) await selectTeam(selectedId);
    } catch(e) { setError(e instanceof Error?e.message:"Admin API request failed"); }
    finally { setBusy(false); }
  };
  const selectTeam=async(id:string)=>{
    setSelectedId(id);setSelected(null);setDraft(null);
    if(!id)return;
    const result=await api<{team:any}>(`/api/admin/teams/${encodeURIComponent(id)}`);
    setSelected(result.team);setDraft({...result.team});
  };
  useEffect(()=>{if(getAdminKey())void load();},[]);
  const connect=async()=>{setAdminKey(adminInput);await load();};
  const saveTeam=async()=>{
    if(!draft)return;
    setBusy(true);setError("");
    try {
      await api(`/api/admin/teams/${encodeURIComponent(draft.id)}`,{method:"PATCH",body:JSON.stringify({
        rpm_limit:Number(draft.rpm_limit),budget_inr:Number(draft.budget_inr),token_budget:Number(draft.token_budget),
        routing_strategy:draft.routing_strategy,blocked_topics:draft.blocked_topics||[],
        ab_test_enabled:Boolean(draft.ab_test_enabled),ab_candidate_provider:draft.ab_candidate_provider||null,
        ab_traffic_percent:Number(draft.ab_traffic_percent||10)
      })});
      await load();
    } catch(e) { setError(e instanceof Error?e.message:"Team update failed"); }
    finally { setBusy(false); }
  };
  const createTeam=async()=>{
    setBusy(true);setError("");setOneTimeKey("");
    try {
      const result=await post<any>("/api/admin/teams",{name:teamName,rpm_limit:60,budget_inr:1000,token_budget:1000000,routing_strategy:"best-quality",blocked_topics:[]});
      setTeamName("");setOneTimeKey(result.api_key);setSelectedId(result.team_id);await load();await selectTeam(result.team_id);
    } catch(e) { setError(e instanceof Error?e.message:"Team creation failed"); }
    finally { setBusy(false); }
  };
  const createKey=async()=>{
    if(!selected)return;
    setBusy(true);setError("");setOneTimeKey("");
    try {
      const result=await post<any>(`/api/admin/teams/${encodeURIComponent(selected.id)}/keys`,{name:newKeyName,rpm_limit:60,expires_in_days:30});
      setOneTimeKey(result.api_key);await load();
    } catch(e) { setError(e instanceof Error?e.message:"API key creation failed"); }
    finally { setBusy(false); }
  };
  const revokeKey=async(id:string)=>{
    if(!selected||!confirm("Revoke this API key?"))return;
    try { await post(`/api/admin/teams/${encodeURIComponent(selected.id)}/keys/${encodeURIComponent(id)}/revoke`,{});await load(); }
    catch(e) { setError(e instanceof Error?e.message:"API key revocation failed"); }
  };
  return <><PageHead eyebrow="CONTROL PLANE / ADMIN" title="Platform administration" description="Cross-team budgets, routing, keys, spend and provider health. Admin credentials are held in memory only."/>
    <section className="panel"><div className="panel-head"><div><h3>Admin authentication</h3><p>Configure ADMIN_API_KEY on the server and keep it in deployment secrets.</p></div></div><div className="inline-create"><input type="password" autoComplete="off" value={adminInput} onChange={e=>setAdminInput(e.target.value)} placeholder="Platform admin key"/><button className="btn primary" disabled={busy||!adminInput.trim()} onClick={()=>void connect()}>{busy?"Connecting…":"Authenticate"}</button><button className="btn secondary" onClick={()=>{setAdminKey("");setAdminInput("");setTeams([]);setProviders([]);setSelected(null);setSelectedId("");}}>Clear admin key</button></div>{error&&<div className="panel-note warning-note">{error}</div>}</section>
    {getAdminKey()&&<><div className="stat-grid"><Stat label="Teams" value={fmt(teams.length)} sub="Across the platform" icon={Boxes}/><Stat label="Providers healthy" value={fmt(providers.filter(p=>p.healthy).length)} sub={`${providers.length} configured provider probes`} icon={Activity} tone="blue"/><Stat label="Provider probes" value={busy?"Checking…":"Live"} sub="Health status is not a billing guarantee" icon={Server} tone="purple"/></div>
    <section className="panel table-panel"><div className="panel-head"><div><h3>Teams and spend</h3><p>Monthly spend and tokens per team · select a team to edit governance or keys.</p></div><button className="btn secondary small" disabled={busy} onClick={()=>void load()}>Refresh</button></div><div className="table-scroll"><table><thead><tr><th>Team</th><th>Status</th><th>RPM</th><th>Monthly spend</th><th>Tokens</th><th>Routing</th></tr></thead><tbody>{teams.map(team=><tr key={team.id} className="click-row" onClick={()=>void selectTeam(team.id)}><td><b>{team.name}</b><small className="mono">{team.id}</small></td><td>{team.is_active?"Active":"Inactive"}</td><td>{fmt(team.rpm_limit)}</td><td>{money(team.usage?.spend_inr)}</td><td>{fmt(team.usage?.tokens)}</td><td>{team.routing_strategy}</td></tr>)}</tbody></table></div>{!teams.length&&<Empty text="No teams returned. Authenticate with the platform admin key."/>}</section>
    <section className="panel"><div className="panel-head"><div><h3>Create team</h3><p>Creates a team and returns its initial API key once.</p></div></div><div className="inline-create"><input value={teamName} onChange={e=>setTeamName(e.target.value)} placeholder="Team name"/><button className="btn primary" disabled={busy||!teamName.trim()} onClick={()=>void createTeam()}>Create team</button></div></section>
    {selected&&draft&&<section className="panel"><div className="panel-head"><div><h3>{selected.name}</h3><p>Team governance · monthly use: {money(selected.usage?.spend_inr)} / {money(selected.budget_inr)}</p></div></div><div className="form-grid"><Field label="Requests per minute"><input type="number" min="1" max="600" value={draft.rpm_limit} onChange={e=>setDraft({...draft,rpm_limit:e.target.value})}/></Field><Field label="Monthly INR budget"><input type="number" min="1" value={draft.budget_inr} onChange={e=>setDraft({...draft,budget_inr:e.target.value})}/></Field><Field label="Monthly token budget"><input type="number" min="100" value={draft.token_budget} onChange={e=>setDraft({...draft,token_budget:e.target.value})}/></Field><Field label="Routing strategy"><select value={draft.routing_strategy} onChange={e=>setDraft({...draft,routing_strategy:e.target.value})}><option value="auto">Auto</option><option value="cheapest">Cheapest</option><option value="fastest">Fastest</option><option value="best-quality">Best quality</option></select></Field><Field label="Blocked topics"><input value={(draft.blocked_topics||[]).join(", ")} onChange={e=>setDraft({...draft,blocked_topics:e.target.value.split(",").map((x:string)=>x.trim()).filter(Boolean)})}/></Field><label className="toggle-line"><input type="checkbox" checked={Boolean(draft.ab_test_enabled)} onChange={e=>setDraft({...draft,ab_test_enabled:e.target.checked})}/><span><b>Enable A/B routing</b><small>Apply to auto-routed traffic.</small></span></label>{draft.ab_test_enabled&&<><Field label="Candidate provider"><select value={draft.ab_candidate_provider||""} onChange={e=>setDraft({...draft,ab_candidate_provider:e.target.value})}><option value="">Choose provider</option>{providers.map(p=><option key={p.name} value={p.name}>{p.name}</option>)}</select></Field><Field label="Candidate traffic (%)"><input type="number" min="1" max="50" value={draft.ab_traffic_percent||10} onChange={e=>setDraft({...draft,ab_traffic_percent:Number(e.target.value)})}/></Field></>}<button className="btn primary" disabled={busy} onClick={()=>void saveTeam()}>Save team policy</button></div><div className="panel-head key-list-head"><div><h3>API keys</h3><p>Only key prefixes are listed; raw keys are never retrievable.</p></div></div><div className="inline-create"><input value={newKeyName} onChange={e=>setNewKeyName(e.target.value)} placeholder="Key name"/><button className="btn secondary" disabled={busy||!newKeyName.trim()} onClick={()=>void createKey()}>Create API key</button></div><div className="table-scroll"><table><thead><tr><th>Name</th><th>Prefix</th><th>RPM</th><th>Status</th><th>Expires</th><th/></tr></thead><tbody>{(selected.keys||[]).map((key:any)=><tr key={key.id}><td>{key.name}</td><td><code>{key.prefix}</code></td><td>{key.rpm_limit}</td><td>{key.is_active?"Active":"Revoked"}</td><td>{key.expires_at?date(key.expires_at):"Never"}</td><td>{key.is_active&&<button className="btn danger small" onClick={()=>void revokeKey(key.id)}>Revoke</button>}</td></tr>)}</tbody></table></div></section>}
    {oneTimeKey&&<section className="panel secret-reveal"><b>Copy this API key now; it will not be shown again.</b><code>{oneTimeKey}</code><button className="btn secondary small" onClick={()=>{void navigator.clipboard.writeText(oneTimeKey);}}>Copy key</button></section>}
    <section className="panel"><div className="panel-head"><div><h3>Provider health</h3><p>Credentials and endpoints are configured through environment secrets; probes only check reachability.</p></div></div>{providers.map(provider=><div className="provider-row" key={provider.name}><div className="provider-logo">{provider.name.slice(0,1).toUpperCase()}</div><div className="provider-info"><b>{provider.name}</b><small>{provider.configured_model} · {fmt(provider.probe_latency_ms)} ms</small></div><span className={`status-pill ${provider.healthy?"success-pill":"error-pill"}`}>{provider.healthy?"Healthy":"Unreachable"}</span></div>)}</section></>}
  </>;
}

function SettingsPage({base,connected,disconnect}:{base:string;connected:boolean;disconnect:()=>void}) { return <><PageHead eyebrow="WORKSPACE / SETTINGS" title="Workspace settings" description="Connection details for this frontend and the Tomato API."/><div className="settings-grid"><section className="panel"><div className="panel-head"><div><h3>API connection</h3><p>Frontend environment configuration</p></div><span className={`status-pill ${connected?"success-pill":"neutral"}`}>{connected?"Connected":"Disconnected"}</span></div><div className="setting-line"><span>API base URL</span><code>{base}</code></div><div className="setting-line"><span>Authentication</span><b>Bearer team API key</b></div><div className="setting-line"><span>Key storage</span><b>In-memory session only</b></div><button className="btn secondary danger-btn" onClick={disconnect}>Disconnect and clear key</button></section><section className="panel"><div className="panel-head"><div><h3>Backend capabilities</h3><p>What this console can currently manage</p></div></div>{["Read team-scoped usage and traces","Read configured provider registry","Create and promote prompt versions","Create datasets and run evaluations","View evaluation history and individual sample outputs","Run OpenAI-compatible chat completions, streaming, tool-call and JSON-schema tests","Inspect cache and shadow traffic counters","Check API, PostgreSQL and Redis readiness"].map(x=><div className="capability" key={x}><Check size={15}/>{x}</div>)}<div className="panel-note">Team and key controls are scoped to the authenticated team. Secrets are shown only once when a key is created.</div></section><TeamControls/></div></>; }

function TeamControls() {
  const [settings,setSettings] = useState<any>(null);
  const [keys,setKeys] = useState<any[]>([]);
  const [name,setName] = useState("reviewer-key");
  const [newSecret,setNewSecret] = useState("");
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState("");
  const refresh = async () => { const [s,k] = await Promise.all([api<any>("/api/workspace/settings"),api<any>("/api/workspace/keys")]); setSettings(s); setKeys(k.keys||[]); };
  useEffect(()=>{ void refresh().catch(e=>setMessage(String(e))); },[]);
  const save = async () => { if(!settings)return; setBusy(true); try { await api("/api/workspace/settings",{method:"PATCH",body:JSON.stringify({rpm_limit:Number(settings.rpm_limit),budget_inr:Number(settings.budget_inr),token_budget:Number(settings.token_budget),routing_strategy:settings.routing_strategy,blocked_topics:settings.blocked_topics||[],ab_test_enabled:Boolean(settings.ab_test_enabled),ab_candidate_provider:settings.ab_candidate_provider||null,ab_traffic_percent:Number(settings.ab_traffic_percent||10)})}); setMessage("Workspace limits and routing policy saved."); await refresh(); } catch(e){setMessage(String(e));} finally{setBusy(false);} };
  const create = async () => { try { const r=await post<any>("/api/workspace/keys",{name,rpm_limit:60,expires_in_days:30}); setNewSecret(r.api_key); setMessage("Copy this API key now. It will not be shown again."); await refresh(); } catch(e){setMessage(String(e));} };
  const revoke = async (id:string) => { if(!confirm("Revoke this API key?"))return; try { await post(`/api/workspace/keys/${id}/revoke`,{}); await refresh(); setMessage("API key revoked."); } catch(e){setMessage(String(e));} };
  return <section className="panel workspace-controls"><div className="panel-head"><div><h3>Team governance controls</h3><p>Manage your authenticated team's limits and routing policy.</p></div></div>
    {settings && <div className="form-grid"><Field label="Requests per minute"><input type="number" min="1" max="600" value={settings.rpm_limit} onChange={e=>setSettings({...settings,rpm_limit:e.target.value})}/></Field><Field label="Monthly budget (INR)"><input type="number" min="1" value={settings.budget_inr} onChange={e=>setSettings({...settings,budget_inr:e.target.value})}/></Field><Field label="Monthly token budget"><input type="number" min="100" value={settings.token_budget} onChange={e=>setSettings({...settings,token_budget:e.target.value})}/></Field><Field label="Default routing strategy"><select value={settings.routing_strategy} onChange={e=>setSettings({...settings,routing_strategy:e.target.value})}><option value="auto">Auto</option><option value="cheapest">Cheapest</option><option value="fastest">Fastest</option><option value="best-quality">Best quality</option></select></Field><Field label="Blocked topics (comma separated)"><input value={(settings.blocked_topics||[]).join(", ")} onChange={e=>setSettings({...settings,blocked_topics:e.target.value.split(",").map((x:string)=>x.trim()).filter(Boolean)})}/></Field><button className="btn primary" disabled={busy} onClick={save}>Save team settings</button></div>}
    <div className="panel-head key-list-head"><div><h3>API keys</h3><p>Keys are stored hashed; only prefixes are listed.</p></div></div><div className="inline-create"><input value={name} onChange={e=>setName(e.target.value)} placeholder="New key name"/><button className="btn secondary" onClick={create}>Create API key</button></div>
    {newSecret && <div className="secret-reveal"><b>Copy your new key now</b><code>{newSecret}</code><button className="btn secondary" onClick={()=>{void navigator.clipboard.writeText(newSecret);setMessage("Copied API key.");}}>Copy key</button></div>}
    <div className="table-wrap"><table><thead><tr><th>Name</th><th>Prefix</th><th>RPM</th><th>Status</th><th>Expires</th><th/></tr></thead><tbody>{keys.map(k=><tr key={k.id}><td>{k.name}</td><td><code>{k.prefix}</code></td><td>{k.rpm_limit}</td><td>{k.is_active?"Active":"Revoked"}</td><td>{k.expires_at?date(k.expires_at):"Never"}</td><td>{k.is_active&&<button className="btn danger small" onClick={()=>void revoke(k.id)}>Revoke</button>}</td></tr>)}</tbody></table></div>
    {message&&<div className="panel-note">{message}</div>}
  </section>;
}
function Modal({title,close,children}:{title:string;close:()=>void;children:ReactNode}) { return <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)close();}}><div className="modal"><div className="modal-head"><h3>{title}</h3><button className="icon-btn" onClick={close}><X size={18}/></button></div>{children}</div></div>; }
function Field({label,children}:{label:string;children:ReactNode}) { return <label className="form-field"><span>{label}</span>{children}</label>; }
function Detail({label,value}:{label:string;value:string}) { return <div className="detail-item"><small>{label}</small><b>{value}</b></div>; }
function Empty({text}:{text:string}) { return <div className="empty"><div className="empty-icon"><Database size={19}/></div><p>{text}</p></div>; }

export default App;
