import { View, Text, ScrollView, ActivityIndicator, TouchableOpacity } from 'react-native';
import { useEffect, useMemo, useState } from 'react';
import { useAuthStore } from '../../../store/authStore';
import { patientApi, PatientEhrData, ConditionCategory } from '../../../services/api/patientApi';
import { COLORS } from '../../../constants/colors';

const TAG_REGEX = /\s*\(([^()]+)\)\s*$/;

function parseCondition(raw: string | null | undefined, explicitCategory?: ConditionCategory): {
  title: string;
  category: ConditionCategory;
} {
  const text = (raw || '').trim();
  if (!text) return { title: 'Condition unavailable', category: explicitCategory || 'other' };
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

const CATEGORY_LABEL: Record<ConditionCategory, { label: string; bg: string; text: string }> = {
  disorder: { label: 'Disorder', bg: 'bg-rose-50', text: 'text-rose-700' },
  finding: { label: 'Finding', bg: 'bg-sky-50', text: 'text-sky-700' },
  situation: { label: 'Situation', bg: 'bg-amber-50', text: 'text-amber-800' },
  other: { label: 'Note', bg: 'bg-slate-100', text: 'text-slate-700' },
};

export default function ConditionsScreen() {
  const user = useAuthStore(s => s.user);
  const [ehr, setEhr] = useState<PatientEhrData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [statusTab, setStatusTab] = useState<'active' | 'past'>('active');
  const [categoryTab, setCategoryTab] = useState<'all' | ConditionCategory>('all');

  useEffect(() => {
    if (user) {
      patientApi
        .getEhr(user.id)
        .then(setEhr)
        .catch(err => setError(err instanceof Error ? err.message : 'Records unavailable'));
    }
  }, [user]);

  const normalized = useMemo(() => {
    const raw = ehr?.conditions ?? [];
    const mapped = raw.map(c => {
      const parsed = parseCondition(c.description, c.category);
      return {
        ...c,
        title: parsed.title,
        category: parsed.category,
      };
    });
    mapped.sort((a, b) => (b.startDate || '').localeCompare(a.startDate || ''));
    return mapped;
  }, [ehr?.conditions]);

  const activeItems = useMemo(() => normalized.filter(c => c.active), [normalized]);
  const pastItems = useMemo(() => normalized.filter(c => !c.active), [normalized]);
  const scoped = statusTab === 'active' ? activeItems : pastItems;

  const categoryCounts = useMemo(() => {
    const counts: Record<'all' | ConditionCategory, number> = {
      all: scoped.length,
      disorder: 0,
      finding: 0,
      situation: 0,
      other: 0,
    };
    for (const c of scoped) {
      counts[c.category] = (counts[c.category] || 0) + 1;
    }
    return counts;
  }, [scoped]);

  const visible = useMemo(() => {
    if (categoryTab === 'all') return scoped;
    return scoped.filter(c => c.category === categoryTab);
  }, [scoped, categoryTab]);

  if (!ehr && !error) {
    return (
      <View className="flex-1 items-center justify-center bg-background">
        <ActivityIndicator color={COLORS.PRIMARY} />
      </View>
    );
  }

  return (
    <ScrollView className="flex-1 bg-background p-4">
      <Text className="text-xl font-bold text-textPrimary">Conditions &amp; History</Text>
      <Text className="text-xs text-textSecondary mt-1 mb-4">
        Active ongoing conditions and resolved medical history, sorted by date recorded
      </Text>
      {error && <Text className="text-urgent mb-4">{error}</Text>}

      {/* Status tabs: Active vs Past History */}
      <View className="flex-row bg-card border border-border rounded-xl p-1 mb-3">
        <TouchableOpacity
          onPress={() => setStatusTab('active')}
          className={`flex-1 py-2.5 rounded-lg items-center ${statusTab === 'active' ? 'bg-primary' : ''}`}
        >
          <Text className={`text-xs font-bold ${statusTab === 'active' ? 'text-white' : 'text-textSecondary'}`}>
            Active ({activeItems.length})
          </Text>
        </TouchableOpacity>
        <TouchableOpacity
          onPress={() => setStatusTab('past')}
          className={`flex-1 py-2.5 rounded-lg items-center ${statusTab === 'past' ? 'bg-primary' : ''}`}
        >
          <Text className={`text-xs font-bold ${statusTab === 'past' ? 'text-white' : 'text-textSecondary'}`}>
            Past History ({pastItems.length})
          </Text>
        </TouchableOpacity>
      </View>

      {/* Category tabs: All / Disorders / Findings / Situations */}
      <View className="flex-row flex-wrap gap-2 mb-4">
        {CATEGORY_TABS.map(tab => {
          const count = categoryCounts[tab.key];
          if (tab.key === 'other' && count === 0) return null;
          const selected = categoryTab === tab.key;
          return (
            <TouchableOpacity
              key={tab.key}
              onPress={() => setCategoryTab(tab.key)}
              className={`px-3 py-1.5 rounded-lg border ${
                selected ? 'bg-primary border-primary' : 'bg-card border-border'
              }`}
            >
              <Text className={`text-xs font-semibold ${selected ? 'text-white' : 'text-textPrimary'}`}>
                {tab.label} ({count})
              </Text>
            </TouchableOpacity>
          );
        })}
      </View>

      {!error && visible.length === 0 && (
        <View className="bg-card p-4 rounded-xl border border-border mb-5">
          <Text className="text-textSecondary text-sm">
            No {statusTab === 'active' ? 'active' : 'past'} {categoryTab === 'all' ? 'condition' : categoryTab} records were returned.
          </Text>
        </View>
      )}

      {visible.map(c => {
        const badge = CATEGORY_LABEL[c.category];
        return (
          <View key={c.id} className="bg-card p-4 rounded-xl border border-border mb-3">
            <View className="flex-row items-start justify-between">
              <Text className="font-bold text-textPrimary flex-1 pr-2">{c.title}</Text>
              <View className={`px-2 py-0.5 rounded-full ${c.active ? 'bg-emerald-50' : 'bg-slate-100'}`}>
                <Text className={`text-[10px] font-bold uppercase ${c.active ? 'text-emerald-700' : 'text-slate-600'}`}>
                  {c.active ? 'Active' : 'Resolved'}
                </Text>
              </View>
            </View>
            <View className="flex-row items-center flex-wrap gap-2 mt-2">
              <View className={`px-2 py-0.5 rounded ${badge.bg}`}>
                <Text className={`text-[10px] font-semibold ${badge.text}`}>{badge.label}</Text>
              </View>
              <Text className="text-textSecondary text-xs">
                Recorded: {c.startDate || 'Unavailable'}
                {!c.active && c.stopDate ? ` · Resolved: ${c.stopDate}` : ''}
              </Text>
            </View>
          </View>
        );
      })}

      <Text className="text-sm font-bold text-textSecondary uppercase mt-4 mb-2">Allergy Information</Text>
      {!error && ehr?.allergies.length === 0 && (
        <View className="bg-card p-4 rounded-xl border border-border mb-8">
          <Text className="text-textSecondary text-sm">No allergy records were returned; this does not establish NKDA.</Text>
        </View>
      )}
      {ehr?.allergies.map(a => (
        <View key={a.id} className="bg-card p-4 rounded-xl border border-border mb-3">
          <Text className="font-bold text-textPrimary">{a.description || 'Allergy unavailable'}</Text>
          <Text className="text-textSecondary text-xs mt-1">
            Severity: {a.severity || 'Unavailable'} · Type: {a.type || 'Unavailable'}
          </Text>
        </View>
      ))}
      <View className="h-6" />
    </ScrollView>
  );
}
