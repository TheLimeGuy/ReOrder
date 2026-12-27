import { Button, Toast, ToastToggle } from "flowbite-react";

interface UndoToastProps {
  message: string | null;
  onUndo: () => void;
  onDismiss: () => void;
}

export function UndoToast({ message, onUndo, onDismiss }: UndoToastProps) {
  if (!message) return null;

  return (
    <div className="fixed bottom-4 left-1/2 z-40 -translate-x-1/2">
      <Toast
        role="status"
        aria-live="polite"
        className="w-auto max-w-md items-center gap-3 rounded-xl border border-gray-200 px-4 py-2.5 shadow-xl dark:border-neutral-700"
      >
        <span className="text-sm font-medium text-gray-800 dark:text-neutral-100">{message}</span>
        <Button size="xs" color="blue" onClick={onUndo}>
          Undo
        </Button>
        <ToastToggle
          onDismiss={onDismiss}
          aria-label="Dismiss notification"
          className="ml-0 h-7 w-7"
        />
      </Toast>
    </div>
  );
}
