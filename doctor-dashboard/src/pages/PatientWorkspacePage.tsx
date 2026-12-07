import { useQuery } from '@tanstack/react-query';
import { useParams, useNavigate } from 'react-router-dom';
import { patientApi } from '../services/api/patientApi';
import { ChevronLeft, AlertTriangle, Download, FileText } from 'lucide-react';
import toast from 'react-hot-toast';

const unavailable = <span className="text-text-muted">Unavailable</span>;

export function PatientWorkspacePage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const { data: ehr, error } = useQuery({
    queryKey: ['patient-ehr', id],
    queryFn: () => patientApi.getPatientEhr(id!),
    enabled: Boolean(id),
  });

  const { data: documents = [] } = useQuery({
    queryKey: ['patient-documents', id],
    queryFn: () => patientApi.listDocuments(id!),
    enabled: Boolean(id),
  });

  if (error) {
    return (
      <div className="p-8">
        <h1 className="text-xl font-bold text-urgent">Patient record unavailable</h1>
        <p className="text-text-muted mt-2">
          {error instanceof Error ? error.message : 'Patient record unavailable'}
        </p>
      </div>
    );
  }
  if (!ehr) return <div className="p-8 text-text-muted">Loading authorized patient record…</div>;

  return (
    <div className="space-y-6">
      <button onClick={() => navigate('/patients')} className="text-primary flex items-center text-sm">
        <ChevronLeft className="w-4 h-4" /> Patients
      </button>
      <header className="bg-white p-6 rounded-xl border border-border-subtle">
        <h1 className="text-2xl font-bold text-text-navy">
          {ehr.firstName} {ehr.lastName}
        </h1>
        <p className="text-sm text-text-muted mt-1">ID: {ehr.id}</p>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mt-4 text-sm">
          <div>
            <b>Date of birth</b>
            <br />
            {ehr.dateOfBirth || unavailable}
          </div>
          <div>
            <b>Age</b>
            <br />
            {ehr.age ?? unavailable}
          </div>
          <div>
            <b>Gender</b>
            <br />
            {ehr.gender || unavailable}
          </div>
          <div>
            <b>Location</b>
            <br />
            {[ehr.city, ehr.state].filter(Boolean).join(', ') || unavailable}
          </div>
        </div>
      </header>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Section title="Documented conditions">
          {ehr.conditions.length ? (
            ehr.conditions.map((c) => (
              <Item
                key={c.id}
                title={c.description || 'Description unavailable'}
                detail={`${c.active ? 'Active' : 'Historical'} · ${c.startDate || 'date unavailable'}`}
              />
            ))
          ) : (
            <Empty />
          )}
        </Section>
        <Section title="Medications">
          {ehr.medications.length ? (
            ehr.medications.map((m) => (
              <Item
                key={m.id}
                title={m.name || 'Name unavailable'}
                detail={`${m.active ? 'Recorded active' : 'Stopped'} · dose ${m.dosage || 'unavailable'} · frequency ${m.frequency || 'unavailable'} · ${m.startDate || 'date unavailable'}`}
              />
            ))
          ) : (
            <Empty />
          )}
        </Section>
      </div>

      <Section title="Recent laboratory results">
        {ehr.labResults.length ? (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead>
                <tr className="text-left text-text-muted">
                  <th className="p-2">Test</th>
                  <th className="p-2">Result</th>
                  <th className="p-2">Date</th>
                  <th className="p-2">Source status</th>
                </tr>
              </thead>
              <tbody>
                {ehr.labResults.map((l) => (
                  <tr key={l.id} className="border-t border-border-subtle">
                    <td className="p-2 font-medium">{l.testName || 'Unavailable'}</td>
                    <td className="p-2">
                      {l.value ?? 'Unavailable'} {l.unit || ''}
                    </td>
                    <td className="p-2">{l.date || 'Unavailable'}</td>
                    <td className="p-2">
                      {l.isOutOfRange === true
                        ? 'Flagged abnormal in source'
                        : l.isOutOfRange === false
                          ? 'No abnormal flag in source'
                          : 'Abnormal flag unavailable'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty />
        )}
      </Section>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Section title="Recent encounters">
          {ehr.encounters.length ? (
            ehr.encounters.map((e) => (
              <Item
                key={e.id}
                title={e.description || e.encounterClass || 'Description unavailable'}
                detail={`${e.date || 'date unavailable'} · ${e.reasonDescription || 'reason unavailable'}`}
              />
            ))
          ) : (
            <Empty />
          )}
        </Section>
        <Section title="Allergy information">
          {ehr.allergies.length ? (
            ehr.allergies.map((a) => (
              <Item
                key={a.id}
                title={a.description || 'Description unavailable'}
                detail={`Severity ${a.severity || 'unavailable'} · type ${a.type || 'unavailable'}`}
              />
            ))
          ) : (
            <div className="flex gap-2 text-sm text-text-muted">
              <AlertTriangle className="w-4 h-4" />
              No allergy records were returned; this does not establish NKDA.
            </div>
          )}
        </Section>
        <Section title="Recent procedures">
          {ehr.procedures.length ? (
            ehr.procedures.map((p) => (
              <Item
                key={p.id}
                title={p.description || 'Description unavailable'}
                detail={`${p.date || 'date unavailable'} · ${p.reasonDescription || 'reason unavailable'}`}
              />
            ))
          ) : (
            <Empty />
          )}
        </Section>
        <Section title="Care plans">
          {ehr.carePlans.length ? (
            ehr.carePlans.map((p) => (
              <Item
                key={p.id}
                title={p.description || 'Description unavailable'}
                detail={`${p.active ? 'Active' : 'Historical'} · ${p.startDate || 'date unavailable'}`}
              />
            ))
          ) : (
            <Empty />
          )}
        </Section>
        <Section title="Recent immunizations">
          {ehr.immunizations.length ? (
            ehr.immunizations.map((i) => (
              <Item key={i.id} title={i.description || 'Description unavailable'} detail={i.date || 'date unavailable'} />
            ))
          ) : (
            <Empty />
          )}
        </Section>
      </div>

      <Section title="Patient-Uploaded Documents">
        {documents.length ? (
          <div className="space-y-2">
            {documents.map((doc) => (
              <div key={doc.id} className="bg-gray-50 border border-border-subtle rounded-lg p-3 flex items-center justify-between">
                <div className="flex items-center space-x-3 min-w-0">
                  <FileText className="w-4 h-4 text-primary shrink-0" />
                  <div className="min-w-0">
                    <div className="font-medium text-text-navy truncate">{doc.filename}</div>
                    <div className="text-xs text-text-muted">
                      {doc.category} · {(doc.sizeBytes / 1024).toFixed(1)} KB · {new Date(doc.createdAt).toLocaleDateString()}
                    </div>
                  </div>
                </div>
                <button
                  onClick={() => {
                    void patientApi.downloadDocument(ehr.id, doc.id, doc.filename).catch((err) => {
                      toast.error(err instanceof Error ? err.message : 'Download failed');
                    });
                  }}
                  className="px-3 py-1.5 bg-white border border-border-subtle rounded-md text-xs font-semibold text-primary hover:bg-blue-50 flex items-center shrink-0"
                >
                  <Download className="w-3.5 h-3.5 mr-1.5" /> Download
                </button>
              </div>
            ))}
          </div>
        ) : (
          <p className="text-sm text-text-muted">No patient documents have been uploaded yet.</p>
        )}
      </Section>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="bg-white p-5 rounded-xl border border-border-subtle">
      <h2 className="font-bold text-text-navy mb-3">{title}</h2>
      <div className="space-y-2">{children}</div>
    </section>
  );
}
function Item({ title, detail }: { title: string; detail: string }) {
  return (
    <div className="bg-gray-50 border border-border-subtle rounded-lg p-3">
      <div className="font-medium text-text-navy">{title}</div>
      <div className="text-xs text-text-muted mt-1">{detail}</div>
    </div>
  );
}
function Empty() {
  return <p className="text-sm text-text-muted">No records were returned. This is not a verified negative finding.</p>;
}
