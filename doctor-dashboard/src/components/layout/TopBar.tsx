import { useLocation } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Database, Cpu, BookOpen } from 'lucide-react';
import { consultationApi } from '../../services/api/consultationApi';

const ROUTE_TITLES: Array<[string, string]> = [
  ['/dashboard', 'Clinician Overview'],
  ['/reviews/', 'Consultation Review & Approval'],
  ['/reviews', 'Clinical Review Queue'],
  ['/patients/', 'Patient Longitudinal EHR Workspace'],
  ['/patients', 'Patient Directory'],
  ['/appointments', 'Follow-up Recommendations'],
  ['/kb', 'Medical Knowledge Base & Citations'],
  ['/analytics', 'Operational & Evaluation Analytics'],
  ['/notifications', 'Priority Clinical Alerts'],
  ['/settings', 'Clinician Account Settings'],
];

export function TopBar() {
  const { pathname } = useLocation();
  const title = ROUTE_TITLES.find(([prefix]) => pathname.startsWith(prefix))?.[1] || 'CarePilot Clinical Portal';

  const { data: health } = useQuery({
    queryKey: ['system', 'health'],
    queryFn: () => consultationApi.getHealth(),
    refetchInterval: 30_000,
  });

  return (
    <header className="h-16 bg-white border-b border-border-subtle flex items-center justify-between px-6 sticky top-0 z-10">
      <div className="text-base font-semibold text-text-navy">{title}</div>
      {health && (
        <div className="flex items-center space-x-2 text-xs">
          <span
            className={`inline-flex items-center px-2.5 py-1 rounded-full border font-medium ${
              health.database_connected
                ? 'bg-green-50 text-success border-green-200'
                : 'bg-red-50 text-urgent border-red-200'
            }`}
          >
            <Database className="w-3.5 h-3.5 mr-1" />
            {health.database_connected ? 'PostgreSQL Ready' : 'DB Degraded'}
          </span>
          <span
            className={`inline-flex items-center px-2.5 py-1 rounded-full border font-medium ${
              health.kb_retrieval_enabled && health.kb_index_ready
                ? 'bg-blue-50 text-primary border-blue-200'
                : 'bg-yellow-50 text-warning border-yellow-200'
            }`}
          >
            <BookOpen className="w-3.5 h-3.5 mr-1" />
            {health.kb_retrieval_enabled && health.kb_index_ready ? 'Hybrid KB Active' : 'KB Disabled'}
          </span>
          <span
            className={`inline-flex items-center px-2.5 py-1 rounded-full border font-medium ${
              health.llm_reachable
                ? 'bg-green-50 text-success border-green-200'
                : 'bg-amber-50 text-warning border-amber-200'
            }`}
          >
            <Cpu className="w-3.5 h-3.5 mr-1" />
            {health.llm_reachable ? `LLM: ${health.llm_model || 'Ollama'}` : 'LLM Offline (Fail-Closed)'}
          </span>
        </div>
      )}
    </header>
  );
}
