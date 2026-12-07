import { useMemo, useState } from 'react';
import { Activity, History } from 'lucide-react';
import { cn } from '../utils/cn';

export type ConditionCategory = 'disorder' | 'finding' | 'situation' | 'other';

export interface ConditionItem {
  id: string;
  description: string | null;
  category?: ConditionCategory;
  startDate?: string | null;
  stopDate?: string | null;
  active: boolean;
}

const TAG_REGEX = /\s*\(([^()]+)\)\s*$/;

function parseCondition(raw: string | null | undefined, explicitCategory?: ConditionCategory): {
  title: string;
  category: ConditionCategory;
} {
  const text = (raw || '').trim();
  if (!text) return { title: 'Description unavailable', category: explicitCategory || 'other' };
  const match = text.match(TAG_REGEX);
  const tag = match?.[1]?.trim().toLowerCase();
  const inferred: ConditionCategory =
    tag === 'disorder' || tag === 'finding' || tag === 'situation' ? tag : 'other';
  const cleanTitle = match ? text.slice(0, match.index).trim() || text : text;
  return {
    title: cleanTitle,
    category: explicitCategory || inferred,
  };
}

const CATEGORY_TABS: Array<{ key: 'all' | ConditionCategory; label: string }> = [
  { key: 'all', label: 'All' },
  { key: 'disorder', label: 'Disorders' },
  { key: 'finding', label: 'Findings' },
  { key: 'situation', label: 'Situations' },
  { key: 'other', label: 'Other' },
];

const CATEGORY_BADGE: Record<ConditionCategory, { label: string; className: string }> = {
  disorder: { label: 'Disorder', className: 'bg-rose-50 text-rose-700 border-rose-200' },
  finding: { label: 'Finding', className: 'bg-sky-50 text-sky-700 border-sky-200' },
  situation: { label: 'Situation', className: 'bg-amber-50 text-amber-800 border-amber-200' },
  other: { label: 'Clinical Note', className: 'bg-slate-100 text-slate-700 border-slate-200' },
};

