// 파이프라인의 단계 목록과, 진행 이벤트를 화면 상태로 바꾸는 함수.
// key는 backend/orchestrator/pipeline.py의 STAGES와 같아야 한다.

export const STAGES = [
  { key: 'classify', name: '페이지 분류', who: '코드', desc: '글자 정보가 있는 페이지와 이미지뿐인 페이지를 나눕니다.' },
  { key: 'layout', name: '그림 후보 잘라 내기', who: 'MinerU', desc: '그림 영역의 좌표를 찾아 잘라 냅니다. 읽기와 동시에 진행됩니다.' },
  { key: 'read', name: '페이지 읽기', who: '읽기 담당 × 페이지', desc: '페이지 한 장을 작업자 하나가 맡아 글로 옮깁니다.' },
  { key: 'verify', name: '검증', who: '규칙 검사 + 검증 담당', desc: 'PDF 글자 정보와 일치하면 통과시키고, 아니면 다른 모델이 이미지와 대조합니다.' },
  { key: 'outline', name: '자료 파악과 목차', who: '목차 담당 → 코드', desc: '자료의 종류와 단원 구성을 제안받고, 코드가 검사해서 단원을 확정합니다.' },
  { key: 'figures', name: '그림 선별', who: '그림 선별 담당 × 그림', desc: '쓸 만한 그림인지, 그림만으로 이해되는지 판단합니다.' },
  { key: 'write', name: '정리와 출제', who: '정리 담당, 출제 담당 × 단원', desc: '단원별로 정리 노트와 문제를 만들고, 근거 문장이 자료에 없으면 버립니다.' },
  { key: 'review', name: '보완 라운드', who: 'Planner → Worker', desc: 'Planner가 문제가 없는 페이지를 찾아 작업을 제안하고, Worker가 채웁니다.' },
  { key: 'export', name: 'PDF 출력', who: '코드', desc: '정리와 문제를 하나의 PDF로 만듭니다.' },
];

// 사용자에게 보여 주는 다섯 단계. 내부 단계 여러 개를 하나로 묶는다.
// 그림 후보 잘라 내기(layout)는 읽기와 동시에 진행되므로 묶음의 상태 계산에서는 빼고, 실행 상세에서만 보여 준다.
export const GROUPS = [
  { key: 'read', name: '자료 읽기', stages: ['classify', 'read'], wait: '페이지를 한 장씩 글로 옮깁니다', done: '자료를 모두 읽었습니다' },
  { key: 'verify', name: '내용 검증', stages: ['verify'], wait: '원본과 다르게 읽은 곳이 있는지 확인합니다', done: '읽은 내용을 원본과 대조했습니다' },
  { key: 'outline', name: '목차와 그림 정리', stages: ['outline', 'figures'], wait: '단원을 나누고 필요한 그림을 고릅니다', done: '단원과 그림을 정했습니다' },
  { key: 'write', name: '정리와 문제 만들기', stages: ['write'], wait: '단원별 정리와 문제를 작성합니다', done: '정리와 문제를 작성했습니다' },
  { key: 'finish', name: '보완과 PDF 출력', stages: ['review', 'export'], wait: '부족한 부분을 채우고 PDF로 만듭니다', done: 'PDF를 만들었습니다' },
];

const blank = () => ({ status: 'wait', done: 0, total: 0, seconds: null, stats: {} });

export function emptyStages() {
  return Object.fromEntries(STAGES.map((s) => [s.key, blank()]));
}

function statsOf(event) {
  const { type, stage, seconds, at, ...stats } = event;
  return stats;
}

/** 진행 이벤트 하나를 반영한 새 상태를 돌려준다. */
export function applyEvent(state, e) {
  if (e.type === 'error') {
    const next = { ...state };
    for (const key of Object.keys(next)) {
      if (next[key].status === 'run') next[key] = { ...next[key], status: 'fail' };
    }
    return next;
  }
  const cur = state[e.stage];
  if (!cur) return state;
  if (e.type === 'stage_start') return { ...state, [e.stage]: { ...cur, status: 'run', total: e.total, done: 0 } };
  if (e.type === 'progress') return { ...state, [e.stage]: { ...cur, done: e.done, total: e.total } };
  if (e.type === 'stage_done') {
    return { ...state, [e.stage]: { ...cur, status: 'done', done: cur.total, seconds: e.seconds, stats: statsOf(e) } };
  }
  return state;
}

/** 끝난 작업의 실행 기록에서 단계 상태를 만든다. 기록에 없는 단계는 실행하지 않은 단계다. */
export function fromReport(report) {
  const state = emptyStages();
  for (const [key, value] of Object.entries(report.stages || {})) {
    if (!state[key]) continue;
    const { seconds, error, ...stats } = value;
    state[key] = { status: error ? 'fail' : 'done', done: 0, total: 0, seconds: seconds ?? null, stats };
  }
  for (const key of Object.keys(state)) {
    if (state[key].status === 'wait') state[key].status = 'skip';
  }
  return state;
}

export function failRunning(state) {
  return applyEvent(state, { type: 'error' });
}

const finished = (s) => s.status === 'done' || s.status === 'skip';

/** 내부 단계의 상태를 사용자용 다섯 단계의 상태로 묶는다. */
export function groupStates(state) {
  const groups = GROUPS.map((g) => {
    const list = g.stages.map((key) => ({ key, ...state[key] }));
    const runIndex = list.findIndex((s) => s.status === 'run');
    const running = runIndex >= 0 ? list[runIndex] : null;
    const doneCount = list.filter(finished).length;
    let status = 'wait';
    if (list.some((s) => s.status === 'fail')) status = 'fail';
    else if (doneCount === list.length) status = 'done';
    else if (running || doneCount > 0) status = 'run';
    const partial = running && running.total ? Math.min(1, running.done / running.total) : 0;
    return {
      ...g,
      status,
      seconds: list.reduce((a, s) => a + (s.seconds || 0), 0),
      ratio: status === 'done' ? 1 : (doneCount + partial) / list.length,
      current: running
        ? { name: STAGES.find((m) => m.key === running.key).name, done: running.done, total: running.total }
        : null,
    };
  });
  // 실행 중에는 건너뛴 단계가 '대기'로 남는다. 뒤 단계가 이미 시작되었다면 앞 단계는 끝난 것으로 본다.
  let laterStarted = false;
  for (let i = groups.length - 1; i >= 0; i -= 1) {
    const g = groups[i];
    if (laterStarted && (g.status === 'wait' || (g.status === 'run' && !g.current))) {
      groups[i] = { ...g, status: 'done', ratio: 1 };
    }
    if (g.status !== 'wait') laterStarted = true;
  }
  return groups;
}

export function formatSeconds(s) {
  if (s == null || Number.isNaN(+s)) return '';
  return s >= 60 ? `${Math.floor(s / 60)}분 ${Math.round(s % 60)}초` : `${(+s).toFixed(1)}초`;
}

/** 흐른 시간처럼 계속 바뀌는 값은 소수점 없이 보여 준다. */
export function formatElapsed(s) {
  if (s == null || Number.isNaN(+s)) return '';
  const sec = Math.max(0, Math.floor(s));
  return sec >= 60 ? `${Math.floor(sec / 60)}분 ${sec % 60}초` : `${sec}초`;
}
