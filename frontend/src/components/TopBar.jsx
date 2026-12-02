import { api } from '../api.js';
import Icon from './Icon.jsx';

/** 본문 위의 얇은 막대. 지금 보는 자료의 이름과, 결과 화면에서 쓰는 버튼만 둔다. */
export default function TopBar({ title, view, job, onRemake }) {
  return (
    <header className="topbar">
      <span className="topbar-title" title={title}>{title}</span>
      {view === 'running' && <span className="pill run">만드는 중</span>}
      {view === 'failed' && <span className="pill fail">중단됨</span>}
      {view === 'done' && (
        <div className="topbar-actions">
          <button type="button" className="btn outline sm" onClick={onRemake}>다시 만들기</button>
          {job?.has_result && (
            <a className="btn primary sm" href={api.resultUrl(job.id, true)}>
              <Icon name="download" size={16} />
              {job.report?.output?.is_pdf === false ? '결과 내려받기' : 'PDF 내려받기'}
            </a>
          )}
        </div>
      )}
    </header>
  );
}
