import { useEffect, useState } from 'react';
import { api } from '../api.js';
import Icon from './Icon.jsx';

// 역할 칸. needsVision이 true인 역할은 페이지 이미지를 받으므로 이미지를 읽는 모델만 고를 수 있다.
const ROLES = [
  { key: 'model_reader', label: '읽기 담당', needsVision: true, help: '읽기 담당에 쓸 모델을 누르세요. 두 개를 고르면 요청을 나눠 보냅니다.' },
  { key: 'model_verifier', label: '검증 담당', needsVision: true, help: '검증 담당에 쓸 모델을 누르세요. 읽기 담당과 다른 모델이면 서로 다른 눈으로 확인합니다.' },
  { key: 'model_writer', label: '정리·출제 담당', needsVision: false, help: '목차, 정리, 출제, 보완에 쓸 모델을 누르세요. 글만 다루므로 이미지를 읽지 못하는 모델도 됩니다.' },
];
const ONE_HELP = '모든 역할에 쓸 모델 하나를 누르세요. 페이지 이미지를 읽어야 하므로 이미지를 읽는 모델이어야 합니다.';

const split = (value) => (value || '').split(',').map((m) => m.trim()).filter(Boolean);
const isOne = (f) => split(f.model_reader).length === 1 && f.model_reader === f.model_verifier && f.model_reader === f.model_writer;

