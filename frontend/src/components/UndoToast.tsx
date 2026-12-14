import { Button } from "flowbite-react";

interface UndoToastProps {
  message: string | null;
  onUndo: () => void;
  onDismiss: () => void;
}

export function UndoToast({ message, onUndo, onDismiss }: UndoToastProps) {
  if (!message) return null;

  return (
    <div
      role="status"
      aria-live="polite"
      className="fixed bottom-4 left-1/2 z-40 flex -translate-x-1/2 items-center gap-3 rounded-xl border border-gray-200 bg-white px-4 py-2.5 text-sm shadow-xl dark:border-neutral-700 dark:bg-neutral-900"
    >
      <span className="font-medium text-gray-800 dark:text-neutral-100">
        {message}
      </span>
      <Button size="xs" color="blue" onClick={onUndo}>
        Undo
      </Button>
      <button
        type="button"
        onClick={onDismiss}
        aria-label="Dismiss notification"
        className="rounded px-1.5 py-0.5 text-xs text-gray-600 hover:bg-gray-100 hover:text-gray-800 dark:text-neutral-400 dark:hover:bg-neutral-800 dark:hover:text-neutral-200"
      >
        ×
      </button>
    </div>
  );
}
