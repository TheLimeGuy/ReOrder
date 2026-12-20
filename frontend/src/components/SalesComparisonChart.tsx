import { Tooltip } from "flowbite-react";

interface SalesComparisonChartProps {
  monthlySales?: number[] | null;
  averageSales: number;
  outlierIndices?: number[] | null;
  periodLabels?: string[];
  tooltipTitle?: string;
  compact?: boolean;
}

export function SalesComparisonChart({
  monthlySales,
  averageSales,
  outlierIndices,
  periodLabels,
  tooltipTitle = "Monthly Sales vs. Avg",
  compact = false,
}: SalesComparisonChartProps) {
  if (!monthlySales || monthlySales.length === 0) {
    return <span className="text-xs text-gray-600 dark:text-neutral-400">—</span>;
  }

  const safeOutliers = outlierIndices ?? [];
  const labels = monthlySales.map((_, idx) => periodLabels?.[idx] ?? `P${idx + 1}`);
  const width = compact
    ? Math.max(84, monthlySales.length * 12)
    : Math.max(144, monthlySales.length * 16);
  const height = 44;
  const paddingX = 6;
  const paddingTop = 6;
  const paddingBottom = 6;
  const plotHeight = height - paddingTop - paddingBottom;
  const maxVal = Math.max(...monthlySales, averageSales, 1);

  const outlierSet = new Set(safeOutliers);
  const slotWidth = (width - paddingX * 2) / monthlySales.length;
  const barWidth = Math.max(2, slotWidth - Math.min(6, slotWidth * 0.35));

  const avgY = paddingTop + plotHeight - (averageSales / maxVal) * plotHeight;

  const tooltipContent = (
    <div className="space-y-1 text-xs">
      <div className="font-semibold">
        {tooltipTitle} ({averageSales})
      </div>
      <div className="grid grid-cols-3 gap-x-3 gap-y-0.5">
        {monthlySales.map((val, idx) => (
          <span
            key={labels[idx]}
            className={outlierSet.has(idx) ? "text-amber-300 line-through" : ""}
          >
            {labels[idx]}: {val}
          </span>
        ))}
      </div>
      {safeOutliers.length > 0 && (
        <div className="text-[11px] text-amber-300">
          Skipped unusual months: {safeOutliers.map((i) => labels[i] ?? `P${i + 1}`).join(", ")}
        </div>
      )}
    </div>
  );

  return (
    <Tooltip content={tooltipContent} placement="top">
      <svg
        role="img"
        width={width}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        className="overflow-visible cursor-help"
        aria-label={`Monthly sales ${monthlySales.join(", ")} compared to average ${averageSales}`}
      >
        {/* Baseline */}
        <line
          x1={paddingX}
          y1={paddingTop + plotHeight}
          x2={width - paddingX}
          y2={paddingTop + plotHeight}
          className="stroke-gray-200 dark:stroke-neutral-800"
          strokeWidth={1}
        />

        {/* Monthly bars */}
        {monthlySales.map((val, idx) => {
          const barHeight = Math.max(val > 0 ? 2 : 1, (val / maxVal) * plotHeight);
          const x = paddingX + idx * slotWidth + (slotWidth - barWidth) / 2;
          const y = paddingTop + plotHeight - barHeight;
          const isOutlier = outlierSet.has(idx);

          return (
            <rect
              key={labels[idx]}
              x={x}
              y={y}
              width={barWidth}
              height={barHeight}
              rx={2}
              fill={isOutlier ? "#fbbf24" : "#2563eb"}
              fillOpacity={isOutlier ? 0.55 : 0.85}
              stroke={isOutlier ? "#d97706" : "none"}
              strokeDasharray={isOutlier ? "2 1" : undefined}
              strokeWidth={isOutlier ? 1 : 0}
            />
          );
        })}

        {/* Average sales reference line */}
        <line
          x1={paddingX - 2}
          y1={avgY}
          x2={width - paddingX + 2}
          y2={avgY}
          stroke="#059669"
          strokeWidth={1.5}
          strokeDasharray="3 2"
        />
      </svg>
    </Tooltip>
  );
}
