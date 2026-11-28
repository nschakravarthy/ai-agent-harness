import { useId } from "react";

interface Props {
  size?: number;
  /** Show the sparkle badge in the top-right corner. */
  badge?: boolean;
  /** Let the eyes blink now and then. */
  blink?: boolean;
  className?: string;
}

/** Otto's mascot: a glossy speech-bubble face with a gradient rim. */
export default function BotMark({ size = 40, badge = false, blink = false, className }: Props) {
  // Gradient ids must be unique per instance, or every copy on the page
  // would resolve to the first one's defs.
  const id = useId().replace(/:/g, "");
  const rim = `rim-${id}`;
  const face = `face-${id}`;
  const spark = `spark-${id}`;

  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 120 120"
      role="img"
      aria-label="Otto"
    >
      <defs>
        <linearGradient id={rim} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#3ddcf0" />
          <stop offset="0.5" stopColor="#6f7bff" />
          <stop offset="1" stopColor="#e57bff" />
        </linearGradient>
        <radialGradient id={face} cx="0.4" cy="0.3" r="0.9">
          <stop offset="0" stopColor="#2c3366" />
          <stop offset="1" stopColor="#0b0e22" />
        </radialGradient>
        <linearGradient id={spark} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#2fd5c4" />
          <stop offset="1" stopColor="#5b8cff" />
        </linearGradient>
      </defs>

      {/* bubble tail + rim */}
      <path d="M30 82 Q27 98 20 106 Q40 102 52 88 Z" fill={`url(#${rim})`} />
      <rect x="8" y="18" width="104" height="76" rx="34" fill={`url(#${rim})`} />
      <rect x="14" y="24" width="92" height="64" rx="28" fill={`url(#${face})`} />
      {/* gloss */}
      <path d="M34 30h52a20 20 0 0 1 14 6H20a20 20 0 0 1 14-6z" fill="#fff" opacity="0.14" />

      <g className={blink ? "bot-eyes blink" : "bot-eyes"} fill="#fff">
        <rect x="40" y="42" width="12" height="24" rx="6" />
        <rect x="68" y="42" width="12" height="24" rx="6" />
      </g>

      {badge && (
        <g>
          <circle cx="100" cy="22" r="15" fill="#fff" />
          <path
            d="M100 12.5l2.4 7.1 7.1 2.4-7.1 2.4-2.4 7.1-2.4-7.1-7.1-2.4 7.1-2.4z"
            fill={`url(#${spark})`}
          />
        </g>
      )}
    </svg>
  );
}
