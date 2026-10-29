import { apiClient } from './apiClient';

export interface PatientListItem {
  id: string;
  firstName: string;
  lastName: string;
  gender: string | null;
  age: number | null;
  dateOfBirth: string | null;
  city: string | null;
  state: string | null;
  conditionsCount: number;
  medicationsCount: number;
}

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
  conditions: Array<{
    id: string;
    description: string;
    startDate: string;
    stopDate?: string | null;
    active: boolean;
  }>;
  medications: Array<{
    id: string;
    patientId: string;
    name: string;
    dosage: string | null;
    frequency: string | null;
    startDate: string;
    stopDate?: string | null;
    active: boolean;
    reasonDescription?: string;
  }>;
  labResults: Array<{
    id: string;
    patientId: string;
    testName: string;
    value: number | string | null;
    unit: string | null;
    date: string | null;
    isOutOfRange: boolean | null;
    referenceMin?: number;
    referenceMax?: number;
  }>;
  encounters: Array<{
    id: string;
    patientId: string;
    date: string;
    type: string;
    encounterClass: string;
    description: string;
    reasonDescription?: string;
  }>;
  allergies: Array<{
    id: string;
    description: string;
    severity?: string;
    type?: string;
  }>;
  allergyInformationStatus: 'available' | 'no_records_available';
  procedures: Array<{ id: string; description?: string | null; date?: string | null; reasonDescription?: string | null }>;
  carePlans: Array<{ id: string; description?: string | null; startDate?: string | null; stopDate?: string | null; active: boolean }>;
  immunizations: Array<{ id: string; description?: string | null; date?: string | null }>;
}

export const patientApi = {
  getPatients: (search?: string, limit = 50, offset = 0) =>
    apiClient.get<PatientListItem[]>('/api/patients', {
      params: { search, limit, offset },
    }),

  getPatientEhr: (patientId: string) =>
    apiClient.get<PatientEhrData>(`/api/patient/${patientId}/ehr`),
};
