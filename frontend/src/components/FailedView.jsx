import { useState } from 'react';
import Icon from './Icon.jsx';
import { StepList } from './ProgressView.jsx';
import StageList from './StageList.jsx';

/** 작업이 중단되었을 때의 화면. 이유와 다시 만들기 버튼을 먼저 보여 준다. */
export default function FailedView({ job, stages, onRemake }) {
  const [detail, setDetail] = useState(false);
  return (
    <div className="view center">
      <div className="column">
        <div className="heading">
          <h1>자료를 만들지 못했습니다</h1>
          <p>{job.document.title}</p>
        </div>
        <p className="msg err">{job.error || '작업이 중단되었습니다.'}</p>
        <StepList stages={stages} />
        <div className="action-row">
          <span className="hint grow">이미 끝난 단계의 결과는 저장되어 있어서, 다시 만들면 그다음부터 이어서 진행합니다.</span>
          <button type="button" className="btn link" onClick={() => setDetail(!detail)} aria-expanded={detail}>
            {detail ? '실행 상세 접기' : '실행 상세 보기'}
            <Icon name={detail ? 'caret-up' : 'caret-down-sm'} size={16} />
          </button>
          <button type="button" className="btn primary" onClick={onRemake}>다시 만들기</button>
        </div>
        {detail && <div className="card pad"><StageList stages={stages} /></div>}
      </div>
    </div>
  );
}
