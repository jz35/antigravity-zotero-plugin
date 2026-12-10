export interface ZoteroLibrary {
  libraryID: number;
  type: string;
  name: string;
  paperCount: number;
  collectionCount: number;
}

export interface ZoteroCollection {
  collectionID: number;
  key: string;
  name: string;
  path: string;
  libraryID: number;
  libraryName: string;
  paperCount: number;
}

export interface ZoteroAttachment {
  attachmentKey: string;
  linkMode: string;
  contentType: string | null;
  filename: string | null;
  label?: string;
  localFilePath: string | null;
  fileExists: boolean;
  fileSizeBytes: number | null;
}

export interface ZoteroAnnotationPosition {
  pageIndex?: number;
  rects?: number[][];
}

export interface ZoteroAnnotation {
  annotationKey: string;
  attachmentKey: string;
  type: string;
  text: string | null;
  comment: string | null;
  color: string | null;
  pageLabel: string | null;
  authorName?: string | null;
  position?: ZoteroAnnotationPosition | null;
}

export interface ZoteroItemSummary {
  key: string;
  libraryID: number;
  libraryName: string;
  itemType: string;
  title: string;
  authors: string[];
  year: string | null;
  publication?: string | null;
  hasPdf: boolean;
  annotationCount: number;
  noteCount: number;
  fulltextSnippet?: string;
}

export interface ZoteroItemDetail extends ZoteroItemSummary {
  citekey?: string;
  DOI?: string | null;
  arxivID?: string | null;
  abstract?: string | null;
  attachments: ZoteroAttachment[];
  annotations: ZoteroAnnotation[];
}

export interface ReaderTab {
  itemKey: string;
  libraryID: number;
  title: string;
  citekey: string;
  attachmentKey: string | null;
  page: number;
}

export interface ReaderPersistedState {
  openTabs: ReaderTab[];
  activeTabKey: string | null;
  activeWorkspace: string | null;
  recentWorkspaces: string[];
  zoom: number;
  rightDrawerWidth?: number;
}

export const ANNOTATION_COLORS = [
  { hex: "#ffd400", name: "明黄" },
  { hex: "#5fb236", name: "草绿" },
  { hex: "#2ea8e5", name: "天蓝" },
  { hex: "#a28ae5", name: "浅紫" },
  { hex: "#ff6666", name: "珊瑚红" },
] as const;

export interface TranscriptTurn {
  role: "user" | "assistant";
  text: string;
  createdAt: string;
}

export interface ConversationTranscript {
  conversationId: string;
  found: boolean;
  turns: TranscriptTurn[];
}

export interface AnnotationThread {
  threadId: string;
  title: string;
  mode: "archived_qa" | "linked_chat";
  conversationId: string | null;
  conversationTitle: string | null;
  answer: string | null;
  codeLinks: string[];
  createdAt: string;
  updatedAt: string;
}

export interface PaperAnnotation {
  id: string;
  source: "local" | "zotero";
  zoteroAnnotationKey: string | null;
  kind: "text" | "crop";
  attachmentKey: string | null;
  attachmentLabel: string;
  page: number;
  color: string;
  rects: number[][];
  text: string | null;
  comment: string | null;
  cropRelPath: string | null;
  cropAbsPath: string | null;
  createdAt: string;
  updatedAt: string;
  threads: AnnotationThread[];
}

export interface PaperAnnotationsPayload {
  storageScope: "project" | "local";
  filePath: string;
  itemKey: string;
  citekey: string;
  annotations: PaperAnnotation[];
}

export interface PaperAnnotationsGroup {
  itemKey: string;
  libraryID: number | null;
  citekey: string;
  title: string;
  updatedAt: string;
  annotationCount: number;
  threadCount: number;
  annotations: PaperAnnotation[];
}

export interface AllPapersAnnotationsPayload {
  storageScope: "project" | "local";
  totalPapers: number;
  totalAnnotations: number;
  totalThreads: number;
  papers: PaperAnnotationsGroup[];
}

export interface ArchivedQAEntry {
  timestamp: string;
  question: string;
  attachmentLabel: string | null;
  page: number | null;
  imageRelPath: string | null;
  annotationId?: string | null;
  conversationId?: string | null;
  conversationTitle?: string | null;
  body: string;
}

export interface ProjectPaperNotes {
  exists: boolean;
  workspaceDir?: string;
  citekey?: string;
  zoteroKey?: string;
  title?: string;
  noteFilePath?: string;
  noteFileUri?: string;
  summary?: string;
  experiments?: string;
  qaEntries: ArchivedQAEntry[];
}

export interface WorkspaceCandidate {
  path: string;
  name: string;
  hasPapers: boolean;
  isRecent: boolean;
}

export interface ReaderInitPayload {
  libraries: ZoteroLibrary[];
  collections: ZoteroCollection[];
  initialItems: {
    items: ZoteroItemSummary[];
    total: number;
    hasMore?: boolean;
  };
  selectedCollection?: string | null;
  state: ReaderPersistedState;
  availableWorkspaces?: WorkspaceCandidate[];
  activeItem?: ZoteroItemDetail | null;
  targetPage?: number | null;
  targetAttachmentKey?: string | null;
  activeProjectNotes?: ProjectPaperNotes | null;
  activeAnnotations?: PaperAnnotationsPayload | null;
}

export interface HighlightRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface ActiveSelection {
  kind: "text" | "crop";
  page: number;
  attachmentLabel: string;
  attachmentKey: string | null;
  text?: string;
  highlightRects?: HighlightRect[];
  pdfRects?: number[][];
  cropId?: string;
  cropPath?: string;
  cropDataUrl?: string;
  x: number;
  y: number;
}