export function ConditionsPanel({
  conditions,
  compact = false,
}: {
  conditions: ConditionItem[];
  compact?: boolean;
}) {
  const normalized = useMemo(() => {
    const items = conditions.map((c) => {
      const { title, category } = parseCondition(c.description, c.category);
      return {
        ...c,
        title,
        category,
      };
    });
    // Sort newest recorded date first
    items.sort((a, b) => {
      const da = a.startDate || '';
      const db = b.startDate || '';
      return db.localeCompare(da);
    });
    return items;
  }, [conditions]);

  const activeItems = useMemo(() => normalized.filter((c) => c.active), [normalized]);
  const pastItems = useMemo(() => normalized.filter((c) => !c.active), [normalized]);

  const [statusTab, setStatusTab] = useState<'active' | 'past'>('active');
  const [categoryTab, setCategoryTab] = useState<'all' | ConditionCategory>('all');

  // If there are zero active items but past items exist, default still lets user toggle clearly
  const scopedByStatus = statusTab === 'active' ? activeItems : pastItems;

  const categoryCounts = useMemo(() => {
    const counts: Record<'all' | ConditionCategory, number> = {
      all: scopedByStatus.length,
      disorder: 0,
      finding: 0,
      situation: 0,
      other: 0,
    };
    for (const item of scopedByStatus) {
      counts[item.category] = (counts[item.category] || 0) + 1;
    }
    return counts;
  }, [scopedByStatus]);

  const visibleItems = useMemo(() => {
    if (categoryTab === 'all') return scopedByStatus;
    return scopedByStatus.filter((item) => item.category === categoryTab);
  }, [scopedByStatus, categoryTab]);

  return (
    <section
      className={cn(
        'bg-white rounded-xl border border-border-subtle',
        compact ? 'p-3.5' : 'p-6',
      )}
    >
      <div className={cn('flex flex-wrap items-center justify-between gap-3', compact ? 'mb-3' : 'mb-4')}>
        <div>
          <h2 className={cn('font-bold text-text-navy', compact ? 'text-sm uppercase tracking-wider' : 'text-lg')}>
            Clinical Conditions &amp; History
          </h2>
          {!compact && (
            <p className="text-xs text-text-muted mt-0.5">
              Separated into ongoing active conditions and resolved historical records, ordered by date recorded.
            </p>
          )}
        </div>

        {/* Active vs Past/History switch */}
        <div className="inline-flex rounded-lg bg-slate-100 p-1 border border-border-subtle">
          <button
            type="button"
            onClick={() => setStatusTab('active')}
            className={cn(
              'flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-semibold transition-colors',
              statusTab === 'active'
                ? 'bg-white text-emerald-700 shadow-sm'
                : 'text-text-muted hover:text-text-navy',
            )}
          >
            <Activity className="w-3.5 h-3.5" />
            Active ({activeItems.length})
          </button>
          <button
            type="button"
            onClick={() => setStatusTab('past')}
            className={cn(
              'flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-semibold transition-colors',
              statusTab === 'past'
                ? 'bg-white text-text-navy shadow-sm'
                : 'text-text-muted hover:text-text-navy',
            )}
          >
            <History className="w-3.5 h-3.5" />
            Past History ({pastItems.length})
          </button>
        </div>
      </div>

      {/* Category tabs: All / Disorders / Findings / Situations / Other */}
      <div className={cn('flex flex-wrap gap-1.5 border-b border-border-subtle pb-3', compact ? 'mb-3' : 'mb-4')}>
        {CATEGORY_TABS.map((tab) => {
          const count = categoryCounts[tab.key];
          if (tab.key === 'other' && count === 0) return null;
          const selected = categoryTab === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              onClick={() => setCategoryTab(tab.key)}
              className={cn(
                'px-2.5 py-1 rounded-md text-xs font-semibold border transition-colors',
                selected
                  ? 'bg-primary text-white border-primary'
                  : 'bg-slate-50 text-text-navy border-border-subtle hover:bg-slate-100',
              )}
            >
              {tab.label} <span className={cn('ml-1', selected ? 'text-blue-100' : 'text-text-muted')}>({count})</span>
            </button>
          );
        })}
      </div>

      {/* Uncollapsed clear list */}
      {visibleItems.length === 0 ? (
        <p className="text-xs text-text-muted py-3">
          No {statusTab === 'active' ? 'active' : 'past'} {categoryTab === 'all' ? 'conditions' : `${categoryTab} records`} recorded.
        </p>
      ) : (
        <div className={cn(compact ? 'space-y-2' : 'grid grid-cols-1 md:grid-cols-2 gap-3')}>
          {visibleItems.map((item) => {
            const badge = CATEGORY_BADGE[item.category];
            return (
              <div
                key={item.id}
                className={cn(
                  'rounded-lg border border-border-subtle bg-slate-50/70 transition-colors',
                  compact ? 'px-3 py-2.5' : 'px-4 py-3',
                )}
              >
                <div className="flex items-start justify-between gap-2">
                  <p className={cn('font-semibold text-text-navy leading-snug', compact ? 'text-xs' : 'text-sm')}>
                    {item.title}
                  </p>
                  <span
                    className={cn(
                      'shrink-0 px-2 py-0.5 rounded-full text-[10px] font-bold uppercase border',
                      item.active
                        ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                        : 'bg-slate-100 text-slate-600 border-slate-200',
                    )}
                  >
                    {item.active ? 'Active' : 'Resolved'}
                  </span>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px] text-text-muted">
                  <span className={cn('px-1.5 py-0.5 rounded border text-[10px] font-medium', badge.className)}>
                    {badge.label}
                  </span>
                  <span>Recorded: {item.startDate || 'Date unavailable'}</span>
                  {!item.active && item.stopDate && <span>· Resolved: {item.stopDate}</span>}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
