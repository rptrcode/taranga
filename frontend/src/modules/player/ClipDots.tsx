import React from "react";

interface ClipDotsProps {
  count: number;
  activeIndex: number;
  isCurrentTile: boolean;
  onSelectClip: (index: number) => void;
}

export const ClipDots: React.FC<ClipDotsProps> = ({ count, activeIndex, isCurrentTile, onSelectClip }) => {
  if (count <= 1) return null;

  return (
    <div
      className="clip-dots"
      role="group"
      aria-label={`${count} audio clips`}
      onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => e.stopPropagation()}
    >
      {Array.from({ length: count }, (_, idx) => {
        const isActive = isCurrentTile && activeIndex === idx;
        return (
          <button
            key={idx}
            type="button"
            className={`clip-dot${isActive ? " is-active" : ""}`}
            aria-pressed={isActive}
            aria-label={`Play clip ${idx + 1} of ${count}`}
            title={`Clip ${idx + 1} of ${count}`}
            onClick={() => onSelectClip(idx)}
          >
            {idx + 1}
          </button>
        );
      })}
    </div>
  );
};
