import { api } from '../api.js';
import { formatSeconds } from '../stages.js';
import StageList from './StageList.jsx';

const TABS = [
  ['pdf', '결과 PDF'],
  ['outline', '목차'],
  ['detail', '실행 상세'],
];
const ROLES = [
  ['model_reader', '읽기 · 그림 선별'],
  ['model_verifier', '검증'],
  ['model_writer', '목차 · 정리 · 출제 · 보완'],
  ['model_fallback', '예비'],
];
const ACTION_NAMES = { add_question: '문제 추가', replace_question: '문제 교체' };
const num = (v) => (v || 0).toLocaleString();

function PdfPane({ job }) {
  if (!job.has_result) return <p className="hint">결과 파일을 찾을 수 없습니다.</p>;
  if (!job.report.output?.is_pdf) {
    return (
      <p className="hint">
        Chrome이나 Edge를 찾지 못해서 PDF 대신 HTML로 만들었습니다.{' '}
        <a href={api.resultUrl(job.id)} target="_blank" rel="noreferrer">새 창에서 열기</a>
      </p>
    );
  }
  return <iframe className="viewer" title="결과 PDF" src={api.resultUrl(job.id)} />;
}

function OutlinePane({ report }) {
  const p = report.profile || {};
  return (
    <div className="pane-scroll">
      <div className="profile">
        <span className="tag soft">{p.kind || '종류 미상'}</span>
        <b>{p.subject || report.title}</b>
        {p.language && <span className="sub">본문 언어: {p.language}</span>}
        {p.summary && <p>{p.summary}</p>}
      </div>
      <div className="table-wrap">
        <table>
          <thead><tr><th>단원</th><th>제목</th><th className="num">페이지</th></tr></thead>
          <tbody>
            {(report.sections || []).map((s, i) => (
              <tr key={s.id}>
                <td>{i + 1}</td>
                <td>{s.title}</td>
                <td className="num">p.{s.pages[0]}{s.pages[1] !== s.pages[0] ? ` ~ p.${s.pages[1]}` : ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function UsageTable({ report }) {
  const rows = Object.entries(report.usage || {});
  if (!rows.length) return <p className="hint">저장된 결과를 다시 사용해서 이번 실행에서는 LLM을 호출하지 않았습니다.</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>모델</th><th className="num">요청</th><th className="num">입력 토큰</th>
            <th className="num">출력 토큰</th><th className="num">재시도</th><th className="num">다른 모델로 전환</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([model, u]) => (
            <tr key={model}>
              <td>{model}</td>
              <td className="num">{num(u.requests)}</td>
              <td className="num">{num(u.input_tokens)}</td>
              <td className="num">{num(u.output_tokens)}</td>
              <td className="num">{num(u.retries)}</td>
              <td className="num">{num(u.fallbacks)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ReviewTable({ report }) {
  const rounds = report.review || [];
  if (!rounds.length) return <p className="hint">보완 라운드를 실행하지 않았습니다.</p>;
  const rows = [];
  rounds.forEach((r) => {
    r.executed.forEach((x, i) => rows.push({
      key: `${r.round}-e${i}`, round: r.round, action: ACTION_NAMES[x.action] || x.action,
      page: x.page, focus: x.focus, result: x.result, ok: x.result === '채택',
    }));
    r.rejected_by_code.forEach((x, i) => rows.push({
      key: `${r.round}-r${i}`, round: r.round, action: ACTION_NAMES[x.intent?.action] || x.intent?.action || '-',
      page: x.intent?.page, focus: x.intent?.focus || '', result: `코드가 거절: ${x.reason}`, ok: false,
    }));
    Object.entries(r.skipped_pages || {}).forEach(([page, why]) => rows.push({
      key: `${r.round}-s${page}`, round: r.round, action: '건너뛰기', page, focus: why, result: '', ok: true,
    }));
  });
  return (
    <div className="table-wrap">
      <table>
        <thead><tr><th>라운드</th><th>Planner가 제안한 작업</th><th>페이지</th><th>출제 방향 또는 이유</th><th>결과</th></tr></thead>
        <tbody>
          {rows.map((x) => (
            <tr key={x.key}>
              <td>{x.round}</td>
              <td>{x.action}</td>
              <td>{x.page ? `p.${x.page}` : '-'}</td>
              <td>{x.focus}</td>
              <td>{x.result && <span className={`tag${x.ok ? '' : ' no'}`}>{x.result}</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** 요약 수치, 내부 단계, 모델별 호출, 보완 라운드 기록을 한곳에 모은 탭. */
function DetailPane({ report, stages, settings }) {
  const st = report.stages || {};
  const out = report.output || {};
  const usage = Object.values(report.usage || {});
  const sum = (key) => usage.reduce((a, u) => a + (u[key] || 0), 0);
  const stats = [
    ['페이지', out.pages],
    ['그림', out.figures],
    ['검증에서 고침', st.verify ? `${st.verify['수정']}쪽` : '-'],
    ['LLM 호출', sum('requests')],
    ['재시도', sum('retries')],
  ];
  return (
    <div className="pane-scroll detail">
      <dl className="stats">
        {stats.map(([label, value]) => (
          <div key={label}><dt>{label}</dt><dd>{value ?? '-'}</dd></div>
        ))}
      </dl>

      <h2>단계별 기록</h2>
      <div className="card pad"><StageList stages={stages} /></div>

      <h2>모델별 호출</h2>
      <UsageTable report={report} />

      <h2>보완 라운드</h2>
      <ReviewTable report={report} />

      {settings && (
        <>
          <h2>지금 설정된 역할별 모델</h2>
          <dl className="roles-list">
            {ROLES.map(([key, role]) => (
              <div key={key}><dt>{role}</dt><dd>{settings[key] || '사용 안 함'}</dd></div>
            ))}
          </dl>
        </>
      )}
    </div>
  );
}

/** 결과 화면. 한 줄 요약과 탭 세 개만 둔다. */
export default function ResultView({ job, stages, settings, tab, onTab }) {
  const report = job.report;
  const out = report.output || {};
  const summary = [
    `문제 ${out.questions ?? 0}개`,
    out.sections != null ? `단원 ${out.sections}개` : null,
    out.figures ? `그림 ${out.figures}개` : null,
    report.total_seconds != null ? `${formatSeconds(report.total_seconds)} 걸림` : null,
  ].filter(Boolean).join(' · ');

  return (
    <div className="view result">
      <div className="column wide fill">
        <div className="heading">
          <div className="title-row">
            <h1>{job.document.title} 시험 대비 자료</h1>
            <span className="tag">완료</span>
          </div>
          <p>{summary}</p>
        </div>
        <div className="tabs" role="tablist">
          {TABS.map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={tab === key}
              className={`tab${tab === key ? ' active' : ''}`}
              onClick={() => onTab(key)}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="tab-pane">
          {tab === 'pdf' && <PdfPane job={job} />}
          {tab === 'outline' && <OutlinePane report={report} />}
          {tab === 'detail' && <DetailPane report={report} stages={stages} settings={settings} />}
        </div>
      </div>
    </div>
  );
}
