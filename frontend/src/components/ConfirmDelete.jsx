import { useEffect, useState } from 'react';

/** 기록을 지우기 전에 한 번 확인하는 창. 무엇을 지우고 무엇이 남는지 알려 준다. */
export default function ConfirmDelete({ job, meta, onConfirm, onClose }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && !busy && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose, busy]);

  const remove = async () => {
    setBusy(true);
    setError('');
    try {
      await onConfirm(job);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  };

  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <div className="dialog narrow" role="alertdialog" aria-modal="true" aria-labelledby="confirmTitle" aria-describedby="confirmBody">
        <h2 id="confirmTitle" className="dialog-title">이 기록을 지울까요?</h2>
        <div className="confirm-target">
          <b>{job.document.title}</b>
          <span className={job.status === 'failed' ? 'bad' : ''}>{meta}</span>
        </div>
        <p id="confirmBody" className="confirm-body">
          기록과 결과 파일을 지웁니다. 올린 PDF는 남아 있어서 같은 자료로 다시 만들 수 있습니다.
        </p>
        {error && <p className="msg err">{error}</p>}
        <div className="dialog-actions">
          <button type="button" className="btn outline sm" onClick={onClose} disabled={busy} autoFocus>취소</button>
          <button type="button" className="btn danger sm" onClick={remove} disabled={busy}>지우기</button>
        </div>
      </div>
    </div>
  );
}
