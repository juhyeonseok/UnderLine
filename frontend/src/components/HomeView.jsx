import { useRef, useState } from 'react';
import { api } from '../api.js';
import Icon from './Icon.jsx';

const KINDS = ['강의 슬라이드', '교재와 유인물', '논문', '스캔본'];

/** 첫 화면. PDF를 올리는 일만 한다. */
export default function HomeView({ settings, documents, maxUploadMb, onUploaded, onSelectDoc, onOpenSettings }) {
  const fileInput = useRef(null);
  const [over, setOver] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [msg, setMsg] = useState('');

  const upload = async (file) => {
    if (!file || uploading) return;
    setUploading(true);
    setMsg('');
    try {
      onUploaded(await api.upload(file));
    } catch (e) {
      setMsg(e.message);
      setUploading(false);
    }
  };
  const pick = () => fileInput.current?.click();

  return (
    <div className="view center">
      <div className="column narrow">
        <div className="heading centered">
          <h1>어떤 자료로 시험 대비 자료를 만들까요?</h1>
          <p>PDF를 올리면 읽기, 검증, 정리, 출제까지 한 번에 진행합니다.</p>
        </div>

        {settings && !settings.ready && (
          <div className="notice">
            <Icon name="info" size={16} />
            <span>처음 쓰신다면 먼저 API를 연결해 주세요.</span>
            <button type="button" className="btn link" onClick={onOpenSettings}>설정 열기</button>
          </div>
        )}

        <div
          className={`drop${over ? ' over' : ''}`}
          role="button"
          tabIndex={0}
          onClick={pick}
          onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && pick()}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); upload(e.dataTransfer.files[0]); }}
        >
          <span className="icon-circle"><Icon name="paperclip" size={22} /></span>
          <b>{uploading ? '올리고 살펴보는 중입니다' : 'PDF를 여기에 놓으세요'}</b>
          <span className="btn outline sm">파일 선택</span>
          <span className="drop-hint">한 번에 파일 하나, 최대 {maxUploadMb}MB</span>
        </div>
        <input
          ref={fileInput}
          type="file"
          accept="application/pdf"
          hidden
          onChange={(e) => { upload(e.target.files[0]); e.target.value = ''; }}
        />
        {msg && <p className="msg err">{msg}</p>}

        <div className="kinds">
          <span>이런 자료를 넣을 수 있습니다</span>
          {KINDS.map((k) => <span className="tag neutral" key={k}>{k}</span>)}
        </div>

        {documents.length > 0 && (
          <label className="reuse">
            <span>이미 올린 자료로 만들기</span>
            <select value="" onChange={(e) => onSelectDoc(Number(e.target.value) || null)}>
              <option value="">자료 선택</option>
              {documents.map((d) => <option key={d.id} value={d.id}>{d.title} ({d.pages}쪽)</option>)}
            </select>
          </label>
        )}
      </div>
    </div>
  );
}
