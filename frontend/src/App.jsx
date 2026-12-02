import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from './api.js';
import { applyEvent, emptyStages, failRunning, fromReport } from './stages.js';
import Rail from './components/Rail.jsx';
import SidePanel, { metaOf } from './components/SidePanel.jsx';
import TopBar from './components/TopBar.jsx';
import HomeView from './components/HomeView.jsx';
import ReadyView from './components/ReadyView.jsx';
import ProgressView from './components/ProgressView.jsx';
import ResultView from './components/ResultView.jsx';
import FailedView from './components/FailedView.jsx';
import SettingsDialog from './components/SettingsDialog.jsx';
import ConfirmDelete from './components/ConfirmDelete.jsx';

// 주소 끝의 #job-7 또는 #job-7-outline을 읽어서, 처음 열 때 그 자료와 탭을 보여 준다
const parseHash = () => window.location.hash.match(/^#job-(\d+)(?:-(pdf|outline|detail))?$/);
const INITIAL = parseHash();

// 화면은 한 번에 한 가지 일만 보여 준다.
// 올리기(home) → 확인(ready) → 진행(running) → 결과(done) 순서이고, 설정은 별도의 창으로 연다.
export default function App() {
  const [settings, setSettings] = useState(null);
  const [maxUploadMb, setMaxUploadMb] = useState(200);
  const [documents, setDocuments] = useState([]);
  const [jobs, setJobs] = useState([]);
  const [docId, setDocId] = useState(null);        // 실행 준비 화면에서 고른 자료
  const [job, setJob] = useState(null);            // 화면에 보이는 작업 (실행 기록 포함)
  const [stages, setStages] = useState(emptyStages);
  const [elapsed, setElapsed] = useState(null);
  const [tab, setTab] = useState('pdf');
  const [loadError, setLoadError] = useState('');
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [deleting, setDeleting] = useState(null);  // 지울지 묻고 있는 기록
  const cursor = useRef(0);                        // 지금까지 받은 진행 이벤트의 수

  const refreshLists = useCallback(async () => {
    const [d, j] = await Promise.all([api.documents(), api.jobs()]);
    setDocuments(d.documents);
    setJobs(j.jobs);
    return j.jobs;
  }, []);

  const openJob = useCallback(async (id) => {
    const detail = await api.job(id);
    cursor.current = 0;
    setJob(detail);
    setStages(detail.report ? fromReport(detail.report) : emptyStages());
    setElapsed(detail.total_seconds ?? null);
    setDocId(null);
    setTab('pdf');
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const boot = await api.bootstrap();
        setSettings(boot.settings);
        if (boot.max_upload_mb) setMaxUploadMb(boot.max_upload_mb);
        if (!boot.settings.ready) setSettingsOpen(true);
        const listed = await refreshLists();
        const active = listed.find((j) => j.status === 'running');
        const linked = INITIAL && listed.find((j) => j.id === Number(INITIAL[1]));
        const target = active || linked;
        if (target) await openJob(target.id);
        if (target && target === linked && INITIAL[2]) setTab(INITIAL[2]);
      } catch (e) {
        setLoadError('서버에 연결하지 못했습니다. Django 서버가 켜져 있는지 확인해 주세요.');
      }
    })();
  }, [refreshLists, openJob]);

  const jobId = job?.id;
  const jobStatus = job?.status;

  // 보고 있는 자료를 주소에 남겨서, 새로 고쳐도 같은 화면이 열리게 한다
  const booted = useRef(false);
  useEffect(() => {
    if (!booted.current) {
      booted.current = true;
      return;
    }
    const suffix = tab === 'pdf' ? '' : `-${tab}`;
    window.history.replaceState(null, '', jobId ? `#job-${jobId}${suffix}` : window.location.pathname);
  }, [jobId, tab]);

  // 주소의 #job-번호를 직접 바꾸거나 뒤로 가기를 눌렀을 때도 그 자료를 연다
  useEffect(() => {
    const onHash = async () => {
      const m = parseHash();
      if (!m) return;
      try {
        await openJob(Number(m[1]));
        if (m[2]) setTab(m[2]);
      } catch (e) {
        // 없는 번호이면 지금 화면을 그대로 둔다
      }
    };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, [openJob]);

  // 실행 중인 작업의 진행 이벤트를 주기적으로 받아 온다
  useEffect(() => {
    if (!jobId || jobStatus !== 'running') return undefined;
    let stopped = false;
    let timer;
    const tick = async () => {
      try {
        const p = await api.progress(jobId, cursor.current);
        if (stopped) return;
        cursor.current = p.next;
        if (p.events.length) setStages((s) => p.events.reduce(applyEvent, s));
        if (p.started) setElapsed(p.now - p.started);
        if (p.status !== 'running') {
          const detail = await api.job(jobId);
          if (stopped) return;
          setJob(detail);
          setStages((s) => (detail.report ? fromReport(detail.report) : failRunning(s)));
          if (detail.total_seconds != null) setElapsed(detail.total_seconds);
          setTab('pdf');
          refreshLists();
          return;
        }
      } catch (e) {
        // 잠깐 연결이 끊겨도 다음 주기에 다시 시도한다
      }
      if (!stopped) timer = setTimeout(tick, 800);
    };
    timer = setTimeout(tick, 0);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [jobId, jobStatus, refreshLists]);

  const startJob = useCallback(async (options) => {
    const created = await api.startJob(options);
    cursor.current = 0;
    setStages(emptyStages());
    setElapsed(0);
    setJob({ ...created, report: null });
    setDocId(null);
    refreshLists();
  }, [refreshLists]);

  const goHome = useCallback(() => {
    setJob(null);
    setDocId(null);
  }, []);

  const onUploaded = useCallback((doc) => {
    setDocuments((list) => [doc, ...list.filter((d) => d.id !== doc.id)]);
    setJob(null);
    setDocId(doc.id);
  }, []);

  const remake = useCallback(() => {
    const id = job?.document.id ?? null;
    setJob(null);
    setDocId(id);
  }, [job]);

  // 기록을 지운다. 지금 보고 있는 기록이었으면 첫 화면으로 돌아간다.
  const deleteJob = useCallback(async (target) => {
    await api.deleteJob(target.id);
    setJobs((list) => list.filter((j) => j.id !== target.id));
    if (target.id === jobId) goHome();
    setDeleting(null);
    refreshLists().catch(() => {});
  }, [jobId, goHome, refreshLists]);
  const cancelDelete = useCallback(() => setDeleting(null), []);

  const closeSettings = useCallback(() => setSettingsOpen(false), []);
  const openSettings = useCallback(() => setSettingsOpen(true), []);

  const doc = documents.find((d) => d.id === docId) || null;
  const busy = jobs.some((j) => j.status === 'running');
  let view = 'home';
  if (job) view = job.status === 'running' ? 'running' : job.status === 'done' && job.report ? 'done' : 'failed';
  else if (doc) view = 'ready';

  const jobDoc = job ? documents.find((d) => d.id === job.document.id) : null;
  const title = job ? job.document.title : doc ? doc.title : '새 자료';

  return (
    <div className="app">
      <Rail atHome={view === 'home'} onHome={goHome} onSettings={openSettings} />
      <SidePanel
        jobs={jobs}
        activeJobId={jobId}
        onOpenJob={openJob}
        onDeleteJob={setDeleting}
        onNew={goHome}
        settings={settings}
        onSettings={openSettings}
      />
      <main className="main">
        <TopBar title={title} view={view} job={job} onRemake={remake} />
        {loadError && <p className="msg err banner">{loadError}</p>}
        {view === 'home' && (
          <HomeView
            settings={settings}
            documents={documents}
            maxUploadMb={maxUploadMb}
            onUploaded={onUploaded}
            onSelectDoc={setDocId}
            onOpenSettings={openSettings}
          />
        )}
        {view === 'ready' && (
          <ReadyView
            key={doc.id}
            doc={doc}
            settings={settings}
            busy={busy}
            onStart={startJob}
            onChangeFile={goHome}
            onOpenSettings={openSettings}
          />
        )}
        {view === 'running' && (
          <ProgressView
            job={job}
            stages={stages}
            elapsed={elapsed}
            estimateMinutes={jobDoc?.profile?.estimate?.minutes ?? null}
          />
        )}
        {view === 'done' && <ResultView job={job} stages={stages} settings={settings} tab={tab} onTab={setTab} />}
        {view === 'failed' && <FailedView job={job} stages={stages} onRemake={remake} />}
      </main>
      {settingsOpen && <SettingsDialog settings={settings} onSettings={setSettings} onClose={closeSettings} />}
      {deleting && <ConfirmDelete job={deleting} meta={metaOf(deleting)} onConfirm={deleteJob} onClose={cancelDelete} />}
    </div>
  );
}
