import {
  LayoutDashboard, Users, ArrowUpCircle, MessageSquare, Send, SlidersHorizontal, Smartphone, Layers, Tags,
  Languages, Gauge, Smile, Bot, Zap, Wallet, Shield, Activity, Settings, Coins, UsersRound, CalendarClock, HeartPulse, BellRing,
  RefreshCw, TrendingUp, ListChecks,
} from 'lucide-react';
import { isSuperAdmin } from './api';

// The panel's pages, grouped as in the design's sidebar. `id` is the tab id App.jsx switches on. A group with an
// empty title is shown without a heading.
export const NAV_GROUPS = [
  { title: '', items: [{ id: 'overview', label: 'Overview', icon: LayoutDashboard }] },
  {
    title: 'People',
    items: [
      { id: 'users', label: 'Users', icon: Users },
      { id: 'upgrade-requests', label: 'Upgrade requests', icon: ArrowUpCircle },
      { id: 'family-books', label: 'Family books', icon: UsersRound },
      { id: 'feedback', label: 'Feedback', icon: MessageSquare },
    ],
  },
  {
    title: 'Growth',
    items: [
      { id: 'renewals', label: 'Renewals', icon: RefreshCw },
      { id: 'funnel', label: 'Sign-up funnel', icon: TrendingUp },
    ],
  },
  {
    title: 'Messaging',
    items: [
      { id: 'broadcast', label: 'Broadcast', icon: Send },
      { id: 'groups', label: 'Saved groups', icon: ListChecks },
    ],
  },
  {
    title: 'App',
    items: [
      { id: 'app-control', label: 'App control', icon: SlidersHorizontal },
      { id: 'app-versions', label: 'App versions', icon: Smartphone },
      { id: 'plans', label: 'Plans', icon: Layers },
      { id: 'currencies', label: 'Currencies', icon: Coins },
      { id: 'categories', label: 'Categories', icon: Tags },
      { id: 'texts', label: 'Texts', icon: Languages },
      { id: 'numbers', label: 'Numbers & times', icon: Gauge },
    ],
  },
  {
    title: 'AI',
    items: [
      { id: 'ko-toe-pwar', label: 'Ko Toe Pwar', icon: Smile },
      { id: 'ai', label: 'AI providers', icon: Bot },
      { id: 'ai-usage', label: 'AI usage & costs', icon: Zap },
    ],
  },
  {
    title: 'Owner',
    items: [
      { id: 'money', label: 'Money', icon: Wallet },
      { id: 'admins', label: 'Admins', icon: Shield },
      { id: 'logs', label: 'Activity log', icon: Activity },
      { id: 'jobs', label: 'Background jobs', icon: CalendarClock },
      { id: 'health', label: 'Server health', icon: HeartPulse },
      { id: 'alerts', label: 'Alerts & summary', icon: BellRing },
    ],
  },
];

// Settings sits in the sidebar footer, with the theme switch and Sign out. Its page is titled "Your account", so search finds it by that too.
export const NAV_FOOTER = [{ id: 'settings', label: 'Settings', alias: 'Your account', icon: Settings }];

/** What the sidebar's user block says under the name: "Super admin", "Admin" or "Moderator · view only". */
export const roleText = (role) => {
  if (role === 'super_admin') return 'Super admin';
  if (role === 'admin') return 'Admin';
  if (role === 'moderator') return 'Moderator · view only';
  return String(role || '').replace(/_/g, ' ');
};

const OWNER_TITLE = 'Owner';

/** The groups a role may see: the Owner group only for a super admin, and no group left empty. */
export const navFor = (role) =>
  NAV_GROUPS
    .filter((g) => g.title !== OWNER_TITLE || isSuperAdmin(role))
    .filter((g) => g.items.length > 0);

/** Every page a role can open, in nav order with Settings last; each carries its group's title (for search results). */
export const allPages = (role) => [
  ...navFor(role).flatMap((g) => g.items.map((item) => ({ ...item, group: g.title }))),
  ...NAV_FOOTER.map((item) => ({ ...item, group: '' })),
];
