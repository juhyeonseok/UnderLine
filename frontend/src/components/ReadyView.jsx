import { useState } from 'react';
import Icon from './Icon.jsx';

/** 올린 자료를 확인하고 옵션을 정한 뒤 시작하는 화면. */
export default function ReadyView({ doc, settings, busy, onStart, onChangeFile, onOpenSettings }) {
  const [opt, setOpt] = useState({ pages: '', useFigures: true, useReview: true, nMc: 3, nSa: 2, language: 'ko' });
  const [msg, setMsg] = useState('');
  const [starting, setStarting] = useState(false);

  const p = doc.profile || {};
  const est = p.estimate || {};
  const hasMineru = Boolean(settings?.has_mineru);
  const ready = Boolean(settings?.ready);
  const meta = [`${doc.pages}쪽`, p.layout, est.minutes != null ? `예상 약 ${est.minutes}분` : null].filter(Boolean).join(' · ');

  const start = async () => {
    setMsg('');
    setStarting(true);
    try {
      await onStart({
        document_id: doc.id,
        pages: opt.pages,
        use_figures: opt.useFigures && hasMineru,
        review_rounds: opt.useReview ? 2 : 0,
        n_mc: Number(opt.nMc),
        n_sa: Number(opt.nSa),
        language: opt.language,
      });
    } catch (e) {
      setMsg(e.message);
      setStarting(false);
    }
  };

  return (
    <div className="view center">
      <div className="column">
        <div className="heading">
          <h1>이 자료로 만들까요?</h1>
          <p>점검이 끝났습니다. 옵션은 기본값 그대로 두어도 됩니다.</p>
        </div>

        <div className="card file-card">
          <span className="icon-circle"><Icon name="book-open" size={22} /></span>
          <div className="file-body">
            <b title={doc.title}>{doc.title}</b>
            <span>{meta}</span>
          </div>
          <span className="tag">점검 완료</span>
          <button type="button" className="btn link" onClick={onChangeFile}>다른 파일</button>
        </div>

        <div className="card options">
          <div className="field-row">
            <label className="field">
              <span>처리할 페이지</span>
              <input type="text" value={opt.pages} placeholder="전체" onChange={(e) => setOpt({ ...opt, pages: e.target.value })} />
            </label>
            <label className="field">
              <span>단원당 객관식</span>
              <input type="number" min="0" max="10" value={opt.nMc} onChange={(e) => setOpt({ ...opt, nMc: e.target.value })} />
            </label>
            <label className="field">
              <span>단원당 주관식</span>
              <input type="number" min="0" max="10" value={opt.nSa} onChange={(e) => setOpt({ ...opt, nSa: e.target.value })} />
            </label>
            <label className="field">
              <span>언어</span>
              <select value={opt.language} onChange={(e) => setOpt({ ...opt, language: e.target.value })}>
                <option value="ko">한국어</option>
                <option value="source">자료와 같은 언어</option>
              </select>
            </label>
          </div>
          <p className="hint">페이지는 "1-14"처럼 적습니다. 비워 두면 전체를 처리합니다.</p>
          <div className="checks">
            <label className="check">
              <input
                type="checkbox"
                checked={opt.useFigures && hasMineru}
                disabled={!hasMineru}
                onChange={(e) => setOpt({ ...opt, useFigures: e.target.checked })}
              />
              <span>그림을 잘라서 넣기</span>
              <span className={`tag${hasMineru ? '' : ' no'}`}>{hasMineru ? '사용 가능' : 'MinerU 경로 미설정'}</span>
            </label>
            <label className="check">
              <input type="checkbox" checked={opt.useReview} onChange={(e) => setOpt({ ...opt, useReview: e.target.checked })} />
              <span>부족한 부분 보완하기</span>
            </label>
          </div>
        </div>

        <div className="action-row">
          <span className="hint grow">
            {busy
              ? '다른 자료를 만드는 중입니다. 끝난 뒤에 시작할 수 있습니다.'
              : ready
                ? '시작한 뒤에는 창을 닫아도 계속 진행됩니다.'
                : 'API가 연결되어 있지 않습니다.'}
            {!ready && <button type="button" className="btn link inline" onClick={onOpenSettings}>설정 열기</button>}
          </span>
          <button type="button" className="btn primary" onClick={start} disabled={busy || starting || !ready}>
            시험 대비 자료 만들기
            <Icon name="paper-plane" size={18} />
          </button>
        </div>
        {msg && <p className="msg err">{msg}</p>}
      </div>
    </div>
  );
}
