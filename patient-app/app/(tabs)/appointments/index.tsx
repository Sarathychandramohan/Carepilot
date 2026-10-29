import {
  View,
  Text,
  ScrollView,
  TouchableOpacity,
  ActivityIndicator,
  TextInput,
  Alert,
  RefreshControl,
} from 'react-native';
import { useCallback, useEffect, useState } from 'react';
import { Feather } from '@expo/vector-icons';
import { COLORS } from '../../../constants/colors';
import { appointmentApi, PatientAppointmentRow, AppointmentStatus } from '../../../services/api/appointmentApi';

/**
 * Patient view of appointment recommendations (authorized v1).
 * A 'patient_confirmed' row means the patient confirmed inside the CarePilot
 * portal; it is NOT a booking with any external clinic, calendar, or
 * scheduling system. A clinician window string is free text and is shown as
 * text — never as a date/time.
 */

const STATUS_CHIP: Record<AppointmentStatus, { label: string; bg: string; text: string }> = {
  recommended: { label: 'Proposed — your response is open', bg: 'bg-warning/10', text: 'text-warning' },
  patient_confirmed: { label: 'Confirmed in CarePilot portal', bg: 'bg-success/10', text: 'text-success' },
  patient_declined: { label: 'Declined by you', bg: 'bg-urgent/10', text: 'text-urgent' },
  cancelled: { label: 'Cancelled by clinician', bg: 'bg-textSecondary/10', text: 'text-textSecondary' },
};

function formatInstant(iso: string): string {
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return 'Proposed time could not be parsed';
    return d.toLocaleString();
  } catch {
    return iso;
  }
}

function proposedText(row: PatientAppointmentRow): string {
  if (row.proposed_start_at) return `Proposed time: ${formatInstant(row.proposed_start_at)}`;
  if (row.follow_up_window) return `Clinician-suggested window: ${row.follow_up_window}`;
  return 'No proposed time or window was recorded';
}

