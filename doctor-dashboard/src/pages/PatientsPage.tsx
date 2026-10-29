import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Search } from 'lucide-react';
import { patientApi, PatientListItem } from '../services/api/patientApi';

export function PatientsPage() {
  const navigate = useNavigate();
  const [searchTerm, setSearchTerm] = useState('');
  const [patients, setPatients] = useState<PatientListItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setLoading(true);
    patientApi.getPatients(searchTerm).then(data => { setPatients(data); setError(null); })
      .catch(err => { setPatients([]); setError(err instanceof Error ? err.message : 'Patient directory unavailable'); })
      .finally(() => setLoading(false));
  }, [searchTerm]);
  return <div className="space-y-6">
    <h1 className="text-2xl font-bold text-text-navy">Patients</h1>
    <div className="relative"><Search className="absolute left-3 top-3 text-text-muted h-5 w-5" /><input value={searchTerm} onChange={e => setSearchTerm(e.target.value)} placeholder="Search by patient name or ID…" className="pl-10 w-full md:w-1/2 rounded-md border border-border-subtle py-2 px-3 text-black" /></div>
    {error && <div className="bg-red-50 border border-red-300 text-urgent rounded-lg p-3">{error}</div>}
    <div className="bg-white rounded-lg border border-border-subtle overflow-hidden">
      {loading ? <div className="p-8 text-text-muted">Loading authorized patient directory…</div> : patients.length === 0 ? <div className="p-8 text-text-muted">{error ? 'Directory unavailable.' : 'No patients match the search.'}</div> : <table className="min-w-full divide-y divide-border-subtle"><thead className="bg-gray-50"><tr><th className="px-6 py-3 text-left text-xs text-text-muted">Name</th><th className="px-6 py-3 text-left text-xs text-text-muted">Age / Gender</th><th className="px-6 py-3 text-left text-xs text-text-muted">Record counts</th><th /></tr></thead><tbody>{patients.map(p => <tr key={p.id} onClick={() => navigate(`/patients/${p.id}`)} className="hover:bg-gray-50 cursor-pointer border-t border-border-subtle"><td className="px-6 py-4"><div className="font-medium text-text-navy">{p.firstName} {p.lastName}</div><div className="text-xs text-text-muted">ID: {p.id}</div></td><td className="px-6 py-4 text-sm">{p.age ?? 'Unavailable'} / {p.gender || 'Unavailable'}</td><td className="px-6 py-4 text-sm text-text-muted">{p.conditionsCount} condition records · {p.medicationsCount} prescription records</td><td className="px-6 py-4 text-right text-primary">View</td></tr>)}</tbody></table>}
    </div>
  </div>;
}
