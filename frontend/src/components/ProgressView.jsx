import { useState } from 'react';
import { formatElapsed, formatSeconds, groupStates } from '../stages.js';
import Icon from './Icon.jsx';
import StageList from './StageList.jsx';

function detailOf(g) {
  if (g.status === 'done') return g.done;
  if (g.status === 'fail') return '이 단계에서 중단되었습니다';
  if (g.status === 'run' && g.current) {
    return g.current.total ? `${g.current.name} · ${g.current.done} / ${g.current.total}` : `${g.current.name} 중입니다`;
  }
  return g.wait;
}

function timeOf(g) {
  if (g.status === 'done') return g.seconds ? formatSeconds(g.seconds) : '완료';
  if (g.status === 'run') return '진행 중';
  if (g.status === 'fail') return '실패';
  return '대기';
}

/** 사용자용 다섯 단계를 한 줄씩 보여 준다. */
export function StepList({ stages }) {
  const groups = groupStates(stages);
  return (
    <ol className="card steps">
      {groups.map((g, i) => (
        <li className={`step ${g.status}`} key={g.key}>
          <span className="step-mark">{g.status === 'done' ? <Icon name="checks" size={14} /> : i + 1}</span>
          <div className="step-body">
            <b>{g.name}</b>
            <span>{detailOf(g)}</span>
            {g.status === 'run' && (
              <div className={`bar${g.current?.total ? '' : ' indeterminate'}`}>
                <i style={g.current?.total ? { width: `${g.ratio * 100}%` } : undefined} />
              </div>
            )}
          </div>
          <span className="step-time">{timeOf(g)}</span>
        </li>
      ))}
    </ol>
  );
}

/** 진행 중 화면. 전체 진행 막대와 다섯 단계만 보여 주고, 내부 단계는 접어 둔다. */
export default function ProgressView({ job, stages, elapsed, estimateMinutes }) {
  const [detail, setDetail] = useState(false);
  const groups = groupStates(stages);
  const doneCount = groups.filter((g) => g.status === 'done').length;
  const stepNo = Math.min(groups.length, doneCount + 1);
  const overall = groups.reduce((a, g) => a + g.ratio, 0) / groups.length;

  return (
    <div className="view center">
      <div className="column">
        <div className="progress-head">
          <div className="heading">
            <h1>시험 대비 자료를 만들고 있습니다</h1>
            <p>{job.document.title}</p>
          </div>
          <span className="step-count">{stepNo} / {groups.length} 단계</span>
        </div>

        <div className="overall">
          <div className="bar thick"><i style={{ width: `${Math.max(2, overall * 100)}%` }} /></div>
          <div className="overall-times">
            <span>{formatElapsed(elapsed)} 지남</span>
            {estimateMinutes != null && <span>예상 약 {estimateMinutes}분</span>}
          </div>
        </div>

        <StepList stages={stages} />

        <div className="action-row">
          <Icon name="info" size={16} />
          <span className="hint grow">창을 닫아도 작업은 계속됩니다. 다시 열면 이어서 보여 줍니다.</span>
          <button type="button" className="btn link" onClick={() => setDetail(!detail)} aria-expanded={detail}>
            {detail ? '실행 상세 접기' : '실행 상세 보기'}
            <Icon name={detail ? 'caret-up' : 'caret-down-sm'} size={16} />
          </button>
        </div>

        {detail && <div className="card pad"><StageList stages={stages} /></div>}
      </div>
    </div>
  );
}
