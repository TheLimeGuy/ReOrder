import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import {
  Alert,
  Button,
  Checkbox,
  Label,
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
  Select,
  Spinner,
  TextInput,
  Textarea,
} from "flowbite-react";
import { apiFetch } from "../lib/apiClient";
import { extractApiError } from "../lib/apiError";
import { safeHttpUrl } from "../lib/safeHttpUrl";
import {
  FeedbackContextSnapshot,
  FeedbackSubmitPayload,
  FeedbackSubmitResponse,
  FeedbackType,
} from "../types/feedback";

const MAX_TITLE_LENGTH = 160;
const MAX_DESCRIPTION_LENGTH = 4000;
const MAX_STEPS_LENGTH = 4000;

interface FeedbackModalProps {
  open: boolean;
  onClose: () => void;
  context: FeedbackContextSnapshot;
}

function buildSafeContext(input: FeedbackContextSnapshot): FeedbackContextSnapshot {
  const pathOnly = String(input.route || "/").split(/[?#]/, 1)[0] || "/";
  const normalized = pathOnly.startsWith("/") ? pathOnly : `/${pathOnly}`;
  const safeRoute =
    !normalized.includes("..") && /^\/[A-Za-z0-9/_.-]*$/.test(normalized)
      ? normalized.slice(0, 256)
      : "/";
  const safeEpoch =
    typeof input.datasetEpoch === "number" &&
    Number.isFinite(input.datasetEpoch) &&
    input.datasetEpoch >= 0
      ? Math.floor(input.datasetEpoch)
      : 1;
  return {
    route: safeRoute,
    viewMode: input.viewMode === "cards" ? "cards" : "table",
    datasetEpoch: safeEpoch,
  };
}

export function FeedbackModal({ open, onClose, context }: FeedbackModalProps) {
  const [feedbackType, setFeedbackType] = useState<FeedbackType>("bug");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [stepsToReproduce, setStepsToReproduce] = useState("");
  const [attachContext, setAttachContext] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<FeedbackSubmitResponse | null>(null);
  const [prevOpen, setPrevOpen] = useState(open);

  const titleInputRef = useRef<HTMLInputElement>(null);
  const descriptionRef = useRef<HTMLTextAreaElement>(null);
  const stepsRef = useRef<HTMLTextAreaElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  const safeContext = useMemo(() => buildSafeContext(context), [context]);

  if (open !== prevOpen) {
    setPrevOpen(open);
    if (open) {
      setError(null);
      setResult(null);
      setSubmitting(false);
    }
  }

  useEffect(() => {
    if (!open) return;
    previousFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;

    return () => {
      const target = previousFocusRef.current;
      previousFocusRef.current = null;
      if (target && target.isConnected) {
        window.requestAnimationFrame(() => target.focus());
      }
    };
  }, [open]);

  const handleClose = () => {
    if (submitting) return;
    onClose();
  };

  const resetForm = () => {
    setTitle("");
    setDescription("");
    setStepsToReproduce("");
    setAttachContext(false);
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (submitting) return;

    setError(null);
    setResult(null);

    const trimmedTitle = title.trim();
    const trimmedDescription = description.trim();
    const trimmedSteps = stepsToReproduce.trim();

    if (!trimmedTitle) {
      setError("Please enter a brief title.");
      titleInputRef.current?.focus();
      return;
    }
    if (trimmedTitle.length > MAX_TITLE_LENGTH) {
      setError(`Title must be ${MAX_TITLE_LENGTH} characters or fewer.`);
      titleInputRef.current?.focus();
      return;
    }
    if (!trimmedDescription) {
      setError("Please provide a detailed description.");
      descriptionRef.current?.focus();
      return;
    }
    if (trimmedDescription.length > MAX_DESCRIPTION_LENGTH) {
      setError(`Description must be ${MAX_DESCRIPTION_LENGTH} characters or fewer.`);
      descriptionRef.current?.focus();
      return;
    }
    if (feedbackType === "bug" && trimmedSteps.length > MAX_STEPS_LENGTH) {
      setError(`Steps to reproduce must be ${MAX_STEPS_LENGTH} characters or fewer.`);
      stepsRef.current?.focus();
      return;
    }

    const payload: FeedbackSubmitPayload = {
      type: feedbackType,
      title: trimmedTitle,
      description: trimmedDescription,
    };
    if (feedbackType === "bug" && trimmedSteps) {
      payload.stepsToReproduce = trimmedSteps;
    }
    if (attachContext) {
      payload.context = safeContext;
    }

    setSubmitting(true);
    try {
      const res = await apiFetch("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const fallback =
          res.status === 429
            ? "Too many feedback submissions. Please wait before trying again."
            : `Failed to submit feedback (${res.status})`;
        throw await extractApiError(res, fallback);
      }
      const saved = (await res.json()) as FeedbackSubmitResponse;
      setResult(saved);
      resetForm();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit feedback");
    } finally {
      setSubmitting(false);
    }
  };

  const safeIssueUrl = result?.githubForwarded ? safeHttpUrl(result.githubIssueUrl) : null;
  const trustedGitHubUrl =
    safeIssueUrl && safeIssueUrl.startsWith("https://github.com/") ? safeIssueUrl : null;

  return (
    <Modal
      show={open}
      onClose={handleClose}
      size="lg"
      initialFocus={titleInputRef}
      dismissible={!submitting}
    >
      <ModalHeader>Send Feedback</ModalHeader>
      <form onSubmit={(e) => void handleSubmit(e)} noValidate>
        <ModalBody className="space-y-4">
          {error && (
            <Alert color="failure" onDismiss={() => setError(null)}>
              {error}
            </Alert>
          )}
          {result && (
            <Alert color="success" onDismiss={() => setResult(null)}>
              <div className="space-y-1">
                <p className="font-medium">
                  {result.githubForwarded
                    ? "Thank you! Feedback saved and forwarded to GitHub."
                    : "Thank you! Your feedback has been saved."}
                </p>
                {trustedGitHubUrl && (
                  <a
                    href={trustedGitHubUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-block text-xs font-semibold underline hover:no-underline"
                  >
                    View GitHub issue
                    {result.githubIssueNumber ? ` #${result.githubIssueNumber}` : ""}
                  </a>
                )}
              </div>
            </Alert>
          )}

          <div>
            <Label htmlFor="feedback-type" className="mb-1 block">
              Feedback type
            </Label>
            <Select
              id="feedback-type"
              sizing="sm"
              value={feedbackType}
              disabled={submitting}
              onChange={(e) => setFeedbackType(e.target.value as FeedbackType)}
            >
              <option value="bug">Bug report</option>
              <option value="feature">Feature request</option>
            </Select>
          </div>

          <div>
            <div className="mb-1 flex items-center justify-between gap-2">
              <Label htmlFor="feedback-title">Title</Label>
              <span className="text-xs text-gray-500 dark:text-neutral-400">
                {title.length}/{MAX_TITLE_LENGTH}
              </span>
            </div>
            <TextInput
              id="feedback-title"
              ref={titleInputRef}
              sizing="sm"
              required
              maxLength={MAX_TITLE_LENGTH}
              disabled={submitting}
              placeholder={
                feedbackType === "bug"
                  ? "Brief summary of what went wrong"
                  : "Short name for the requested feature"
              }
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          </div>

          <div>
            <div className="mb-1 flex items-center justify-between gap-2">
              <Label htmlFor="feedback-description">Description</Label>
              <span className="text-xs text-gray-500 dark:text-neutral-400">
                {description.length}/{MAX_DESCRIPTION_LENGTH}
              </span>
            </div>
            <Textarea
              id="feedback-description"
              ref={descriptionRef}
              rows={4}
              required
              maxLength={MAX_DESCRIPTION_LENGTH}
              disabled={submitting}
              placeholder={
                feedbackType === "bug"
                  ? "Describe what happened and what you expected instead."
                  : "Explain the workflow problem and the improvement you would like."
              }
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>

          {feedbackType === "bug" && (
            <div>
              <div className="mb-1 flex items-center justify-between gap-2">
                <Label htmlFor="feedback-steps">Steps to reproduce (optional)</Label>
                <span className="text-xs text-gray-500 dark:text-neutral-400">
                  {stepsToReproduce.length}/{MAX_STEPS_LENGTH}
                </span>
              </div>
              <Textarea
                id="feedback-steps"
                ref={stepsRef}
                rows={3}
                maxLength={MAX_STEPS_LENGTH}
                disabled={submitting}
                placeholder={"1. Go to ...\n2. Click ...\n3. Observe ..."}
                value={stepsToReproduce}
                onChange={(e) => setStepsToReproduce(e.target.value)}
              />
            </div>
          )}

          <div className="space-y-2 rounded-lg border border-gray-200 bg-gray-50 p-3 dark:border-neutral-800 dark:bg-black">
            <div className="flex items-start gap-2">
              <Checkbox
                id="feedback-attach-context"
                checked={attachContext}
                disabled={submitting}
                onChange={(e) => setAttachContext(e.target.checked)}
                className="mt-0.5"
              />
              <div className="space-y-0.5">
                <Label
                  htmlFor="feedback-attach-context"
                  className="cursor-pointer text-xs font-medium text-gray-800 dark:text-neutral-200"
                >
                  Attach safe app context (page, view mode, dataset epoch)
                </Label>
                <p className="text-xs text-gray-600 dark:text-neutral-400">
                  No credentials, cookies, tokens, or catalog/supplier data are included.
                </p>
              </div>
            </div>
            {attachContext && (
              <div className="grid grid-cols-1 gap-1 rounded border border-gray-200 bg-white px-2.5 py-2 font-mono text-[11px] text-gray-700 dark:border-neutral-800 dark:bg-neutral-950 dark:text-neutral-300 sm:grid-cols-3">
                <div>Route: {safeContext.route}</div>
                <div>View: {safeContext.viewMode}</div>
                <div>Epoch: {safeContext.datasetEpoch}</div>
              </div>
            )}
          </div>
        </ModalBody>

        <ModalFooter className="justify-end">
          <Button type="button" color="light" onClick={handleClose} disabled={submitting}>
            Close
          </Button>
          <Button type="submit" color="blue" disabled={submitting}>
            {submitting ? (
              <span className="inline-flex items-center gap-2">
                <Spinner size="sm" aria-label="Submitting feedback" />
                <span>Submitting...</span>
              </span>
            ) : (
              "Submit Feedback"
            )}
          </Button>
        </ModalFooter>
      </form>
    </Modal>
  );
}
