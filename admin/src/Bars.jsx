// A small bar chart drawn with plain divs (no chart library).
// items: [{ label, value, tone?, axis? }]  axis: the text the end labels under the chart show (default: label).  tone: 'chart1' | 'chart2' | 'chart3' (the chart colours in series order; the older names blue, emerald, violet, amber map onto them) or 'rose'. A negative value is
// red unless a tone is given. Bars share one scale, so a 90-item chart still fits a phone: bars just get thin.
// Every bar is a focusable button whose title and aria-label read "label: formatted value".

const TONES = {
  chart1: 'bg-chart-1',
  chart2: 'bg-chart-2',
  chart3: 'bg-chart-3',
  blue: 'bg-chart-3',
  emerald: 'bg-chart-1',
  violet: 'bg-chart-3',
  amber: 'bg-chart-2',
  rose: 'bg-red-fill',
};

const defaultFormat = (n) => Number(n).toLocaleString('en-US');

export default function Bars({ items, format = defaultFormat, height = 140, ariaLabel }) {
  const maxPos = Math.max(0, ...items.map((i) => i.value));
  const maxNeg = Math.max(0, ...items.map((i) => -i.value));
  const range = maxPos + maxNeg;   // 0 when every value is 0: draw the baseline only, never divide by it
  const unit = range > 0 ? height / range : 0;
  const zeroY = maxPos * unit;     // distance from the top of the chart to the zero line
  const first = items[0];
  const last = items[items.length - 1];

  return (
    <div role="group" aria-label={ariaLabel}>
      <div className="relative flex items-stretch gap-px" style={{ height }}>
        <div
          className="absolute left-0 right-0 border-t border-outline pointer-events-none"
          style={{ top: range > 0 ? zeroY : height - 1 }}
        />
        {items.map((item, i) => {
          const text = `${item.label}: ${format(item.value)}`;
          const h = item.value === 0 ? 0 : Math.max(2, Math.abs(item.value) * unit);
          const tone = TONES[item.tone] || (item.value < 0 ? TONES.rose : TONES.chart1);
          return (
            <button
              key={`${item.label}-${i}`}
              type="button"
              title={text}
              aria-label={text}
              className="group relative flex-1 min-w-0 p-0 border-0 bg-transparent cursor-default rounded-sm hover:bg-hover focus-visible:bg-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade"
            >
              {h > 0 && (
                <span
                  className={`absolute left-0 right-0 ${tone} ${item.value < 0 ? 'rounded-b-sm' : 'rounded-t-[4px]'} opacity-90 group-hover:opacity-100 group-focus-visible:opacity-100`}
                  style={item.value < 0 ? { top: zeroY, height: h } : { top: zeroY - h, height: h }}
                />
              )}
            </button>
          );
        })}
      </div>
      {first && (
        <div className="flex justify-between gap-2 mt-1.5 text-xs font-semibold text-muted" aria-hidden="true">
          <span>{first.axis ?? first.label}</span>
          {items.length > 1 && <span>{last.axis ?? last.label}</span>}
        </div>
      )}
    </div>
  );
}