export default function AppointmentsScreen() {
  const [rows, setRows] = useState<PatientAppointmentRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [noteDrafts, setNoteDrafts] = useState<Record<string, string>>({});

  const loadRows = useCallback(async () => {
    setError(null);
    try {
      const data = await appointmentApi.listMine();
      setRows(data);
    } catch (err) {
      setRows(null);
      setError(err instanceof Error ? err.message : 'Appointment recommendations unavailable');
    }
  }, []);

  useEffect(() => {
    void loadRows();
  }, [loadRows]);

  const onRefresh = async () => {
    setRefreshing(true);
    try {
      await loadRows();
    } finally {
      setRefreshing(false);
    }
  };

  const handleRespond = async (row: PatientAppointmentRow, response: 'confirm' | 'decline') => {
    if (busyId) return;
    setBusyId(row.appointment_id);
    try {
      const note = (noteDrafts[row.appointment_id] || '').trim();
      const updated = await appointmentApi.respond(row.appointment_id, {
        response,
        response_note: note || undefined,
      });
      setRows(current =>
        current ? current.map(r => (r.appointment_id === updated.appointment_id ? updated : r)) : current,
      );
    } catch (err) {
      // 409/403 responses carry the honest backend reason.
      Alert.alert('Response not saved', err instanceof Error ? err.message : 'The response was not saved');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <ScrollView
      className="flex-1 bg-background p-4"
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => void onRefresh()} />}
    >
      <Text className="text-2xl font-bold text-textPrimary">Visits &amp; Scheduling</Text>
      <Text className="text-textSecondary text-xs mt-1">Follow-up appointments proposed by your clinician</Text>

      <View className="mt-4 bg-card p-4 rounded-2xl border border-border">
        <View className="flex-row items-start">
          <Feather name="info" size={14} color={COLORS.TEXT_SECONDARY} />
          <Text className="text-textSecondary text-[11px] flex-1 ml-2">
            Confirming here records an intention inside the CarePilot portal. CarePilot does not
            book times with a clinic calendar or any external scheduling system.
          </Text>
        </View>
      </View>

      {error && (
        <View className="mt-4 bg-urgent/10 p-4 rounded-2xl border border-urgent/30">
          <Text className="text-urgent font-bold text-sm">Appointment recommendations unavailable</Text>
          <Text className="text-urgent text-xs mt-1">{error}</Text>
          <TouchableOpacity
            onPress={() => void loadRows()}
            className="mt-3 bg-card py-2.5 px-4 rounded-xl border border-urgent"
          >
            <Text className="text-urgent font-bold text-xs text-center">Try again</Text>
          </TouchableOpacity>
        </View>
      )}

      {!error && rows === null && (
        <View className="mt-6 bg-card p-8 rounded-2xl border border-border items-center">
          <ActivityIndicator color={COLORS.PRIMARY} />
          <Text className="text-textSecondary text-sm mt-3">Loading appointment recommendations…</Text>
        </View>
      )}

      {!error && rows && rows.length === 0 && (
        <View className="mt-6 bg-card p-5 rounded-2xl border border-border items-center">
          <Feather name="calendar" size={32} color={COLORS.TEXT_SECONDARY} />
          <Text className="text-textPrimary font-bold mt-3">No appointment recommendations</Text>
          <Text className="text-textSecondary text-sm text-center mt-2">
            No recommendation has been shared with you yet. When your clinician proposes a
            follow-up, it will appear here for you to confirm or decline.
          </Text>
        </View>
      )}

      {!error && rows && rows.length > 0 && (
        <View className="mt-6">
          {rows.map(row => {
            const chip = STATUS_CHIP[row.status] ?? STATUS_CHIP.recommended;
            const isOpen = row.status === 'recommended';
            return (
              <View key={row.appointment_id} className="bg-card p-5 rounded-2xl border border-border mb-4">
                <View className="flex-row items-center justify-between">
                  <View className={`px-2.5 py-1 rounded-full ${chip.bg}`}>
                    <Text className={`text-[10px] font-bold ${chip.text}`}>{chip.label.toUpperCase()}</Text>
                  </View>
                </View>

                <Text className="text-textPrimary font-semibold mt-3">{proposedText(row)}</Text>

                {row.recommendation_note && (
                  <Text className="text-textSecondary text-xs mt-1">Clinician note: {row.recommendation_note}</Text>
                )}
                <Text className="text-textSecondary text-[10px] mt-2">
                  {isOpen ? 'Recommended ' : 'Updated '}
                  {formatInstant(isOpen ? row.recommended_at : row.updated_at)}
                  {row.patient_responded_at
                    ? ` · you responded ${formatInstant(row.patient_responded_at)}`
                    : ''}
                </Text>

                {isOpen && (
                  <View className="mt-4 border border-border rounded-xl p-3 bg-background">
                    <Text className="text-textSecondary text-[11px] mb-2">
                      Optional note to your clinician:
                    </Text>
                    <TextInput
                      value={noteDrafts[row.appointment_id] ?? ''}
                      onChangeText={text => setNoteDrafts(current => ({ ...current, [row.appointment_id]: text }))}
                      placeholder="e.g. This time works for me"
                      placeholderTextColor={COLORS.TEXT_SECONDARY}
                      multiline
                      className="text-textPrimary text-xs bg-card border border-border rounded-lg p-2"
                    />
                    <View className="flex-row mt-3">
                      <TouchableOpacity
                        onPress={() => void handleRespond(row, 'confirm')}
                        disabled={busyId !== null}
                        className="flex-1 bg-primary py-3 rounded-xl items-center mr-2 disabled:opacity-50"
                      >
                        {busyId === row.appointment_id ? (
                          <ActivityIndicator color="white" size="small" />
                        ) : (
                          <Text className="text-white font-bold text-xs">Confirm</Text>
                        )}
                      </TouchableOpacity>
                      <TouchableOpacity
                        onPress={() => void handleRespond(row, 'decline')}
                        disabled={busyId !== null}
                        className="flex-1 border border-urgent py-3 rounded-xl items-center ml-2 disabled:opacity-50"
                      >
                        <Text className="text-urgent font-bold text-xs">Decline</Text>
                      </TouchableOpacity>
                    </View>
                    <Text className="text-textSecondary text-[10px] mt-2">
                      Your decision is final; you cannot change it after responding.
                    </Text>
                  </View>
                )}

                {row.status === 'patient_confirmed' && row.patient_response_note && (
                  <Text className="text-textSecondary text-[11px] italic mt-2">Your note: {row.patient_response_note}</Text>
                )}
              </View>
            );
          })}
        </View>
      )}

      <View className="h-6" />
    </ScrollView>
  );
}
