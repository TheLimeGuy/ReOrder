import { ViewMode } from "./stock";

export type FeedbackType = "bug" | "feature";

export interface FeedbackContextSnapshot {
  route: string;
  viewMode: ViewMode;
  datasetEpoch: number;
}

export interface FeedbackSubmitPayload {
  type: FeedbackType;
  title: string;
  description: string;
  stepsToReproduce?: string;
  context?: FeedbackContextSnapshot;
}

export interface FeedbackSubmitResponse {
  id: number;
  type: FeedbackType;
  title: string;
  reporterUsername: string;
  context: FeedbackContextSnapshot | null;
  githubForwarded: boolean;
  githubIssueUrl: string | null;
  githubIssueNumber: number | null;
  createdAt: string | null;
}