/** 설정 창. API 주소와 키를 넣어 연결하면 모델 목록이 나오고, 역할마다 쓸 모델을 눌러서 고른다. */
export default function SettingsDialog({ settings, onSettings, onClose }) {
  const [form, setForm] = useState(null);
  const [apiKey, setApiKey] = useState('');
  const [models, setModels] = useState([]);   // [{ id, vision: true | false | null }]
  const [mode, setMode] = useState('split');  // 'one': 모델 하나로 통일, 'split': 역할별로 나누기
  const [slot, setSlot] = useState('model_reader');
  const [manual, setManual] = useState('');
  const [linkedUrl, setLinkedUrl] = useState(null); // 화면의 모델 목록과 배정이 속한 API 주소. null이면 아직 연결 전이다
  const [loaded, setLoaded] = useState(false);      // 모델 목록 요청이 끝났는지
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);       // { kind: 'ok' | 'err', text }

  useEffect(() => {
    if (!settings) return;
    setForm({ ...settings });
    setMode(isOne(settings) ? 'one' : 'split');
    if (settings.ready) setLinkedUrl(settings.base_url);
  }, [settings]);

  // 이미 연결되어 있으면 창을 열 때 모델 목록을 불러온다 (저장된 키를 사용한다)
  const ready = settings?.ready;
  const savedUrl = settings?.base_url;
  useEffect(() => {
    if (!ready) return;
    api.connect({ base_url: savedUrl, api_key: '' }).then((r) => setModels(r.models)).catch(() => {}).finally(() => setLoaded(true));
  }, [ready, savedUrl]);

  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const body = (f = form) => ({
    base_url: f.base_url.trim(),
    api_key: apiKey.trim(),
    model_reader: f.model_reader,
    model_verifier: f.model_verifier,
    model_writer: f.model_writer,
    model_fallback: f.model_fallback,
    max_concurrency: Number(f.max_concurrency) || 6,
  });

  // 역할이 나뉘어 있으면 읽기 담당의 첫 모델을 예비 모델로 쓴다
  const withFallback = (f, m = mode) => ({ ...f, model_fallback: m === 'one' ? '' : split(f.model_reader)[0] || '' });

  const changeMode = (next) => {
    setMode(next);
    if (next === 'one') {
      const one = split(form.model_reader)[0] || '';
      setForm(withFallback({ ...form, model_reader: one, model_verifier: one, model_writer: one }, 'one'));
    } else {
      setForm(withFallback(form, 'split'));
      setSlot('model_reader');
    }
  };

  // 지금 고른 칸에 모델을 넣었을 때의 배정
  const assign = (f, id) => {
    if (mode === 'one') return withFallback({ ...f, model_reader: id, model_verifier: id, model_writer: id });
    if (slot !== 'model_reader') return { ...f, [slot]: id };
    const readers = split(f.model_reader);
    let next;
    if (readers.includes(id)) next = readers.length > 1 ? readers.filter((m) => m !== id) : readers;
    else next = readers.length < 2 ? [...readers, id] : [readers[1], id];
    return withFallback({ ...f, model_reader: next.join(',') });
  };
  const choose = (id) => setForm(assign(form, id));

  const addManual = () => {
    const id = manual.trim();
    if (!id) return;
    if (!models.some((m) => m.id === id)) setModels([...models, { id, vision: null }]);
    choose(id);
    setManual('');
  };

  const connect = async () => {
    setBusy(true);
    setMsg({ kind: 'ok', text: '연결과 모델을 확인하는 중입니다.' });
    const url = form.base_url.trim();
    try {
      const { models: found, suggestion } = await api.connect(body());
      // 처음 연결하는 주소이면 화면의 배정은 이전 주소의 것이므로 쓰지 않고, 제안된 배정으로 시작한다
      const fresh = linkedUrl !== url;
      let next = form;
      if (fresh) {
        setLinkedUrl(url);
        setModels(found);
        setLoaded(true);
        if (found.length === 0) {
          // 모델 목록을 주지 않는 API: 모델 이름을 직접 입력받은 뒤에 저장한다
          setForm({ ...form, model_reader: '', model_verifier: '', model_writer: '', model_fallback: '' });
          setMode('one');
          setMsg({ kind: 'ok', text: '서버에는 연결했지만 모델 목록은 받지 못했습니다. 아래에 쓸 모델 이름을 직접 입력한 뒤 다시 눌러 주세요.' });
          setBusy(false);
          return;
        }
        const { note, ...roles } = suggestion;
        next = { ...form, ...roles };
      } else if (manual.trim()) {
        next = assign(form, manual.trim()); // 입력 칸에 적어 두고 "추가"를 누르지 않은 이름도 반영한다
        setManual('');
      }
      if (next !== form) setForm(next);
      const saved = await api.saveSettings({ ...body(next), check: true });
      setModels(found);
      setApiKey('');
      onSettings(saved);
      setMsg({
        kind: 'ok',
        text: fresh
          ? `연결되었습니다. 모델 ${found.length}개를 불러왔습니다. ${suggestion.note} 아래에서 바꿀 수 있습니다.`
          : '저장했습니다. 배정한 모델을 실제로 쓸 수 있는지도 확인했습니다.',
      });
    } catch (e) {
      setMsg({ kind: 'err', text: e.message });
    }
    setBusy(false);
  };

  const useLocal = () => {
    setForm({ ...form, base_url: 'http://localhost:11434/v1' });
    setApiKey('');
  };

  // 목록에 없는데 이미 배정되어 있는 모델(직접 입력해서 저장한 모델)도 칩으로 보여 준다
  const assigned = form ? [...split(form.model_reader), form.model_verifier, form.model_writer].filter(Boolean) : [];
  const chips = [...models, ...[...new Set(assigned)].filter((id) => !models.some((m) => m.id === id)).map((id) => ({ id, vision: null }))];
  const role = ROLES.find((r) => r.key === slot);
  const needsVision = mode === 'one' || role.needsVision;
  const picked = !form ? [] : mode === 'one' ? split(form.model_reader) : slot === 'model_reader' ? split(form.model_reader) : [form[slot]];
  const hasUnknown = chips.some((m) => m.vision === null);
  const slotText = (key) => {
    const list = split(form[key]);
    return list.length > 1 ? `${list[0]} 외 ${list.length - 1}개` : list[0] || '고르지 않음';
  };

  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="settingsTitle">
        <div className="dialog-head">
          <h2 id="settingsTitle">설정</h2>
          <button type="button" className="icon-btn sm" aria-label="닫기" onClick={onClose}><Icon name="x" size={18} /></button>
        </div>

        {!form && <p className="hint">불러오는 중입니다.</p>}
        {form && (
          <>
            <label className="field">
              <span>API 주소 (OpenAI 호환)<button type="button" className="btn link inline" onClick={useLocal}>로컬 Ollama 주소 넣기</button></span>
              <input type="text" value={form.base_url} onChange={(e) => setForm({ ...form, base_url: e.target.value })} placeholder="https://.../v1" autoFocus />
            </label>
            <label className="field">
              <span>API 키</span>
              <input
                type="password"
                autoComplete="off"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={settings.has_key ? '저장된 키를 사용합니다' : '키를 붙여 넣으세요'}
              />
            </label>
            <p className="hint">키는 이 PC의 .env 파일에만 저장되고, 화면에 다시 표시되지 않습니다.</p>

            <div className="status-row">
              <span className={`tag${settings.ready ? '' : ' no'}`}>{settings.ready ? '연결됨' : '연결 필요'}</span>
              {msg && <span className={`status-text ${msg.kind}`}>{msg.text}</span>}
            </div>

            {linkedUrl !== null && linkedUrl === form.base_url.trim() && (
              <div className="picker">
                <div className="picker-head">
                  <b>모델 선택</b>
                  <div className="seg" role="tablist" aria-label="모델 배정 방식">
                    <button type="button" role="tab" aria-selected={mode === 'one'} className={mode === 'one' ? 'on' : ''} onClick={() => changeMode('one')}>하나로 통일</button>
                    <button type="button" role="tab" aria-selected={mode === 'split'} className={mode === 'split' ? 'on' : ''} onClick={() => changeMode('split')}>역할별로 나누기</button>
                  </div>
                </div>

                <div className="slots">
                  {mode === 'one' ? (
                    <div className="slot on">
                      <small>모든 역할</small>
                      <b>{slotText('model_reader')}</b>
                    </div>
                  ) : ROLES.map((r) => (
                    <button type="button" key={r.key} className={`slot${slot === r.key ? ' on' : ''}`} aria-pressed={slot === r.key} onClick={() => setSlot(r.key)}>
                      <small>{r.label}</small>
                      <b title={form[r.key]}>{slotText(r.key)}</b>
                    </button>
                  ))}
                </div>

                <p className="hint">{mode === 'one' ? ONE_HELP : role.help}</p>

                {chips.length === 0 && (
                  <p className="hint">
                    {loaded ? '이 API는 모델 목록을 제공하지 않습니다. 아래 칸에 모델 이름을 직접 입력해 주세요.' : '모델 목록을 불러오는 중입니다.'}
                  </p>
                )}
                <div className="chips">
                  {chips.map((m) => {
                    const blocked = needsVision && m.vision === false;
                    return (
                      <button
                        type="button"
                        key={m.id}
                        className={`chip${picked.includes(m.id) ? ' on' : ''}${blocked ? ' off' : ''}`}
                        aria-pressed={picked.includes(m.id)}
                        disabled={blocked}
                        title={blocked ? '이미지를 읽지 못하는 모델이라서 이 역할에는 쓸 수 없습니다' : m.id}
                        onClick={() => choose(m.id)}
                      >
                        {m.id}
                        {m.vision === false && <em>이미지 불가</em>}
                      </button>
                    );
                  })}
                </div>
                {hasUnknown && needsVision && (
                  <p className="hint">이미지를 읽을 수 있는지 API가 알려 주지 않는 모델과 목록에 없는 모델은, 저장할 때 작은 요청을 한 번 보내서 확인합니다.</p>
                )}

                <div className="picker-foot">
                  <input
                    type="text"
                    value={manual}
                    onChange={(e) => setManual(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && addManual()}
                    placeholder="목록에 없는 모델 이름을 직접 입력"
                    aria-label="목록에 없는 모델 이름"
                  />
                  <button type="button" className="btn link" onClick={addManual}>추가</button>
                  <label>
                    동시 실행
                    <input type="number" min="1" max="8" value={form.max_concurrency} onChange={(e) => setForm({ ...form, max_concurrency: e.target.value })} />
                  </label>
                </div>
              </div>
            )}

            <div className="dialog-actions">
              <button type="button" className="btn outline sm" onClick={onClose}>닫기</button>
              <button type="button" className="btn primary sm" onClick={connect} disabled={busy}>연결 확인하고 저장</button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
