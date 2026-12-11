import type {
  ConversationTranscript,
  PaperAnnotation,
  ProjectPaperNotes,
  ReaderPersistedState,
  ZoteroCollection,
  ZoteroItemDetail,
  ZoteroLibrary,
} from "../lib/types";

export const DEMO_WORKSPACE_DIR = "/workspace/embodied-memory-agent";

export const DEMO_LIBRARIES: ZoteroLibrary[] = [
  {
    libraryID: 1,
    type: "user",
    name: "My Library",
    paperCount: 2,
    collectionCount: 2,
  },
  {
    libraryID: 2,
    type: "group",
    name: "Lab Reading Group",
    paperCount: 1,
    collectionCount: 1,
  },
];

export const DEMO_COLLECTIONS: ZoteroCollection[] = [
  {
    collectionID: 10,
    key: "COLMEM01",
    name: "Robot Memory",
    path: "Robot Memory",
    libraryID: 1,
    libraryName: "My Library",
    paperCount: 2,
  },
  {
    collectionID: 11,
    key: "COLATT01",
    name: "Efficient Attention",
    path: "Robot Memory / Efficient Attention",
    libraryID: 1,
    libraryName: "My Library",
    paperCount: 1,
  },
  {
    collectionID: 20,
    key: "COLGRP01",
    name: "Weekly Seminars",
    path: "Weekly Seminars",
    libraryID: 2,
    libraryName: "Lab Reading Group",
    paperCount: 1,
  },
];

export const DEMO_ITEMS: ZoteroItemDetail[] = [
  {
    key: "CHEN2026",
    libraryID: 1,
    libraryName: "My Library",
    itemType: "conferencePaper",
    citekey: "chen2026memory",
    title: "Memory-Guided Policy Distillation for Long-Horizon Robot Manipulation",
    authors: ["Wei Chen", "Hannah Park", "Lucas Meyer", "Sophia Patel"],
    year: "2026",
    publication: "Proceedings of Robot Learning (CoRL 2026)",
    DOI: "10.5555/demo.chen2026memory",
    arxivID: "2603.04128",
    abstract:
      "We propose MemoDistill, a two-stage framework that distills an episodic key-value memory retriever together with a diffusion action head for long-horizon robot manipulation.",
    hasPdf: true,
    annotationCount: 2,
    noteCount: 1,
    attachments: [
      {
        attachmentKey: "ATTCHEN1",
        linkMode: "imported_file",
        contentType: "application/pdf",
        filename: "chen2026memory.pdf",
        label: "main",
        localFilePath: "demo/chen2026memory.pdf",
        fileExists: true,
        fileSizeBytes: 12000,
      },
    ],
    annotations: [
      {
        annotationKey: "ZANN0001",
        attachmentKey: "ATTCHEN1",
        type: "highlight",
        text: "Standard frame-stacking policies forget critical intermediate object states",
        comment: "Why frame-stacking fails on multi-stage drawer tasks",
        color: "#ffd400",
        pageLabel: "1",
        authorName: "Wei",
        position: {
          pageIndex: 0,
          rects: [[225.06, 604.8, 494.1, 617.08]],
        },
      },
      {
        annotationKey: "ZANN0002",
        attachmentKey: "ATTCHEN1",
        type: "highlight",
        text: "MemoDistill (Full, tau=0.07)",
        comment: "Baseline target: 78.4% success @ 23.4ms",
        color: "#2ea8e5",
        pageLabel: "2",
        authorName: "Wei",
        position: {
          pageIndex: 1,
          rects: [[56.0, 530.49, 158.45, 542.03]],
        },
      },
    ],
  },
  {
    key: "LIN2025",
    libraryID: 1,
    libraryName: "My Library",
    itemType: "conferencePaper",
    citekey: "lin2025sparse",
    title: "Adaptive Block-Sparse Attention for Edge Vision Transformers",
    authors: ["Ming Lin", "Oliver Grant"],
    year: "2025",
    publication: "CVPR Workshop on Efficient Vision",
    DOI: "10.5555/demo.lin2025sparse",
    arxivID: "2501.09812",
    abstract:
      "AdaBlock dynamically prunes low-saliency 16x16 token tiles in self-attention to achieve 2.7x speedup on embedded edge GPUs.",
    hasPdf: true,
    annotationCount: 1,
    noteCount: 1,
    attachments: [
      {
        attachmentKey: "ATTLIN01",
        linkMode: "imported_file",
        contentType: "application/pdf",
        filename: "lin2025sparse.pdf",
        label: "main",
        localFilePath: "demo/lin2025sparse.pdf",
        fileExists: true,
        fileSizeBytes: 9000,
      },
    ],
    annotations: [
      {
        annotationKey: "ZANN0003",
        attachmentKey: "ATTLIN01",
        type: "highlight",
        text: "Tiles with S_tile < gamma (default gamma = 0.25) are skipped prior to SRAM loading",
        comment: "Threshold gamma=0.25 saves up to 64% HBM bandwidth",
        color: "#ffd400",
        pageLabel: "1",
        authorName: "Wei",
        position: {
          pageIndex: 0,
          rects: [
            [50.0, 415.85, 283.92, 428.26],
            [50.0, 403.31, 136.55, 415.72],
          ],
        },
      },
    ],
  },
];

