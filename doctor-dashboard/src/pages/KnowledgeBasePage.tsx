import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { BookOpen, CalendarClock, ExternalLink, FileCheck2, Search, ShieldCheck, X } from 'lucide-react';
import { apiClient } from '../services/api/apiClient';

interface KBStatsResponse {
  snapshot_id: string;
  chroma_collection: string;
  embedding_model: string;
  frozen: boolean;
  total_documents: number;
  total_chunks: number;
  by_source: Array<{ source: string; count: number }>;
}

interface KBDocumentRow {
  doc_id: string;
  title: string;
  source_name: string;
  source_url: string;
  license: string;
  commercial_use_restricted: boolean;
  topic: string | null;
  snapshot_id: string | null;
  chunk_count: number | null;
  sha256: string;
  retrieved_at: string;
}

interface KBFreshnessResponse {
  audited_at: string;
  total_tracked_documents: number;
  stale_count: number;
  fresh_count: number;
  guideline_sla_days: number;
  patient_ed_sla_days: number;
}

interface KBGuidelineDoc {
  doc_id: string;
  source_name: string;
  title: string;
  guideline_version?: string;
  published_date?: string;
  source_url?: string;
}

export function KnowledgeBasePage() {
  const [search, setSearch] = useState('');
  const [sourceFilter, setSourceFilter] = useState('');
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [showGuidelines, setShowGuidelines] = useState(false);

  const { data: stats } = useQuery({
    queryKey: ['kb', 'stats'],
    queryFn: () => apiClient.get<KBStatsResponse>('/api/kb/stats'),
  });

  const { data: freshness } = useQuery({
    queryKey: ['kb', 'freshness'],
    queryFn: () => apiClient.get<KBFreshnessResponse>('/api/kb/freshness'),
  });

  const { data: guidelines } = useQuery({
    queryKey: ['kb', 'guidelines'],
    queryFn: () => apiClient.get<{ documents: KBGuidelineDoc[]; total_documents?: number }>('/api/kb/guidelines'),
  });

  const { data: docDetail } = useQuery({
    queryKey: ['kb', 'document-detail', selectedDocId],
    queryFn: () => apiClient.get<KBDocumentRow>(`/api/kb/documents/${encodeURIComponent(selectedDocId!)}`),
    enabled: Boolean(selectedDocId),
  });

  const { data: docs = [], isLoading, error } = useQuery({
    queryKey: ['kb', 'documents', search, sourceFilter],
    queryFn: () =>
      apiClient.get<KBDocumentRow[]>('/api/kb/documents', {
        params: {
          search: search.trim() || undefined,
          source: sourceFilter || undefined,
          limit: 80,
        },
      }),
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-text-navy flex items-center">
            <BookOpen className="w-6 h-6 mr-2.5 text-primary" />
            Medical Knowledge Base &amp; Citations
          </h1>
          <p className="text-sm text-text-muted mt-0.5">
            Curated public-domain and clinical authority documents indexed in ChromaDB &amp; BM25 for RAG citation grounding
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          {stats && (
            <span className="px-3 py-1.5 rounded-full bg-blue-50 text-primary font-semibold border border-blue-200">
              Snapshot {stats.snapshot_id} · {stats.total_documents} docs · {stats.total_chunks} chunks
            </span>
          )}
          {freshness && (
            <span
              className={`px-3 py-1.5 rounded-full font-semibold border inline-flex items-center ${
                freshness.stale_count === 0
                  ? 'bg-green-50 text-success border-green-200'
                  : 'bg-amber-50 text-amber-800 border-amber-200'
              }`}
            >
              <CalendarClock className="w-3.5 h-3.5 mr-1.5" />
              SLA: {freshness.fresh_count}/{freshness.total_tracked_documents} fresh ({freshness.stale_count} stale)
            </span>
          )}
          {guidelines?.documents && guidelines.documents.length > 0 && (
            <button
              onClick={() => setShowGuidelines((prev) => !prev)}
              className="px-3 py-1.5 rounded-full bg-white text-text-navy font-semibold border border-border-subtle hover:bg-gray-50 inline-flex items-center"
            >
              <FileCheck2 className="w-3.5 h-3.5 mr-1.5 text-primary" />
              {showGuidelines ? 'Hide Guidelines' : `Clinical Guidelines (${guidelines.documents.length})`}
            </button>
          )}
        </div>
      </div>

      {showGuidelines && guidelines?.documents && (
        <div className="bg-white rounded-xl border border-border-subtle p-4 space-y-2 shadow-sm">
          <h2 className="text-sm font-bold text-text-navy">Dated Clinical Practice Guidelines</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
            {guidelines.documents.map((g) => (
              <div key={g.doc_id} className="p-3 rounded-lg bg-gray-50 border border-border-subtle text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-mono font-semibold text-primary">{g.doc_id}</span>
                  <span className="text-text-muted">{g.published_date || 'Date unavailable'}</span>
                </div>
                <div className="font-semibold text-text-navy mt-1">{g.title}</div>
                <div className="text-text-muted mt-0.5">{g.source_name}{g.guideline_version ? ` · ${g.guideline_version}` : ''}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {stats?.by_source && stats.by_source.length > 0 && (
        <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-3">
          {stats.by_source.map((s) => (
            <button
              key={s.source}
              onClick={() => setSourceFilter(sourceFilter === s.source ? '' : s.source)}
              className={`p-3 rounded-xl border text-left transition-all ${
                sourceFilter === s.source
                  ? 'bg-primary text-white border-primary shadow-sm'
                  : 'bg-white border-border-subtle hover:border-primary/40'
              }`}
            >
              <div className={`text-xs font-medium truncate ${sourceFilter === s.source ? 'text-blue-100' : 'text-text-muted'}`}>
                {s.source}
              </div>
              <div className="text-xl font-bold mt-0.5">{s.count}</div>
            </button>
          ))}
        </div>
      )}

      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-text-muted absolute left-3.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by condition, medication, lab test, doc ID (e.g. Creatinine, KB-MP)..."
            className="w-full pl-10 pr-4 py-2.5 bg-white border border-border-subtle rounded-lg text-sm text-text-navy focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary"
          />
        </div>
        {sourceFilter && (
          <button
            onClick={() => setSourceFilter('')}
            className="px-4 py-2 bg-white border border-border-subtle rounded-lg text-sm font-medium text-text-navy hover:bg-gray-50"
          >
            Clear source: {sourceFilter}
          </button>
        )}
      </div>

      {error && (
        <div className="bg-red-50 border border-red-200 text-urgent rounded-lg p-3 text-sm">
          {error instanceof Error ? error.message : 'KB documents unavailable'}
        </div>
      )}

      <div className="bg-white rounded-xl border border-border-subtle overflow-hidden shadow-sm">
        {isLoading ? (
          <div className="p-8 text-center text-text-muted text-sm">Loading curated medical citation catalog…</div>
        ) : docs.length === 0 ? (
          <div className="p-8 text-center text-text-muted text-sm">No KB documents match your filter.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-border-subtle text-sm">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-4 py-3 text-left text-xs font-semibold text-text-muted uppercase">Doc ID</th>
                  <th className="px-4 py-3 text-left text-xs font-semibold text-text-muted uppercase">Title</th>
                  <th className="px-4 py-3 text-left text-xs font-semibold text-text-muted uppercase">Source &amp; License</th>
                  <th className="px-4 py-3 text-left text-xs font-semibold text-text-muted uppercase">Chunks</th>
                  <th className="px-4 py-3 text-left text-xs font-semibold text-text-muted uppercase">SHA-256</th>
                  <th className="px-4 py-3 text-right text-xs font-semibold text-text-muted uppercase">Reference</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {docs.map((doc) => (
                  <tr key={doc.doc_id} className="hover:bg-gray-50/80">
                    <td className="px-4 py-3 font-mono text-xs font-semibold text-primary whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => setSelectedDocId(doc.doc_id)}
                        className="hover:underline text-left"
                      >
                        {doc.doc_id}
                      </button>
                    </td>
                    <td className="px-4 py-3 font-medium text-text-navy">{doc.title}</td>
                    <td className="px-4 py-3">
                      <div className="text-xs font-semibold text-text-navy">{doc.source_name}</div>
                      <div className="text-[11px] text-text-muted flex items-center mt-0.5">
                        <ShieldCheck className="w-3 h-3 mr-1 text-success shrink-0" />
                        {doc.license}
                      </div>
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-text-muted">{doc.chunk_count ?? '—'}</td>
                    <td className="px-4 py-3 font-mono text-[11px] text-text-muted">{doc.sha256.slice(0, 12)}…</td>
                    <td className="px-4 py-3 text-right whitespace-nowrap">
                      {doc.source_url ? (
                        <a
                          href={doc.source_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center text-xs font-semibold text-primary hover:underline"
                        >
                          Source <ExternalLink className="w-3.5 h-3.5 ml-1" />
                        </a>
                      ) : (
                        <span className="text-xs text-text-muted">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {selectedDocId && docDetail && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <div className="bg-white rounded-xl border border-border-subtle max-w-xl w-full p-5 shadow-xl space-y-3">
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="font-mono text-xs font-semibold text-primary">{docDetail.doc_id}</div>
                <h3 className="text-base font-bold text-text-navy mt-0.5">{docDetail.title}</h3>
              </div>
              <button
                type="button"
                onClick={() => setSelectedDocId(null)}
                className="p-1.5 rounded-lg hover:bg-gray-100 text-text-muted"
                aria-label="Close document details"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="grid grid-cols-2 gap-3 text-xs bg-gray-50 p-3 rounded-lg border border-border-subtle">
              <div><span className="text-text-muted">Source:</span> <span className="font-semibold text-text-navy">{docDetail.source_name}</span></div>
              <div><span className="text-text-muted">License:</span> <span className="font-semibold text-text-navy">{docDetail.license}</span></div>
              <div><span className="text-text-muted">Topic:</span> <span className="font-semibold text-text-navy">{docDetail.topic || '—'}</span></div>
              <div><span className="text-text-muted">Chunks:</span> <span className="font-semibold text-text-navy">{docDetail.chunk_count ?? '—'}</span></div>
              <div className="col-span-2 break-all"><span className="text-text-muted">SHA-256:</span> <span className="font-mono text-text-navy">{docDetail.sha256}</span></div>
              <div className="col-span-2"><span className="text-text-muted">Retrieved At:</span> <span className="text-text-navy">{docDetail.retrieved_at}</span></div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
