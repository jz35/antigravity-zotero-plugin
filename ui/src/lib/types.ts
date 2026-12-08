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
}

export interface ArchivedQAEntry {
  timestamp: string;
  question: string;
  attachmentLabel: string | null;
  page: number | null;
  imageRelPath: string | null;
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
  cropId?: string;
  cropPath?: string;
  cropDataUrl?: string;
  x: number;
  y: number;
}