export const DEMO_INITIAL_STATE: ReaderPersistedState = {
  openTabs: [
    {
      itemKey: "CHEN2026",
      libraryID: 1,
      title: "Memory-Guided Policy Distillation for Long-Horizon Robot Manipulation",
      citekey: "chen2026memory",
      attachmentKey: "ATTCHEN1",
      page: 1,
    },
    {
      itemKey: "LIN2025",
      libraryID: 1,
      title: "Adaptive Block-Sparse Attention for Edge Vision Transformers",
      citekey: "lin2025sparse",
      attachmentKey: "ATTLIN01",
      page: 1,
    },
  ],
  activeTabKey: "CHEN2026",
  activeWorkspace: DEMO_WORKSPACE_DIR,
  recentWorkspaces: [DEMO_WORKSPACE_DIR, "/workspace/edge-vit-inference"],
  zoom: 1.15,
  rightDrawerWidth: 360,
};

export const DEMO_INITIAL_ANNOTATIONS: Record<string, PaperAnnotation[]> = {
  CHEN2026: [
    {
      id: "ann_eq1mem01",
      source: "local",
      zoteroAnnotationKey: null,
      kind: "text",
      attachmentKey: "ATTCHEN1",
      attachmentLabel: "main",
      page: 1,
      color: "#5fb236",
      rects: [[59.3, 218.92, 238.6, 231.33]],
      text: "alpha_i = softmax( (q_t^T k_i) / (tau * sqrt(d)) )",
      comment: "公式 (1) 检索温度系数 tau=0.07 与维度 d=256",
      cropRelPath: null,
      cropAbsPath: null,
      createdAt: "2026-12-10T10:15:00+08:00",
      updatedAt: "2026-12-10T10:22:00+08:00",
      threads: [
        {
          threadId: "thr_eq1a0001",
          title: "为什么温度 tau 要设为 0.07？",
          mode: "archived_qa",
          conversationId: "demo-conv-eq1a",
          conversationTitle: "检索注意力温度系数分析",
          answer:
            "### 温度系数 `tau = 0.07` 的作用\n\n- **锐化稀疏检索**：由于记忆库 `M_t` 只保留 `Top-K = 8` 个关键帧，较小的 `tau` 会让 softmax 权重集中到与当前子目标最相关的 1~2 帧。\n- **实现建议**：在 `src/models/memory_retriever.py` 中直接按 `tau = 0.07` 缩放点积即可：\n\n```python\nlogits = (q @ keys.transpose(-1, -2)) / (0.07 * math.sqrt(d))\nalpha = torch.softmax(logits, dim=-1)\n```",
          codeLinks: ["src/models/memory_retriever.py"],
          createdAt: "2026-12-10T10:16:00+08:00",
          updatedAt: "2026-12-10T10:22:00+08:00",
        },
        {
          threadId: "thr_eq1b0002",
          title: "与当前代码库的 Cosine Retriever 对比",
          mode: "archived_qa",
          conversationId: "demo-conv-eq1b",
          conversationTitle: "代码对照：Memory Retriever",
          answer:
            "当前仓库使用的是无温度缩放的 `scaled_dot_product_attention`，在长程任务上权重过于平滑。\n\n| 配置项 | 当前项目代码 | MemoDistill 论文 |\n| :--- | :---: | :---: |\n| 温度 `tau` | `1.0` | `0.07` |\n| 槽位数 `K` | `4` | `8` |\n| 损失权重 `lambda` | `0.0` | `0.35` |",
          codeLinks: ["configs/train_distill.yaml"],
          createdAt: "2026-12-10T11:05:00+08:00",
          updatedAt: "2026-12-10T11:08:00+08:00",
        },
      ],
    },
    {
      id: "ann_hp000002",
      source: "local",
      zoteroAnnotationKey: null,
      kind: "text",
      attachmentKey: "ATTCHEN1",
      attachmentLabel: "main",
      page: 1,
      color: "#a28ae5",
      rects: [
        [316.0, 231.85, 544.05, 244.26],
        [316.0, 219.31, 416.29, 231.72],
      ],
      text: "We set lambda = 0.35, action chunk size H = 16, batch size = 256, and AdamW lr = 1e-4",
      comment: "核心训练超参（可直接用于复现）",
      cropRelPath: null,
      cropAbsPath: null,
      createdAt: "2026-12-10T11:30:00+08:00",
      updatedAt: "2026-12-10T11:30:00+08:00",
      threads: [],
    },
  ],
  LIN2025: [
    {
      id: "ann_lin00001",
      source: "local",
      zoteroAnnotationKey: null,
      kind: "text",
      attachmentKey: "ATTLIN01",
      attachmentLabel: "main",
      page: 1,
      color: "#ff6666",
      rects: [
        [50.0, 503.59, 283.92, 516.0],
        [50.0, 491.06, 338.21, 503.47],
      ],
      text: "To hit a target sparsity budget rho = 0.40 without collapsing early layers",
      comment: "稀疏率预算 rho=0.40, beta=2.0",
      cropRelPath: null,
      cropAbsPath: null,
      createdAt: "2026-12-09T16:10:00+08:00",
      updatedAt: "2026-12-09T16:14:00+08:00",
      threads: [
        {
          threadId: "thr_lin00001",
          title: "如何避免早期层全部被剪枝坍塌？",
          mode: "archived_qa",
          conversationId: "demo-conv-lin1",
          conversationTitle: "AdaBlock 稀疏预算损失解析",
          answer:
            "通过 **Straight-Through Budget Loss** 对所有层平均稀疏度施加二次惩罚 `(mean(M_tile) - 0.40)^2`，使浅层保留更多全局纹理 token，深层自适应提升剪枝率。",
          codeLinks: ["src/layers/adablock_attn.py"],
          createdAt: "2026-12-09T16:12:00+08:00",
          updatedAt: "2026-12-09T16:14:00+08:00",
        },
      ],
    },
  ],
};

