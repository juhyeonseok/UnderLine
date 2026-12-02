import { STAGES, formatSeconds } from '../stages.js';

const GOOD_KEYS = new Set(['문제없는_페이지', '추가']);

function chipClass(key) {
  if (key === '재시도') return 'chip retry';
  if (key === '실패') return 'chip bad';
  return GOOD_KEYS.has(key) ? 'chip good' : 'chip';
}

function rightText(s) {
  if (s.status === 'run') return s.total ? `${s.done} / ${s.total}` : '진행 중';
  if (s.status === 'done') return formatSeconds(s.seconds);
  if (s.status === 'skip') return '건너뜀';
  if (s.status === 'fail') return '실패';
  return '';
}

/** 내부 단계 아홉 개를 모두 보여 주는 상세 목록. 실행 상세에서만 쓴다. */
export default function StageList({ stages }) {
  return (
    <ol className="stages">
      {STAGES.map((meta, i) => {
        const s = stages[meta.key];
        return (
          <li className={`stage ${s.status}`} key={meta.key}>
            <span className="stage-no">{i + 1}</span>
            <div className="stage-body">
              <div className="stage-head">
                <b>{meta.name}</b>
                <span className="who">{meta.who}</span>
              </div>
              <p>{meta.desc}</p>
              {Object.keys(s.stats).length > 0 && (
                <div className="chips">
                  {Object.entries(s.stats).map(([k, v]) => (
                    <span className={chipClass(k)} key={k}>{k.replaceAll('_', ' ')} {String(v)}</span>
                  ))}
                </div>
              )}
            </div>
            <span className="stage-time">{rightText(s)}</span>
          </li>
        );
      })}
    </ol>
  );
}
