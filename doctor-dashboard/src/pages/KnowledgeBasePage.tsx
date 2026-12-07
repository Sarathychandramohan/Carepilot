import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { BookOpen, ExternalLink, Search, ShieldCheck } from 'lucide-react';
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

export function KnowledgeBasePage() {
  const [search, setSearch] = useState('');
  const [sourceFilter, setSourceFilter] = useState('');

  const { data: stats } = useQuery({
    queryKey: ['kb', 'stats'],
    queryFn: () => apiClient.get<KBStatsResponse>('/api/kb/stats'),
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
        {stats && (
          <div className="flex items-center space-x-2 text-xs">
            <span className="px-3 py-1.5 rounded-full bg-blue-50 text-primary font-semibold border border-blue-200">
              Snapshot {stats.snapshot_id} · {stats.total_documents} docs · {stats.total_chunks} chunks
            </span>
          </div>
        )}
      </div>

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
                      {doc.doc_id}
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
    </div>
  );
}