export const DEMO_INITIAL_NOTES: Record<string, ProjectPaperNotes> = {
  CHEN2026: {
    exists: true,
    workspaceDir: DEMO_WORKSPACE_DIR,
    citekey: "chen2026memory",
    zoteroKey: "CHEN2026",
    title: "Memory-Guided Policy Distillation for Long-Horizon Robot Manipulation",
    noteFilePath: `${DEMO_WORKSPACE_DIR}/papers/chen2026memory.md`,
    noteFileUri: `file://${DEMO_WORKSPACE_DIR}/papers/chen2026memory.md`,
    summary:
      "- **记忆库容量**：`K = 8`，新颖度余弦阈值 `0.88` `[main p.2]`\n- **检索温度与维度**：`tau = 0.07`, `d = 256` `[main p.1]`\n- **训练超参**：`lambda = 0.35`, `H = 16`, `batch_size = 256`, `AdamW lr = 1e-4`, `warmup = 2000` `[main p.1]`",
    experiments:
      "- **[2026-12-10 11:10]** 已在 `src/models/memory_retriever.py` 接入 `tau = 0.07` 与 KL 蒸馏损失，Drawer-Put 任务成功率提升至 76.2%（关联代码：`src/models/memory_retriever.py`, `configs/train_distill.yaml`）。",
    qaEntries: [
      {
        timestamp: "2026-12-10 10:22",
        question: "为什么温度 tau 要设为 0.07？",
        attachmentLabel: "main",
        page: 1,
        imageRelPath: null,
        annotationId: "ann_eq1mem01",
        conversationId: "demo-conv-eq1a",
        conversationTitle: "检索注意力温度系数分析",
        body: "### 温度系数 `tau = 0.07` 的作用\n\n- **锐化稀疏检索**：由于记忆库 `M_t` 只保留 `Top-K = 8` 个关键帧，较小的 `tau` 会让 softmax 权重集中到与当前子目标最相关的 1~2 帧。\n- **实现建议**：在 `src/models/memory_retriever.py` 中直接按 `tau = 0.07` 缩放点积即可。",
      },
    ],
  },
  LIN2025: {
    exists: true,
    workspaceDir: DEMO_WORKSPACE_DIR,
    citekey: "lin2025sparse",
    zoteroKey: "LIN2025",
    title: "Adaptive Block-Sparse Attention for Edge Vision Transformers",
    noteFilePath: `${DEMO_WORKSPACE_DIR}/papers/lin2025sparse.md`,
    noteFileUri: `file://${DEMO_WORKSPACE_DIR}/papers/lin2025sparse.md`,
    summary:
      "- **块大小与阈值**：`16x16` tile，`gamma = 0.25`，目标稀疏率 `rho = 0.40`，`beta = 2.0` `[main p.1]`",
    experiments: "",
    qaEntries: [
      {
        timestamp: "2026-12-09 16:14",
        question: "如何避免早期层全部被剪枝坍塌？",
        attachmentLabel: "main",
        page: 1,
        imageRelPath: null,
        annotationId: "ann_lin00001",
        conversationId: "demo-conv-lin1",
        conversationTitle: "AdaBlock 稀疏预算损失解析",
        body: "通过 **Straight-Through Budget Loss** 对所有层平均稀疏度施加二次惩罚 `(mean(M_tile) - 0.40)^2`，使浅层保留更多全局纹理 token。",
      },
    ],
  },
};

