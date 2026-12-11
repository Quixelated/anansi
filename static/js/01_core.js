/* static/js/01_core.js — Shared State, DOM Registry, API Client & Config (F-23) */
"use strict";


  // Centralized UI state. The authoritative catalog and preferences remain in
  // SQLite; this state is only the current view/session representation.
  const state = {
    config: {
      muted: true,
      playback_rate: 1,
      auto_advance: false,
      library_root: "",
      rename_on_next: false,
      rename_move_enabled: false,
      rename_move_dir: "",
      metadata_write_mode: "off",
      metadata_preserve_mtime: true,
      local_metadata_tools: { exiftool: false, ffmpeg: false },
      video_fingerprint_tools: { ffmpeg: false, ffprobe: false },
      face_engine: { active_tier: "tier2_opencv", label: "Local OpenCV", can_server_detect: true },
      face_match_min_similarity: 72,
      face_cluster_min_similarity: 68,
      face_auto_apply_linked_tag: true,
      face_video_sample_mode: "storyboards_first",
      studio_rail_collapsed: false,
      visual_theme: "obsidian_studio",
      collapse_relationship_tags: false,
      tag_sort_by: "name",
      tag_sort_dir: "asc",
      active_catalog_id: "all",
      queue_sort_by: "path",
      queue_sort_dir: "asc",
      queue_shuffle_seed: 1,
      default_queue_filter: "untagged",
      library_page_size: 80,
      thumbnail_width_px: 400,
      thumbnail_quality: 86,
      thumbnail_auto_generate: true,
      thumbnail_max_bytes_per_file: 524288,
      thumbnail_sampling_mode: "auto",
      thumbnail_interval_sec: 30,
      thumbnail_fixed_count: 8,
      thumbnail_scrub_interval_ms: 1500,
      dup_mode: "exact",
      dup_video_min_similarity: 85,
      dup_video_sample_count: 8,
      dup_video_subclip_enabled: true,
      dup_video_keeper_pref: "quality_first",
    },
    tags: [],
    queue: [],
    queueIndex: -1,
    currentMedia: null,
    currentVideo: null,
    searchTimer: null,
    scanTimer: null,
    toastTimer: null,
    loadingMedia: false,
    pageView: "assign",
    settingsSubtab: "playback", // "playback" | "thumbnails" | "video_dedup" | "faces" | "portability"
    stats: { total: 0, untagged: 0, favorites: 0, recycled: 0 },
    library: { tagId: null, personId: null, personName: "", favoritesOnly: false, facetsCollapsed: false, presetsOpen: false, offset: 0, limit: 80, count: 0, items: [] },
    librarySearchTimer: null,
    // Each media ID has a small serialized heart-request queue. Optimistic
    // counts update immediately, while requests are sent one by one so the UI
    // can reconcile the exact persistent count without losing rapid clicks.
    heartQueues: new Map(),
    // Catalog-wide custom emojis already used in this library (F-02).
    usedEmojis: [],
    // Active confirmation modal callback and trigger focus restoration (F-01/F-02).
    confirmAction: null,
    confirmReturnFocus: null,
    // Tag Configuration state (F-03): currently edited tag ID, inline staged
    // priority edits (Map<tagId, string>), and active conflict advisor context.
    editingTagId: null,
    stagedRelatedTagIds: [],
    stagedPriorities: new Map(),
    activeConflict: null,
    // Feature F-04 File Renaming state:
    renameTab: {
      mode: "pending", // "pending" | "history"
      items: [],
      selectedIds: new Set(),
      inlineOverrides: new Map(),
      searchTimer: null,
      historyTimer: null,
    },
    overrideContext: null,
    historyMediaId: null,
    // Feature F-05 Video Thumbnail background capture locks & seek target:
    thumbJobs: new Set(),
    pendingVideoSeekSec: null,
    pendingSeekShouldPlay: false,
    pendingStageAutoplay: false,
    reviewStudio: {
      inspectorTab: "tags",
      theaterMode: false,
      filmstripOpen: true,
      presetsOpen: false,
      extraFiltersOpen: false,
      photoZoomed: false,
      scrubbing: false,
    },
    // Feature F-06 Collections Screen state:
    collections: {
      list: [],
      selectedTagId: null,
      focusSectionTagId: null,
      mediaSearchTimer: null,
    },
    // Feature F-07 Contextual Navigation & Persistent Return Memory Stack:
    navStack: [],
    restoringNav: false,
    navSaveTimer: null,
    // Feature F-13 Local Recycle Bin UI state:
    recycleBin: {
      items: [],
      selectedIds: new Set(),
      totalBytes: 0,
      searchTimer: null,
    },
    // Feature F-16 Duplicate Finder & Manual Deduplication state:
    duplicates: {
      groups: [],
      groupCount: 0,
      redundantFiles: 0,
      reclaimableBytes: 0,
      unindexedVideos: 0,
      suppressedDecisions: 0,
      minSimilarity: 85,
      includeSubclips: true,
      keeperPref: "quality_first",
      selectedKeepByGroup: new Map(),
      loading: false,
      reloadQueued: false,
      searchTimer: null,
    },
    videoCompare: {
      open: false,
      groupKey: null,
      idA: null,
      idB: null,
      syncing: false,
      returnFocus: null,
    },
    // Feature F-20 Bulk Multi-Select state for Library & Collections:
    bulk: {
      active: false,
      selectedIds: new Set(),
      visibleCollectionIds: [],
    },
    // Feature F-35 JSON Project Tracker & Git-Less Change Control state:
    tracker: {
      ledger: null,
      workspaceStatus: null,
      submode: "items",
      searchTimer: null,
    },
    users: { active: "Quix", list: [] },
    activity: { searchTimer: null },
    catalogs: { list: [], editingId: null },
    batchThumb: { running: false, cancelRequested: false, candidates: [] },
    weaver: {
      graph: null,
      mediaNodes: [],
      focusTagIds: [],
      pivotMediaId: null,
      includeDescendants: true,
      showCanopyMedia: true,
      minSharedTags: 1,
      maxMedia: 36,
      sidebarCollapsed: false,
      showRelatedEdges: true,
      expandedParentIds: new Set(),
      selectedKind: null,
      selectedKey: null,
      searchTimer: null,
      viewBox: { x: -640, y: -420, w: 1280, h: 840 },
      nodeCoords: new Map(),
    },
    molt: {
      launching: false,
      candidates: [],
      carryover: null,
      oldSources: [],
      activeOldPreview: null,
      loadingOldData: false,
    },
    relationships: {
      systemTag: null,
      groups: [],
      list: [],
      editingGroupId: null,
      selectedGroupIds: new Set(),
      weaverSelectedGroupIds: new Set(),
      weaverBuilderOpen: true,
      modalSelectedGroupIds: new Set(),
      modalBuilderOpen: false,
    },
    tagGraph: {
      mode: "list",
      showRelatedEdges: true, // "list" | "tree" | "web"
      collapsedIds: new Set(),
      draggedTagId: null,
      selectedNodeId: null,
      hoverNodeId: null,
      panX: 0,
      panY: 0,
      zoom: 1,
      isPanning: false,
      panStartX: 0,
      panStartY: 0,
      draggingNodeId: null,
      dropTargetNodeId: null,
      nodePositions: new Map(),
    },
    presets: [],
    exportsList: [],
    relatedMedia: {
      matchMode: "all_or_some", // "all_or_some" | "all" | "some_only"
      previewTagId: null,
      items: [],
      exactCount: 0,
      partialCount: 0,
      miniIndex: -1,
      quickModalItem: null,
      quickModalList: [],
      quickModalIndex: -1,
      quickModalSource: "related",
      reqSeq: 0,
    },
    videoIndex: {
      pollTimer: null,
      clientRunning: false,
      clientCancel: false,
      totalVideos: 0,
      indexedVideos: 0,
      unindexedVideos: 0,
    },
    mediaDetails: {
      expanded: false,
      dirty: false,
      openOnNextLoad: false,
    },
    faceIndex: {
      pollTimer: null,
      clientRunning: false,
      clientCancel: false,
      totalMedia: 0,
      indexedMedia: 0,
      unindexedMedia: 0,
      totalFaces: 0,
    },
    people: {
      submode: "suggestions",
      list: [],
      suggestions: [],
      clusters: [],
      selectedFaceIds: new Set(),
      filterPersonId: "",
      minSimilarity: 72,
      editingPersonId: null,
      searchTimer: null,
      loading: false,
    },
    stageFaces: {
      visible: false,
      drawMode: false,
      selectedFaceId: null,
      drawingStart: null,
    },
  };

  // 100% local, zero-dependency Unicode emoji palette with searchable keywords (F-02).
  // Users can also paste or type any arbitrary OS Unicode emoji in customEmojiInput.
  const EMOJI_CATALOG = [
    { emoji: "🕷️", keywords: "spider anansi web bug" },
    { emoji: "🕸️", keywords: "spider web anansi net" },
    { emoji: "🔥", keywords: "fire lit hot flame best" },
    { emoji: "⭐", keywords: "star favorite gold top" },
    { emoji: "✨", keywords: "sparkles magic clean shine" },
    { emoji: "💎", keywords: "gem diamond crystal quality" },
    { emoji: "🏆", keywords: "trophy winner award best" },
    { emoji: "💯", keywords: "100 hundred perfect score" },
    { emoji: "😍", keywords: "love heart eyes smile cute" },
    { emoji: "😂", keywords: "laugh joy funny tears lol" },
    { emoji: "🥹", keywords: "emotional proud happy tears" },
    { emoji: "🤯", keywords: "mind blown shock wow" },
    { emoji: "😎", keywords: "cool sunglasses chill" },
    { emoji: "🤩", keywords: "starstruck wow amazing" },
    { emoji: "🥳", keywords: "party celebrate birthday" },
    { emoji: "🤔", keywords: "thinking hmm question review" },
    { emoji: "😮", keywords: "surprised wow open mouth" },
    { emoji: "😢", keywords: "sad cry tear" },
    { emoji: "😡", keywords: "angry mad rage" },
    { emoji: "👍", keywords: "thumbs up approve good yes" },
    { emoji: "👎", keywords: "thumbs down dislike skip no" },
    { emoji: "👏", keywords: "clap applause bravo" },
    { emoji: "🙌", keywords: "hands hooray praise" },
    { emoji: "👀", keywords: "eyes look watch check" },
    { emoji: "🧠", keywords: "brain smart idea memory" },
    { emoji: "⚡", keywords: "lightning bolt fast energy" },
    { emoji: "🎉", keywords: "party tada confetti" },
    { emoji: "🎬", keywords: "clapper video movie film clip" },
    { emoji: "📸", keywords: "camera photo picture snapshot" },
    { emoji: "🎨", keywords: "art palette design color" },
    { emoji: "🎵", keywords: "music note audio song" },
    { emoji: "🌈", keywords: "rainbow colorful bright" },
    { emoji: "☀️", keywords: "sun sunny summer day" },
    { emoji: "🌙", keywords: "moon night dark" },
    { emoji: "🌊", keywords: "wave ocean water beach" },
    { emoji: "🌲", keywords: "tree nature forest outdoors" },
    { emoji: "🌸", keywords: "flower blossom spring" },
    { emoji: "🐶", keywords: "dog puppy pet animal" },
    { emoji: "🐱", keywords: "cat kitty pet animal" },
    { emoji: "🦅", keywords: "bird eagle wildlife" },
    { emoji: "🍕", keywords: "pizza food meal" },
    { emoji: "☕", keywords: "coffee tea drink cafe" },
    { emoji: "✈️", keywords: "airplane travel trip flight" },
    { emoji: "🏠", keywords: "home house family" },
    { emoji: "📌", keywords: "pin keep bookmark save" },
    { emoji: "✅", keywords: "check done approved verified" },
    { emoji: "⚠️", keywords: "warning alert attention" },
    { emoji: "❓", keywords: "question unknown unsorted" },
  ];

  // Keep DOM references in one place so functions below stay readable.
  const el = {};
  [
    "rootPath", "scanBtn", "scanStatus", "scanProgressWrap", "scanProgressBar",
    "scanProgressText", "statTotal", "statVideos", "statImages", "statUntagged",
    "statTags", "statPendingRenames", "queuePosition", "queueFilter", "tagFilter", "mediaTypeFilter",
    "extensionFilter", "searchInput", "refreshQueueBtn",
    "mediaStage", "heartControls", "heartBtn", "heartCount", "heartDecBtn",
    "heartResetBtn", "customReactionList", "emojiPickerAnchor", "addEmojiBtn",
    "emojiPickerPopover", "emojiPickerCloseBtn", "emojiSearchInput",
    "customEmojiForm", "customEmojiInput", "usedEmojiSection", "usedEmojiGrid",
    "emojiCatalogTitle", "emojiCatalogGrid", "confirmModal", "confirmModalTitle",
    "confirmModalDesc", "confirmCancelBtn", "confirmAcceptBtn", "playerToolbar",
    "mediaCaption", "mediaFilename", "mediaOriginalName", "mediaPath",
    "mediaFacts", "mediaRenameBar", "mediaProposedFilename", "mediaRenameStatusPill",
    "renameNowBtn", "manualRenameBtn", "fileRenameHistoryBtn",
    "previousBtn", "renameOnNextCheck", "nextBtn", "skipBackBtn", "skipForwardBtn",
    "frameBackBtn", "frameForwardBtn", "muteBtn", "playbackRateSelect", "fullscreenBtn",
    "undoBtn", "redoBtn", "openTagConfigBtn", "tagOmniForm", "tagOmniInput",
    "tagOmniSubmitBtn", "newTagOptionsBtn", "newTagOptionsPanel",
    "quickNewPriorityInput", "quickNewParentSelect", "quickNewCollectionCheck",
    "tagMessage", "tagCount", "assignTagSortBy", "assignTagSortDirBtn",
    "tagList", "autoAdvanceToggle", "footerVersion", "footerStatus", "toast", "assignViewTab",
    "libraryViewTab", "tagsViewTab", "assignView", "libraryView", "tagsView",
    "libraryTagCount", "libraryTagSearch", "libraryTagSortBy", "libraryTagSortDirBtn",
    "libraryTagList", "libraryHeading", "librarySubheading", "libraryTypeFilter",
    "librarySearchInput", "refreshLibraryBtn", "libraryGrid", "libraryPageStatus",
    "libraryPrevBtn", "libraryNextBtn", "tagEditorHeading", "tagEditorResetBtn",
    "tagConfigForm", "cfgTagNameInput", "cfgDelimiterWarning", "cfgTagPriorityInput",
    "cfgClearPriorityBtn", "cfgTagParentSelect", "cfgTagCollectionToggle",
    "cfgFormMessage", "cfgSaveTagBtn", "cfgDeleteTagBtn", "priorityConflictBox",
    "conflictTitle", "conflictDismissBtn", "conflictSummaryText", "conflictSpansList",
    "conflictQuickActions", "cfgTotalTagsCount", "tagConfigSearch", "tagConfigFilter",
    "configTagSortBy", "configTagSortDirBtn", "batchPriorityBar", "batchPriorityStatus",
    "batchPriorityDiscardBtn", "batchPrioritySaveBtn", "tagConfigList",
    "renameViewTab", "pendingRenameTabBadge", "renameView",
    "renameModePendingBtn", "renameModeHistoryBtn", "renamePendingCountLabel",
    "renamePendingSection", "renameHistorySection", "renameScopeSelect",
    "renameTagFilter", "renameTypeFilter", "renameExtFilter",
    "renameOrigOpSelect", "renameOrigInput", "refreshRenameBtn",
    "renameSelectAllCheck", "renameSelectionStatus", "renameSelectedBtn",
    "renameAllPendingBtn", "renameAllBtnCount", "renamePendingList",
    "renameHistorySearchInput", "refreshRenameHistoryBtn", "renameGlobalHistoryList",
    "renameOverrideModal", "renameOverrideEyebrow", "renameOverrideTitle",
    "renameOverrideDesc", "renameValidationErrors", "overrideOrigName",
    "overrideCurrName", "overrideAutoName", "renameOverrideForm",
    "useProposedSafeNameBtn", "renameOverrideInput", "renameOverrideCancelBtn",
    "renameOverrideSubmitBtn", "fileHistoryModal", "fileHistoryModalTitle",
    "fileHistoryCloseBtn", "histOrigFilename", "histCurrFilename",
    "revertToOriginalBtn", "fileHistoryEntries",
    "navBackBtn", "navBackLabel", "collectionsViewTab", "collectionsTabBadge",
    "queueReactionFilter", "videoThumbBar", "videoThumbPreviewBtn", "videoThumbImg",
    "videoThumbPlaceholder", "videoThumbMeta", "videoThumbBudgetBadge",
    "regenStoryboardBtn", "videoStoryboardStrip", "setThumbBudgetNote",
    "usePausedFrameCheck",
    "captureCurrentFrameBtn", "regenMiddleThumbBtn", "mediaAppliedTagLinks",
    "libraryEditSelectedTagBtn", "libraryReactionFilter", "collectionsView",
    "collectionsCountBadge", "collectionsSearchInput", "collectionsTagSortBy",
    "collectionsTagSortDirBtn", "collectionsSidebarList", "manageCollectionsBtn",
    "collectionsHeading", "collectionEditTagBtn", "collectionReviewQueueBtn",
    "collectionsSubheading", "collectionsMediaSearchInput", "refreshCollectionsBtn",
    "collectionsContent", "favoriteBtn", "favoriteGlyph", "favoriteLabel",
    "recycleCurrentBtn", "libraryFavFilterBtn", "recycleViewTab", "recycleTabBadge",
    "recycleView", "recycleTotalCount", "recycleTotalBytes", "emptyRecycleBinBtn",
    "recycleSelectAllCheck", "recycleSelectionStatus", "recycleSearchInput",
    "refreshRecycleBtn", "recycleRestoreSelectedBtn", "recycleRestoreAllBtn",
    "recycleDeleteSelectedBtn", "recycleList",
    "duplicatesViewTab", "duplicatesTabBadge", "mediaMoveDestHint", "forceRenameBtn",
    "renameMoveDestinationBar", "renameMoveEnabledCheck", "renameMoveStatusText",
    "renameMoveDirForm", "renameMoveDirInput", "saveRenameMoveDirBtn", "histOrigPath",
    "duplicatesView", "dupGroupCountLabel", "dupRedundantCountLabel",
    "dupReclaimableBytesLabel", "dupModeSelect", "dupTypeFilter", "dupSearchInput",
    "dupMergeMetaCheck", "scanDuplicatesBtn", "duplicatesList",
    "bulkActionBar", "bulkSelectedCount", "bulkSelectVisibleBtn",
    "bulkClearSelectionBtn", "bulkTagSelect", "bulkApplyTagBtn",
    "bulkRemoveTagBtn", "bulkFavBtn", "bulkUnfavBtn", "bulkRecycleBtn",
    "bulkExitModeBtn", "writeMetaNowBtn", "libraryBulkModeBtn",
    "collectionsBulkModeBtn", "renameMetadataBar", "metadataWriteModeSelect",
    "metadataPreserveMtimeCheck", "localMetaToolsBadge",
    "trackerViewTab", "trackerHeadBadge", "trackerView", "trackerBranchPill",
    "trackerHeadPill", "trackerCleanPill", "trackerSubheading", "trackerVerifyBtn",
    "trackerToggleNewItemBtn", "trackerToggleCommitBtn", "trackerDirtyFilesBox",
    "trackerNewItemForm", "trkNewItemType", "trkNewItemId", "trkNewItemParent",
    "trkNewItemMilestone", "trkNewItemStatus", "trkNewItemAuthor", "trkNewItemTitle",
    "trkNewItemDesc", "trkCancelNewItemBtn", "trackerCommitForm", "trkCommitBranch",
    "trkCommitItems", "trkCommitAuthor", "trkCommitAllowEmpty", "trkCommitMessage",
    "trkCancelCommitBtn", "trackerSubItemsBtn", "trackerSubPrsBtn",
    "trackerSubCommitsBtn", "trackerSubCrsBtn", "trkItemsCount", "trkPrsCount",
    "trkCommitsCount", "trkCrsCount", "trackerItemsPanel", "trackerMilestonesStrip",
    "trkFilterMilestone", "trkFilterType", "trkFilterStatus", "trkSearchInput",
    "trackerWorkItemsList", "trackerPrsPanel", "trackerToggleNewPrBtn",
    "trackerNewPrForm", "trkPrSource", "trkPrTarget", "trkPrCrId", "trkPrItems",
    "trkPrTitle", "trkPrSummary", "trkCancelPrBtn", "trackerPrsList",
    "trackerCommitsPanel", "trackerCommitsList", "trackerCrsPanel",
    "trackerToggleNewCrBtn", "trackerNewCrForm", "trkCrRisk", "trkCrItems",
    "trkCrRequester", "trkCrTitle", "trkCrRationale", "trkCrImpact",
    "trkCancelCrBtn", "trackerCrsList", "trackerSessionsList",
    "userPickerAnchor", "activeUserBtn", "activeUserDot", "activeUserLabel",
    "userAccountPopover", "userPopoverCloseBtn", "userAccountForm", "usernameInput",
    "generateFolkloreBtn", "folkloreSuggestionsList", "previousUsersList",
    "dbImportToggleBtn", "dbImportPanel", "dbImportedFromLabel",
    "refreshDbCandidatesBtn", "discoveredDbsList", "manualDbImportForm",
    "manualDbPathInput", "manualDbThumbsDirInput", "manualDbImportBtn",
    "dbImportModal", "dbImportModalTitle", "dbImportModalCloseBtn",
    "modalDbStatusBanner", "modalDbImportResult", "modalDbFileInput",
    "modalSelectedDbFileLabel", "modalDbUploadThumbsInput", "modalUploadDbBtn",
    "modalRescanDbsBtn", "modalDiscoveredDbsList", "modalManualDbForm",
    "modalDbPathInput", "modalDbThumbsDirInput", "modalPathImportBtn",
    "dbImportModalDoneBtn",
    "setThumbScrubSecInput",
    "relatedMediaPanel", "relatedMediaCountBadge", "relatedModeAllSomeBtn",
    "relatedModeAllBtn", "relatedModeSomeBtn", "relatedPreviewTagBanner",
    "relatedPreviewTagText", "relatedClearPreviewTagBtn", "relatedMediaSummary",
    "relatedMediaGrid",
    "relatedMiniPlayerPopover", "miniPlayerMatchBadge", "miniPlayerPosLabel",
    "miniPlayerTitle", "miniPlayerPrevBtn", "miniPlayerNextBtn",
    "miniPlayerOpenQueueBtn", "miniPlayerCloseBtn", "miniPlayerStage",
    "miniPlayerStoryboardBar", "miniPlayerMetaLine", "miniPlayerTagsCompare",
    "dupVideoIndexBar", "dupVideoEngineBadge", "dupVideoIndexSummaryText",
    "dupRefreshVideoIndexBtn", "dupStartVideoIndexBtn", "dupCancelVideoIndexBtn",
    "dupVideoIndexProgressWrap", "dupVideoIndexProgressSvg",
    "dupVideoIndexProgressFill", "dupVideoIndexProgressText",
    "dupPerceptualControlsWrap", "dupMinSimilarityRange", "dupMinSimilarityValue",
    "dupIncludeSubclipsCheck", "videoCompareModal", "vidCmpModalTitle",
    "vidCmpConfidenceBadge", "vidCmpGroupPosBadge", "vidCmpReasonsRow",
    "vidCmpPrevGroupBtn", "vidCmpNextGroupBtn", "vidCmpCloseBtn",
    "vidCmpSelectA", "vidCmpSwapBtn", "vidCmpSelectB", "vidCmpPlayBothBtn",
    "vidCmpBack5Btn", "vidCmpFrameBackBtn", "vidCmpFrameFwdBtn", "vidCmpFwd5Btn",
    "vidCmpOffsetLockCheck", "vidCmpOffsetInput", "vidCmpAudioModeSelect",
    "vidCmpPaneA", "vidCmpTitleA", "vidCmpKeeperBadgeA", "vidCmpTimecodeA",
    "vidCmpVideoA", "vidCmpFallbackA", "vidCmpCopyPathBtnA", "vidCmpContactSheetA",
    "vidCmpPaneB", "vidCmpTitleB", "vidCmpKeeperBadgeB", "vidCmpTimecodeB",
    "vidCmpVideoB", "vidCmpFallbackB", "vidCmpCopyPathBtnB", "vidCmpContactSheetB",
    "vidCmpKeyframeSection", "vidCmpKeyframeStrip", "vidCmpSpecsTable",
    "vidCmpMergeMetaCheck", "vidCmpKeepABtn", "vidCmpKeepBBtn",
    "vidCmpNotDupBtn", "vidCmpRecycleBothBtn",
    "settingsVideoDedupPanel", "setVidDedupToolsBadge", "setVidDedupCacheBadge",
    "setClearVidFpCacheBtn", "setVidDupMinSimRange", "setVidDupMinSimValue",
    "setVidDupSampleCountInput", "setVidDupKeeperPrefSelect", "setVidDupSubclipCheck",
    "setSaveVidDupConfigBtn", "setDismissedPairsCountBadge",
    "setRefreshDismissedPairsBtn", "setDismissedPairsList",
    "mediaDetailsPanel", "mediaDetailsCountBadge", "mediaDetailsSummaryPreview",
    "mediaDetailsToggleBtn", "mediaDetailsBody", "mediaDetailsForm",
    "detailDisplayNameInput", "detailCreatorInput", "detailSourceInput",
    "detailRecordedDateInput", "detailLocationInput", "detailNotesTextarea",
    "detailAddCustomFieldBtn", "detailCustomFieldsList", "mediaDetailsDirtyHint",
    "detailResetBtn", "detailSaveBtn",
    "settingsFaceIndexerPanel", "setFaceEngineTierBadge", "setFaceIndexSummaryText",
    "setFaceRefreshBtn", "setFaceStartIndexBtn", "setFaceCancelIndexBtn",
    "setFaceIndexProgressWrap", "setFaceIndexProgressSvg",
    "setFaceIndexProgressFill", "setFaceIndexProgressText",
    "peopleViewTab", "peopleTabBadge", "stageFacesToggleBtn", "stageFacesCountSpan", "stageDrawFaceBtn", "stageFaceInspectorBar", "stageFaceCropImg", "stageFaceStatusBadge", "stageFaceQuickConfirmBtn", "stageFaceQuickRejectBtn", "stageFaceAssignForm", "stageFacePersonInput", "stageFaceAssignBtn", "stageFaceIgnoreBtn", "stageScanFacesNowBtn", "stageFaceCloseBtn", "peopleNamesDatalist", "libraryPersonFilterBanner", "libraryPersonFilterText", "libraryOpenPeopleTabBtn", "libraryClearPersonFilterBtn", "peopleView", "peopleNamedCountPill", "peoplePendingMatchesPill", "peopleUnnamedClustersPill", "peopleEngineTierBadge", "peopleIndexSummaryText", "peopleRunFaceIndexBtn", "peopleStopFaceIndexBtn", "peopleFaceIndexProgressWrap", "peopleFaceIndexProgressSvg", "peopleFaceIndexProgressFill", "peopleFaceIndexProgressText", "peopleSubSuggestionsBtn", "peopleSubRosterBtn", "peopleSubClustersBtn", "peopleFilterPersonSelect", "peopleMinSimRange", "peopleMinSimValue", "peopleSearchInput", "peopleRefreshBtn", "peopleSuggestionsSection", "peopleBatchBar", "peopleSelectAllCheck", "peopleSelectedCountLabel", "peopleBatchConfirmBtn", "peopleBatchRejectBtn", "peopleBatchIgnoreBtn", "peopleSuggestionsGrid", "peopleRosterSection", "personCreateForm", "personEditorHeading", "personNameInput", "personNotesInput", "personAutoTagCheck", "personCreateSubmitBtn", "personEditCancelBtn", "personMergeSourceSelect", "personMergeTargetSelect", "personMergeBtn", "peopleRosterGrid", "peopleClustersSection", "peopleClustersGrid",
    "settingsFaceRecognitionPanel", "setClearFaceCacheBtn", "setFaceMatchMinSimRange", "setFaceMatchMinSimValue", "setFaceClusterMinSimRange", "setFaceClusterMinSimValue", "setFaceVideoSampleModeSelect", "setFaceAutoTagCheck", "setSaveFaceConfigBtn", "setOnnxRoleSelect", "setOnnxFileInput", "setSelectedOnnxLabel", "setUploadOnnxBtn", "setOnnxModelsStatus", "setRejectedFacesCountBadge", "setRefreshRejectedFacesBtn", "setRejectedFacesList",
    "dupBulkActionBar", "dupBulkSummaryText", "dupBulkActionSelect",
    "dupSyncCheckboxesBtn", "dupApplyAllFilteredBtn", "dupBulkAllCount",
    "studioAppShell", "studioCommandBar", "studioRailToggleBtn", "nowPlayingStageBtn", "nowPlayingStageLabel", "scanPopoverAnchor", "scanPopoverBtn", "scanPopoverBtnLabel", "scanFolderPopover", "scanOpenFullDbModalBtn", "scanPopoverCloseBtn", "scanProgressSvg", "scanProgressFill", "indexerPopoverAnchor", "indexerPopoverBtn", "indexerActiveBadge", "indexerHubPopover", "indexerPopoverCloseBtn", "hubVidFpSummaryText", "hubVidFpEngineBadge", "hubVidFpRunBtn", "hubVidFpStopBtn", "hubVidFpProgressWrap", "hubVidFpProgressSvg", "hubVidFpProgressFill", "hubVidFpProgressText", "hubFaceSummaryText", "hubFaceEngineBadge", "hubFaceRunBtn", "hubFaceStopBtn", "hubFaceProgressWrap", "hubFaceProgressSvg", "hubFaceProgressFill", "hubFaceProgressText", "hubThumbSummaryText", "hubOpenBatchThumbsBtn", "studioBodyGrid", "studioLeftRail", "studioMainViewport", "assignTabBadge", "libraryTabBadge", "tagsTabBadge",
    "reviewStudioHeader", "queueExtraFiltersToggleBtn", "queueExtraFiltersBadge", "assignPresetsDrawerToggleBtn", "stageFilmstripToggleBtn", "stageTheaterToggleBtn", "queueExtraFiltersRow", "queueClearExtraFiltersBtn", "reviewStudioGrid", "stageTopMetaBar", "stageMediaTypeBadge", "stageHeroTitle", "stageTechSpecsChip", "stagePhotoZoomBtn", "stageCopyPathBtn", "stagePlayPauseBtn", "stageTimecodeCurrent", "stageCustomScrubberWrap", "stageScrubSvg", "stageScrubTrack", "stageScrubFill", "stageScrubPlayhead", "stageTimecodeTotal", "playerTheaterBtn", "stageControlDock", "stageFilmstripDrawer", "queueUpNextBar", "queueUpNextStrip", "reviewInspectorDock", "inspTabTagsBtn", "inspTagsCountBadge", "inspTabDetailsBtn", "inspDetailsCountBadge", "inspTabCommentsBtn", "inspCommentsCountBadge", "inspPaneTags", "inspPaneDetails", "inspPaneComments",
    "libraryFacetSidebar", "libraryResetFacetsBtn", "libraryPersonFacetSelect", "libraryFacetToggleBtn", "libraryModeGridBtn", "libraryModeCollectionsBtn", "libraryModeColCount", "libraryPresetsToggleBtn", "collectionsModeGridBtn", "collectionsModeCollectionsBtn", "miniPlayerDirectTagsSection", "miniPlayerDirectTagsHeading", "miniPlayerDirectTagsCount", "miniPlayerAppliedTagsList", "miniPlayerTagOmniForm", "miniPlayerTagOmniInput", "miniPlayerTagOmniSubmitBtn", "miniPlayerQuickAddChips",
    "catalogsOpenDbModalBtn", "catalogsDbImportCard", "catalogsRescanDbsBtn", "catalogsDbStatusText", "catalogsDiscoveredDbsList", "catalogsLaunchDbModalBtn", "settingsSubtabBar", "setSubtabPlaybackBtn", "setSubtabThumbsBtn", "setSubtabVidDedupBtn", "setSubtabFacesBtn", "setSubtabPortabilityBtn", "settingsPanePlayback", "settingsPaneThumbnails", "settingsPaneVideoDedup", "settingsPaneFaces", "settingsPanePortability", "setPortabilityOpenDbBtn",
    "setSubtabEnvBtn", "settingsPaneEnvironment", "settingsEnvironmentPanel", "envConfigFileBadge", "envRefreshBtn", "envResetPathsBtn", "envPathsForm", "envDataDirInput", "envDbPathInput", "envThumbsDirInput", "envFaceCropsDirInput", "envModelsDirInput", "envBackupsDirInput", "envExportsDirInput", "envImportDirInput", "envRecycleDirInput", "envCopyExistingCheck", "envSavePathsBtn", "envResolvedPathsList",
    "startupDiagnosticsCard", "startupTraceLogPath", "startupTraceSummaryPill", "startupRefreshTraceBtn", "startupCopyTraceBtn", "startupTraceDetailsPre", "weaverSidebarFilterHead", "weaverActiveSelectionPill", "weaverClearFilterSelectionBtn", "weaverExpandAllParentsBtn", "weaverCollapseAllParentsBtn",
    "quickNewAbbrevInput", "cfgTagAbbrevInput", "cfgClearAbbrevBtn", "toggleCollapseRelTagsBtn",
    "weaverStageRelatedHintsBar", "weaverStageRelatedHintsChips", "weaverRelatedPivotChips", "weaverShowRelatedCheck", "cfgRelatedTagsField", "cfgRelatedTagSelect", "cfgAddRelatedTagBtn", "cfgRelatedTagsChips", "tagWebShowRelatedBtn", "tagWebInspRelatedSection", "tagWebInspRelatedChips", "tagWebInspRelatedSelect", "tagWebInspAddRelatedBtn",
    "moltTopbarBtn", "moltTopbarBtnLabel", "moltUpgradeModal", "moltModalTitle", "moltModalCloseBtn", "moltCurrentStatusBanner", "moltStatusBox", "moltLaunchForm", "moltTargetSpecInput", "moltLaunchNowBtn", "moltDestDirInput", "moltZipFileInput", "moltRescanCandidatesBtn", "moltSearchDirInput", "moltScanCustomDirBtn", "moltCandidatesList", "moltCarryoverChecklist", "moltModalCancelBtn",
    "settingsOpenMoltManualLoadBtn", "settingsMoltManualLoadCard", "moltOldFileInput", "moltOldRescanBtn", "moltOldVersionSelect", "moltOldPreviewBtn", "moltOldSourceInput", "moltOldThumbsDirInput", "moltOldStatusBox", "moltOldPreviewCard", "moltOldPreviewTitle", "moltOldPreviewSourceMeta", "moltOldCancelPreviewBtn", "moltOldConfirmLoadBtn", "moltOldPreviewCountsGrid", "moltOldPreviewThumbsWrap", "moltOldPreviewThumbsGrid", "moltOldPreviewTagsList", "moltOldPreviewRelsList", "moltOpenManualLoadBtn",
    "themePopoverAnchor", "themePopoverBtn", "themePopoverBtnLabel", "themePickerPopover", "themePopoverCloseBtn", "themePopoverList", "settingsThemesCard", "settingsActiveThemeBadge", "settingsThemeSwatchesGrid", "openArcadeSpikeLink",
    "weaverViewTab", "weaverTabBadge", "openAnansiWeaverBtn", "weaverView", "weaverHeaderBar", "weaverModeBadge", "weaverJumpStageBtn", "weaverStatsTagsPill", "weaverStatsMediaPill", "weaverStatsStrandsPill", "weaverBreadcrumbBar", "weaverToggleSidebarBtn", "weaverResetCanopyBtn", "weaverBreadcrumbsTrail", "weaverCrossNavRow", "weaverChildDrillChips", "weaverBridgePivotChips", "weaverToolbar", "weaverSearchInput", "weaverMediaTypeSelect", "weaverMinSharedRange", "weaverMinSharedValue", "weaverMaxMediaRange", "weaverMaxMediaValue", "weaverIncludeDescendantsCheck", "weaverShowCanopyMediaCheck", "weaverZoomInBtn", "weaverZoomOutBtn", "weaverFitBtn", "weaverRefreshBtn", "weaverStageGrid", "weaverCanopySidebar", "weaverParentCountBadge", "weaverParentTagsList", "weaverOrphanCountBadge", "weaverOrphanTagsList", "weaverCanvasCard", "weaverSvg", "weaverEmptyOverlay", "weaverEmptyTitle", "weaverEmptyDesc", "weaverInspectorCard", "weaverInspEyebrow", "weaverInspTitle", "weaverInspCloseBtn", "weaverInspMeta", "weaverInspTagsWrap", "weaverInspActions",
    "relManagerCard", "relSystemTagBadge", "relGroupForm", "relGroupNameInput", "relGroupSaveBtn", "relGroupCancelEditBtn", "relGroupsCountBadge", "relGroupsChipsList", "relComposeBox", "relCanonicalPreviewCode", "relClearSelectionBtn", "relCreateRelationshipBtn", "relManagerMessage", "relDefsCountBadge", "relDefinitionsList",
    "weaverRelPanel", "weaverRelAppliedBadge", "weaverRelToggleBtn", "weaverRelManageBtn", "weaverRelAppliedList", "weaverRelBody", "weaverRelQuickGroupForm", "weaverRelQuickGroupInput", "weaverRelQuickGroupBtn", "weaverRelGroupChips", "weaverRelPreviewCode", "weaverRelClearBtn", "weaverRelApplyBtn", "weaverRelSavedWrap", "weaverRelSavedChips", "miniPlayerRelSection", "miniPlayerRelToggleBtn", "miniPlayerRelBody", "miniPlayerRelGroupChips", "miniPlayerRelPreviewCode", "miniPlayerRelClearBtn", "miniPlayerRelApplyBtn", "miniPlayerRelSavedChips", "activityViewTab", "activityView",
    "activityUserFilter", "activityCategoryFilter", "activitySearchInput",
    "refreshActivityBtn", "actDistinctReviewed", "actTotalReviews",
    "actTagsAdded", "actTagsRemoved", "actHeartsLeft", "actMediaHearted",
    "actEmojisLeft", "actMediaEmojied", "actTotalEvents", "actFavsAdded",
    "activityReactedMediaList", "activityTopTagsList", "activityTimelineList",
    "globalCatalogSelect", "catalogsViewTab", "catalogsTabBadge", "catalogsView",
    "scanAllCatalogsBtn", "refreshCatalogsBtn", "catalogFormEyebrow",
    "catalogFormHeading", "catalogFormResetBtn", "catalogForm",
    "catalogNameInput", "catalogDescInput", "catalogPathInput",
    "catalogFormMessage", "catalogSaveBtn", "catalogsListGrid",
    "queueModePills", "queueSortBy", "queueSortDirBtn", "queueReshuffleBtn",
    "settingsViewTab", "settingsView", "thumbBarSettingsBtn", "renameMetaSettingsBtn",
    "mediaCommentsPanel", "mediaCommentsCountBadge", "commentPinTimeWrap",
    "commentPinTimeCheck", "commentPinTimeLabel", "mediaCommentForm",
    "commentUsernameInput", "commentUserDatalist", "commentTextInput",
    "commentSubmitBtn", "mediaCommentsList", "settingsOpenDbImportBtn",
    "settingsOpenCatalogsBtn", "setDefaultMuteCheck", "setAutoAdvanceCheck",
    "setRenameOnNextCheck", "setPlaybackRateSelect", "setDefaultQueueFilterSelect",
    "setQueueSortBySelect", "setQueueSortDirSelect", "setRenameMoveEnabledCheck",
    "setMoveDirForm", "setRenameMoveDirInput", "setSaveMoveDirBtn",
    "setMetadataWriteModeSelect", "setMetadataPreserveMtimeCheck", "setLocalToolsBadge",
    "setTagSortBySelect", "setTagSortDirSelect", "setLibraryPageSizeSelect",
    "setThumbWidthInput", "setThumbQualityRange", "setThumbQualityValue",
    "setThumbSamplingModeSelect", "setThumbIntervalSecInput", "setThumbFixedCountInput",
    "setThumbSamplingSummary", "setThumbAutoGenCheck", "setSaveThumbConfigBtn", "batchThumbCountLabel",
    "batchThumbRefreshBtn", "batchThumbStartBtn", "batchThumbStopBtn",
    "batchThumbScopeSelect", "batchThumbCatalogSelect", "batchThumbTagSelect",
    "batchThumbIncludeChildrenCheck", "batchThumbTypeSelect", "batchThumbExtSelect",
    "batchThumbFavOnlyCheck", "batchThumbSkipManualCheck", "batchThumbSearchInput",
    "batchThumbProgressWrap", "batchThumbProgressBar", "batchThumbProgressText",
    "tagManagerModePills", "tagModeListBtn", "tagModeTreeBtn", "tagModeWebBtn",
    "tagTreePanel", "tagTreeExpandAllBtn", "tagTreeCollapseAllBtn", "tagRootDropzone",
    "tagHierarchyTreeList", "tagWebPanel", "tagWebZoomInBtn", "tagWebZoomOutBtn",
    "tagWebFitBtn", "tagWebPromoteRootBtn", "tagWebStatusLabel", "tagWebSvg",
    "tagWebInspector", "tagWebInspEyebrow", "tagWebInspTitle", "tagWebInspMeta",
    "tagWebInspCloseBtn", "tagWebInspBrowseBtn", "tagWebInspCollectionBtn",
    "tagWebInspEditBtn", "tagWebInspDetachBtn",
    "assignPresetsBar", "assignPresetsChips", "assignSavePresetToggleBtn",
    "assignSavePresetForm", "assignPresetNameInput", "assignPresetPinCheck",
    "assignPresetCancelBtn", "libraryPresetsBar", "libraryPresetsChips",
    "librarySavePresetToggleBtn", "librarySavePresetForm", "libraryPresetNameInput",
    "libraryPresetPinCheck", "libraryPresetCancelBtn", "settingsPortabilityPanel",
    "exportJsonSnapshotBtn", "exportCsvCatalogBtn", "refreshExportsListBtn",
    "localExportsList", "importSnapshotFileInput", "previewSnapshotImportBtn",
    "applySnapshotImportBtn", "importSnapshotTextarea", "snapshotImportPreviewBox",
  ].forEach((id) => { el[id] = document.getElementById(id); });

  // -----------------------------------------------------------------------
  // Small general-purpose helpers
  // -----------------------------------------------------------------------

  async function api(url, options = {}) {
    // All API URLs are relative to this locally served page. JSON is used for
    // requests so no arbitrary path or executable content is passed around.
    const fetchOptions = { ...options, headers: { ...(options.headers || {}) } };
    if (fetchOptions.body && typeof fetchOptions.body !== "string") {
      fetchOptions.headers["Content-Type"] = "application/json";
      fetchOptions.body = JSON.stringify(fetchOptions.body);
    }
    const response = await fetch(url, fetchOptions);
    const text = await response.text();
    let result;
    try { result = text ? JSON.parse(text) : {}; }
    catch { result = { error: text || `HTTP ${response.status}` }; }
    if (!response.ok) {
      const err = new Error(result.error || `Request failed (${response.status})`);
      err.status = response.status;
      err.payload = result;
      throw err;
    }
    return result;
  }

  function showToast(message, isError = false) {
    el.toast.textContent = message;
    el.toast.classList.toggle("is-error", Boolean(isError));
    el.toast.classList.add("visible");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => el.toast.classList.remove("visible"), 2600);
  }

  function setFooter(message) {
    el.footerStatus.textContent = message;
  }

  function humanBytes(bytes) {
    if (!Number.isFinite(Number(bytes))) return "—";
    const value = Number(bytes);
    if (value < 1024) return `${value} B`;
    const units = ["KB", "MB", "GB", "TB"];
    let amount = value / 1024;
    let unit = units[0];
    for (let i = 1; amount >= 1024 && i < units.length; i += 1) {
      amount /= 1024;
      unit = units[i];
    }
    return `${amount.toFixed(amount >= 100 ? 0 : 1)} ${unit}`;
  }

  function humanDate(epochMilliseconds) {
    const date = new Date(epochMilliseconds);
    if (Number.isNaN(date.getTime())) return "Unknown date";
    return date.toLocaleString(undefined, {
      year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
    });
  }

  function formatTimecode(seconds) {
    if (!Number.isFinite(Number(seconds)) || Number(seconds) < 0) return "0:00";
    const total = Math.floor(Number(seconds));
    const mins = Math.floor(total / 60);
    const secs = total % 60;
    return `${mins}:${String(secs).padStart(2, "0")}`;
  }

  function setButtonDisabled(button, disabled) {
    button.disabled = Boolean(disabled);
  }

  // -----------------------------------------------------------------------
  // Load catalog information and refresh the dashboard
  // -----------------------------------------------------------------------

  async function loadConfig() {
    const loaded = await api("/api/config");
    state.config = {
      ...state.config,
      ...loaded,
      tag_sort_by: loaded.tag_sort_by || "name",
      tag_sort_dir: loaded.tag_sort_dir || "asc",
      collapse_relationship_tags: Boolean(loaded.collapse_relationship_tags),
    };
    el.rootPath.value = state.config.library_root || "";
    if (el.footerVersion) {
      const rawVer = String(state.config.app_version || "13.3.0").replace(/^v/i, "");
      el.footerVersion.textContent = `v${rawVer}`;
    }
    el.autoAdvanceToggle.checked = Boolean(state.config.auto_advance);
    el.renameOnNextCheck.checked = Boolean(state.config.rename_on_next);
    syncRenameMoveControls();
    syncMetadataWriteControls();
    if (typeof syncActiveUserBadge === "function") syncActiveUserBadge(loaded.active_username);
    if (loaded.nav_state && Array.isArray(loaded.nav_state.stack)) {
      state.navStack = loaded.nav_state.stack.slice(-25);
    }
    renderNavBackButton();
    syncTagSortControls();
    if (typeof syncQueueSortControls === "function") syncQueueSortControls();
    if (typeof syncGlobalCatalogSelect === "function") syncGlobalCatalogSelect();
    if (loaded.default_queue_filter && el.queueFilter) el.queueFilter.value = loaded.default_queue_filter;
    if (loaded.library_page_size) state.library.limit = Number(loaded.library_page_size) || 80;
    if (loaded.dup_mode && el.dupModeSelect && ["exact", "perceptual_video", "original_filename"].includes(loaded.dup_mode)) {
      el.dupModeSelect.value = loaded.dup_mode;
    }
    if (loaded.dup_video_min_similarity !== undefined) {
      state.duplicates.minSimilarity = Number(loaded.dup_video_min_similarity) || 85;
    }
    if (loaded.dup_video_subclip_enabled !== undefined) {
      state.duplicates.includeSubclips = loaded.dup_video_subclip_enabled !== false;
    }
    if (loaded.dup_video_keeper_pref) {
      state.duplicates.keeperPref = loaded.dup_video_keeper_pref;
    }
    if (loaded.face_match_min_similarity !== undefined) {
      state.people.minSimilarity = Math.round(Number(loaded.face_match_min_similarity) || 72);
      if (el.peopleMinSimRange) el.peopleMinSimRange.value = String(state.people.minSimilarity);
      if (el.peopleMinSimValue) el.peopleMinSimValue.textContent = `${state.people.minSimilarity}%`;
    }
    if (typeof syncDuplicatesToolbarMode === "function") syncDuplicatesToolbarMode();
    if (typeof applyStudioRailCollapsedClass === "function") applyStudioRailCollapsedClass(Boolean(state.config.studio_rail_collapsed));
    if (typeof applyVisualThemeToDom === "function") applyVisualThemeToDom(state.config.visual_theme);
    if (typeof syncSettingsViewControls === "function") syncSettingsViewControls();
  }

  function activeCatalogQueryParam() {
    const cid = String(state.config.active_catalog_id || "all").trim();
    return cid && cid !== "all" ? cid : "";
  }

  // Universal Tag Sorting (F-11: US-11.1 & US-11.2):
  // Supports ascending/descending sort by Name, Priority (0 highest .. 999999 lowest,
  // keeping unprioritized tags grouped cleanly at the bottom), Date Added, and File Count.
  function sortTagsArray(tagsList) {
    const sortBy = state.config.tag_sort_by || "name";
    const dir = state.config.tag_sort_dir === "desc" ? -1 : 1;
    const copy = [...tagsList];
    copy.sort((a, b) => {
      if (sortBy === "priority") {
        const aHas = a.priority !== null && a.priority !== undefined;
        const bHas = b.priority !== null && b.priority !== undefined;
        if (aHas !== bHas) return aHas ? -1 : 1;
        if (aHas && bHas && Number(a.priority) !== Number(b.priority)) {
          return (Number(a.priority) - Number(b.priority)) * dir;
        }
      } else if (sortBy === "usage_count") {
        const diff = (Number(a.usage_count) || 0) - (Number(b.usage_count) || 0);
        if (diff !== 0) return diff * dir;
      } else if (sortBy === "last_used") {
        const aTime = String(a.last_used_at || "");
        const bTime = String(b.last_used_at || "");
        const aUsed = Boolean(aTime);
        const bUsed = Boolean(bTime);
        if (aUsed !== bUsed) return aUsed ? -1 : 1;
        if (aUsed && bUsed && aTime !== bTime) return aTime.localeCompare(bTime) * dir;
      } else if (sortBy === "created_at") {
        const aTime = String(a.created_at || "");
        const bTime = String(b.created_at || "");
        if (aTime !== bTime) return aTime.localeCompare(bTime) * dir;
      } else {
        const nameCmp = String(a.name).localeCompare(String(b.name), undefined, { sensitivity: "base" });
        if (nameCmp !== 0) return nameCmp * dir;
      }
      return String(a.name).localeCompare(String(b.name), undefined, { sensitivity: "base" });
    });
    return copy;
  }

  function syncTagSortControls() {
    const sortBy = state.config.tag_sort_by || "name";
    const isDesc = state.config.tag_sort_dir === "desc";
    [el.assignTagSortBy, el.libraryTagSortBy, el.collectionsTagSortBy, el.configTagSortBy, el.setTagSortBySelect].forEach((sel) => {
      if (sel) sel.value = sortBy;
    });
    if (el.setTagSortDirSelect) {
      el.setTagSortDirSelect.value = isDesc ? "desc" : "asc";
    }
    const dirLabel = isDesc ? "↓ Desc" : "↑ Asc";
    let dirHint = isDesc ? "Descending order" : "Ascending order";
    if (sortBy === "priority") {
      dirHint = isDesc
        ? "Priority descending: lowest priority (999999) → highest (0)"
        : "Priority ascending: highest priority (0) → lowest (999999)";
    } else if (sortBy === "last_used") {
      dirHint = isDesc
        ? "Recently used descending: most recently applied → oldest (never-used at bottom)"
        : "Recently used ascending: least recently applied → newest (never-used at bottom)";
    }
    [el.assignTagSortDirBtn, el.libraryTagSortDirBtn, el.collectionsTagSortDirBtn, el.configTagSortDirBtn].forEach((btn) => {
      if (btn) {
        btn.textContent = dirLabel;
        btn.title = `${dirHint}. Click to reverse.`;
      }
    });
  }

  async function updateTagSort(nextSortBy = null, toggleDirection = false) {
    const prevSortBy = state.config.tag_sort_by || "name";
    if (nextSortBy) {
      state.config.tag_sort_by = nextSortBy;
      if (nextSortBy === "last_used" && prevSortBy !== "last_used" && !toggleDirection) {
        state.config.tag_sort_dir = "desc";
      }
    }
    if (toggleDirection) {
      state.config.tag_sort_dir = state.config.tag_sort_dir === "desc" ? "asc" : "desc";
    }
    syncTagSortControls();
    rebuildAllTagViews();
    try {
      await saveSettings({
        tag_sort_by: state.config.tag_sort_by,
        tag_sort_dir: state.config.tag_sort_dir,
      });
    } catch (error) {
      showToast(error.message, true);
    }
  }

  async function refreshStats() {
    const cid = activeCatalogQueryParam();
    const stats = await api(`/api/stats${cid ? `?catalog_id=${encodeURIComponent(cid)}` : ""}`);
    state.stats = { ...state.stats, ...stats };
    el.statTotal.textContent = stats.total.toLocaleString();
    el.statVideos.textContent = stats.videos.toLocaleString();
    el.statImages.textContent = stats.images.toLocaleString();
    el.statUntagged.textContent = stats.untagged.toLocaleString();
    el.statTags.textContent = stats.tags.toLocaleString();
    const pendingCount = Number(stats.pending_renames || 0);
    if (el.statPendingRenames) el.statPendingRenames.textContent = pendingCount.toLocaleString();
    if (el.pendingRenameTabBadge) {
      el.pendingRenameTabBadge.hidden = pendingCount <= 0;
      el.pendingRenameTabBadge.textContent = pendingCount.toLocaleString();
    }
    const colCount = Number(stats.collections || 0);
    if (el.collectionsTabBadge) {
      el.collectionsTabBadge.hidden = colCount <= 0;
      el.collectionsTabBadge.textContent = colCount.toLocaleString();
    }
    if (el.libraryModeColCount) {
      el.libraryModeColCount.textContent = colCount.toLocaleString();
    }
    const recCount = Number(stats.recycled || 0);
    if (el.recycleTabBadge) {
      el.recycleTabBadge.hidden = recCount <= 0;
      el.recycleTabBadge.textContent = recCount.toLocaleString();
    }
    const catCount = Number(stats.catalogs || 0);
    if (el.catalogsTabBadge) {
      el.catalogsTabBadge.hidden = catCount <= 0;
      el.catalogsTabBadge.textContent = catCount.toLocaleString();
    }
    const potDups = Number(stats.potential_duplicates || 0);
    if (el.duplicatesTabBadge) {
      el.duplicatesTabBadge.hidden = potDups <= 0;
      el.duplicatesTabBadge.textContent = potDups.toLocaleString();
    }
    const pplCount = Number(stats.people || 0);
    if (el.peopleTabBadge) {
      el.peopleTabBadge.hidden = pplCount <= 0;
      el.peopleTabBadge.textContent = pplCount.toLocaleString();
    }
    const untaggedCount = Number(stats.untagged || 0);
    if (el.assignTabBadge) {
      el.assignTabBadge.hidden = untaggedCount <= 0;
      el.assignTabBadge.textContent = untaggedCount.toLocaleString();
    }
    const totalCount = Number(stats.total || 0);
    if (el.libraryTabBadge) {
      el.libraryTabBadge.hidden = totalCount <= 0;
      el.libraryTabBadge.textContent = totalCount.toLocaleString();
    }
    const tagsTotal = Number(stats.tags || 0);
    if (el.tagsTabBadge) {
      el.tagsTabBadge.hidden = tagsTotal <= 0;
      el.tagsTabBadge.textContent = tagsTotal.toLocaleString();
    }
    if (el.weaverTabBadge) {
      el.weaverTabBadge.hidden = tagsTotal <= 0;
      el.weaverTabBadge.textContent = tagsTotal.toLocaleString();
    }
    if (el.hubThumbSummaryText) {
      const thCnt = Number(stats.thumbnails || 0);
      el.hubThumbSummaryText.textContent = `${thCnt.toLocaleString()} / ${totalCount.toLocaleString()} active files have cached thumbnails`;
    }
    renderLibraryTagList();
    return stats;
  }

  function populateParentSelect(selectEl, excludeTagId = null, selectedParentId = null) {
    if (!selectEl) return;
    const currentTag = excludeTagId !== null
      ? state.tags.find((t) => t.id === excludeTagId)
      : null;
    const forbiddenIds = new Set(
      currentTag ? [currentTag.id, ...(currentTag.descendant_ids || [])] : [],
    );

    selectEl.replaceChildren();
    const noneOpt = document.createElement("option");
    noneOpt.value = "";
    noneOpt.textContent = "None (top-level tag)";
    selectEl.append(noneOpt);

    // Bug Fix B-002: Do NOT display [#priority] prefixes inside Parent Tag dropdowns;
    // display clean tag / hierarchy names only.
    sortTagsArray(state.tags).forEach((tag) => {
      if (tag.is_system && Number(selectedParentId) !== Number(tag.id)) {
        return;
      }
      const opt = document.createElement("option");
      opt.value = String(tag.id);
      const blocked = forbiddenIds.has(tag.id);
      const prefix = tag.is_system ? "🔒 " : "";
      opt.textContent = `${prefix}${tag.full_path || tag.name}${blocked ? " (cycle blocked)" : ""}`;
      opt.disabled = blocked;
      selectEl.append(opt);
    });

    const desired = selectedParentId !== null && selectedParentId !== undefined
      ? String(selectedParentId)
      : "";
    if (desired && !forbiddenIds.has(Number(desired)) && [...selectEl.options].some((o) => o.value === desired)) {
      selectEl.value = desired;
    } else {
      selectEl.value = "";
    }
  }

  function rebuildAllTagViews() {
    el.tagCount.textContent = String(state.tags.filter((t) => !t.is_system).length);
    if (el.cfgTotalTagsCount) el.cfgTotalTagsCount.textContent = String(state.tags.filter((t) => !t.is_system).length);

    // Keep queue tagFilter sorted according to the user's universal sort preference.
    const previousFilter = el.tagFilter.value;
    el.tagFilter.replaceChildren();
    const allOption = document.createElement("option");
    allOption.value = "";
    allOption.textContent = "All tags";
    el.tagFilter.append(allOption);
    sortTagsArray(state.tags).forEach((tag) => {
      const option = document.createElement("option");
      option.value = String(tag.id);
      option.textContent = tag.full_path || tag.name;
      el.tagFilter.append(option);
    });
    if ([...el.tagFilter.options].some((option) => option.value === previousFilter)) {
      el.tagFilter.value = previousFilter;
    }

    if (el.renameTagFilter) {
      const prevRenameTag = el.renameTagFilter.value;
      el.renameTagFilter.replaceChildren();
      const allRenOpt = document.createElement("option");
      allRenOpt.value = "";
      allRenOpt.textContent = "All tags";
      el.renameTagFilter.append(allRenOpt);
      sortTagsArray(state.tags).forEach((tag) => {
        const opt = document.createElement("option");
        opt.value = String(tag.id);
        opt.textContent = tag.full_path || tag.name;
        el.renameTagFilter.append(opt);
      });
      if ([...el.renameTagFilter.options].some((o) => o.value === prevRenameTag)) {
        el.renameTagFilter.value = prevRenameTag;
      }
    }

    if (el.bulkTagSelect) {
      const prevBulkTag = el.bulkTagSelect.value;
      el.bulkTagSelect.replaceChildren();
      const chooseOpt = document.createElement("option");
      chooseOpt.value = "";
      chooseOpt.textContent = "Choose tag…";
      el.bulkTagSelect.append(chooseOpt);
      sortTagsArray(state.tags).forEach((tag) => {
        const opt = document.createElement("option");
        opt.value = String(tag.id);
        opt.textContent = tag.full_path || tag.name;
        el.bulkTagSelect.append(opt);
      });
      if ([...el.bulkTagSelect.options].some((o) => o.value === prevBulkTag)) {
        el.bulkTagSelect.value = prevBulkTag;
      }
      syncBulkActionBar();
    }

    const prevQuickParent = el.quickNewParentSelect ? el.quickNewParentSelect.value : "";
    populateParentSelect(el.quickNewParentSelect, null, prevQuickParent || null);

    const editingTag = state.editingTagId !== null
      ? state.tags.find((t) => t.id === state.editingTagId)
      : null;
    const prevCfgParent = el.cfgTagParentSelect ? el.cfgTagParentSelect.value : "";
    populateParentSelect(
      el.cfgTagParentSelect,
      state.editingTagId,
      editingTag ? editingTag.parent_id : (prevCfgParent || null),
    );

    renderTagList();
    renderLibraryTagList();
    renderTagConfigList();
    if (state.pageView === "collections") renderCollectionsView();
  }

  async function loadTags() {
    const response = await api("/api/tags");
    state.tags = response.tags || [];
    // Prune staged priority entries for deleted tags.
    const validIds = new Set(state.tags.map((t) => t.id));
    for (const tid of [...state.stagedPriorities.keys()]) {
      if (!validIds.has(tid)) state.stagedPriorities.delete(tid);
    }
    if (state.editingTagId !== null && !validIds.has(state.editingTagId)) {
      resetTagEditor();
    }
    updateBatchPriorityBar();
    rebuildAllTagViews();
  }

  async function loadExtensions(mediaType = "") {
    const previous = el.extensionFilter.value;
    const ep = new URLSearchParams();
    if (mediaType) ep.set("media_type", mediaType);
    const cid = activeCatalogQueryParam();
    if (cid) ep.set("catalog_id", cid);
    const qs = ep.toString();
    const response = await api(`/api/extensions${qs ? `?${qs}` : ""}`);
    el.extensionFilter.replaceChildren();
    const all = document.createElement("option");
    all.value = "";
    all.textContent = "All extensions";
    el.extensionFilter.append(all);
    response.extensions.forEach((entry) => {
      const option = document.createElement("option");
      option.value = entry.extension;
      option.textContent = `${entry.extension} (${entry.media_count.toLocaleString()})`;
      el.extensionFilter.append(option);
    });
    if ([...el.extensionFilter.options].some((option) => option.value === previous)) {
      el.extensionFilter.value = previous;
    } else {
      el.extensionFilter.value = "";
    }
  }

  async function refreshHistoryButtons() {
    const history = await api("/api/history");
    setButtonDisabled(el.undoBtn, !history.can_undo);
    setButtonDisabled(el.redoBtn, !history.can_redo);
  }

  // -----------------------------------------------------------------------
