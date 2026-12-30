import React from 'react';

export {
    Building2 as OrganizationIcon,
    PenLine as PenIcon,
    Calendar as CalendarIcon,
    Briefcase as EntityIcon,
    DollarSign as FinancialIcon,
    FileText as DocumentTypeIcon,
    BarChart3 as ChartIcon,
    Users as UsersIcon,
    User as UserIcon,
    Link2 as LinkIcon,
    File as FileIcon,
    BookOpen as BookOpenIcon,
    Globe as GlobeIcon,
    GlobeLock as GlobeLockIcon,
    Paperclip as PaperclipIcon,
    Search as SearchIcon,
    Wrench as WrenchIcon,
    Eye as EyeIcon,
    Download as DownloadIcon,
    ExternalLink as ExternalLinkIcon,
    Loader2 as LoaderIcon,
    Check as CheckIcon,
    X as XIcon,
    AlertCircle as AlertIcon,
    Pencil as PencilIcon,
    Boxes as UnitIcon,
    Store as CompanyIcon,
    Timer as TimerIcon,
    Trash2 as TrashIcon,
    Network as NetworkIcon,
    NotebookPen as NotebookPenIcon,
    FolderOpen as FolderOpenIcon,
    LibraryBig as LibraryToggleIcon,
    BookMarked as LibraryIconInSidebar,
    Star as LibraryFavoriteInSidebar,
    Timer as LibraryTimerInSidebar,
    ChevronUp,
    ChevronDown,
    ChevronLeft,
    ChevronRight,
    GripVertical,
    FolderPlus as FolderPlusIcon,
    Share2 as Share2Icon,
    Copy as CopyIcon,
    Forward as ForwardIcon,
    Info as InfoIcon,
    FileSearch as FileSearchIcon,
    Quote as QuoteIcon,
    Play as PlayIcon,
    Lock as LockIcon,
    KeyRound as KeyIcon,
    Landmark as LandmarkIcon,
    UserRound as CompanyPersonIcon,
    MapPin as LocationIcon,
    HeartPulse as HealthIcon,
    Waves as IslandIcon,
    Leaf as EnvironmentIcon,
    ClipboardList as ClipboardListIcon,
    List as ListIcon,
    SlidersHorizontal as SlidersIcon
} from 'lucide-react';

// export const OrganizationIcon = () => (
//   <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="metadata-icon">
//     <path d="M3 21h18M5 21V7l8-4 8 4v14M9 10a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v11H9V10z" />
//   </svg>
// );
// export const PenIcon = () => (
//   <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="metadata-icon">
//     <path d="M17 3a2.828 2.828 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5L17 3z"></path>
//   </svg>
// );

// export const CalendarIcon = () => (
//   <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="metadata-icon">
//     <rect x="3" y="4" width="18" height="18" rx="2" ry="2"></rect>
//     <line x1="16" y1="2" x2="16" y2="6"></line>
//     <line x1="8" y1="2" x2="8" y2="6"></line>
//     <line x1="3" y1="10" x2="21" y2="10"></line>
//   </svg>
// );


/** Rounded square with a sparkle — bulk AI action icon (lucide-style). */
export const SquareSparkles = ({
  size = 24,
  className = '',
  strokeWidth = 1.5,
  ...props
}) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth={strokeWidth}
    strokeLinecap="round"
    strokeLinejoin="round"
    className={className}
    aria-hidden="true"
    {...props}
  >
    <rect width="18" height="18" x="3" y="3" rx="2" />
    <path d="M11 7c.45 1.9 1.35 2.8 3.25 3.25-1.9.45-2.8 1.35-3.25 3.25-.45-1.9-1.35-2.8-3.25-3.25 1.9-.45 2.8-1.35 3.25-3.25Z" />
    <path d="M17.75 14.75v2" />
    <path d="M16.75 15.75h2" />
  </svg>
);