export const DEMO_INITIAL_TRANSCRIPTS: Record<string, ConversationTranscript> = {
  "demo-conv-main": {
    conversationId: "demo-conv-main",
    found: true,
    turns: [
      {
        role: "assistant",
        createdAt: "2026-12-10T10:00:00+08:00",
        text: "你好！这是 **Zotero Desktop Plugin for Antigravity** 的在线交互演示。\n\n你可以在右侧 PDF 阅读器中体验：\n1. **划选原文** 或 **⊞ 框选公式/图**，选择高亮颜色并提问或保存为批注；\n2. 点击右侧 **「🔖 批注 & 笔记」**，自由**拖拽左边缘**调宽面板；\n3. 切换 **「当前论文 / 所有论文」**，或点击批注下方的 **关联对话** 直接查看 Markdown 排版记录。",
      },
    ],
  },
  "demo-conv-eq1a": {
    conversationId: "demo-conv-eq1a",
    found: true,
    turns: [
      {
        role: "user",
        createdAt: "2026-12-10T10:15:30+08:00",
        text: "请结合论文上下文，通俗准确地解释公式 (1) 中的温度系数 tau = 0.07。",
      },
      {
        role: "assistant",
        createdAt: "2026-12-10T10:16:05+08:00",
        text: "### 公式 (1) 解析：`alpha_i = softmax((q_t^T k_i) / (tau * sqrt(d)))`\n\n1. **锐化检索分布**：当 `tau = 0.07` 时，余弦相似度差值会被放大约 **14 倍**，使注意力权重迅速聚焦在最关键的历史关键帧上。\n2. **与 Top-K 记忆库配合**：因为 `M_t` 仅保留 `K = 8` 个高新颖度帧，锐化权重能避免无关历史帧稀释动作头输入 `c_t`。\n\n```python\n# src/models/memory_retriever.py\nattn = torch.softmax((q @ k.T) / (0.07 * math.sqrt(256)), dim=-1)\nctx = attn @ v\n```",
      },
    ],
  },
  "demo-conv-eq1b": {
    conversationId: "demo-conv-eq1b",
    found: true,
    turns: [
      {
        role: "user",
        createdAt: "2026-12-10T11:05:10+08:00",
        text: "请对照我当前项目代码库的实现，指出论文这段设计与现有代码的异同。",
      },
      {
        role: "assistant",
        createdAt: "2026-12-10T11:05:40+08:00",
        text: "对比当前工作区 `src/models/memory_retriever.py` 与论文第 1 页设计：\n\n| 参数 | 现有代码 | 论文设定 | 建议修改 |\n| :--- | :--- | :--- | :--- |\n| 温度 `tau` | `1.0` | `0.07` | 引入 `temperature=0.07` 参数 |\n| 记忆容量 `K` | `4` | `8` | 调整 `configs/train_distill.yaml` |\n| KL 蒸馏项 | 无 | `lambda = 0.35` | 新增教师注意力对齐损失 |",
      },
    ],
  },
  "demo-conv-lin1": {
    conversationId: "demo-conv-lin1",
    found: true,
    turns: [
      {
        role: "user",
        createdAt: "2026-12-09T16:11:00+08:00",
        text: "解释公式 (2) 中的稀疏预算损失，以及如何避免浅层坍塌？",
      },
      {
        role: "assistant",
        createdAt: "2026-12-09T16:12:00+08:00",
        text: "公式 (2) `L = L_CE + beta * (mean(M_tile) - rho)^2` 约束的是**全局平均激活比例** `rho = 0.40`，而不是对每一层强行做相等剪枝：\n- 浅层保留高密度的边缘/空间信息；\n- 深层语义集中，可安全跳过大量背景 `16x16` token tiles。",
      },
    ],
  },
};
