import { apiClient } from './apiClient';

export type ConditionCategory = 'disorder' | 'finding' | 'situation' | 'other';

export interface PatientEhrData {
  id: string;
  firstName: string;
  lastName: string;
  dateOfBirth: string | null;
  gender: string | null;
  age: number | null;
  address: string | null;
  city: string | null;
  state: string | null;
  conditionCounts?: {
    active: number;
    past: number;
    total: number;
    byCategory: Record<string, number>;
  };
  conditions: Array<{
    id: string;
    description: string | null;
    category?: ConditionCategory;
    startDate: string | null;
    stopDate: string | null;
    active: boolean;
  }>;
  medications: Array<{ id: string; patientId: string; name: string | null; dosage: string | null; frequency: string | null; startDate: string | null; stopDate: string | null; active: boolean; reasonDescription: string | null }>;
  labResults: Array<{ id: string; patientId: string; testName: string | null; value: number | string | null; unit: string | null; date: string | null; isOutOfRange: boolean | null; referenceMin: number | null; referenceMax: number | null }>;
  encounters: Array<{ id: string; patientId: string; date: string | null; type: string | null; encounterClass: string | null; description: string | null; reasonDescription: string | null }>;
  allergies: Array<{ id: string; description: string | null; severity: string | null; type: string | null; startDate: string | null; stopDate: string | null }>;
  allergyInformationStatus: 'available' | 'no_records_available';
  procedures: Array<{ id: string; description: string | null; date: string | null; reasonDescription: string | null }>;
  carePlans: Array<{ id: string; description: string | null; startDate: string | null; stopDate: string | null; active: boolean }>;
  immunizations: Array<{ id: string; description: string | null; date: string | null }>;
}

export const patientApi = {
  getEhr: (patientId: string) =>
    apiClient.get<PatientEhrData>(`/api/patient/${patientId}/ehr`),
};
