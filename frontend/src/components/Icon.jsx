/** public/icons의 SVG를 글자색(currentColor)으로 칠해서 보여 준다. */
export default function Icon({ name, size = 20 }) {
  return (
    <span
      className="ico"
      aria-hidden="true"
      style={{ width: size, height: size, '--src': `url(/icons/${name}.svg)` }}
    />
  );
}
