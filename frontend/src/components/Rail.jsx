import Icon from './Icon.jsx';

/** 화면 왼쪽 끝의 좁은 막대. 로고, 홈, 설정만 둔다. */
export default function Rail({ atHome, onHome, onSettings }) {
  return (
    <nav className="rail" aria-label="주요 이동">
      <div className="rail-top">
        <img className="logo" src="/icons/brand.svg" width="32" height="32" alt="밑줄" />
        <button
          type="button"
          className={`icon-btn${atHome ? ' active' : ''}`}
          title="새 자료 만들기"
          aria-label="새 자료 만들기"
          onClick={onHome}
        >
          <Icon name="nav-house" size={22} />
        </button>
      </div>
      <button type="button" className="icon-btn" title="설정" aria-label="설정" onClick={onSettings}>
        <Icon name="nav-gear" size={22} />
      </button>
    </nav>
  );
}
