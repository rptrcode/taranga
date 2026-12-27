import React, { useEffect, useRef, useState } from "react";
import { ChevronDownIcon } from "./Icons";

export interface InlinePickerOption {
  value: string;
  label: string;
  count?: number;
  accent?: string;
}

interface InlinePickerProps {
  value: string;
  options: InlinePickerOption[];
  onChange: (value: string) => void;
  ariaLabel: string;
  className?: string;
}

export const InlinePicker: React.FC<InlinePickerProps> = ({
  value,
  options,
  onChange,
  ariaLabel,
  className = "",
}) => {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const handleOutside = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleKey);
    };
  }, [open]);

  const activeOption = options.find((o) => o.value === value) || options[0];

  return (
    <div ref={rootRef} className={`inline-picker${open ? " is-open" : ""}${className ? ` ${className}` : ""}`}>
      <button
        type="button"
        className="inline-picker-trigger"
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        style={
          activeOption?.accent
            ? ({ "--topic-accent": activeOption.accent } as React.CSSProperties)
            : undefined
        }
        onClick={() => setOpen((v) => !v)}
      >
        <span className="inline-picker-trigger-left">
          {activeOption?.accent && <span className="topic-chip-dot" aria-hidden="true" />}
          <span className="inline-picker-trigger-label">
            {activeOption?.label || ""}
            {activeOption?.count !== undefined ? ` (${activeOption.count})` : ""}
          </span>
        </span>
        <ChevronDownIcon className={`ui-icon chevron-icon${open ? " is-rotated" : ""}`} />
      </button>

      {open && (
        <div className="inline-picker-menu" role="listbox" aria-label={ariaLabel}>
          {options.map((opt) => {
            const selected = opt.value === value;
            return (
              <button
                key={opt.value || "__all__"}
                type="button"
                role="option"
                aria-selected={selected}
                className={`inline-picker-option${selected ? " is-selected" : ""}`}
                style={
                  opt.accent
                    ? ({ "--topic-accent": opt.accent } as React.CSSProperties)
                    : undefined
                }
                onClick={() => {
                  onChange(opt.value);
                  setOpen(false);
                }}
              >
                <span className="inline-picker-option-left">
                  {opt.accent && <span className="topic-chip-dot" aria-hidden="true" />}
                  <span className="inline-picker-option-label">{opt.label}</span>
                </span>
                {opt.count !== undefined && <span className="inline-picker-option-count">{opt.count}</span>}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
};

interface TopicTreeBranchProps {
  id: string;
  label: string;
  count: number;
  accent?: string;
  expanded: boolean;
  onToggle: () => void;
  children: React.ReactNode;
}

export const TopicTreeBranch: React.FC<TopicTreeBranchProps> = ({
  label,
  count,
  accent,
  expanded,
  onToggle,
  children,
}) => {
  const style = accent
    ? ({ "--topic-accent": accent } as React.CSSProperties)
    : undefined;

  return (
    <div className={`topic-tree-branch${expanded ? " is-expanded" : ""}`} style={style}>
      <button
        type="button"
        className="topic-tree-branch-btn"
        aria-expanded={expanded}
        onClick={onToggle}
      >
        <span className="topic-tree-branch-left">
          <ChevronDownIcon className={`ui-icon topic-tree-chevron${expanded ? " is-expanded" : ""}`} />
          <span className="topic-chip-dot" aria-hidden="true" />
          <span className="topic-tree-branch-label">{label}</span>
        </span>
        <span className="topic-tree-branch-count">{count}</span>
      </button>
      {expanded && <div className="topic-tree-children">{children}</div>}
    </div>
  );
};
