import React, { useEffect, useRef } from "react";

interface AppDialogProps {
  id?: string;
  className?: string;
  open: boolean;
  onClose: () => void;
  children: React.ReactNode;
}

/**
 * Native <dialog> wrapper that uses showModal()/close() for top-layer modal rendering,
 * applies the `.is-open` class expected by base.css transitions, and supports Escape
 * and backdrop click dismissal.
 */
export const AppDialog: React.FC<AppDialogProps> = ({ id, className = "", open, onClose, children }) => {
  const ref = useRef<HTMLDialogElement | null>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open) {
      if (!dialog.open) {
        if (typeof dialog.showModal === "function") {
          try {
            dialog.showModal();
          } catch {
            dialog.setAttribute("open", "");
          }
        } else {
          dialog.setAttribute("open", "");
        }
      }
      dialog.classList.add("is-open");
    } else {
      dialog.classList.remove("is-open");
      if (dialog.open) {
        if (typeof dialog.close === "function") {
          dialog.close();
        } else {
          dialog.removeAttribute("open");
        }
      }
    }
  }, [open]);

  if (!open) return null;

  return (
    <dialog
      ref={ref}
      id={id}
      className={`app-dialog ${className} is-open`.trim()}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        // Close when clicking directly on the modal ::backdrop outside the dialog box
        if (e.target === ref.current) {
          onClose();
        }
      }}
    >
      {children}
    </dialog>
  );
};
