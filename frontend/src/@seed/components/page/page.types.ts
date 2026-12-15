import type { InventoryType } from 'app/modules/inventory'

/**
 * A breadcrumb is either a plain label or a label that links to a parent page.
 * Labels are translated unless `translate` is false (use false for user data such as a dataset name).
 */
export type Breadcrumb = string | BreadcrumbItem

export type BreadcrumbItem = {
  label: string;
  link?: string | null;
  translate?: boolean;
}

export type Config = {
  action?: () => void;
  actionClasses?: string;
  actionExpanded?: boolean; // for an action that opens a panel (e.g. help): whether that panel is open
  actionIcon?: string;
  actionLabel?: string; // accessible name for an icon-only action button (translated)
  actionText?: string; // button text, passed as an English translation key (translated)
  action2?: () => void;
  action2Classes?: string;
  action2Icon?: string;
  action2Label?: string; // accessible name for an icon-only action2 button (translated)
  action2Text?: string; // button text, passed as an English translation key (translated)
  breadcrumbs?: Breadcrumb[];
  compactHeader?: boolean;
  dense?: boolean; // compact header (the default); set false for the roomier legacy header
  subTitle?: string; // not translated (usually user data such as a record name)
  switchLink?: boolean; // shows a 'switch to <other type>' link beside the title instead of the tab strip
  sideNavToggle?: boolean;
  tabs?: InventoryType[];
  title: string; // passed as an English translation key (translated)
  titleIcon?: string;
}
