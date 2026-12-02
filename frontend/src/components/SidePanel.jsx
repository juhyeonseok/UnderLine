import { useEffect, useRef } from 'react';
import Icon from './Icon.jsx';

function when(iso) {
  return new Date(iso).toLocaleDateString('ko-KR', { month: 'numeric', day: 'numeric' });
}

export function metaOf(job) {
  if (job.status === 'running') return '만드는 중';
  if (job.status === 'failed') return `만들지 못함 · ${when(job.created_at)}`;
  return `${job.questions ?? 0}문항 · ${when(job.created_at)}`;
}

/** 왼쪽 패널. 새 자료 만들기 버튼, 최근 자료 목록, 연결 상태만 둔다. 목록이 길어지면 목록 안에서만 스크롤된다. */
export default function SidePanel({ jobs, activeJobId, onOpenJob, onDeleteJob, onNew, settings, onSettings }) {
  const ready = Boolean(settings?.ready);
  const list = useRef(null);

  // 보고 있는 자료가 목록의 보이지 않는 곳에 있으면 그 자리까지 스크롤한다
  useEffect(() => {
    list.current?.querySelector('.recent-item.active')?.scrollIntoView({ block: 'nearest' });
  }, [activeJobId, jobs.length]);
  return (
    <aside className="panel">
      <div className="panel-top">
        <div className="brand">밑줄</div>
        <button type="button" className="btn primary sm block" onClick={onNew}>
          <Icon name="plus" size={16} />
          새 자료 만들기
        </button>
      </div>
      <div className="recent">
        <p className="recent-label">최근 자료</p>
        {jobs.length === 0 && <p className="recent-empty">아직 만든 자료가 없습니다.</p>}
        <ul ref={list}>
          {jobs.map((j) => (
            <li key={j.id}>
              <button
                type="button"
                className={`recent-item${j.id === activeJobId ? ' active' : ''}`}
                onClick={() => onOpenJob(j.id)}
                title={j.document.title}
              >
                <span className="recent-title">{j.document.title}</span>
                <span className={`recent-meta${j.status === 'failed' ? ' bad' : ''}`}>{metaOf(j)}</span>
              </button>
              {j.status !== 'running' && (
                <button
                  type="button"
                  className="recent-del"
                  aria-label={`${j.document.title} 기록 지우기`}
                  title="기록 지우기"
                  onClick={() => onDeleteJob(j)}
                >
                  <Icon name="trash" size={16} />
                </button>
              )}
            </li>
          ))}
        </ul>
      </div>
      <footer className="panel-foot">
        <span className={`dot${ready ? '' : ' off'}`} />
        <span className="panel-foot-text">{settings ? (ready ? 'API 연결됨' : 'API 연결이 필요합니다') : '불러오는 중'}</span>
        <button type="button" className="btn link" onClick={onSettings}>설정</button>
      </footer>
    </aside>
  );
}
